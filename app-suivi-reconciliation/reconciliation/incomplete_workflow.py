"""Aperçu et correction/rapprochement atomiques, incomplets et Envoyé SAGE."""

from copy import copy
from decimal import Decimal
from uuid import uuid5

from django.core.exceptions import ValidationError
from django.db import transaction
from reconciliation_contract import digest, money

from .business import (_locked_inventory, _request, confirm_inventory_link, correct_inventory,
                       selection_summary, validate_adjustment)
from .incomplete_accounting import comparison_amount, missing_labels
from .models import AtlasAdjustment, CampaignAction


def tolerance_for(inventory):
    """Même tolérance que confirm_inventory_link, indépendante du cadrage."""
    return money(inventory.campaign.metadata.get("tolerance", "0.01"))


def workflow_summary(inventory, user, entry_ids, values, *, amounts=None):
    """Simule la correction en mémoire ; aucune écriture, même provisoire."""
    original_reference = comparison_amount(inventory)
    sent = inventory.data.get("bap_status") == "Envoyé SAGE"
    initial_summary = selection_summary(inventory, user, entry_ids, amounts=amounts) if sent else None
    proposed_amount = initial_summary["sage_total"].quantize(Decimal("0.01")) if sent else None
    if sent and values.get("apply_correction"):
        total = initial_summary["sage_total"]
        if (original_reference is None or total != proposed_amount
                or total * original_reference < 0
                or abs(total) <= abs(original_reference) + tolerance_for(inventory)):
            raise ValidationError("La sélection ne justifie pas cet ajustement du montant retenu.")
        # Le montant corrigé vient de la sélection rechargée, jamais du champ caché.
        values = {**values, "corrected_amount": proposed_amount}
    proposed = inventory
    if values.get("apply_correction"):
        amount = validate_adjustment(inventory, reason="AMOUNT", amount=values["corrected_amount"],
                                     comment=values["correction_comment"])
        proposed = copy(inventory)
        proposed._state = copy(inventory._state)
        proposed._state.fields_cache = inventory._state.fields_cache.copy()
        proposed.adjustment = AtlasAdjustment(inventory=proposed, reason="AMOUNT", amount=amount, active=True)
    summary = (initial_summary if sent and not values.get("apply_correction") else
               selection_summary(proposed, user, entry_ids, amounts=amounts))
    tolerance = tolerance_for(inventory)
    reference, total, gap = summary["reference"], summary["sage_total"], summary["gap"]
    try:
        target = total.quantize(Decimal("0.01"))
        validate_adjustment(inventory, reason="AMOUNT", amount=target, comment="Préremplissage proposé")
        if sent and target != total:
            raise ValidationError("Une correction exige un montant à deux décimales.")
        can_prefill = True
    except ValidationError:
        can_prefill = False
    summary.update(original_reference=original_reference, tolerance=tolerance,
        within_tolerance=gap is not None and abs(gap) <= tolerance and reference * total >= 0,
        can_prefill=can_prefill,
        proposed_amount=total.quantize(Decimal("0.01")),
        offer_correction=bool(sent and can_prefill and original_reference is not None
                              and total * original_reference >= 0
                              and abs(total) > abs(original_reference) + tolerance),
        adjustment_gap=total - original_reference if original_reference is not None else None)
    return summary


@transaction.atomic
def confirm_workflow(pk, user, *, entry_ids, values, amounts=None):
    """Réutilise les deux services sous une transaction commune et leurs verrous.

    Une erreur d'affectation annule aussi la correction. L'événement LINK existant
    porte l'empreinte complète de la demande, sans événement d'audit supplémentaire.
    Les répétitions identiques sont sans effet ; une UUID réemployée différemment est refusée.
    """
    inventory = _locked_inventory(pk, user)
    sent = inventory.data.get("bap_status") == "Envoyé SAGE"
    if not sent and not missing_labels(inventory):
        raise ValidationError("Ce parcours est réservé aux Comptabilisés incomplets.")
    payload = {"kind": "INCOMPLETE_WORKFLOW", "ids": sorted(str(value) for value in entry_ids),
        "version": values["version"], "comment": values["comment"].strip(),
        "replace": values["replace_existing"], "correct": values["apply_correction"],
        "amount": str(values["corrected_amount"]) if values["apply_correction"] else None,
        "correction_comment": values["correction_comment"].strip() if values["apply_correction"] else ""}
    if sent:
        payload["kind"] = "MANUAL_WORKFLOW"
        payload["allocations"] = {str(k): str(v) for k, v in sorted((amounts or {}).items())}
    fingerprint = digest(payload)
    previous = CampaignAction.objects.filter(request_id=values["request_id"]).first()
    if previous:
        if previous.inventory_id != pk or previous.after.get("workflow_request_hash") != fingerprint:
            raise ValidationError("Cette soumission a déjà été utilisée pour une autre action.")
        return inventory
    _request(inventory, values["request_id"], payload, values["version"])
    if sent and values["apply_correction"]:
        if not values["comment"].strip() or not values["correction_comment"].strip():
            raise ValidationError("Justifiez la correction et le rapprochement.")
        summary = workflow_summary(inventory, user, entry_ids, values, amounts=amounts)
        values = {**values, "corrected_amount": summary["reference"]}
    if values["apply_correction"]:
        inventory = correct_inventory(pk, user, reason="AMOUNT", amount=values["corrected_amount"],
            comment=values["correction_comment"], expected_version=values["version"],
            request_id=uuid5(values["request_id"], "correction"))
    result = confirm_inventory_link(pk, user, entry_ids=entry_ids, comment=values["comment"],
        expected_version=inventory.business_version, replace_existing=values["replace_existing"],
        request_id=values["request_id"], amounts=amounts)
    event = CampaignAction.objects.get(request_id=values["request_id"])
    event.after["workflow_request_hash"] = fingerprint
    # Complète l'événement créé dans cette transaction, avant toute publication.
    event.save(update_fields=["after"])
    return result
