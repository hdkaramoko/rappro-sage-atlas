"""Résolution motivée et atomique d'une reprise incompatible."""

import json
from collections import defaultdict
from decimal import Decimal
from types import SimpleNamespace
from uuid import UUID, uuid5

from django import forms
from django.core.exceptions import PermissionDenied, ValidationError
from django.core.serializers.json import DjangoJSONEncoder
from django.db import transaction
from django.utils import timezone
from reconciliation_contract import STANDARD, digest

from imports_app.resumable import publication_lock

from . import business
from .business_carry import sage_identity
from .business_forms import BusinessActionForm
from .campaign_views import projects_for
from .models import (
    CampaignAction,
    CampaignInventory,
    ControlContribution,
    ReviewEvent,
)
from .reexamination import pending_event, resolution_context


class ReexaminationForm(BusinessActionForm):
    treatment = forms.ChoiceField(
        label="Comment souhaitez-vous traiter cette ligne ?", required=False,
        choices=[("PREVIOUS", "Reprendre la validation précédente"),
                 ("MODIFY", "Modifier le rapprochement"),
                 ("NONE", "Laisser la ligne non rapprochée")],
        widget=forms.RadioSelect,
    )
    comment = forms.CharField(
        label="Justification de la résolution",
        max_length=2000,
        widget=forms.Textarea(attrs={"rows": 2}),
    )
    pending_id = forms.IntegerField(widget=forms.HiddenInput)
    correction_action = forms.ChoiceField(
        label="Montant Atlas retenu",
        choices=[
            ("SOURCE", "Retenir le montant source courant"),
            ("KEEP", "Reconduire explicitement la correction précédente"),
            ("SET", "Saisir une nouvelle correction"),
        ],
    )
    amount = forms.DecimalField(
        label="Nouveau montant corrigé (€)",
        required=False,
        max_digits=18,
        decimal_places=2,
        localize=True,
    )
    review_action = forms.ChoiceField(
        label="Rapprochement",
        choices=[
            ("NONE", "Ne pas confirmer d'affectation Sage"),
            ("PREVIOUS", "Confirmer les affectations précédentes, après contrôle"),
            ("SELECT", "Confirmer une nouvelle sélection Sage"),
        ],
    )

    def __init__(self, *args, inventory, pending, history_visible=True, **kwargs):
        # Les champs masqués d'une autre action ne doivent ni bloquer ni altérer
        # la décision choisie. Les anciens clients restent pris en charge.
        if args and args[0] is not None and args[0].get("treatment") in ("PREVIOUS", "NONE"):
            data = args[0].copy()
            data["correction_action"], data["review_action"], data["amount"] = "SOURCE", "NONE", ""
            args = (data, *args[1:])
        elif args and args[0] is not None and args[0].get("correction_action") != "SET":
            data = args[0].copy()
            data["amount"] = ""
            args = (data, *args[1:])
        super().__init__(*args, **kwargs)
        self.inventory, self.pending = inventory, pending
        self.previous_available = False
        self.fields["replace_existing"].label = "Je confirme le remplacement de la décision actuelle."
        if inventory.data.get("bap_status") not in ("Envoyé SAGE", "Comptabilisé"):
            self.fields["correction_action"].choices = [("SOURCE", "Retenir la source courante")]
            self.fields["review_action"].choices = [("NONE", "Ne pas confirmer d'affectation Sage")]
            self.fields["amount"].widget = forms.HiddenInput()
        if not pending.after.get("adjustment") or not history_visible:
            self.fields["correction_action"].choices = [
                choice for choice in self.fields["correction_action"].choices if choice[0] != "KEEP"
            ]
        if (
            inventory.data.get("bap_status") != "Envoyé SAGE"
            or pending.after.get("migration_run")
            or not history_visible
            or not (pending.after.get("decision", {}).get("state") == "VALIDATED")
        ):
            self.fields["review_action"].choices = [
                choice for choice in self.fields["review_action"].choices if choice[0] != "PREVIOUS"
            ]

    def clean(self):
        values = super().clean()
        treatment = values.get("treatment")
        if treatment == "PREVIOUS":
            if not self.previous_available:
                self.add_error("treatment", "La reprise est indisponible. Choisissez une autre action.")
            values["review_action"] = "PREVIOUS"
            values["correction_action"] = "KEEP" if self.pending.after.get("adjustment") else "SOURCE"
        elif treatment == "NONE":
            values["review_action"] = "NONE"
            adjustment = getattr(self.inventory, "adjustment", None)
            values["correction_action"] = "SET" if adjustment and adjustment.active else "SOURCE"
            values["amount"] = business.retained_amount(self.inventory)
        elif treatment == "MODIFY" and values.get("review_action") == "PREVIOUS":
            self.add_error("review_action", "Choisissez une nouvelle sélection ou une correction sans rapprochement.")
        if values.get("correction_action") == "SET" and values.get("amount") is None:
            self.add_error("amount", "Renseignez le nouveau montant corrigé.")
        return values


def _previous_plan(inventory, pending, user):
    """Retrouve les preuves par contenu exact dans l'inventaire courant, jamais par montant seul."""
    old = CampaignInventory.objects.select_related("campaign").get(
        pk=pending.after["origin_inventory"]
    )
    if not projects_for(user).filter(code=old.project_code).exists():
        raise PermissionDenied
    if inventory.data.get("bap_status") != "Envoyé SAGE" or (
        old.project_code,
        old.fiscal_year,
        old.source_id,
    ) != (inventory.project_code, inventory.fiscal_year, inventory.source_id):
        raise ValidationError(
            "Les anciennes affectations ne peuvent pas être reconduites sous ce nouveau "
            "statut ou périmètre. Recherchez une nouvelle correspondance."
        )
    prior = (
        old.campaign.reviews.filter(source__source_id=old.source_id, project__code=old.project_code)
        .select_related("line")
        .first()
    )
    line = business.line_for(inventory)
    if not prior or line is None:
        raise ValidationError(
            "Décision précédente indisponible : recherchez une correspondance actuelle."
        )
    parts = list(
        ControlContribution.objects.filter(
            control__campaign=old.campaign, line=prior.line
        ).select_related("control")
    )
    legacy_link = getattr(old, "inventory_match", None)
    legacy_link = legacy_link if legacy_link and legacy_link.active else None
    if not parts and legacy_link:
        grouped = defaultdict(list)
        for allocation in legacy_link.allocations.filter(active=True).select_related("entry"):
            grouped[allocation.entry.control_key].append(allocation)
        parts = [
            SimpleNamespace(
                entries=[a.entry.entry_ref for a in values],
                amount=sum((a.amount for a in values), Decimal(0)),
            )
            for values in grouped.values()
        ]
    if not parts:
        raise ValidationError("Utilisez la recherche Sage pour confirmer une nouvelle sélection.")
    if any(not part.entries for part in parts):
        raise ValidationError(
            "Les anciennes références Sage ne sont pas démontrées. "
            "Choisissez une nouvelle sélection."
        )
    references = {ref for part in parts for ref in part.entries}
    previous = defaultdict(list)
    for entry in old.campaign.sage_inventory.filter(entry_ref__in=references):
        previous[entry.entry_ref].append(entry)
    current = defaultdict(list)
    for entry in inventory.campaign.sage_inventory.filter(
        project_code=inventory.project_code,
        fiscal_year=inventory.fiscal_year,
        document__in={e.document for rows in previous.values() for e in rows},
    ):
        current[sage_identity(entry)].append(entry)
    plans, selection, partial_amounts = [], {}, {}
    old_amounts = {a.entry.entry_ref: a.amount for a in legacy_link.allocations.filter(active=True).select_related("entry")} if legacy_link else {}
    for part in parts:
        mapped = []
        for ref in part.entries:
            before = previous[ref]
            found = current[sage_identity(before[0])] if len(before) == 1 else []
            if (
                len(found) != 1
                or not found[0].eligible
                or not found[0].data["entry"].get("identity_complete")
            ):
                raise ValidationError(
                    "Écriture Sage absente, modifiée ou ambiguë : "
                    "sélectionnez une correspondance actuelle."
                )
            mapped.append(found[0])
            selection[found[0].entry_ref] = found[0]
            if legacy_link:
                partial_amounts[str(found[0].pk)] = str(old_amounts[ref])
        if not mapped or len({e.control_key for e in mapped}) != 1:
            raise ValidationError("La répartition précédente n'est plus démontrée.")
        control = inventory.campaign.controls.filter(key=mapped[0].control_key).first()
        if not legacy_link and (not control or control.strategy != STANDARD or any(
            e.data["entry"] not in control.data["entries"] for e in mapped
        )):
            raise ValidationError("Preuves incompatibles avec les contrôles courants.")
        plans.append((control, part.amount, [e.entry_ref for e in mapped]))
    return (
        line,
        prior.decision,
        plans,
        [e.data["entry"] for e in selection.values()],
        partial_amounts if legacy_link else None,
    )


@transaction.atomic
@publication_lock(business_write=True)
@resolution_context()
def resolve_reexamination(
    pk,
    user,
    *,
    version,
    pending_id,
    request_id,
    comment,
    correction_action,
    review_action,
    amount=None,
    entry_ids=(),
    amounts=None,
):
    inventory = business._locked_inventory(pk, user)
    if not comment.strip():
        raise ValidationError("Justifiez la résolution du réexamen.")
    try:
        key = UUID(str(request_id))
    except (ValueError, TypeError) as exc:
        raise ValidationError("Identifiant de demande invalide.") from exc
    payload = json.loads(
        json.dumps(
            dict(
                version=version,
                pending=pending_id,
                comment=comment.strip(),
                correction=correction_action,
                review=review_action,
                amount=amount,
                entries=sorted(map(str, entry_ids)),
                actor=user.pk,
            ),
            cls=DjangoJSONEncoder,
        )
    )
    if amounts is not None:
        payload["amounts"] = json.loads(json.dumps(amounts, cls=DjangoJSONEncoder))
    fingerprint = digest(payload)
    previous = CampaignAction.objects.filter(request_id=key).first()
    if previous:
        if (
            previous.kind != "CARRY_RESOLVED"
            or previous.inventory_id != pk
            or previous.request_hash != fingerprint
            or previous.after.get("resolved_version") != inventory.business_version
        ):
            raise ValidationError("Cette demande a changé ou la résolution est devenue obsolète.")
        return inventory
    pending = pending_event(inventory)
    if not pending or pending.pk != pending_id or inventory.business_version != version:
        raise ValidationError("Le réexamen ou la ligne a changé. Actualisez la proposition.")
    if inventory.data.get("bap_status") not in ("Envoyé SAGE", "Comptabilisé") and (
        correction_action != "SOURCE" or review_action != "NONE"
    ):
        raise ValidationError(
            "Le statut courant impose de retenir la source sans confirmation Sage."
        )
    if correction_action not in ("KEEP", "SOURCE", "SET") or review_action not in (
        "NONE",
        "PREVIOUS",
        "SELECT",
    ):
        raise ValidationError("Choix de résolution inconnu.")
    if correction_action == "KEEP":
        prior = pending.after.get("adjustment")
        if not prior:
            raise ValidationError("Aucune correction précédente à reconduire.")
        old = CampaignInventory.objects.get(pk=pending.after["origin_inventory"])
        if not projects_for(user).filter(code=old.project_code).exists():
            raise PermissionDenied
        amount = prior["amount"]
        reason = prior["reason"]
        if reason == "SIGN_ERROR":
            # Même si la source est devenue égale à l'ancienne cible, KEEP ne
            # peut pas contourner l'éligibilité ni réinterpréter la correction.
            business.validate_adjustment(inventory, reason=reason, amount=amount, comment=comment)
    else:
        reason = "AMOUNT"
    plan = _previous_plan(inventory, pending, user) if review_action == "PREVIOUS" else None
    from .campaigns import save_decision_snapshot

    operation_before = business._snapshot(inventory)
    from .review import signature, source_snapshot

    with business.collective_review_changes():
        line = business.line_for(inventory)
        if line and line.state == "VALIDATED":
            from .revision import reopen_review

            reopen_review(
                line.pk,
                user,
                version=line.version,
                group_version=line.group.version,
                source=signature(line),
                comment=comment,
            )
            inventory.refresh_from_db()
        link = getattr(inventory, "inventory_match", None)
        if review_action == "NONE" and link and link.active:
            business.cancel_inventory_link(
                pk,
                user,
                comment=comment,
                expected_version=inventory.business_version,
                request_id=uuid5(key, "unlink"),
            )
            inventory.refresh_from_db()
        adjustment = getattr(inventory, "adjustment", None)
        if correction_action == "SOURCE":
            if adjustment and adjustment.active:
                business.correct_inventory(
                    pk,
                    user,
                    cancel=True,
                    comment=comment,
                    expected_version=inventory.business_version,
                    request_id=uuid5(key, "correction"),
                )
        elif business.money(amount) != business.retained_amount(inventory):
            business.correct_inventory(
                pk,
                user,
                reason=reason,
                amount=amount,
                comment=comment,
                expected_version=inventory.business_version,
                request_id=uuid5(key, "correction"),
            )
        inventory = CampaignInventory.objects.select_related("campaign", "adjustment").get(pk=pk)
        if review_action == "SELECT" or plan and plan[4] is not None:
            business.confirm_inventory_link(
                pk,
                user,
                entry_ids=plan[4] if plan else entry_ids,
                amounts=plan[4] if plan else amounts,
                comment=comment,
                expected_version=inventory.business_version,
                replace_existing=True,
                request_id=uuid5(key, "selection"),
            )
        elif plan:
            line, decision, plans, selection, _ = plan
            line.refresh_from_db()
            decision_before = business._snapshot(inventory)
            from .multiple_review import diagnose_plan

            if any(
                d["status"] not in ("BALANCED", "SHORTFALL") or d["shared_entries"]
                for d in diagnose_plan(line, plans, manual=True)
            ):
                raise ValidationError(
                    "Les affectations précédentes ne sont plus disponibles "
                    "ou dépassent la capacité Sage."
                )
            resolved = decision.get("effective", {})
            business.prepare_review_change(line, resolved, "VALIDATED", actor=user)
            from .campaigns import json_data
            from .intercampaign import _restore_line

            decision = {
                **decision,
                "actor_id": user.pk,
                "comment": comment,
                "origin_id": inventory.campaign_id,
                "validated_at": json_data(timezone.now()),
                "version": line.version + 1,
                "validation_source": "MANUAL",
            }
            _restore_line(line, inventory, decision, selection)
            line.group.version += 1
            line.group.save(update_fields=["version"])
            ControlContribution.objects.filter(
                control__campaign=inventory.campaign, line=line
            ).delete()
            ControlContribution.objects.bulk_create(
                [
                    ControlContribution(line=line, control=c, amount=a, entries=r)
                    for c, a, r in plans
                ]
            )
            ReviewEvent.objects.create(
                line=line,
                campaign=inventory.campaign,
                actor=user,
                snapshot={
                    "matching_decision": "REEXAMINATION_RESOLVED",
                    "state": "VALIDATED",
                    "version": line.version,
                    "values": line.values,
                    "comment": comment,
                    "source": source_snapshot(line),
                    "origin_campaign": pending.after["origin_campaign"],
                },
            )
            save_decision_snapshot(line)
            business._finish(
                inventory,
                user,
                uuid5(key, "decision"),
                fingerprint,
                "DECISION",
                decision_before,
                {c.key for c, _, _ in plans},
            )
        else:
            line = business.line_for(inventory)
            if line:
                ControlContribution.objects.filter(
                    control__campaign=inventory.campaign, line=line
                ).delete()
                line.state, line.manual_assignment, line.automatic_assignment = "DRAFT", [], {}
                line.version += 1
                line.updated_by, line.comment = user, comment
                line.validated_at, line.validation_origin = None, None
                line.source_signature = signature(line)
                line.save()
                line.group.version += 1
                line.group.save(update_fields=["version"])
                ReviewEvent.objects.create(
                    line=line,
                    campaign=inventory.campaign,
                    actor=user,
                    snapshot={
                        "matching_decision": "REEXAMINATION_RESOLVED",
                        "state": "DRAFT",
                        "version": line.version,
                        "comment": comment,
                        "values": line.values,
                    },
                )
                save_decision_snapshot(line)
    inventory.refresh_from_db()
    inventory.business_version += 1
    inventory.save(update_fields=["business_version"])
    CampaignAction.objects.create(
        inventory=inventory,
        actor=user,
        request_id=key,
        request_hash=fingerprint,
        kind="CARRY_RESOLVED",
        before={**operation_before, "pending": pending.pk},
        after={
            **business._snapshot(inventory),
            "request": payload,
            "resolved_version": inventory.business_version,
            "origin_campaign": pending.after["origin_campaign"],
        },
    )
    return inventory
