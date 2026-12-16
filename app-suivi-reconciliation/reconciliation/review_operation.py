"""Correction Atlas et décision de revue, sous une seule transaction métier."""

import json
from decimal import Decimal
from uuid import UUID, uuid5

from django.core.exceptions import PermissionDenied, ValidationError
from django.core.serializers.json import DjangoJSONEncoder
from django.db import transaction
from reconciliation_contract import STANDARD, control_identity, digest, is_ods, money

from imports_app.resumable import publication_lock
from .history import history_batch

from .business import (
    collective_review_changes,
    correct_inventory,
    retained_amount,
    validate_adjustment,
)
from .models import (
    Campaign,
    CampaignAction,
    CampaignInventory,
    LineReview,
    ReconciliationTransaction,
    ReviewGroup,
)
from .multiple_review import (
    allocation_plan,
    candidates_for,
    diagnose_plan,
    selected_entries,
    selection_values,
)
from .review import decide, effective, is_current, signature


def _payload(value):
    return json.loads(json.dumps(value, cls=DjangoJSONEncoder))


def _operation_request(inventory, user, request_id, payload):
    try:
        key = UUID(str(request_id))
    except (ValueError, TypeError, AttributeError) as exc:
        raise ValidationError("Identifiant de demande invalide. Actualisez le formulaire.") from exc
    fingerprint = digest(_payload({**payload, "actor": user.pk, "campaign": inventory.campaign_id}))
    previous = CampaignAction.objects.filter(request_id=key).first()
    if previous:
        if (
            previous.kind != "REVIEW_OPERATION"
            or previous.inventory_id != inventory.pk
            or previous.request_hash != fingerprint
        ):
            raise ValidationError(
                "Cet identifiant de demande a déjà été utilisé avec un contenu différent."
            )
        members = previous.after.get("members", [])
        rows = {
            line.pk: line
            for line in LineReview.objects.filter(pk__in=[m["id"] for m in members]).select_related(
                "transaction__project", "group", "campaign", "inventory_link"
            )
        }
        if not members or any(
            m["id"] not in rows
            or rows[m["id"]].version != m["version"]
            or rows[m["id"]].campaign_id != inventory.campaign_id
            or rows[m["id"]].state != "VALIDATED"
            or not is_current(rows[m["id"]])
            for m in members
        ):
            raise ValidationError(
                "Cette opération a été révisée ou ses sources ont changé. "
                "Actualisez la proposition."
            )
        return key, fingerprint, previous.after
    return key, fingerprint, None


def _remember(inventory, user, key, fingerprint, line_ids, total, payload):
    members = list(
        LineReview.objects.filter(pk__in=line_ids).order_by("pk").values("id", "version")
    )
    CampaignAction.objects.create(
        inventory=inventory,
        actor=user,
        request_id=key,
        request_hash=fingerprint,
        kind="REVIEW_OPERATION",
        before={"request": _payload(payload)},
        after={"members": members, "count": len(members), "total": str(total)},
    )


def _inventories(campaign, lines):
    rows = {
        row.business_key: row
        for row in CampaignInventory.objects.filter(
            campaign=campaign,
            present=True,
            business_key__in=[line.transaction.business_key for line in lines],
        ).select_related("adjustment", "inventory_match")
    }
    for row in rows.values():
        row.campaign = campaign
    return rows


def _corrections(lines, inventories, proposed_amounts, justification):
    """Valide les cibles et les no-op avant tout appel de correction."""
    allowed = {str(line.pk) for line in lines}
    if not isinstance(proposed_amounts, dict) or set(proposed_amounts) - allowed:
        raise ValidationError(
            "Les montants proposés contiennent une ligne non modifiable du groupe."
        )
    changes, targets = [], {}
    for line in lines:
        inventory = inventories.get(line.transaction.business_key)
        current = (
            retained_amount(inventory) if inventory else line.transaction.total_project_charges
        )
        targets[line.pk] = current
        if str(line.pk) not in proposed_amounts:
            continue
        raw = proposed_amounts[str(line.pk)]
        if current is None and raw in (None, ""):
            continue
        value = money(
            str(raw).replace("\u202f", "").replace("\u00a0", "").replace(" ", "").replace(",", ".")
        )
        if value is None:
            raise ValidationError(
                f"Ligne {line.transaction.source_id} : montant Atlas proposé invalide."
            )
        if value == current:
            continue
        if (
            inventory is None
            or inventory.data.get("bap_status") != "Envoyé SAGE"
            or line.state == "VALIDATED"
            or not inventory.campaign.is_current
            or not inventory.campaign.published
            or is_ods(inventory.data.get("sage_document_number", ""))
            or any(
                control_identity(entry, sage=True)["strategy"] != STANDARD
                for entry in candidates_for(line).values()
            )
            or getattr(inventory, "inventory_match", None)
            and inventory.inventory_match.active
            or getattr(inventory, "adjustment", None)
            and inventory.adjustment.active
            and inventory.adjustment.reason == "DUPLICATE"
        ):
            raise ValidationError(
                f"Ligne {line.transaction.source_id} : correction indisponible. "
                "Révisez une validation existante avant de la modifier."
            )
        if not justification.strip():
            raise ValidationError(
                "Une justification non vide est obligatoire pour modifier un montant Atlas."
            )
        if abs(value) >= Decimal("1e16"):
            raise ValidationError(
                "Le montant Atlas corrigé dépasse la capacité de stockage au centime."
            )
        if value == value.quantize(Decimal("0.01")):
            value = value.quantize(Decimal("0.01"))
        value = validate_adjustment(inventory, reason="AMOUNT", amount=value, comment=justification)
        targets[line.pk] = value
        changes.append((line, inventory, value))
    return changes, targets


def _apply(changes, user, key, justification):
    for line, inventory, value in changes:
        correct_inventory(
            inventory.pk,
            user,
            reason="AMOUNT",
            amount=value,
            comment=justification,
            expected_version=inventory.business_version,
            request_id=uuid5(key, f"atlas-correction:{line.pk}"),
        )


def _exact_correction_amount(changes, amounts):
    for line, _, value in changes:
        if amounts[line.pk] != value:
            raise ValidationError(
                f"Ligne {line.transaction.source_id} : le montant Sage affecté doit égaler "
                "exactement le montant Atlas corrigé au centime. La précision ou la "
                "répartition sélectionnée ne permet pas cette correction."
            )


@transaction.atomic
@publication_lock(business_write=True)
def confirm_individual(
    line_id,
    user,
    *,
    proposed_amount=None,
    justification="",
    request_id,
    inventory_version,
    **decision,
):
    """Vérifie la base initiale, corrige puis réutilise decide sans assouplissement."""
    anchor = LineReview.objects.get(pk=line_id)
    campaign = Campaign.all_objects.select_for_update().get(pk=anchor.campaign_id)
    group = ReviewGroup.objects.select_for_update().get(pk=anchor.group_id)
    line = (
        LineReview.objects.select_for_update()
        .select_related("transaction__project")
        .get(pk=line_id)
    )
    if (
        not user.is_active
        or not ReconciliationTransaction.objects.visible_for(user)
        .filter(pk=line.transaction_id)
        .exists()
    ):
        raise PermissionDenied
    if not campaign.is_current or not campaign.published or line.group_id != group.pk:
        raise ValidationError("La campagne ou le groupe a changé. Actualisez le formulaire.")
    line.group, line.campaign = group, campaign
    inventories = _inventories(campaign, [line])
    inventory = inventories.get(line.transaction.business_key)
    if inventory is None:
        raise ValidationError("L'inventaire Atlas de cette ligne n'est plus disponible.")
    if decision.get("state") != "VALIDATED":
        raise ValidationError(
            "Une correction de montant doit être confirmée avec un rapprochement validé."
        )
    proposed = {} if proposed_amount is None else {str(line.pk): proposed_amount}
    payload = {
        "kind": "INDIVIDUAL",
        "line": line.pk,
        "decision": decision,
        "amounts": proposed,
        "justification": justification,
        "inventory_version": inventory_version,
    }
    key, fingerprint, replay = _operation_request(inventory, user, request_id, payload)
    if replay:
        return line
    if (
        line.version != decision["expected_version"]
        or group.version != decision["expected_group_version"]
        or signature(line) != decision["expected_source"]
        or inventory.business_version != inventory_version
    ):
        raise ValidationError(
            "La ligne, sa correction ou les sources ont changé. Actualisez la proposition."
        )
    if line.state == "VALIDATED":
        raise ValidationError("Révisez le rapprochement avant de modifier cette ligne validée.")
    changes, _ = _corrections([line], inventories, proposed, justification)
    if changes:
        refs = decision.get("manual_refs")
        selection = line.manual_assignment if refs is None else selected_entries(line, refs)
        values = selection_values(
            line, decision["values"], selection, decision.get("selection_autofill", ())
        )
        resolved = effective(line, values)
        _exact_correction_amount(changes, {line.pk: resolved["amount"]})
        diagnose_plan(line, allocation_plan(line, resolved, selection), manual=bool(selection))
    with collective_review_changes():
        _apply(changes, user, key, justification)
        if changes:
            line.refresh_from_db()
            group.refresh_from_db()
            line.group, line.campaign = group, campaign
            decision = {
                **decision,
                "expected_version": line.version,
                "expected_group_version": group.version,
                "expected_source": signature(line),
                "comment": decision.get("comment", "").strip() or justification.strip(),
            }
        result = decide(line.pk, user, **decision)
    _remember(inventory, user, key, fingerprint, [line.pk], effective(result)["amount"], payload)
    return result


@transaction.atomic
@publication_lock(business_write=True)
@history_batch
def confirm_group_corrections(
    line_id, user, *, token, assignments, proposed_amounts, justification="", comment="", request_id
):
    from .group_review import (
        _basis,
        confirm_group,
        locked_group_request,
        prepare_confirmation,
        prepare_group,
    )

    anchor, campaign, group, lines, claim = locked_group_request(line_id, user, token)
    inventories = _inventories(campaign, lines)
    inventory = inventories.get(anchor.transaction.business_key)
    if inventory is None:
        raise ValidationError("L'inventaire Atlas de ce groupe n'est plus disponible.")
    payload = {
        "kind": "GROUP",
        "group": group.pk,
        "token": token,
        "assignments": assignments,
        "amounts": proposed_amounts,
        "justification": justification,
        "comment": comment,
    }
    key, fingerprint, replay = _operation_request(inventory, user, request_id, payload)
    if replay:
        return replay["count"], Decimal(replay["total"])
    if claim["basis"] != _basis(group, campaign, lines):
        raise ValidationError(
            "Le groupe, les corrections ou les disponibilités Sage ont changé. "
            "Actualisez la proposition."
        )
    proposal = prepare_group(anchor, user)
    pending = [row["line"] for row in proposal["rows"] if not row["fixed"]]
    changes, targets = _corrections(pending, inventories, proposed_amounts, justification)
    projected = {
        **proposal,
        "rows": [
            {**row, "amount": targets.get(row["line"].pk, row["amount"])}
            for row in proposal["rows"]
        ],
    }
    plans, _ = prepare_confirmation(group, projected, assignments)
    _exact_correction_amount(
        changes, {line.pk: effective(line, values)["amount"] for line, values, _, _ in plans}
    )
    with collective_review_changes():
        _apply(changes, user, key, justification)
        # The ORIGINAL request has already passed freshness checks under the same
        # campaign/group locks. This token represents only our authorized writes.
        if changes:
            anchor.refresh_from_db()
            group.refresh_from_db()
            anchor.group, anchor.campaign = group, campaign
            token = prepare_group(anchor, user)["token"]
        count, total = confirm_group(
            line_id, user, token=token, assignments=assignments, comment=comment
        )
    _remember(inventory, user, key, fingerprint, [line.pk for line in pending], total, payload)
    return count, total
