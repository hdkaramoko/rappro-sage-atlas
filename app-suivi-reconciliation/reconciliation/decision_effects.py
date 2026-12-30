"""Lecture des parts confirmées, distinctes de la référence de rapprochement.

Aucune écriture ni modification de retained_amount/comparison_amount. Le noyau
pur est commun à la projection de cadrage et à la reconstruction. Les preuves
de projection et capacités cumulées sont vérifiées par le lecteur par lots.
"""

from dataclasses import dataclass
from decimal import Decimal

from reconciliation_contract import money

ZERO = Decimal(0)


class InvalidDecisionEffect(ValueError):
    def __init__(self, code, message):
        super().__init__(message)
        self.code = code


@dataclass(frozen=True)
class ManualEffect:
    reference: Decimal
    sage_amount: Decimal
    allocations: tuple


def manual_effect(inventory, selected):
    """Lit une confirmation locale admissible ; ne prouve pas seule sa projection.

    inventory.adjustment/inventory_match et selected.entry sont préchargés.
    L'admission compare référence/parts avec la tolérance métier. Le montant
    effectif, lui, est exactement la somme Decimal des parts, sans arrondi.
    """
    from .incomplete_accounting import current_manual_link

    link = current_manual_link(inventory)
    if link is None:
        raise InvalidDecisionEffect("inactive_assignment", "Lien absent ou périmé après modification métier.")
    selected = tuple(selected)
    if not selected:
        raise InvalidDecisionEffect("individual_distribution", "Lien sans affectation active.")
    if len({a.entry_id for a in selected}) != len(selected):
        raise InvalidDecisionEffect("ambiguous_entry", "Écriture répétée dans la décision individuelle.")
    for allocation in selected:
        entry, amount = allocation.entry, allocation.amount
        if (not allocation.active or allocation.link_id != link.pk
                or entry.campaign_id != inventory.campaign_id
                or entry.project_code != inventory.project_code
                or entry.fiscal_year != inventory.fiscal_year or not entry.eligible):
            raise InvalidDecisionEffect("entry_scope", "Affectation hors du périmètre de la dépense.")
        if (amount is None or not amount.is_finite() or amount == 0
                or entry.amount is None or not entry.amount.is_finite()
                or amount * entry.amount <= 0 or abs(amount) > abs(entry.amount)):
            raise InvalidDecisionEffect("individual_distribution", "Signe ou montant individuel incompatible avec SAGE.")
    assigned = sum((a.amount for a in selected), ZERO)
    tolerance = money(inventory.campaign.metadata.get("tolerance", "0.01"))
    if (not link.amount.is_finite() or assigned * link.amount < 0
            or abs(assigned - link.amount) > tolerance):
        raise InvalidDecisionEffect("individual_distribution", "Parts incompatibles avec la référence de confirmation.")
    return ManualEffect(link.amount, assigned, selected)


def accounted_effective_amount(inventory, selected):
    """Attendu individuel du cadrage ; les liens non effectifs restent diagnostiqués.

    La projection de cadrage contrôle séparément l'effet global. En son absence,
    conserver l'ancien attendu source/référence afin de ne pas faire disparaître
    une dépense ni masquer une projection manquante.
    """
    from .business import retained_amount

    link = getattr(inventory, "inventory_match", None)
    if link and link.active:
        try:
            return manual_effect(inventory, selected).sage_amount
        except InvalidDecisionEffect:
            pass
    return retained_amount(inventory)


def verify_manual_projection(inventory, effect, controls, capacities):
    """Vérifie provenance, parts individuelles et plafonds, sans requête SQL."""
    from collections import defaultdict

    link = inventory.inventory_match
    if getattr(inventory, "has_unresolved_carry", False):
        raise InvalidDecisionEffect("inactive_assignment", "Reprise non résolue : décision à réexaminer.")
    grouped = defaultdict(list)
    for allocation in effect.allocations:
        available = capacities.available(inventory, allocation.entry)
        if (available is None or available * allocation.amount <= 0
                or abs(allocation.amount) > abs(available)):
            raise InvalidDecisionEffect("assignment_capacity", "Écriture réservée ou capacité cumulée dépassée.")
        grouped[allocation.entry.control_key].append(allocation)
    tolerance = money(inventory.campaign.metadata.get("tolerance", "0.01"))
    for key, selected in grouped.items():
        data = controls.get(key, {})
        provenance = [p for p in data.get("business_provenance", [])
                      if p.get("manual_link") == link.pk and p.get("source_id") == inventory.source_id]
        if (len(provenance) != 1 or not provenance[0].get("current")
                or provenance[0].get("version") != link.version):
            raise InvalidDecisionEffect("inactive_assignment", "Provenance du lien absente ou non courante dans le cadrage.")
        totals = [money(data.get(name)) for name in ("accounted_total", "confirmed_sent_total", "sage_total")]
        if (data.get("state") in (None, "INDETERMINE", "EXCLU") or any(v is None for v in totals)
                or abs(totals[0] + totals[1]) > abs(totals[2]) + tolerance):
            raise InvalidDecisionEffect("assignment_capacity", "Preuve de groupe insuffisante ou capacité dépassée.")
        if inventory.data.get("bap_status") == "Envoyé SAGE":
            confirmed = [a for a in data.get("confirmed_allocations", [])
                         if str(a.get("line_key")) == f"inventory:{inventory.pk}"]
            expected = {a.entry.entry_ref: a.amount for a in selected}
            if len(expected) != len(selected) or len(confirmed) != 1:
                raise InvalidDecisionEffect("inactive_assignment", "Affectation individuelle absente ou ambiguë dans le cadrage.")
            allocation = confirmed[0]
            actual = {ref: money(amount) for ref, amount in allocation.get("entry_amounts", {}).items()}
            if (not allocation.get("validated") or not allocation.get("current")
                    or set(allocation.get("refs", [])) != set(expected) or actual != expected
                    or money(allocation.get("amount")) != sum(expected.values(), ZERO)):
                raise InvalidDecisionEffect("individual_distribution", "Les parts confirmées du cadrage divergent de la décision.")


def displayed_review(inventory, line):
    """Lecture prouvée du seul détail autorisé, jamais d'une liste de revues."""
    from .review import effective, is_current

    resolved = effective(line)
    if not line.inventory_link_id or line.state != "VALIDATED" or not is_current(line):
        return resolved, None
    from .corrected_jdd import DecisionBatch, ReconstructionBlocked

    try:
        if inventory is None:
            raise ReconstructionBlocked("inactive_assignment", "Source de campagne absente.")
        context = DecisionBatch(inventory.campaign, [inventory])
        parts, decision, _ = context.effects(inventory, context.reviews.get(inventory.business_key))
        if decision is None:
            raise ReconstructionBlocked("inactive_assignment", "Décision manuelle non effective.")
        for field in ("document", "date"):
            values = {part[field] for part in parts}
            decision[field] = next(iter(values)) if len(values) == 1 else None
        return decision, None
    except ReconstructionBlocked as exc:
        return {**resolved, "amount": None, "document": None, "date": None}, str(exc)
