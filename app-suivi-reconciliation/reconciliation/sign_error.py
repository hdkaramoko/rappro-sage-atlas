"""Preuve en lecture seule d'une inversion exacte sur une Comptabilisée complète."""

from decimal import Decimal
from contextlib import contextmanager
from contextvars import ContextVar

from django.core.exceptions import ValidationError
from reconciliation_contract import STANDARD, control_identity, digest, money
from reconciliation_contract.sage_inventory import CAPABILITY

carry_origin = ContextVar("sign_error_carry_origin", default=None)


@contextmanager
def technical_carry(correction, proposal):
    """Distingue la reprise technique de l'acte humain d'origine dans l'audit."""
    token = carry_origin.set({"origin_inventory": proposal["origin_inventory"],
        "origin_campaign": proposal["origin_campaign"], "actor_id": correction.actor_id,
        "origin_date": correction.updated_at.isoformat()})
    try:
        yield
    finally:
        carry_origin.reset(token)


def sign_error_preview(inventory):
    """Les écritures métier revérifient cette preuve sous le verrou de campagne."""
    from .business import source_amount
    from .incomplete_accounting import missing_mask
    from .models import ControlContribution, GeneratedSalaryLine, ManualAllocation
    from .partial_allocation import entry_balances

    def refuse(message):
        raise ValidationError(message + " Réexaminez la ligne ou annulez l'affectation incompatible.")

    campaign, data = inventory.campaign, inventory.data
    if (not campaign.is_current or not campaign.published or not inventory.present
            or CAPABILITY not in campaign.metadata.get("capabilities", [])):
        refuse("La campagne ou l'inventaire SAGE n'est pas disponible pour cette correction.")
    if data.get("bap_status") != "Comptabilisé" or missing_mask(data, inventory.fiscal_year):
        refuse("L'erreur de signe concerne uniquement les lignes Comptabilisées complètes avec pièce SAGE.")
    identity = control_identity(data)
    if identity["strategy"] != STANDARD or inventory.ods_scope:
        refuse("Cette identité comptable nécessite un traitement de groupe.")
    source = source_amount(inventory)
    if (source is None or source == 0 or abs(source) >= Decimal("10000000000000000")
            or source != source.quantize(Decimal("0.01"))):
        refuse("Le montant source doit être connu, non nul et représentable à deux décimales.")
    correction = getattr(inventory, "adjustment", None)
    if correction and correction.active and correction.reason != "SIGN_ERROR":
        refuse("Une correction d'un autre motif est déjà active.")
    link = getattr(inventory, "inventory_match", None)
    if link and link.active or ManualAllocation.objects.filter(link__inventory=inventory, active=True).exists():
        refuse("Une association ou ventilation est déjà active.")
    # Une seule source Atlas : sa contribution naturelle à C n'est pas une réservation concurrente.
    others = campaign.inventory.filter(present=True, control_key=inventory.control_key).exclude(pk=inventory.pk)
    if others.exists():
        refuse("Plusieurs lignes Atlas partagent cette pièce comptable.")
    entries = list(campaign.sage_inventory.filter(project_code=inventory.project_code,
        fiscal_year=inventory.fiscal_year, document=data["sage_document_number"])[:2])
    if len(entries) != 1:
        refuse("La preuve SAGE est absente ou ambiguë.")
    entry = entries[0]
    if (not entry.eligible or not entry.data.get("entry", {}).get("identity_complete")
            or entry.control_key != inventory.control_key
            or control_identity(entry.data["entry"], sage=True) != identity
            or money(entry.data["entry"].get("amount")) != entry.amount
            or entry.amount != -source):
        refuse("La preuve SAGE n'est pas compatible avec l'inversion exacte du montant source.")
    if campaign.sage_inventory.filter(entry_ref=entry.entry_ref).exclude(pk=entry.pk).exists():
        refuse("L'identité de la preuve SAGE est ambiguë.")
    if (ManualAllocation.objects.filter(entry=entry, active=True).exists()
            or ControlContribution.objects.filter(control__campaign=campaign,
                control__key=inventory.control_key).exists()
            or GeneratedSalaryLine.objects.filter(active=True, entry_ref=entry.entry_ref).exists()
            or entry_balances(inventory, [entry])[entry.pk] != entry.amount):
        refuse("La preuve SAGE est déjà consommée ou réservée.")
    control = campaign.global_controls.filter(key=inventory.control_key).first()
    current = (control.current_data or control.data) if control else {}
    if (not control or current.get("odg") or current.get("state") in ("EXCLU", "INDETERMINE")
            or money(current.get("confirmed_sent_total")) != 0):
        refuse("La capacité du contrôle comptable nécessite un réexamen.")
    # Empreinte indépendante des PK/références techniques renouvelées à l'import.
    proof = digest({"entry": {k: v for k, v in entry.data["entry"].items() if k != "ref"},
                    "attributes": entry.data.get("attributes", {}), "eligible": entry.eligible})
    retained = correction.amount if correction and correction.active else source
    return {"source": source, "target": -source, "entry": entry, "proof": proof,
            "gap_before": retained - entry.amount, "gap_after": -source - entry.amount}
