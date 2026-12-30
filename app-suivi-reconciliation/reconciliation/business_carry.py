"""Reprise explicite et auditée des actions métier sur des sources inchangées."""

from collections import defaultdict
from contextlib import nullcontext
from uuid import uuid4

from django.core.exceptions import PermissionDenied, ValidationError
from django.db import transaction
from .history import historical_batch
from django.db.models import Q
from reconciliation_contract import digest

from .business import (adjustment_version, confirm_inventory_link, correct_inventory,
                       manual_link_snapshot, technical_link_carry)
from .models import CampaignAction, CampaignReview


def sage_identity(entry):
    """Signe le contenu métier Sage, sans empreinte de fichier ni référence dérivée.

    Inclut montants, devise, tiers, libellés, pièce, date, journal et numéros de
    ligne ainsi que les attributs source. Une collision interdit toute reprise.
    Lecture pure ; aucune normalisation susceptible de masquer un changement.
    """
    return digest({"entry": {k: v for k, v in entry.data["entry"].items() if k != "ref"},
                   "attributes": entry.data.get("attributes", {}), "eligible": entry.eligible})


def duplicate_witnesses(inventory):
    """Retourne les témoins strictement identiques d'un doublon dans sa campagne.

    source_id et le BAP de présentation sont écartés ; identité projet/exercice, contenu et présence
    doivent coïncider. Sans témoin conservé, l'exclusion exige confirmation.
    L'ajout du champ d'affichage ne modifie pas la définition historique du doublon.
    """
    if hasattr(inventory, "_history_duplicate_witnesses"):
        return list(inventory._history_duplicate_witnesses)
    content = {k: v for k, v in inventory.data.items() if k not in ("source_id", "display_bap")}
    return sorted(row.business_key for row in inventory.campaign.inventory.filter(
        project_code=inventory.project_code, fiscal_year=inventory.fiscal_year, present=True
    ).exclude(pk=inventory.pk) if {k: v for k, v in row.data.items() if k not in ("source_id", "display_bap")} == content)


def carry_business_actions(campaign, *, progress=None):
    from .intercampaign import _sources, carry_decisions
    sources = _sources(campaign) if campaign.previous_id else {}
    # Les corrections Comptabilisé déterminent C et donc la capacité disponible
    # des confirmations Envoyé. Conserver cet ordre, sans élargir les règles ODS.
    _carry_legacy_actions(campaign, progress=progress, handled=sources)
    carry_decisions(campaign, progress=progress, sources=sources)


def _carry_legacy_actions(campaign, *, progress=None, handled=()):
    """Réapplique les corrections/liens identiques après initialisation des contrôles.

    Chaque ligne est atomique : échec de droits, capacité ou unicité => proposition
    auditée sans correction partielle. Les sources et décisions antérieures restent
    intactes. Les annulations ne sont pas reprises. Aucune preuve moteur n'est créée.
    Les propositions non résolues restent visibles à la campagne suivante.
    `progress`, optionnel, signale l'avancement par lots au worker d'import.
    Le BAP d'affichage, absent des anciens inventaires, ne déclenche pas à lui
    seul une rupture de reprise ; tous les anciens champs restent contrôlés.
    """
    previous = campaign.previous
    if not previous:
        return
    from .history_sources import source_rows, old_sage
    historical = source_rows(previous)
    sources = [row for row in historical if row.present and (
        getattr(row, 'adjustment', None) and row.adjustment.active
        or getattr(row, 'inventory_match', None) and row.inventory_match.active
        or row._history_pending)] if historical is not None else list(previous.inventory.filter(present=True).filter(
        Q(adjustment__active=True) | Q(inventory_match__active=True) | Q(business_events__kind="CARRY_PENDING")
    ).select_related("adjustment__actor", "inventory_match__actor").distinct())
    if not sources:
        return
    decisions = dict(CampaignReview.objects.filter(campaign=previous,
        line__transaction__business_key__in=[old.business_key for old in sources]).values_list(
        "line__transaction__business_key", "decision"))
    current = {row.business_key: row for row in campaign.inventory.filter(
        present=True, business_key__in=[old.business_key for old in sources])}
    old_index, new_index = defaultdict(list), defaultdict(list)
    projects = {row.project_code for row in sources if getattr(row, "inventory_match", None)}
    proofs = old_sage([previous]) if historical is not None else None
    entries = proofs if proofs is not None else previous.sage_inventory.filter(project_code__in=projects).iterator(chunk_size=500)
    for entry in entries:
        old_index[sage_identity(entry)].append(entry)
    for entry in campaign.sage_inventory.filter(project_code__in=projects).iterator(chunk_size=500):
        new_index[sage_identity(entry)].append(entry)
    policy_same = all(previous.metadata.get(k) == campaign.metadata.get(k)
                      for k in ("amount_field", "tolerance", "sage_exclusions"))
    # Prépare les identités une seule fois pour toute la campagne.
    plans = []
    for old in sources:
        target = current.get(old.business_key)
        old_correction = getattr(old, "adjustment", None)
        if target is None and old_correction and old_correction.active and old_correction.reason == "SIGN_ERROR":
            # Une identité projet/exercice changée ne justifie jamais une reprise.
            # Relier seulement un identifiant Atlas retrouvé sans ambiguïté pour exposer le réexamen.
            candidates = list(campaign.inventory.filter(present=True, source_id=old.source_id)[:2])
            if len(candidates) == 1:
                target = candidates[0]
        if old.business_key in handled:
            continue
        if target is None or target.business_version or target.business_events.filter(kind__in=["CARRY", "CARRY_PENDING"]).exists():
            continue
        correction, link = getattr(old, "adjustment", None), getattr(old, "inventory_match", None)
        correction = correction if correction and correction.active else None
        link = link if link and link.active else None
        if not correction and not link:
            pending = old.business_events.filter(kind="CARRY_PENDING").first()
            if pending and old.business_version == 0:
                CampaignAction.objects.create(inventory=target, request_id=uuid4(),
                    request_hash=digest(pending.after), kind="CARRY_PENDING", after=pending.after)
            continue
        proposal = {"origin_inventory": old.pk, "origin_campaign": previous.pk,
                    "adjustment": {"reason": correction.reason, "amount": str(correction.amount) if correction.amount is not None else None,
                                   "comment": correction.comment} if correction else None,
                    "link": manual_link_snapshot(link)}
        if correction and correction.reason == "SIGN_ERROR":
            proposal["adjustment"].update(actor_id=correction.actor_id,
                origin_date=correction.updated_at.isoformat())
            from .sign_error import sign_error_preview
            previous_action = CampaignAction.objects.filter(inventory_id=old.pk,
                after__sign_error_proof__isnull=False).order_by("-pk").first()
            try:
                proof = sign_error_preview(target)["proof"]
            except ValidationError:
                proof = None
            proposal["sign_error_proof"] = proof
            sign_proof_same = bool(previous_action and proof
                and previous_action.after["sign_error_proof"] == proof)
        else:
            sign_proof_same = True
        reasons, entries = [], {}
        old_source = {k: v for k, v in old.data.items() if k != "display_bap"}
        target_source = {k: v for k, v in target.data.items() if k != "display_bap"}
        if old_source != target_source or (old.project_code, old.fiscal_year, old.source_id) != (target.project_code, target.fiscal_year, target.source_id):
            reasons.append("Les données Atlas ont changé.")
        if not policy_same:
            reasons.append("La politique de calcul a changé.")
        if correction and correction.reason == "SIGN_ERROR":
            if not sign_proof_same:
                reasons.append("La preuve SAGE de l'erreur de signe est absente, modifiée ou indisponible.")
            if any(previous.metadata.get(k) != campaign.metadata.get(k)
                   for k in ("schema_version", "sage_amount_currency", "validation_policy", "matching_tolerances")):
                reasons.append("La politique de la correction de signe a changé.")
        if correction and correction.reason == "DUPLICATE":
            witnesses = duplicate_witnesses(old)
            if not witnesses or witnesses != duplicate_witnesses(target):
                reasons.append("Le doublon justifiant l'exclusion n'est pas retrouvé à l'identique.")
        if link:
            if link.adjustment_version != adjustment_version(old):
                reasons.append("La correspondance précédente nécessite déjà une confirmation.")
            selected = [a for a in link._history_allocations if a.active] if hasattr(link, '_history_allocations') else link.allocations.filter(active=True).select_related('entry')
            for allocation in selected:
                identity = sage_identity(allocation.entry)
                matches = new_index[identity]
                if len(old_index[identity]) != 1 or len(matches) != 1:
                    reasons.append("Une écriture Sage est absente, modifiée ou ambiguë.")
                else:
                    entries[str(matches[0].pk)] = str(allocation.amount)
            if not entries:
                reasons.append("Aucune sélection Sage complète à reprendre.")
        plans.append((old, target, correction, link, proposal, reasons, entries))
    from .zero_incomplete import SAGE_APPEARED, explicit_zero, sage_correspondence_ids
    zero_plans = [plan for plan in plans if explicit_zero(plan[0])]
    corresponding = sage_correspondence_ids([plan[1] for plan in zero_plans], campaign)
    for _, target, _, _, _, reasons, _ in zero_plans:
        if target.pk in corresponding:
            reasons.append(SAGE_APPEARED)
    # Les corrections sans lien libèrent d'abord leurs capacités comptables.
    plans.sort(key=lambda plan: bool(plan[3]))
    # Un même lot atomique par ligne conserve correction et lien indissociables.
    for number, (old, target, correction, link, proposal, reasons, entries) in enumerate(plans, 1):
        if not reasons:
            try:
                with transaction.atomic(), historical_batch(isolated=True):
                    if any(obj and (obj.actor is None or not obj.actor.is_active) for obj in (correction, link)):
                        raise PermissionDenied
                    if correction:
                        from .sign_error import technical_carry
                        context = technical_carry(correction, proposal) if correction.reason == "SIGN_ERROR" else nullcontext()
                        with context:
                            target = correct_inventory(target.pk, correction.actor, reason=correction.reason,
                                amount=correction.amount, comment=correction.comment, expected_version=target.business_version)
                        if correction.reason == "SIGN_ERROR":
                            from .models import AtlasAdjustment
                            AtlasAdjustment.objects.filter(inventory=target).update(updated_at=correction.updated_at)
                    if link:
                        with technical_link_carry(link, decisions.get(old.business_key, {}), previous.pk):
                            target = confirm_inventory_link(target.pk, link.actor, entry_ids=entries, amounts=entries,
                                comment=link.comment, expected_version=target.business_version, replace_existing=True)
                    CampaignAction.objects.create(inventory=target, request_id=uuid4(), request_hash=digest(proposal),
                        kind="CARRY", after={**proposal, "automatic": True}, actor=None)
                    if link:
                        CampaignReview.objects.filter(campaign=campaign, line__transaction__business_key=target.business_key).update(
                            comparison="CARRIED", reasons=["Rapprochement manuel repris : sources identiques et capacité vérifiée."])
            except (ValidationError, PermissionDenied):
                reasons.append("Reprise à confirmer : droits, disponibilité ou capacité incompatibles.")
        if reasons:
            CampaignAction.objects.create(inventory=target, request_id=uuid4(), request_hash=digest(proposal),
                kind="CARRY_PENDING", after={**proposal, "reasons": list(dict.fromkeys(reasons))})
        if progress and number % 50 == 0:
            progress("Reprise des actions métier contrôlée", number)
