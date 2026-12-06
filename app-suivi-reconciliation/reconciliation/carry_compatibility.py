"""Compatibilité métier des sources, distincte pour correction et rapprochement."""

from imports_app.metrics import measured

from .business import source_amount

IDENTITY = ("source_id", "project_code", "fiscal_year", "bap_status", "currency")
REVIEW_FIELDS = (
    "total_project_charges",
    "total_sage_charges",
    "sage_document_number",
    "accounting_date",
    "sage_third_party_code",
    "display_bap",
    "atlas_label",
)
POLICIES = (
    "schema_version",
    "amount_field",
    "tolerance",
    "sage_exclusions",
    "validation_policy",
    "matching_tolerances",
    "sage_amount_currency",
)
LABELS = {
    "source_id": "Identité Atlas",
    "project_code": "Projet",
    "fiscal_year": "Exercice",
    "bap_status": "Statut source",
    "currency": "Devise",
    "total_project_charges": "Charges projet Atlas",
    "total_sage_charges": "Charges Sage dans Atlas",
    "sage_document_number": "Pièce dans Atlas",
    "accounting_date": "Date comptable",
    "sage_third_party_code": "Tiers",
    "display_bap": "Référence BAP",
    "atlas_label": "Libellé Atlas",
}


def reference_field(inventory):
    from reconciliation_contract import money

    data = inventory.data
    if data.get("bap_status") == "Comptabilisé":
        return inventory.campaign.metadata.get("amount_field") or "total_sage_charges"
    if (
        data.get("sage_document_number")
        and data.get("accounting_date")
        and money(data.get("total_sage_charges")) is not None
    ):
        return "total_sage_charges"
    return "total_project_charges"


@measured("carry_source_comparison")
def compatibility(old, current, correction=None, old_review=None):
    """Les informations BAP, libellés de présentation et dates de modification ne bloquent pas."""
    identity = [
        f"{LABELS[field]} modifié."
        for field in IDENTITY
        if old.data.get(field) != current.data.get(field)
    ]
    correction_reasons = list(identity)
    before, after = source_amount(old), source_amount(current)
    absorbed = bool(
        correction
        and correction.reason == "AMOUNT"
        and before != after
        and after == correction.amount
        and not identity
        and reference_field(old) == reference_field(current)
    )
    if (
        correction
        and (before != after or reference_field(old) != reference_field(current))
        and not absorbed
    ):
        correction_reasons.append("Montant source Atlas de référence modifié.")
    if old.campaign.metadata.get("sage_amount_currency") != current.campaign.metadata.get(
        "sage_amount_currency"
    ):
        correction_reasons.append("Politique de devise modifiée.")
    review_reasons = list(identity)
    old_values = {**old.data}
    old_values.setdefault(
        "display_bap", old_review.source.get("sage_bap_number", "") if old_review else ""
    )
    for field in REVIEW_FIELDS:
        before_value, after_value = old_values.get(field), current.data.get(field)
        if field == "display_bap":
            before_value, after_value = before_value or "", after_value or ""
        if before_value != after_value:
            if absorbed and field == reference_field(old):
                continue
            review_reasons.append(f"{LABELS[field]} modifié.")
    if any(
        old.campaign.metadata.get(key) != current.campaign.metadata.get(key) for key in POLICIES
    ):
        review_reasons.append("Politique de rapprochement ou de calcul modifiée.")
    return correction_reasons, review_reasons, absorbed
