"""Actions métier Lot 2 : corrections et liens d'inventaire, atomiques et audités."""

from contextlib import contextmanager
from contextvars import ContextVar
from decimal import Decimal
from uuid import UUID, uuid4

from django.core.exceptions import PermissionDenied, ValidationError
from django.db import IntegrityError, transaction
from django.db.models import Count
from django.utils import timezone
from reconciliation_contract import digest, money
from reconciliation_contract.sage_inventory import CAPABILITY

from .models import (AtlasAdjustment, Campaign, CampaignAction, CampaignGlobalControl,
                     CampaignInventory, CampaignSageEntry, ControlContribution,
                     LineReview, ManualAllocation, ManualReconciliation, ReviewEvent)

IMPORTING = ContextVar("lot2_importing", default=False)
_COLLECTIVE_CHANGES = ContextVar("collective_review_changes", default=None)
_LINK_CARRY_ORIGIN = ContextVar("manual_link_carry_origin", default=None)
LOCAL_BUSINESS_REVIEW_REASON = "Correction ou rapprochement manuel local à la campagne précédente : nouvelle confirmation requise"


@contextmanager
def technical_link_carry(link, decision, campaign_id):
    """Origine immuable d'une reprise interne, jamais une valeur de formulaire."""
    from django.utils.dateparse import parse_datetime

    token = _LINK_CARRY_ORIGIN.set({
        "actor_id": decision.get("actor_id", link.actor_id),
        "validated_at": parse_datetime(decision["validated_at"]) if decision.get("validated_at") else link.updated_at,
        "campaign_id": decision.get("origin_id") or campaign_id,
        "link_updated_at": link.updated_at,
        "inventory_id": link.inventory_id, "source_campaign_id": campaign_id,
    })
    try:
        yield
    finally:
        _LINK_CARRY_ORIGIN.reset(token)


def source_amount(inventory: CampaignInventory) -> Decimal | None:
    """Retourne la charge individuelle EUR source sans mutation ni conversion float.

    Comptabilisé suit la politique de campagne ; Confirmé suit les charges Sage
    Atlas (preuve locale pièce/date/montant), les autres Envoyé les charges projet.
    Une absence reste None, jamais zéro. Aucun effet de bord.
    """
    data = inventory.data
    field = "total_project_charges"
    if data.get("bap_status") == "Comptabilisé":
        field = inventory.campaign.metadata.get("amount_field") or "total_sage_charges"
    elif data.get("sage_document_number") and data.get("accounting_date") and money(data.get("total_sage_charges")) is not None:
        field = "total_sage_charges"
    return money(data.get(field))


def retained_amount(inventory: CampaignInventory) -> Decimal | None:
    """Retourne le montant métier EUR retenu, distinct du montant source immuable.

    Une correction active AMOUNT fournit son Decimal à deux décimales ; DUPLICATE
    retient zéro comme exclusion explicite. Une annulation rend la valeur source.
    Peut charger la relation adjustment si elle n'est pas préchargée ; aucune écriture.
    Un Comptabilisé incomplet confirmé utilise le montant de sa décision courante.
    """
    adjustment = getattr(inventory, "adjustment", None)
    if adjustment and adjustment.active:
        return Decimal(0) if adjustment.reason == AtlasAdjustment.Reason.DUPLICATE else adjustment.amount
    from .incomplete_accounting import current_manual_link, missing_mask
    if missing_mask(inventory.data, inventory.fiscal_year):
        link = current_manual_link(inventory)
        if link:
            return link.amount
    return source_amount(inventory)


def adjustment_version(inventory: CampaignInventory) -> int:
    """Retourne la version de correction, même annulée, ou zéro en son absence.

    Une annulation exige aussi une réévaluation de la confirmation précédente.
    Lecture seule de l'objet/relation de la ligne exacte de campagne.
    """
    adjustment = getattr(inventory, "adjustment", None)
    return adjustment.version if adjustment else 0


def contribution_is_current(contribution, inventory=None) -> bool:
    """Vérifie qu'une réservation historique consomme encore réellement Sage.

    Retourne False pour un doublon exclu, une correction non reconfirmée, un
    lien d'inventaire séparé ou une décision périmée/refusée. `inventory` peut
    être préchargé pour éviter les N+1 ; sinon une lecture indexée est effectuée.
    Aucun effet de bord ni libération silencieuse de la décision historique.
    """
    from .review import is_current
    line = contribution.line
    if line.inventory_link_id or line.state != "VALIDATED" or not is_current(line):
        return False
    if inventory is None:
        inventory = CampaignInventory.objects.filter(campaign_id=contribution.control.campaign_id,
            business_key=line.transaction.business_key, present=True).select_related("adjustment").first()
    if inventory is None:
        return False
    correction = getattr(inventory, "adjustment", None)
    return (adjustment_version(inventory) == line.adjustment_version
            and not (correction and correction.active and correction.reason == AtlasAdjustment.Reason.DUPLICATE))


def line_for(inventory: CampaignInventory):
    """Charge la projection de revue de cette ligne/campagne ou retourne None.

    L'identité indexée business_key évite une recherche globale dans le JSON.
    Une ligne Comptabilisé peut légitimement n'avoir aucune LineReview.
    """
    return LineReview.objects.filter(campaign=inventory.campaign, transaction__business_key=inventory.business_key).select_related(
        "group", "campaign", "transaction__project", "inventory_link").first()


def affected_keys(inventory: CampaignInventory) -> set[str]:
    """Retourne les clés source et toutes les cibles actuellement affectées.

    Sert avant ET après une action pour recalculer aussi les anciennes pièces.
    Lecture indexée limitée à la ligne ; aucune décision n'est modifiée.
    """
    keys = {inventory.control_key} if inventory.control_key else set()
    keys.update(ManualAllocation.objects.filter(link__inventory=inventory, active=True).values_list("entry__control_key", flat=True))
    keys.update(ControlContribution.objects.filter(control__campaign=inventory.campaign,
                line__transaction__business_key=inventory.business_key).values_list("control__key", flat=True))
    return keys


def recalculate(campaign: Campaign, keys: set[str]) -> dict:
    """Actualise synchroniquement les seuls contrôles `keys` dans la transaction métier.

    Réutilise campaign_controls du Lot 1 et conserve `data` initial intact. Les
    contrôles sont verrouillés en ordre stable ; un calcul identique n'incrémente
    pas sa version. Retourne {clé: signature courante}. Les anciens fichiers sans
    inventaire Sage n'ont pas de faux zéro : retourne {} (UI indisponible).
    Le circuit d'import suspend ce hook pendant ses auto-validations initiales.
    Les synthèses de cadrage déjà préparées sont ensuite actualisées pour les
    seuls projets touchés ; aucune ancienne campagne n'est reconstruite.
    Les compteurs de diagnostic des seules clés touchées sont synchronisés.
    """
    if IMPORTING.get() or CAPABILITY not in campaign.metadata.get("capabilities", []) or not keys:
        return {}
    if campaign.metadata.get("odg_policy"):
        from .odg import release_groups
        keys = release_groups(campaign, keys)
    from .global_control import campaign_controls
    rows = {c.key: c for c in campaign.global_controls.select_for_update().filter(key__in=keys).order_by("key")}
    from .incomplete_accounting import control_counts
    counts = control_counts(campaign, keys)
    result = {}
    projects = {row.project_code for row in rows.values()}
    for data in campaign_controls(campaign, keys=sorted(keys)):
        projects.add(data["identity"]["parts"][0])
        row = rows.get(data["key"])
        if row is None:
            row = CampaignGlobalControl.objects.create(campaign=campaign, key=data["key"],
                project_code=data["identity"]["parts"][0], state=data["state"], data=data)
        if (row.current_data or row.data) != data:
            row.current_data = data
            row.current_updated_at = timezone.now()
            row.current_version += 1
            row.save(update_fields=["current_data", "current_updated_at", "current_version"])
        if row.sage_incomplete_count != counts.get(row.key, 0):
            row.sage_incomplete_count = counts.get(row.key, 0)
            row.save(update_fields=["sage_incomplete_count"])
        result[row.key] = data["signature"]
    from .accounting import refresh_project
    from .accounting_models import AccountingProject
    for project in AccountingProject.objects.filter(campaign=campaign, project_code__in=projects).values_list("project_code", flat=True):
        refresh_project(campaign, project)
    return result


def _locked_inventory(pk: int, user) -> CampaignInventory:
    """Vérifie droits, publication et campagne courante sous verrou stable.

    Retourne la ligne avec correction préchargée. PermissionDenied interdit les
    projets hors portefeuille ; ValidationError signale une campagne close ou
    source absente. L'appelant doit être dans transaction.atomic.
    """
    from .campaign_views import projects_for
    from imports_app.resumable import publication_lock
    with publication_lock(business_write=True):
        pass  # Le verrou transactionnel demeure acquis jusqu'au commit métier.
    entry = CampaignInventory.objects.select_related("campaign").get(pk=pk)
    if not user.is_authenticated or not user.is_active or not projects_for(user).filter(code=entry.project_code).exists():
        raise PermissionDenied
    campaign = Campaign.all_objects.select_for_update().get(pk=entry.campaign_id)
    if not campaign.is_current or not campaign.published or not entry.present:
        raise ValidationError("Cette campagne est close ou cette ligne absente. Actualisez la page.")
    from .reexamination import with_pending_flag
    entry = with_pending_flag(CampaignInventory.objects.select_for_update()).get(pk=pk)
    entry.campaign = campaign
    from .reexamination import assert_resolved
    assert_resolved(entry)
    return entry


def _request(inventory, request_id, payload, expected_version):
    """Valide version optimiste et idempotence d'une soumission autorisée.

    Retourne (UUID, empreinte, déjà_traitée). Un UUID réutilisé pour un autre
    contenu ou une version périmée lève ValidationError avant toute mutation.
    Les doublons identiques sont des lectures sans événement supplémentaire.
    """
    try:
        key = UUID(str(request_id)) if request_id else uuid4()
    except ValueError as exc:
        raise ValidationError("Identifiant de soumission invalide.") from exc
    fingerprint = digest(payload)
    previous = CampaignAction.objects.filter(request_id=key).first()
    if previous:
        if previous.inventory_id != inventory.pk or previous.request_hash != fingerprint:
            raise ValidationError("Cette soumission a déjà été utilisée pour une autre action.")
        return key, fingerprint, True
    if inventory.business_version != expected_version:
        raise ValidationError("Cette ligne a changé depuis son ouverture. Actualisez la page.")
    return key, fingerprint, False


def _snapshot(inventory) -> dict:
    """Photographie les valeurs métier et leurs versions pour l'audit sans altérer la source.

    Retourne des valeurs JSON portables (montants EUR en chaînes ou None).
    Les cibles sont des références réellement réservées avec pièce/date/montant,
    jamais une preuve moteur. Inclut les états chiffrés des contrôles impactés.
    """
    adjustment = getattr(inventory, "adjustment", None)
    link = getattr(inventory, "inventory_match", None)
    controls = {}
    for control in inventory.campaign.global_controls.filter(key__in=affected_keys(inventory)):
        data = control.current_data or control.data
        controls[control.key] = {name: data.get(name) for name in (
            "state", "accounted_state", "gap", "accounted_gap", "accounted_total", "confirmed_sent_total", "sage_total", "signature")}
    from .review import is_current
    line = line_for(inventory)
    return {"retained": str(retained_amount(inventory)) if retained_amount(inventory) is not None else None,
            "controls": controls,
            "decision": {"state": line.state, "version": line.version, "comment": line.comment,
                         "origin": line.validation_source, "current": is_current(line)} if line else None,
            "business_version": inventory.business_version,
            "adjustment": {"reason": adjustment.reason, "amount": str(adjustment.amount) if adjustment.amount is not None else None,
                           "active": adjustment.active, "version": adjustment.version, "comment": adjustment.comment} if adjustment else None,
            "link": manual_link_snapshot(link)}


def manual_link_snapshot(link) -> dict | None:
    """Retourne la preuve manuelle portable, ou None si aucun lien n'existe.

    Lit les allocations actives avec leurs écritures (une requête). Pièce,
    date, référence et montant EUR exact sont photographiés pour rendre lisibles
    remplacements, annulations et exports historiques, sans modifier les sources.
    """
    if link is None:
        return None
    selected = [a for a in link._history_allocations if a.active] if hasattr(link, '_history_allocations') else link.allocations.filter(active=True).select_related('entry').order_by('pk')
    allocations = [{"ref": a.entry.entry_ref, "record_id": a.entry.record_id,
                    "document": a.entry.document, "date": a.entry.data["entry"]["date"],
                    "amount": str(a.amount)}
                   for a in selected]
    return {"id": link.pk, "active": link.active, "version": link.version,
            "amount": str(link.amount), "comment": link.comment,
            "entries": [a["ref"] for a in allocations], "allocations": allocations}


def _finish(inventory, user, key, fingerprint, kind, before, keys, *, workflow_request_hash=None):
    """Incrémente la révision métier, recalcule les anciennes/nouvelles cibles et audite.

    Appel interne atomique : retourne la ligne actualisée ; une erreur de calcul
    annule aussi correction/lien. Aucun événement n'est écrit pour un simple GET.
    """
    inventory.business_version += 1
    inventory.save(update_fields=["business_version"])
    inventory = CampaignInventory.objects.select_related("campaign", "adjustment", "inventory_match").get(pk=inventory.pk)
    sign_metadata = {}
    if kind == "LINK" and _LINK_CARRY_ORIGIN.get():
        origin = _LINK_CARRY_ORIGIN.get()
        sign_metadata.update(automatic=True, validation_origin={
            "actor_id": origin["actor_id"], "validated_at": origin["validated_at"].isoformat(),
            "campaign_id": origin["campaign_id"],
        })
        sign_metadata.update(origin_inventory=origin["inventory_id"], origin_campaign=origin["source_campaign_id"])
        user = None
    adjustment = getattr(inventory, "adjustment", None)
    if kind == "CORRECTION" and adjustment and adjustment.active and adjustment.reason == AtlasAdjustment.Reason.SIGN_ERROR:
        from .sign_error import carry_origin, sign_error_preview
        sign_metadata["sign_error_proof"] = sign_error_preview(inventory)["proof"]
        if carry_origin.get():
            sign_metadata.update(automatic=True, correction_origin=carry_origin.get())
            user = None
    batch = _COLLECTIVE_CHANGES.get()
    if batch is not None:
        after = {**_snapshot(inventory), **sign_metadata}
        if workflow_request_hash is not None:
            after["workflow_request_hash"] = workflow_request_hash
        before = {**before, "financial_phase": "OPERATION_INITIAL"}
        after["financial_phase"] = "OPERATION_FINAL"
        after["business_state_phase"] = "AFTER_ACTION"
        batch.append((inventory, user, key, fingerprint, kind, before, after,
                      keys | affected_keys(inventory)))
        return inventory
    signatures = recalculate(inventory.campaign, keys | affected_keys(inventory))
    inventory.refresh_from_db(fields=["control_key"])
    after = {**_snapshot(inventory), **sign_metadata, "control_signatures": signatures,
             "actor_name": str(user) if user else "Automatique"}
    if workflow_request_hash is not None:
        after["workflow_request_hash"] = workflow_request_hash
    CampaignAction.objects.create(inventory=inventory, request_id=key, request_hash=fingerprint,
                                 kind=kind, before=before, after=after, actor=user)
    return inventory


def validate_adjustment(inventory, *, reason, amount, comment, cancel=False):
    """Valide une correction sans écriture ; partagé par aperçu et enregistrement."""
    value = money(amount)
    from .incomplete_accounting import missing_mask
    incomplete = missing_mask(inventory.data, inventory.fiscal_year)
    if incomplete and not cancel and not comment.strip():
        raise ValidationError("Justifiez distinctement la correction de cette ligne incomplète.")
    if not cancel:
        if reason not in AtlasAdjustment.Reason.values:
            raise ValidationError("Choisissez un motif de correction.")
        if reason == AtlasAdjustment.Reason.SIGN_ERROR:
            from .sign_error import sign_error_preview
            preview = sign_error_preview(inventory)
            if not comment.strip():
                raise ValidationError("Justifiez l'erreur de signe.")
            if value is None or value.as_tuple().exponent < -2 or value != preview["target"]:
                raise ValidationError("Le montant doit être l'opposé exact du montant source Atlas.")
        elif reason == AtlasAdjustment.Reason.AMOUNT:
            if value is None or value.as_tuple().exponent < -2:
                raise ValidationError("Le montant corrigé doit être un montant EUR fini à deux décimales.")
            original = source_amount(inventory)
            if original is None and incomplete:
                original = money(inventory.data.get("total_project_charges"))
            if original is not None and original * value < 0:
                raise ValidationError("Le montant corrigé doit conserver le signe du montant source.")
        else:
            value = None
    return value


@transaction.atomic
def correct_inventory(pk: int, user, *, reason: str = "", amount=None, comment: str = "",
                      cancel: bool = False, expected_version: int, request_id=None):
    """Corrige la ligne sous verrou, avec droits, version, idempotence et audit existants.

    La validation pure est aussi utilisée pour les brouillons, sans les persister.
    Toute erreur annule correction, recalcul et audit dans la même transaction.
    """
    inventory = _locked_inventory(pk, user)
    value = money(amount)
    payload = {"kind": "CORRECTION", "reason": reason, "amount": str(value) if value is not None else None,
               "comment": comment.strip(), "cancel": cancel, "version": expected_version}
    key, fingerprint, done = _request(inventory, request_id, payload, expected_version)
    if done:
        return inventory
    adjustment = getattr(inventory, "adjustment", None)
    value = validate_adjustment(inventory, reason=reason, amount=amount, comment=comment, cancel=cancel)
    if cancel and (adjustment is None or not adjustment.active):
        return inventory
    if adjustment and not cancel and adjustment.active and (adjustment.reason, adjustment.amount, adjustment.comment) == (reason, value, comment.strip()):
        return inventory
    before, keys = _snapshot(inventory), affected_keys(inventory)
    if adjustment is None:
        adjustment = AtlasAdjustment(inventory=inventory)
    else:
        adjustment.version += 1
    if not cancel:
        adjustment.reason, adjustment.amount = reason, value
    adjustment.active, adjustment.comment, adjustment.actor = not cancel, comment.strip(), user
    adjustment.save()
    line = line_for(inventory)
    if line:
        # L'état/auteur de la décision restent visibles ; seule sa fraîcheur est
        # invalidée par cette correction explicite, jamais réécrite en AUTO.
        from .campaigns import save_decision_snapshot
        line.source_signature = ""
        line.adjustment_version = adjustment.version
        line.version += 1
        line.save(update_fields=["source_signature", "version", "adjustment_version"])
        line.group.version += 1
        line.group.save(update_fields=["version"])
        save_decision_snapshot(line)
    return _finish(inventory, user, key, fingerprint, "CORRECTION_CANCEL" if cancel else "CORRECTION", before, keys)


def search_sage(inventory: CampaignInventory, user, filters: dict | None = None):
    """Recherche paginable dans l'inventaire Sage autorisé, jamais dans les candidats moteur.

    Filtre campagne/projet/exercice/éligibilité et propose pièce, tiers, montant,
    libellé. Toutes les charges comparées sont en EUR (politique Lot 1), même
    lorsque la devise d'opération Sage diffère. Lève PermissionDenied hors droits,
    ValidationError pour un ancien fichier/source incompatible ; aucune écriture.
    La devise d'origine Atlas ne restreint pas cette recherche en charges EUR.
    Les incomplets sont classés par preuves BAP/tiers/libellé puis montant/signe,
    sans filtrage implicite d'égalité et sans validation automatique.
    """
    from .campaign_views import projects_for
    if not user.is_authenticated or not user.is_active or not projects_for(user).filter(code=inventory.project_code).exists():
        raise PermissionDenied
    if not inventory.campaign.published or not inventory.present:
        raise ValidationError("Cette photographie n'est pas disponible pour la recherche.")
    if CAPABILITY not in inventory.campaign.metadata.get("capabilities", []):
        raise ValidationError("Contrôle global indisponible : cette campagne n'a pas d'inventaire Sage.")
    if inventory.data.get("bap_status") not in ("Comptabilisé", "Envoyé SAGE"):
        raise ValidationError("Le statut Atlas nécessite une revue avant rapprochement.")
    rows = inventory.campaign.sage_inventory.filter(project_code=inventory.project_code,
            fiscal_year=inventory.fiscal_year, eligible=True, data__entry__identity_complete=True)
    filters = filters or {}
    for field, lookup in (("document", "document__icontains"), ("third_party", "data__entry__third_party__icontains"), ("label", "data__entry__label__icontains")):
        if filters.get(field):
            rows = rows.filter(**{lookup: str(filters[field]).strip()})
    if filters.get("amount") not in (None, ""):
        value = money(filters["amount"])
        if value is None:
            raise ValidationError("Montant recherché invalide.")
        rows = rows.filter(amount=value)
    from django.db.models import Case, IntegerField, TextField, Value, When
    from django.db.models.fields.json import KeyTextTransform
    from django.db.models.functions import Replace, Trim, Upper
    from .presentation import inventory_baps
    bap = inventory_baps([inventory], inventory.campaign)[inventory.pk] or ""
    bap = bap.replace("\u00a0", " ").replace("\u202f", " ").strip().upper()
    reference = KeyTextTransform.from_lookup("data__attributes__Référence")
    for space in ("\u00a0", "\u202f"):
        reference = Replace(reference, Value(space), Value(" "), output_field=TextField())
    rows = rows.annotate(bap_reference=Upper(Trim(reference)))
    exact = (Case(When(bap_reference=bap, then=Value(0)), default=Value(1),
                  output_field=IntegerField()) if bap else Value(1, output_field=IntegerField()))
    rows = rows.annotate(bap_rank=exact)
    from .incomplete_accounting import missing_mask, comparison_amount
    if missing_mask(inventory.data, inventory.fiscal_year):
        from .incomplete_candidates import ranked_candidates
        return ranked_candidates(rows, inventory, comparison_amount(inventory)).order_by("bap_rank", "-relevance", "document", "pk")
    return rows.annotate(relevance=Case(When(amount=retained_amount(inventory), then=Value(0)), default=Value(1), output_field=IntegerField())).order_by("bap_rank", "relevance", "document", "pk")


def selection_summary(inventory, user, entry_ids, *, amounts=None) -> dict:
    """Prévisualise les parts signées et leurs soldes exacts, sans confirmer.

    Les identifiants doivent être distincts, éligibles et univoques dans la campagne.
    Retourne entrées, sommes Decimal EUR et écart. ValidationError interdit les
    sélections hors périmètre, collisions ou montants manquants. Aucun effet de bord.
    La référence projet d'un incomplet reste distincte du montant source absent.
    """
    try:
        ids = [int(value) for value in entry_ids]
    except (ValueError, TypeError) as exc:
        raise ValidationError("Sélection Sage invalide.") from exc
    if not ids or len(ids) != len(set(ids)) or len(ids) > 100:
        raise ValidationError("Sélectionnez de une à cent écritures distinctes.")
    entries = list(search_sage(inventory, user).filter(pk__in=ids).order_by("pk"))
    if len(entries) != len(ids):
        raise ValidationError("Une écriture sélectionnée est exclue, absente ou hors du périmètre autorisé.")
    refs = [entry.entry_ref for entry in entries]
    collisions = inventory.campaign.sage_inventory.filter(entry_ref__in=refs).values("entry_ref").annotate(n=Count("pk")).filter(n__gt=1)
    if collisions.exists():
        raise ValidationError("L'identité d'une écriture Sage est ambiguë : contrôle manuel de la source requis.")
    from .partial_allocation import assigned_amounts, entry_balances, piece_available
    assigned = assigned_amounts(entries, amounts)
    balances = entry_balances(inventory, entries)
    if any(v < 0 for v in assigned.values()) and any(v > 0 for v in assigned.values()):
        raise ValidationError("Une compensation charge/avoir ne peut pas être affectée automatiquement.")
    total, retained = sum(assigned.values(), Decimal(0)), retained_amount(inventory)
    from .incomplete_accounting import comparison_amount
    reference = comparison_amount(inventory)
    capacities, alerts, requires_odg_replace = [], [], False
    for control in inventory.campaign.global_controls.filter(key__in={e.control_key for e in entries}):
        data = control.current_data or control.data
        requires_odg_replace |= bool(data.get("odg") and data.get("auto_validated"))
        accounted, sent = (money(data[k]) for k in ("accounted_total", "confirmed_sent_total"))
        available = piece_available(data)
        capacities.append({"document": next(e.document for e in entries if e.control_key == control.key),
                           "accounted": accounted, "confirmed": sent, "available": available})
        if data["state"] in ("INDETERMINE", "EXCLU"):
            alerts.append("Un contrôle de la sélection est à revoir ou exclu ; aucune confirmation trompeuse ne sera autorisée.")
    for entry in entries:
        entry.assigned_amount = assigned[entry.pk]
        entry.entry_available = balances[entry.pk]
        if entry.entry_available is None or entry.entry_available * entry.assigned_amount < 0 or abs(entry.assigned_amount) > abs(entry.entry_available):
            raise ValidationError("Écriture déjà affectée ou capacité de l'écriture Sage dépassée : actualisez la sélection.")
        entry.remaining_amount = entry.entry_available - entry.assigned_amount
    if reference is None or abs(reference - total) > money(inventory.campaign.metadata["tolerance"]):
        alerts.append("La sélection ne correspond pas au montant retenu : corrigez-la avant confirmation.")
    return {"entries": entries, "sage_total": total, "retained": retained,
            "reference": reference, "gap": reference - total if reference is not None else None,
            "capacities": capacities, "alerts": sorted(set(alerts)), "requires_odg_replace": requires_odg_replace,
            "assigned_amounts": assigned, "sage_reference": sum((e.amount for e in entries), Decimal(0))}


def _mirror_link(inventory, link, user, *, cancel=False, allocations=None):
    """Photographie la décision manuelle dans la revue existante sans fabriquer de candidat.

    Conserve rule/evidence moteur. Crée un ReviewEvent explicite d'origine
    INVENTORY_MANUAL, met à jour auteur/versions et libère les anciennes contributions.
    Une annulation rouvre la revue ; les sources et décisions historiques restent intactes.
    """
    from .review import signature, source_snapshot
    from .campaigns import save_decision_snapshot
    line = line_for(inventory)
    if line is None:
        return
    before = {"state": line.state, "values": line.values, "version": line.version}
    ControlContribution.objects.filter(control__campaign=inventory.campaign, line=line).delete()
    line.inventory_link = link
    line.adjustment_version = adjustment_version(inventory)
    line.validation_source, line.auto_validation_rule = "MANUAL", ""
    line.manual_assignment, line.automatic_assignment = [], {}
    line.state = "DRAFT" if cancel else "VALIDATED"
    if not cancel:
        from .decision_effects import InvalidDecisionEffect, manual_effect

        selected = (list(link.allocations.filter(active=True).select_related("entry").order_by("pk"))
                    if allocations is None else allocations)
        try:
            confirmed = manual_effect(inventory, selected)
        except InvalidDecisionEffect as exc:
            raise ValidationError(str(exc)) from exc
        first = confirmed.allocations[0].entry.data["entry"]
        line.values = {key: {"mode": "SET", "value": value} for key, value in {
            "amount": str(confirmed.sage_amount), "status": "Comptabilisé", "document": first["document"], "date": first["date"]}.items()}
    line.version += 1
    line.updated_by, line.validated_at = user, None if cancel else timezone.now()
    line.validation_origin = inventory.campaign if not cancel else None
    origin = _LINK_CARRY_ORIGIN.get() if not cancel else None
    if origin:
        line.updated_by_id = origin["actor_id"]
        line.validated_at = origin["validated_at"]
        line.validation_origin_id = origin["campaign_id"]
    line.comment = link.comment
    line.source_signature = signature(line)
    line.save()
    line.group.version += 1
    line.group.save(update_fields=["version"])
    ReviewEvent.objects.create(line=line, actor=None if origin else user, campaign=inventory.campaign,
        snapshot={"before": before, "state": line.state, "values": line.values, "version": line.version,
                  "validation_source": "MANUAL", "matching_decision": "INVENTORY_MANUAL_CANCEL" if cancel else "INTERCAMPAIGN_CARRY" if origin else "INVENTORY_MANUAL",
                  "comment": line.comment, "source": source_snapshot(line), "inventory_link": link.pk,
                  **({"origin_campaign": origin["source_campaign_id"], "origin_inventory": origin["inventory_id"],
                      "validation_origin": {"actor_id": origin["actor_id"], "validated_at": origin["validated_at"].isoformat(), "campaign_id": origin["campaign_id"]}} if origin else {})})
    save_decision_snapshot(line)


def _assert_capacity(campaign, keys):
    """Refuse une confirmation dont une cible courante est ambiguë ou surconsommée.

    `keys` sont uniquement les cibles nouvellement confirmées, pas les anciennes
    pièces libérées. Les montants sont Decimal EUR et la tolérance celle de la
    campagne. ValidationError annule l'action parente et son recalcul/audit ;
    aucun état d'équilibre trompeur ne peut ainsi être publié par un bouton ancien.
    """
    tolerance = money(campaign.metadata.get("tolerance", "0.01"))
    for control in campaign.global_controls.filter(key__in=keys):
        data = control.current_data or control.data
        a, s, sent = money(data["accounted_total"]), money(data["sage_total"]), money(data["confirmed_sent_total"])
        if (data["state"] in ("INDETERMINE", "EXCLU") or a is None or s is None or sent is None
                or abs(a + sent) > abs(s) + tolerance):
            raise ValidationError("Affectation impossible : preuve ambiguë ou capacité de la pièce dépassée. Actualisez et vérifiez les montants.")


@transaction.atomic
def confirm_inventory_link(pk: int, user, *, entry_ids, comment: str, expected_version: int,
                           replace_existing: bool = False, request_id=None, amounts=None,
                           workflow_request_hash=None):
    """Confirme des parts de l'inventaire, indépendamment du moteur.

    Verrouille la campagne, vérifie droits/versions, unicité, montants EUR et
    capacité exacte par écriture et plafonds des pièces. Remplacer
    une décision antérieure exige replace_existing explicite et un commentaire.
    Retourne l'inventaire actualisé ; tout refus annule allocations, décision,
    recalcul et audit. Une répétition du même UUID est idempotente.
    Un incomplet compare explicitement la référence de revue ; aucune donnée source
    n'est complétée et tout écart hors tolérance exige une correction séparée.
    workflow_request_hash est fourni par le service d'orchestration : il est
    enregistré à la création de LINK, avant le scellement de sa preuve.
    """
    inventory = _locked_inventory(pk, user)
    ids = sorted(str(v) for v in entry_ids)
    payload = {"kind": "LINK", "ids": ids, "comment": comment.strip(), "replace": replace_existing, "version": expected_version}
    if amounts is not None:
        payload["amounts"] = {str(k): str(v) for k, v in sorted(amounts.items())}
    key, fingerprint, done = _request(inventory, request_id, payload, expected_version)
    if done:
        return inventory
    from .reexamination import assert_resolved
    assert_resolved(inventory)
    if not comment.strip():
        raise ValidationError("Expliquez votre rapprochement manuel dans le commentaire.")
    adjustment = getattr(inventory, "adjustment", None)
    if adjustment and adjustment.active and adjustment.reason == AtlasAdjustment.Reason.DUPLICATE:
        raise ValidationError("Une ligne exclue comme doublon ne peut pas consommer une écriture Sage.")
    summary = selection_summary(inventory, user, ids, amounts=amounts)
    retained, total = summary["reference"], summary["sage_total"]
    tolerance = money(inventory.campaign.metadata.get("tolerance", "0.01"))
    if retained is None or abs(retained - total) > tolerance or retained * total < 0:
        raise ValidationError("La sélection doit expliquer le montant retenu. Une affectation partielle non démontrée reste à revoir.")
    line, previous = line_for(inventory), getattr(inventory, "inventory_match", None)
    if (previous and previous.active or line and line.version and line.state in ("VALIDATED", "REJECTED")) and not replace_existing:
        raise ValidationError("Confirmez explicitement le remplacement de la décision ou de l'affectation existante.")
    entries, keys = summary["entries"], affected_keys(inventory)
    if inventory.campaign.metadata.get("odg_policy") and not replace_existing:
        automatic = inventory.campaign.global_controls.filter(
            key__in=keys | {e.control_key for e in entries}, data__odg__isnull=False)
        if any(not (c.current_data or {}).get("odg_released") for c in automatic):
            raise ValidationError("Confirmez explicitement le remplacement du rapprochement automatique ODG.")
    before = _snapshot(inventory)
    link = previous or ManualReconciliation(inventory=inventory)
    if previous:
        link.version += 1
        link.allocations.filter(active=True).update(active=False)
    link.active, link.amount, link.adjustment_version = True, retained, adjustment_version(inventory)
    link.actor, link.comment = user, comment.strip()
    link.save()
    if _LINK_CARRY_ORIGIN.get():
        ManualReconciliation.objects.filter(pk=link.pk).update(updated_at=_LINK_CARRY_ORIGIN.get()["link_updated_at"])
        link.updated_at = _LINK_CARRY_ORIGIN.get()["link_updated_at"]
    allocations = [ManualAllocation(link=link, entry=e, amount=summary["assigned_amounts"][e.pk]) for e in entries]
    try:
        ManualAllocation.objects.bulk_create(allocations)
    except IntegrityError as exc:
        raise ValidationError("Cette écriture vient d'être affectée. Actualisez la page.") from exc
    _mirror_link(inventory, link, user, allocations=allocations)
    keys.update(e.control_key for e in entries)
    result = _finish(inventory, user, key, fingerprint, "LINK", before, keys,
                     workflow_request_hash=workflow_request_hash)
    if _COLLECTIVE_CHANGES.get() is None:
        # Le recalcul peut libérer/recléer un groupe ODG. Les instances de la
        # sélection portent alors encore son ancienne clé : relire les cibles
        # courantes ensemble, sous le même verrou Campaign et la même transaction.
        targets = list(CampaignSageEntry.objects.filter(
            campaign=inventory.campaign, pk__in=[e.pk for e in entries],
        ).values_list("pk", "control_key"))
        target_keys = {control_key for _, control_key in targets}
        existing_keys = set(inventory.campaign.global_controls.filter(
            key__in=target_keys,
        ).values_list("key", flat=True))
        if len(targets) != len(entries) or not all(target_keys) or existing_keys != target_keys:
            raise ValidationError(
                "Cibles Sage absentes ou ambiguës après recalcul. Actualisez la sélection."
            )
        _assert_capacity(inventory.campaign, target_keys)
    return result


@transaction.atomic
def cancel_inventory_link(pk: int, user, *, expected_version: int, comment: str = "", request_id=None):
    """Annule logiquement un lien manuel et libère ses écritures dans la même transaction.

    Retourne la ligne actualisée ; conserve allocations passées, auteur et
    événement. Droits/version/UUID sont contrôlés avant toute mutation et seules
    les anciennes pièces concernées sont recalculées, jamais la campagne entière.
    """
    inventory = _locked_inventory(pk, user)
    payload = {"kind": "UNLINK", "comment": comment.strip(), "version": expected_version}
    key, fingerprint, done = _request(inventory, request_id, payload, expected_version)
    if done:
        return inventory
    link = getattr(inventory, "inventory_match", None)
    if not link or not link.active:
        return inventory
    before, keys = _snapshot(inventory), affected_keys(inventory)
    link.active, link.actor, link.comment = False, user, comment.strip() or "Annulation du rapprochement manuel"
    link.version += 1
    link.save()
    link.allocations.filter(active=True).update(active=False)
    _mirror_link(inventory, link, user, cancel=True)
    return _finish(inventory, user, key, fingerprint, "UNLINK", before, keys)


def prepare_review_change(line, resolved, state, *, automatic=False, actor=None):
    """Capture les anciennes cibles d'une décision existante et vérifie la correction.

    Appel sous le verrou Campaign de decide, après contrôle des versions/droits.
    Retourne (inventaire, avant, clés) ou None pendant l'import/sans inventaire
    Lot 1. Une correction ne vaut pas validation ; un lien manuel actif doit être
    modifié explicitement dans son parcours dédié. Refus/réouverture annulent
    logiquement son lien, attribué à `actor`, avec le ReviewEvent de l'action.
    Aucun recalcul ici.
    """
    if IMPORTING.get() or not line.campaign_id or CAPABILITY not in line.campaign.metadata.get("capabilities", []):
        return None
    inventory = CampaignInventory.objects.filter(campaign=line.campaign, business_key=line.transaction.business_key,
                                                present=True).select_related("campaign", "adjustment", "inventory_match").first()
    if inventory is None:
        return None
    if state == "VALIDATED":
        from .reexamination import assert_resolved
        assert_resolved(inventory)
    before, keys = _snapshot(inventory), affected_keys(inventory)
    correction = getattr(inventory, "adjustment", None)
    if correction and correction.active and state == "VALIDATED":
        if automatic or correction.reason == AtlasAdjustment.Reason.DUPLICATE:
            raise ValidationError("Cette correction exige une revue manuelle ; un doublon exclu ne peut pas être confirmé.")
        if money(resolved["amount"]) != retained_amount(inventory):
            raise ValidationError("Le montant validé doit correspondre au montant métier retenu.")
    if line.inventory_link_id and line.inventory_link.active:
        if state == "VALIDATED":
            raise ValidationError("Modifiez ce rapprochement via Rechercher une correspondance, ou annulez-le explicitement.")
        link = line.inventory_link
        link.active, link.version = False, link.version + 1
        link.actor = actor
        link.save(update_fields=["active", "version", "actor", "updated_at"])
        link.allocations.filter(active=True).update(active=False)
    line.inventory_link = None
    line.adjustment_version = adjustment_version(inventory)
    return inventory, before, keys


@contextmanager
def collective_review_changes():
    """Finalise corrections et décisions ensemble, sans perdre leurs états individuels.

    Réservé à une transaction parente détenant le verrou Campaign. Les services
    individuels conservent leurs contrôles ; les hooks sont vidés avant commit.
    Une erreur au recalcul ou à l'audit annule toute l'opération collective.
    """
    if _COLLECTIVE_CHANGES.get() is not None:
        yield
        return
    changes = []
    token = _COLLECTIVE_CHANGES.set(changes)
    try:
        yield
        if not changes:
            return
        campaign = changes[0][0].campaign
        keys, capacity_keys = set(), set()
        for inventory, _, _, _, _, _, _, affected in changes:
            if inventory.campaign_id != campaign.pk:
                raise ValidationError("Une opération groupée ne peut pas traverser les campagnes.")
            keys.update(affected)
        capacity_keys.update(
            ControlContribution.objects.filter(
                control__campaign=campaign,
                line__transaction__business_key__in={change[0].business_key for change in changes},
                line__state="VALIDATED",
            ).values_list("control__key", flat=True)
        )
        capacity_keys.update(ManualAllocation.objects.filter(active=True, link__active=True,
            link__inventory__campaign=campaign,
            link__inventory__business_key__in={change[0].business_key for change in changes}
        ).values_list("entry__control_key", flat=True))
        signatures = recalculate(campaign, keys)
        _assert_capacity(campaign, capacity_keys)
        controls = {control.key: {name: (control.current_data or control.data).get(name)
                    for name in ("state", "accounted_state", "gap", "accounted_gap",
                                 "accounted_total", "confirmed_sent_total", "sage_total", "signature")}
                    for control in campaign.global_controls.filter(key__in=keys)}
        for inventory, user, key, fingerprint, kind, before, after, affected in changes:
            after = {**after, "controls": {k: controls[k] for k in affected if k in controls},
                     "control_signatures": signatures,
                     "actor_name": str(user) if user else "Automatique"}
            CampaignAction.objects.create(inventory=inventory, request_id=key,
                request_hash=fingerprint, kind=kind, before=before, after=after, actor=user)
    finally:
        _COLLECTIVE_CHANGES.reset(token)


def after_review_change(context, line, user):
    """Recalcule après la décision effective et audite seulement les groupes impactés.

    `context` provient de prepare_review_change ; None suspend le hook pendant
    l'import initial. Retourne None et conserve la transaction de decide ; un
    échec de recalcul annule aussi décision/événement. Aucun recalcul sur lecture.
    """
    if context is None:
        return
    inventory, before, keys = context
    _finish(inventory, user, uuid4(), digest({"decision": line.pk, "version": line.version}),
            "DECISION", before, keys)
    if line.state == "VALIDATED" and _COLLECTIVE_CHANGES.get() is None:
        current_keys = set(ControlContribution.objects.filter(control__campaign=inventory.campaign, line=line).values_list("control__key", flat=True))
        _assert_capacity(inventory.campaign, current_keys)
