"""Préparation en lecture seule et confirmation humaine atomique d'un groupe."""

import json
from decimal import Decimal

from django.core import signing
from django.core.exceptions import PermissionDenied, ValidationError
from django.core.serializers.json import DjangoJSONEncoder
from django.db import transaction
from reconciliation_contract import STANDARD, control_identity, digest, money
from reconciliation_contract.matching_policy import rule_tolerance

from .models import (
    Campaign,
    CampaignInventory,
    ControlContribution,
    LineReview,
    ManualAllocation,
    ReconciliationTransaction,
    ReviewEvent,
    ReviewGroup,
)
from .history import history_batch
from .multiple_review import allocation_plan, candidates_for, diagnose_plan, selected_entries
from .review import FIELDS, decide, effective, is_current, locked_group_current_checks, signature

SALT = "human-group-review-v1"


def _members(group, campaign, user):
    lines = list(
        LineReview.objects.filter(group=group, campaign=campaign).select_related(
            "transaction__project", "group", "campaign", "inventory_link"
        )
    )
    allowed = set(
        ReconciliationTransaction.objects.visible_for(user)
        .filter(pk__in=[line.transaction_id for line in lines])
        .values_list("pk", flat=True)
    )
    if (
        not user.is_authenticated
        or not user.is_active
        or any(line.transaction_id not in allowed for line in lines)
    ):
        raise PermissionDenied
    return sorted(lines, key=lambda line: (line.transaction.source_id, line.pk))


def _basis(group, campaign, lines):
    """Signe aussi les réservations concurrentes et corrections, jamais leur affichage."""
    keys = {digest(control_identity(e, sage=True)) for e in candidates_for(lines[0]).values()}
    controls = campaign.controls.filter(key__in=keys)
    data = {
        "group": [group.pk, group.version],
        "campaign": [campaign.pk, campaign.metadata],
        "lines": [
            [
                line.pk,
                line.version,
                line.state,
                signature(line),
                line.values,
                line.manual_assignment,
            ]
            for line in lines
        ],
        "controls": list(controls.order_by("pk").values("key", "data")),
        "contributions": list(
            ControlContribution.objects.filter(control__in=controls)
            .order_by("pk")
            .values("line_id", "control_id", "amount", "entries")
        ),
        "manual": list(
            ManualAllocation.objects.filter(
                entry__campaign=campaign, active=True, entry__entry_ref__in=candidates_for(lines[0])
            )
            .order_by("pk")
            .values("entry_id", "amount")
        ),
        "adjustments": list(
            CampaignInventory.objects.filter(
                campaign=campaign,
                business_key__in=[line.transaction.business_key for line in lines],
            )
            .order_by("pk")
            .values(
                "business_key",
                "business_version",
                "adjustment__version",
                "adjustment__active",
                "adjustment__amount",
            )
        ),
    }
    return digest(json.loads(json.dumps(data, cls=DjangoJSONEncoder)))


def _reference_amounts(campaign, lines):
    from .business import retained_amount

    inventory = {
        row.business_key: row
        for row in CampaignInventory.objects.filter(
            campaign=campaign,
            present=True,
            business_key__in=[line.transaction.business_key for line in lines],
        ).select_related("campaign", "adjustment")
    }
    return {
        line.pk: retained_amount(inventory[line.transaction.business_key])
        if line.transaction.business_key in inventory
        else line.transaction.total_project_charges
        for line in lines
    }


def _equivalence(entry, raw):
    # Identités comptable/analytique exclues ; toutes les caractéristiques métier
    # disponibles sont conservées. Deux montants égaux seuls ne suffisent jamais.
    return digest(
        {
            "entry": {
                key: value
                for key, value in entry.items()
                if key not in ("ref", "line", "analytic_line")
            },
            "business": {
                key: value
                for key, value in raw.items()
                if key not in ("entry_ref", "N° de ligne comptable", "N° de ligne Analytique")
            },
        }
    )


def prepare_group(line, user):
    """Aucun écrit. Les candidats ambigus restent à répartir explicitement."""
    campaign, group = line.campaign, line.group
    if not campaign or not campaign.is_current or not campaign.published:
        raise ValidationError("La validation collective exige une campagne courante publiée.")
    if campaign.metadata.get("schema_version") != 3 or group.match_status != "MATCHED":
        raise ValidationError("Ce groupe ne dispose pas de preuves Sage v3 uniques.")
    lines = _members(group, campaign, user)
    if not lines:
        raise ValidationError("Le groupe est vide.")
    if any(item.state == "VALIDATED" and not is_current(item) for item in lines):
        raise ValidationError("Révisez les validations obsolètes avant de traiter ce groupe.")
    if any(item.state == "REJECTED" for item in lines):
        raise ValidationError(
            "Une ligne a été refusée. Réexaminez-la individuellement "
            "avant la validation collective."
        )
    candidates = candidates_for(line)
    if not candidates or any(
        control_identity(e, sage=True)["strategy"] != STANDARD for e in candidates.values()
    ):
        raise ValidationError("ODS/ODG ou preuves absentes : utilisez le parcours existant.")
    raw_candidates = {
        raw["entry_ref"]: raw for candidate in group.evidence for raw in candidate.get("rows", [])
    }
    keys = {digest(control_identity(e, sage=True)) for e in candidates.values()}
    contributions = ControlContribution.objects.filter(
        control__campaign=campaign, control__key__in=keys
    )
    reserved = set(ref for refs in contributions.values_list("entries", flat=True) for ref in refs)
    reserved.update(
        ManualAllocation.objects.filter(active=True, entry__campaign=campaign)
        .filter(entry__entry_ref__in=candidates)
        .values_list("entry__entry_ref", flat=True)
    )
    available_entries = sorted(
        (e for e in candidates.values() if e["ref"] not in reserved and e["identity_complete"]),
        key=lambda e: (e["document"], e["line"], e["analytic_line"], e["ref"]),
    )
    equivalences = {
        ref: _equivalence(entry, raw_candidates[ref]) for ref, entry in candidates.items()
    }
    amounts = _reference_amounts(campaign, lines)
    rows = []
    for item in lines:
        fixed = item.state == "VALIDATED"
        choices = [] if fixed else [e for e in available_entries if e["ref"] not in reserved]
        compatible = [
            e
            for e in choices
            if amounts[item.pk] is not None
            and money(e["amount"]) is not None
            and abs(money(e["amount"]) - amounts[item.pk])
            <= rule_tolerance(group.rule, campaign.metadata.get("matching_tolerances"))
            and money(e["amount"]) * amounts[item.pk] >= 0
            and (
                not item.transaction.sage_third_party_code
                or e["third_party"] == item.transaction.sage_third_party_code.strip().upper()
            )
            and (
                not item.transaction.sage_document_number
                or e["document"] == item.transaction.sage_document_number.strip().upper()
            )
            and (
                not item.transaction.accounting_date
                or e["date"] == str(item.transaction.accounting_date)
            )
            and (
                not item.transaction.sage_bap_number
                or str(raw_candidates[e["ref"]].get("Référence", "")).strip().upper()
                == item.transaction.sage_bap_number.strip().upper()
            )
        ]
        proposed = []
        draft = [entry["ref"] for entry in item.manual_assignment]
        if not fixed and draft and set(draft).issubset({e["ref"] for e in choices}):
            proposed = draft
            reserved.update(proposed)
        elif compatible and len({equivalences[e["ref"]] for e in compatible}) == 1:
            proposed = [compatible[0]["ref"]]
            reserved.update(proposed)
        rows.append(
            {
                "line": item,
                "amount": amounts[item.pk],
                "fixed": fixed,
                "choices": choices,
                "refs": proposed,
                "allocated": effective(item)["amount"] if fixed else None,
            }
        )
    # Tous les sélecteurs exposent les mêmes écritures disponibles, y compris
    # celles proposées ailleurs : la permutation porte uniquement sur le brouillon.
    choices = available_entries
    for row in rows:
        row["choices"] = choices
        row["selected"] = [candidates[ref] for ref in row["refs"]]
        assigned = row["line"].manual_assignment
        if not assigned and row["line"].automatic_assignment.get("entry"):
            assigned = [row["line"].automatic_assignment["entry"]]
        row["assigned"] = assigned
    atlas_total = (
        sum(amounts.values(), Decimal(0))
        if all(value is not None for value in amounts.values())
        else None
    )
    token = signing.dumps(
        {"group": group.pk, "campaign": campaign.pk, "basis": _basis(group, campaign, lines)},
        salt=SALT,
    )
    return {
        "rows": rows,
        "token": token,
        "entries": choices,
        "initial": {str(row["line"].pk): row["refs"] for row in rows if not row["fixed"]},
        "tolerance": str(rule_tolerance(group.rule, campaign.metadata.get("matching_tolerances"))),
        "pending": sum(not row["fixed"] for row in rows),
        "validated": sum(row["fixed"] for row in rows),
        "available": sum((money(e["amount"]) or Decimal(0) for e in choices), Decimal(0)),
        "sage_count": len(candidates),
        "sage_total": group.sage_total,
        "atlas_total": atlas_total,
        "global_gap": atlas_total - group.sage_total
        if atlas_total is not None and group.sage_total is not None
        else None,
    }


def prepare_confirmation(group, proposal, assignments):
    """Prépare et contrôle toutes les affectations, sans enregistrer de décision."""
    pending = [row for row in proposal["rows"] if not row["fixed"]]
    if not pending or set(assignments) != {str(row["line"].pk) for row in pending}:
        raise ValidationError("Renseignez exactement les lignes restant à valider.")
    campaign = pending[0]["line"].campaign
    plans, used, total = [], set(), Decimal(0)
    for row in pending:
        item = row["line"]
        refs = assignments[str(item.pk)]
        if not isinstance(refs, list) or not refs or any(not isinstance(ref, str) for ref in refs):
            raise ValidationError(f"Ligne {item.transaction.source_id} : affectation manquante.")
        if used.intersection(refs):
            raise ValidationError("Une écriture Sage est attribuée à plusieurs lignes.")
        used.update(refs)
        selection = selected_entries(item, refs)
        if any(money(e["amount"]) is None for e in selection):
            raise ValidationError("Une écriture sélectionnée ne possède pas de montant fiable.")
        amount = sum((money(e["amount"]) for e in selection), Decimal(0))
        if (
            row["amount"] is None
            or abs(amount - row["amount"])
            > rule_tolerance(group.rule, campaign.metadata.get("matching_tolerances"))
            or amount * row["amount"] < 0
        ):
            raise ValidationError(
                f"Ligne {item.transaction.source_id} : écart hors tolérance. "
                "Corrigez la répartition ou le montant Atlas."
            )
        documents, dates = {e["document"] for e in selection}, {e["date"] for e in selection}
        resolved = effective(item)
        for field, distinct in (("document", documents), ("date", dates)):
            if len(distinct) == 1:
                resolved[field] = next(iter(distinct))
            elif str(resolved[field]) not in distinct:
                raise ValidationError(
                    "Plusieurs pièces/dates : précisez la valeur principale "
                    "dans la validation individuelle."
                )
        resolved.update(status="Comptabilisé", amount=amount)
        values = {field: {"mode": "SET", "value": str(resolved[field])} for field in FIELDS}
        plan = allocation_plan(item, resolved, selection)
        # Contrôle des références déjà consommées avant réservation du brouillon.
        diagnose_plan(item, plan, manual=True)
        plans.append((item, values, refs, plan))
        total += amount
    fixed_total = sum((row["allocated"] for row in proposal["rows"] if row["fixed"]), Decimal(0))
    if group.sage_total is None or abs(total + fixed_total - group.sage_total) > Decimal("0.01"):
        raise ValidationError("La répartition complète ne correspond pas au total Sage du groupe.")
    return plans, total


def locked_group_request(line_id, user, token):
    """Recharge et verrouille la demande dans la transaction de son appelant."""
    anchor = LineReview.objects.get(pk=line_id)
    campaign = Campaign.all_objects.select_for_update().get(pk=anchor.campaign_id)
    group = ReviewGroup.objects.select_for_update().get(pk=anchor.group_id)
    lines = _members(group, campaign, user)
    if anchor.pk not in {line.pk for line in lines}:
        raise ValidationError("La composition du groupe a changé. Actualisez la proposition.")
    if not campaign.is_current or not campaign.published:
        raise ValidationError("La campagne est close. Rechargez la page.")
    try:
        claim = signing.loads(token, salt=SALT)
    except signing.BadSignature as exc:
        raise ValidationError("Proposition invalide. Rechargez la page.") from exc
    if claim.get("group") != group.pk or claim.get("campaign") != campaign.pk:
        raise ValidationError("Cette proposition appartient à un autre groupe.")
    anchor.group, anchor.campaign = group, campaign
    return anchor, campaign, group, lines, claim


@transaction.atomic
@history_batch
def confirm_group(line_id, user, *, token, assignments, comment=""):
    """Tout ou rien, verrou commun à decide/import/révision, rejeu sans nouvel écrit."""
    anchor, campaign, group, lines, claim = locked_group_request(line_id, user, token)
    request_key = digest({"token": token, "assignments": assignments, "comment": comment})
    previous = list(
        ReviewEvent.objects.filter(
            campaign=campaign,
            snapshot__collective_request=request_key,
            line_id__in=[item.pk for item in lines],
        ).select_related("line__group", "line__transaction__project")
    )
    if previous:
        if any(
            event.line.state != "VALIDATED"
            or not is_current(event.line)
            or event.line.version != event.snapshot["version"]
            for event in previous
        ):
            raise ValidationError("Cette opération a été révisée. Rechargez le groupe.")
        return len(previous), sum(
            (effective(event.line)["amount"] for event in previous), Decimal(0)
        )
    if claim.get("basis") != _basis(group, campaign, lines):
        raise ValidationError(
            "Le groupe ou les disponibilités Sage ont changé. Actualisez la proposition."
        )
    anchor.group, anchor.campaign = group, campaign
    proposal = prepare_group(anchor, user)
    plans, total = prepare_confirmation(group, proposal, assignments)
    # Réserver tout le groupe avant les contrôles de capacité et la première décision.
    for item, _, _, plan in plans:
        ControlContribution.objects.filter(control__campaign=campaign, line=item).delete()
        for control, amount, refs in plan:
            ControlContribution.objects.create(
                control=control, line=item, amount=amount, entries=refs
            )
    for item, _, _, plan in plans:
        if any(
            d["status"] not in ("BALANCED", "SHORTFALL") or d["shared_entries"] or d["shared_piece"]
            for d in diagnose_plan(item, plan, manual=True)
        ):
            raise ValidationError(
                "La répartition collective dépasse la capacité Sage "
                "ou partage une pièce hors du groupe."
            )
    from .business import collective_review_changes

    with collective_review_changes(), locked_group_current_checks():
        for item, values, refs, _ in plans:
            group.refresh_from_db()
            result = decide(
                item.pk,
                user,
                state="VALIDATED",
                values=values,
                comment=comment.strip()
                or "Validation collective du groupe — affectations individuelles confirmées.",
                expected_version=item.version,
                expected_group_version=group.version,
                expected_source=signature(item),
                manual_refs=refs,
                manual_confirm=True,
                acknowledge=True,
            )
            event = result.events.order_by("-pk").first()
            event.snapshot["collective_request"] = request_key
            event.save(update_fields=["snapshot"])
    return len(plans), total
