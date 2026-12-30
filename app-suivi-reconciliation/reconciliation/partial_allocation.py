"""Capacités exactes des écritures ; confirmations sérialisées par Campaign."""

from collections import defaultdict
from decimal import Decimal

from django.core.exceptions import ValidationError
from reconciliation_contract import money

from .models import ControlContribution, ManualAllocation


def entry_balances(inventory, entries):
    """Solde signé, hors décision remplacée ; les preuves moteur restent entières.

    Les allocations actives périmées restent réservées jusqu'à révision explicite.
    Les brouillons/refus n'ont pas d'allocation active. Une contribution moteur
    courante réserve chaque référence entière : sa ventilation n'est pas inférée.
    Le plafond de pièce est contrôlé séparément par les contrôles consolidés.
    """
    entries = list(entries)
    batch = EntryCapacityBatch(inventory.campaign, entries)
    return {entry.pk: batch.available(inventory, entry) for entry in entries}


class EntryCapacityBatch:
    """Les mêmes réservations que la confirmation, chargées une fois par lot.

    L'exclusion de la décision remplacée se fait en mémoire, par propriétaire.
    available() n'effectue aucune lecture SQL, y compris pour plusieurs dépenses.
    """

    def __init__(self, campaign, entries):
        from .business import contribution_is_current, retained_amount
        from .models import CampaignInventory, GeneratedSalaryLine

        entries = list(entries)
        keys = {e.control_key for e in entries}
        self.used = defaultdict(lambda: defaultdict(Decimal))
        self.review_owners = defaultdict(set)
        self.source_owners = defaultdict(set)
        for entry, owner, amount in ManualAllocation.objects.filter(
            entry_id__in=[e.pk for e in entries], active=True, link__active=True,
        ).values_list("entry_id", "link__inventory_id", "amount"):
            self.used[entry][owner] += amount
        self.generated = set(GeneratedSalaryLine.objects.filter(
            active=True, entry_ref__in=[e.entry_ref for e in entries],
        ).values_list("entry_ref", flat=True))
        contributions = list(ControlContribution.objects.filter(
            control__campaign=campaign, control__key__in=keys, line__state="VALIDATED",
        ).select_related("line__transaction__project", "line__group", "line__campaign", "control"))
        base = CampaignInventory.objects.filter(campaign=campaign, present=True)
        selected = base.filter(control_key__in=keys, data__bap_status="Comptabilisé").values("pk")
        business_keys = {c.line.transaction.business_key for c in contributions}
        if business_keys:
            selected = selected.union(base.filter(business_key__in=business_keys).values("pk"))
        inventories = list(base.filter(pk__in=selected).select_related("adjustment", "inventory_match"))
        indexed = {i.business_key: i for i in inventories}
        for inventory in inventories:
            inventory.campaign = campaign
        for contribution in contributions:
            owner = contribution.line.transaction.business_key
            inventory = indexed.get(owner)
            if inventory is not None and contribution_is_current(contribution, inventory):
                for ref in contribution.entries:
                    self.review_owners[ref].add(owner)
        by_control = defaultdict(list)
        for ref, key, amount in campaign.sage_inventory.filter(control_key__in=keys).values_list(
            "entry_ref", "control_key", "amount",
        ):
            by_control[key].append((ref, amount))
        for source in inventories:
            if source.data.get("bap_status") != "Comptabilisé" or source.control_key not in keys:
                continue
            link = getattr(source, "inventory_match", None)
            if link and link.active:
                continue
            amount = retained_amount(source)
            if amount == 0:
                continue
            candidates = by_control[source.control_key]
            matches = [ref for ref, value in candidates if amount is not None and value is not None
                       and value * amount >= 0 and abs(value - amount) <= Decimal("0.01")]
            for ref in matches or [ref for ref, _ in candidates]:
                self.source_owners[ref].add(source.pk)

    def available(self, inventory, entry):
        if entry.amount is None:
            return None
        if (entry.entry_ref in self.generated
                or self.review_owners[entry.entry_ref] - {inventory.business_key}
                or self.source_owners[entry.entry_ref] - {inventory.pk}):
            return Decimal(0)
        return entry.amount - sum((amount for owner, amount in self.used[entry.pk].items()
                                   if owner != inventory.pk), Decimal(0))


def assigned_amounts(entries, amounts=None):
    """Valide un montant explicite par sélection ; absence = sélection intégrale.

    Ne tronque jamais la précision et ne prend aucune tolérance sur la capacité.
    """
    expected = {str(e.pk) for e in entries}
    if amounts is not None and set(amounts) != expected:
        raise ValidationError("Renseignez un montant pour chaque écriture sélectionnée.")
    result = {}
    for entry in entries:
        raw = entry.amount if amounts is None else amounts[str(entry.pk)]
        value = money(raw)
        if (
            value is None
            or value.as_tuple().exponent < -9
            or len(value.as_tuple().digits) > 25
            or abs(value) >= Decimal("10000000000000000")
            or value == 0
            or entry.amount is None
            or value * entry.amount <= 0
            or abs(value) > abs(entry.amount)
        ):
            raise ValidationError(
                "Montant affecté invalide : vérifiez le signe, la précision et le montant SAGE."
            )
        result[entry.pk] = value
    return result


def posted_amounts(data):
    """None garde la compatibilité des anciens formulaires d'affectation intégrale."""
    keys = [key for key in data if key.startswith("allocation_")]
    if not keys:
        return None
    if any(len(data.getlist(key)) != 1 for key in keys):
        raise ValidationError("Montants affectés répétés.")
    from .business_forms import AllocationAmountField

    field = AllocationAmountField()
    return {key.removeprefix("allocation_"): str(field.clean(data[key])) for key in keys}


def piece_available(data):
    """Disponible signé de la pièce, partagé par les listes et le détail."""
    if not data or data.get("state") in ("INDETERMINE", "EXCLU"):
        return None
    sage, accounted, confirmed = (money(data.get(key)) for key in (
        "sage_total", "accounted_total", "confirmed_sent_total",
    ))
    return sage - accounted - confirmed if None not in (sage, accounted, confirmed) else None
