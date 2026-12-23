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
    from .business import contribution_is_current

    entries = list(entries)
    used = defaultdict(Decimal)
    for allocation in ManualAllocation.objects.filter(
        entry_id__in=[e.pk for e in entries],
        active=True,
        link__active=True,
    ).exclude(link__inventory=inventory):
        used[allocation.entry_id] += allocation.amount
    blocked = set()
    # Une ligne créée dans Équinoxe consomme déjà sa référence SAGE.
    # Son annulation doit précéder un nouveau rapprochement manuel.
    from .models import GeneratedSalaryLine
    blocked.update(GeneratedSalaryLine.objects.filter(active=True,
        entry_ref__in=[e.entry_ref for e in entries]).values_list('entry_ref', flat=True))
    contributions = (
        ControlContribution.objects.filter(
            control__campaign=inventory.campaign,
            control__key__in={e.control_key for e in entries},
            line__state="VALIDATED",
        )
        .exclude(line__transaction__business_key=inventory.business_key)
        .select_related(
            "line__transaction__project",
            "line__group",
            "line__campaign",
            "control",
        )
    )
    for contribution in contributions:
        if contribution_is_current(contribution):
            blocked.update(contribution.entries)
    # Une source Comptabilisé peut consommer sans ligne d'affectation. Ne pas
    # proposer de nouveau son écriture sous prétexte que la pièce a encore du solde.
    accounted = list(
        inventory.campaign.inventory.filter(
            present=True,
            control_key__in={e.control_key for e in entries},
            data__bap_status="Comptabilisé",
        )
        .exclude(pk=inventory.pk)
        .select_related("adjustment", "inventory_match")
    )
    if accounted:
        from .business import retained_amount

        by_control = defaultdict(list)
        for ref, key, amount in inventory.campaign.sage_inventory.filter(
            control_key__in={e.control_key for e in entries},
        ).values_list("entry_ref", "control_key", "amount"):
            by_control[key].append((ref, amount))
        for source in accounted:
            source.campaign = inventory.campaign
            link = getattr(source, "inventory_match", None)
            if link and link.active:
                continue  # Ses parts sont déjà réservées ci-dessus.
            amount = retained_amount(source)
            if amount == 0:
                continue
            candidates = by_control[source.control_key]
            matches = [
                ref
                for ref, value in candidates
                if amount is not None
                and value is not None
                and value * amount >= 0
                and abs(value - amount) <= Decimal("0.01")
            ]
            # Sans preuve de ventilation, ne jamais inventer un solde analytique.
            blocked.update(matches or [ref for ref, _ in candidates])
    return {
        e.pk: None
        if e.amount is None
        else Decimal(0)
        if e.entry_ref in blocked
        else e.amount - used[e.pk]
        for e in entries
    }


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
