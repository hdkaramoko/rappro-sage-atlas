"""Aperçu sans écriture et confirmation atomique du parcours des incomplets."""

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


def workflow_summary(inventory, user, entry_ids, values):
    """Simule la correction en mémoire ; aucune écriture, même provisoire."""
    original_reference = comparison_amount(inventory)
    proposed = inventory
    if values.get("apply_correction"):
        amount = validate_adjustment(inventory, reason="AMOUNT", amount=values["corrected_amount"],
                                     comment=values["correction_comment"])
        proposed = copy(inventory)
        proposed._state = copy(inventory._state)
        proposed._state.fields_cache = inventory._state.fields_cache.copy()
        proposed.adjustment = AtlasAdjustment(inventory=proposed, reason="AMOUNT", amount=amount, active=True)
    summary = selection_summary(proposed, user, entry_ids)
    tolerance = tolerance_for(inventory)
    reference, total, gap = summary["reference"], summary["sage_total"], summary["gap"]
    try:
        validate_adjustment(inventory, reason="AMOUNT", amount=total, comment="Préremplissage proposé")
        can_prefill = True
    except ValidationError:
        can_prefill = False
    summary.update(original_reference=original_reference, tolerance=tolerance,
        within_tolerance=gap is not None and abs(gap) <= tolerance and reference * total >= 0,
        can_prefill=can_prefill,
        proposed_amount=total.quantize(Decimal("0.01")))
    return summary


@transaction.atomic
def confirm_workflow(pk, user, *, entry_ids, values):
    """Réutilise les deux services sous une transaction commune et leurs verrous.

    Une erreur d'affectation annule aussi la correction. L'événement LINK existant
    porte l'empreinte complète de la demande, sans événement d'audit supplémentaire.
    Les répétitions identiques sont sans effet ; une UUID réemployée différemment est refusée.
    """
    inventory = _locked_inventory(pk, user)
    if not missing_labels(inventory):
        raise ValidationError("Ce parcours est réservé aux Comptabilisés incomplets.")
    payload = {"kind": "INCOMPLETE_WORKFLOW", "ids": sorted(str(value) for value in entry_ids),
        "version": values["version"], "comment": values["comment"].strip(),
        "replace": values["replace_existing"], "correct": values["apply_correction"],
        "amount": str(values["corrected_amount"]) if values["apply_correction"] else None,
        "correction_comment": values["correction_comment"].strip() if values["apply_correction"] else ""}
    fingerprint = digest(payload)
    previous = CampaignAction.objects.filter(request_id=values["request_id"]).first()
    if previous:
        if previous.inventory_id != pk or previous.after.get("workflow_request_hash") != fingerprint:
            raise ValidationError("Cette soumission a déjà été utilisée pour une autre action.")
        return inventory
    _request(inventory, values["request_id"], payload, values["version"])
    if values["apply_correction"]:
        inventory = correct_inventory(pk, user, reason="AMOUNT", amount=values["corrected_amount"],
            comment=values["correction_comment"], expected_version=values["version"],
            request_id=uuid5(values["request_id"], "correction"))
    result = confirm_inventory_link(pk, user, entry_ids=entry_ids, comment=values["comment"],
        expected_version=inventory.business_version, replace_existing=values["replace_existing"],
        request_id=values["request_id"])
    event = CampaignAction.objects.get(request_id=values["request_id"])
    event.after["workflow_request_hash"] = fingerprint
    # Complète l'événement créé dans cette transaction, avant toute publication.
    event.save(update_fields=["after"])
    return result
