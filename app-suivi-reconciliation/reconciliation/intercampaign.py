"""Reprise d'import : compatibilité par ligne, réservations en ensemble et audit.

Appelé dans la transaction de publication, après les contrôles initiaux. Aucun
appel du workflow interactif par ligne : ses validations pures sont réutilisées.
"""

from collections import defaultdict
from decimal import Decimal
from time import perf_counter
from uuid import NAMESPACE_URL, uuid5

from django.contrib.auth import get_user_model
from django.db import transaction
from django.db.models import Count, Exists, OuterRef, Q, Sum
from django.utils.dateparse import parse_datetime
from reconciliation_contract import STANDARD, digest, is_ods, money

from imports_app.metrics import count as metric_count
from imports_app.metrics import measured, phase
from projects.models import ProjectPortfolio

from .business import (
    LOCAL_BUSINESS_REVIEW_REASON,
    adjustment_version,
    recalculate,
    retained_amount,
    validate_adjustment,
)
from .carry_compatibility import compatibility
from .models import (
    AtlasAdjustment,
    Campaign,
    CampaignAction,
    CampaignInventory,
    CampaignReview,
    CampaignSageEntry,
    ControlContribution,
    LineReview,
    ManualAllocation,
    ManualReconciliation,
    ReviewEvent,
    ReviewGroup,
)
from .reexamination import unresolved_events


def action_key(campaign, inventory):
    return uuid5(NAMESPACE_URL, f"intercampaign:{campaign.pk}:{inventory.pk}")


def _prior_review_candidates(campaign):
    """Même sélection historique, sans matérialiser tous les identifiants Atlas.

    Sous un OR, IN ne devient pas toujours une semi-jointure : à faible work_mem
    le sous-plan peut être relu pour chaque décision automatique. EXISTS utilise
    l'index unique (campaign, business_key). Une décision MANUAL validée reste
    sélectionnée indépendamment de la présence et du statut Atlas courant.
    """
    current = campaign.inventory.filter(present=True).exclude(data__bap_status="Envoyé SAGE")
    matching = current.filter(business_key=OuterRef("line__transaction__business_key"))
    return campaign.previous.reviews.filter(decision__state="VALIDATED").filter(
        Q(decision__validation_source="MANUAL") | Exists(matching))


@measured("carry_identification")
def _sources(campaign):
    from .history_sources import source_rows
    from .models import HistorySource
    from reconciliation_contract import is_ods
    previous = campaign.previous
    cached = source_rows(previous)
    if cached is None:
        return _legacy_sources(campaign)
    nonstandard = set(ControlContribution.objects.filter(control__campaign=previous)
        .exclude(control__strategy=STANDARD).values_list('line__transaction__business_key', flat=True))
    review_keys = set(_prior_review_candidates(campaign).values_list("line__transaction__business_key", flat=True))
    result = {row.business_key: row for row in cached
              if (row.business_version > 0 or row.business_key in review_keys or row._history_pending)
              and row.data.get('bap_status') == 'Envoyé SAGE'
              and not is_ods(row.data.get('sage_document_number', ''))
              and row.business_key not in nonstandard
              and not (getattr(row, 'adjustment', None) and row.adjustment.active and row.adjustment.reason == 'DUPLICATE')}
    wanted = set(campaign.inventory.filter(present=True, change='RETURNED').values_list('business_key', flat=True))
    origins = HistorySource.objects.filter(campaign__scope=campaign.scope,
        campaign__fiscal_year=campaign.fiscal_year, campaign__published=True, campaign_id__lt=campaign.pk,
        business_key__in=wanted, payload__inventory__present=True).select_related('campaign').order_by('-campaign_id')
    selected = defaultdict(list)
    for origin in origins.iterator(chunk_size=500):
        if origin.business_key not in wanted:
            continue
        selected[origin.campaign].append(origin.business_key)
        wanted.remove(origin.business_key)
        if not wanted:
            break
    if selected:
        from .models import HistoryCoverage
        first_origin = min(origin.pk for origin in selected)
        uncovered = Campaign.objects.filter(scope=campaign.scope, fiscal_year=campaign.fiscal_year,
            pk__gt=first_origin, pk__lt=campaign.pk).exclude(
                pk__in=HistoryCoverage.objects.filter(complete=True).values('campaign_id'))
        if uncovered.exists():
            return _legacy_sources(campaign)
    if wanted:
        # Une origine héritée non projetée exige encore sa source exacte.
        return _legacy_sources(campaign)
    for origin, keys in selected.items():
        rows = source_rows(origin, keys)
        if rows is None:
            return _legacy_sources(campaign)
        result.update({row.business_key: row for row in rows})
    return result


def _legacy_sources(campaign):
    previous = campaign.previous
    reviews = list(
        _prior_review_candidates(campaign)
        .select_related("line__transaction")
        .iterator(chunk_size=500)
    )
    # La clé métier complète reste l'autorité ; source_id sert uniquement au
    # rapprochement conservateur d'un changement de périmètre non ambigu.
    review_keys = [row.line.transaction.business_key for row in reviews]
    rows = (
        previous.inventory.filter(
            Q(business_version__gt=0)
            | Q(business_key__in=review_keys)
            | Q(business_events__kind="CARRY_PENDING")
        )
        .select_related("adjustment__actor", "inventory_match__actor")
        .distinct()
    )
    nonstandard = (
        ControlContribution.objects.filter(control__campaign=previous)
        .exclude(control__strategy=STANDARD)
        .values("line__transaction__business_key")
    )
    rows = rows.exclude(business_key__in=nonstandard)
    result = {
        row.business_key: row
        for row in rows
        if row.data.get("bap_status") == "Envoyé SAGE"
        and not is_ods(row.data.get("sage_document_number", ""))
        and not (
            getattr(row, "adjustment", None)
            and row.adjustment.active
            and row.adjustment.reason == "DUPLICATE"
        )
    }
    for row in result.values():
        row.campaign = previous
    # Réapparitions : une requête ciblée par projet et identifiant, pas un scan
    # de tous les historiques pour chacune des lignes courantes.
    returned = list(
        campaign.inventory.filter(present=True, change="RETURNED").values(
            "business_key", "project_code", "source_id"
        )
    )
    wanted = {row["business_key"] for row in returned}
    if wanted:
        history = (
            CampaignInventory.objects.filter(
                campaign__scope=campaign.scope,
                campaign__fiscal_year=campaign.fiscal_year,
                campaign__published=True,
                campaign_id__lt=campaign.pk,
                present=True,
                project_code__in={r["project_code"] for r in returned},
                source_id__in={r["source_id"] for r in returned},
            )
            .select_related("adjustment__actor", "inventory_match__actor")
            .order_by("-campaign_id")
        )
        for row in history.iterator(chunk_size=500):
            if row.business_key in wanted:
                result[row.business_key] = row
                wanted.remove(row.business_key)
            if not wanted:
                break
        origins = Campaign.all_objects.in_bulk({row.campaign_id for row in result.values()})
        for row in result.values():
            row.campaign = origins[row.campaign_id]
    return result


def _rights(actor_id, project, actors, portfolios):
    actor = actors.get(actor_id)
    return bool(
        actor and actor.is_active and (actor.is_global_admin or (actor_id, project) in portfolios)
    )


@measured("carry_sage_search")
def _sage_records(campaign, old_campaigns, references, projects, sources=()):
    from .business_carry import sage_identity

    old_entries, new_entries = defaultdict(list), defaultdict(list)
    from .history_sources import old_sage
    if sources and all(hasattr(row, '_history_sage') for row in sources):
        historical = list({entry.pk: entry for row in sources for entry in row._history_sage.values()
                           if entry.entry_ref in references}.values())
    else:
        historical = old_sage(Campaign.all_objects.filter(pk__in=old_campaigns), references)
    rows = historical if historical is not None else CampaignSageEntry.objects.filter(
        campaign_id__in=old_campaigns, entry_ref__in=references).iterator(chunk_size=500)
    for entry in rows:
        old_entries[entry.campaign_id, entry.entry_ref].append(entry)
    pieces = {e.document for entries in old_entries.values() for e in entries}
    for entry in campaign.sage_inventory.filter(
        project_code__in=projects, document__in=pieces
    ).iterator(chunk_size=500):
        new_entries[sage_identity(entry)].append(entry)
    controls = {
        c.key: c
        for c in campaign.controls.filter(
            key__in={e.control_key for entries in new_entries.values() for e in entries}
        )
    }
    return old_entries, new_entries, controls


@measured("carry_correction_restore")
def _restore_correction(target, correction):
    value = validate_adjustment(
        target, reason=correction.reason, amount=correction.amount, comment=correction.comment
    )
    created = AtlasAdjustment.objects.create(
        inventory=target,
        reason=correction.reason,
        amount=value,
        comment=correction.comment,
        actor_id=correction.actor_id,
    )
    AtlasAdjustment.objects.filter(pk=created.pk).update(updated_at=correction.updated_at)
    restored = CampaignInventory.objects.select_related("adjustment").get(pk=target.pk)
    restored.campaign = target.campaign
    return restored


@measured("carry_alert_audit")
def _record_result(campaign, target, plan, reasons, restored, line):
    prior_amount, current_amount = retained_amount(plan["old"]), retained_amount(target)
    CampaignAction.objects.create(
        inventory=target,
        request_id=action_key(campaign, target),
        request_hash=digest(plan["payload"]),
        kind="CARRY_PENDING" if reasons else "CARRY",
        before={
            "retained": str(prior_amount) if prior_amount is not None else None,
            "decision": plan["decision"],
        },
        after={
            **plan["payload"],
            "reasons": reasons,
            "automatic": True,
            "origin_scope": "HISTORICAL_ORIGIN",
            "validation_carried": bool(restored),
            "correction_absorbed": bool(plan["absorbed"] and not plan["cr"]),
            "retained": str(current_amount) if current_amount is not None else None,
            "current_decision": {
                "state": line.state,
                "version": line.version,
                "current": bool(line.source_signature),
                "comment": line.comment,
            }
            if line
            else None,
        },
    )


@measured("carry_validation_restore")
def _restore_line(line, inventory, decision, assignments, link=None):
    """Nouvelle base de fraîcheur, provenance et dates de la décision conservées."""
    from .multiple_review import context_for
    from .review import signature

    line.campaign = inventory.campaign
    line.state = decision["state"]
    line.values = decision["values"]
    line.manual_assignment = assignments if decision.get("manual_assignment") else []
    line.automatic_assignment = {}
    line.inventory_link = link
    line.adjustment_version = adjustment_version(inventory)
    line.validation_source = decision.get("validation_source", "MANUAL")
    line.auto_validation_rule = decision.get("auto_validation_rule", "")
    line.comment = decision.get("comment", "")
    line.updated_by_id = decision.get("actor_id")
    if not line.validated_at or line.validation_origin_id != decision.get("origin_id"):
        line.validated_at = parse_datetime(decision.get("validated_at") or "")
    line.validation_origin_id = decision.get("origin_id") or inventory.campaign.previous_id
    line.version = max(line.version, decision.get("version", 0))
    line.multiple_context = context_for(line)
    line.source_signature = signature(line)
    line.save(
        update_fields=[
            "campaign",
            "state",
            "values",
            "manual_assignment",
            "automatic_assignment",
            "inventory_link",
            "adjustment_version",
            "validation_source",
            "auto_validation_rule",
            "comment",
            "updated_by",
            "validated_at",
            "validation_origin",
            "version",
            "multiple_context",
            "source_signature",
        ]
    )


@transaction.atomic
def carry_decisions(campaign, *, progress=None, sources=None):
    """Retourne les clés traitées ; le parcours historique conserve les autres populations."""
    if not campaign.previous_id:
        return set()
    started = perf_counter()
    sources = _sources(campaign) if sources is None else sources
    if not sources:
        return set()
    # DISTINCT ne garantit aucun ordre. La capacité est arbitrée en ensemble
    # ci-dessous ; départager ces pairs par leur clé métier complète stabilise
    # les nouveaux liens/événements sans changer leur admissibilité ni le SQL.
    sources = dict(sorted(sources.items()))
    targets = list(
        campaign.inventory.filter(present=True)
        .filter(
            Q(business_key__in=sources)
            | Q(source_id__in={old.source_id for old in sources.values()})
        )
        .select_related("adjustment", "inventory_match")
    )
    by_key = {row.business_key: row for row in targets}
    by_id = defaultdict(list)
    for row in targets:
        row.campaign = campaign
        by_id[row.source_id].append(row)
    from .models import HistoryCoverage
    coverage = HistoryCoverage.objects.filter(campaign=campaign.previous, complete=True).first()
    old_counts = coverage.source_counts if coverage else {
        row["source_id"]: row["n"]
        for row in campaign.previous.inventory.filter(
            present=True, source_id__in={old.source_id for old in sources.values()}
        )
        .values("source_id")
        .annotate(n=Count("pk"))
    }
    old_campaigns = {old.campaign_id for old in sources.values()}
    old_reviews = {
        (row.campaign_id, row.line.transaction.business_key): row
        for row in CampaignReview.objects.filter(
            campaign_id__in=old_campaigns, line__transaction__business_key__in=sources
        ).select_related("line__transaction")
    }
    pending = {
        event.inventory_id: event
        for event in unresolved_events()
        .filter(inventory_id__in=[old.pk for old in sources.values()])
        .order_by("pk")
    }
    existing = set(
        CampaignAction.objects.filter(
            inventory_id__in=[t.pk for t in targets],
            kind__in=["CARRY", "CARRY_PENDING", "CORRECTION_ABSORBED"],
        ).values_list("inventory_id", flat=True)
    )
    actor_ids = {row.decision.get("actor_id") for row in old_reviews.values()}
    for old in sources.values():
        for related in (getattr(old, "adjustment", None), getattr(old, "inventory_match", None)):
            if related:
                actor_ids.add(related.actor_id)
    actors = get_user_model().objects.in_bulk(actor_ids - {None})
    portfolios = set(
        ProjectPortfolio.objects.filter(
            user_id__in=actors, project__code__in={t.project_code for t in targets}
        ).values_list("user_id", "project__code")
    )
    lines = {
        line.transaction.business_key: line
        for line in LineReview.objects.filter(
            campaign=campaign, transaction__business_key__in=[t.business_key for t in targets]
        ).select_related("transaction__project", "inventory_link")
    }
    groups = ReviewGroup.objects.in_bulk({line.group_id for line in lines.values()})
    for line in lines.values():
        line.group, line.campaign = groups[line.group_id], campaign
    old_contributions = defaultdict(list)
    source_changes = dict(
        campaign.reviews.filter(line_id__in=[row.pk for row in lines.values()]).values_list(
            "line_id", "reasons"
        )
    )
    source_changes = {
        key: [reason for reason in reasons if reason != LOCAL_BUSINESS_REVIEW_REASON]
        for key, reasons in source_changes.items()
    }
    for contribution in (
        ControlContribution.objects.filter(
            control__campaign_id__in=old_campaigns,
            line_id__in=[r.line_id for r in old_reviews.values()],
        )
        .select_related("control")
        .defer("control__data")
    ):
        old_contributions[contribution.control.campaign_id, contribution.line_id].append(
            contribution
        )
    links = {old.pk: getattr(old, "inventory_match", None) for old in sources.values()}
    allocations = defaultdict(list)
    frozen = [a for old in sources.values() for a in getattr(old, '_history_allocations', []) if a.active]
    live_ids = [link.pk for link in links.values() if link and link.active and not hasattr(link, '_history_allocations')]
    for allocation in [*frozen, *ManualAllocation.objects.filter(
        active=True, link_id__in=live_ids).select_related('entry')]:
        allocations[allocation.link_id].append(allocation)
    plans, handled, refs = [], set(), set()
    for old in sources.values():
        target = by_key.get(old.business_key)
        if target is None and old_counts.get(old.source_id) == 1 and len(by_id[old.source_id]) == 1:
            target = by_id[old.source_id][0]
        if target is None:
            continue
        correction = getattr(old, "adjustment", None)
        correction = correction if correction and correction.active else None
        link = links[old.pk]
        link = link if link and link.active else None
        prior = old_reviews.get((old.campaign_id, old.business_key))
        decision = prior.decision if prior else {}
        unreviewed = pending.get(old.pk)
        if (
            not correction
            and not link
            and not unreviewed
            and not (
                decision.get("state") == "VALIDATED"
                and (
                    decision.get("validation_source") == "MANUAL"
                    or old.data.get("bap_status") != target.data.get("bap_status")
                )
            )
        ):
            continue
        handled.add(target.business_key)
        if target.pk in existing or target.business_version:
            continue
        cr, rr, absorbed = compatibility(old, target, correction, old_review=prior)
        if correction and not _rights(correction.actor_id, target.project_code, actors, portfolios):
            cr.append("Auteur de correction inactif ou hors portefeuille courant.")
        if (
            decision.get("state") == "VALIDATED"
            and decision.get("validation_source") == "MANUAL"
            and not _rights(decision.get("actor_id"), target.project_code, actors, portfolios)
        ):
            rr.append("Auteur de validation inactif ou hors portefeuille courant.")
        if link and not _rights(link.actor_id, target.project_code, actors, portfolios):
            rr.append("Auteur du rapprochement inactif ou hors portefeuille courant.")
        if unreviewed:
            rr.extend(
                reason if reason.startswith("Motif antérieur : ") else f"Motif antérieur : {reason}"
                for reason in unreviewed.after.get("reasons", [])
                if reason != "Réexamen précédent non résolu."
            )
            rr.append("Réexamen précédent non résolu.")
        if decision.get("state") == "VALIDATED" and not decision.get("current"):
            rr.append("Validation antérieure déjà obsolète.")
        if link and link.adjustment_version != adjustment_version(old):
            rr.append("Rapprochement antérieur déjà obsolète après correction.")
        review_requested = decision.get("state") == "VALIDATED" and decision.get("current") or link
        parts = []
        if link:
            parts = [(None, str(a.amount), [a.entry.entry_ref]) for a in allocations[link.pk]]
        elif review_requested:
            parts = [
                (c.control.key, str(c.amount), c.entries)
                for c in old_contributions.get((old.campaign_id, prior.line_id), [])
            ]
        if review_requested and (not parts or any(not references for _, _, references in parts)):
            rr.append("Affectations historiques absentes ou non démontrées.")
        if (
            review_requested
            and not link
            and sum((Decimal(amount) for _, amount, _ in parts), Decimal(0))
            != money(decision.get("effective", {}).get("amount"))
        ):
            rr.append("Répartition historique incompatible avec le montant de la décision.")
        if not cr and not rr:
            for _, _, references in parts:
                refs.update(references)
        payload = {
            "origin_inventory": old.pk,
            "origin_campaign": old.campaign_id,
            "source": old.data,
            "decision": decision,
            "adjustment": {
                "reason": correction.reason,
                "amount": str(correction.amount),
                "comment": correction.comment,
                "actor_id": correction.actor_id,
            }
            if correction
            else None,
            "link": {
                "amount": str(link.amount),
                "comment": link.comment,
                "actor_id": link.actor_id,
                "allocations": [
                    {
                        "ref": a.entry.entry_ref,
                        "document": a.entry.document,
                        "date": a.entry.data["entry"]["date"],
                        "amount": str(a.amount),
                    }
                    for a in allocations[link.pk]
                ],
            }
            if link
            else None,
        }
        if unreviewed:
            payload = {
                **unreviewed.after,
                **{
                    k: v
                    for k, v in payload.items()
                    if k
                    not in (
                        "origin_inventory",
                        "origin_campaign",
                        "source",
                        "decision",
                        "adjustment",
                        "link",
                    )
                },
            }
        plans.append(
            dict(
                old=old,
                target=target,
                correction=correction,
                link=link,
                decision=decision,
                payload=payload,
                cr=cr,
                rr=rr,
                absorbed=absorbed,
                requested=bool(review_requested),
                parts=parts,
                mapped=[],
                entries=[],
                assigned={},
            )
        )
    if not plans:
        return handled
    from .zero_incomplete import SAGE_APPEARED, explicit_zero, sage_correspondence_ids
    zero_plans = [plan for plan in plans if explicit_zero(plan["old"])]
    corresponding = sage_correspondence_ids([plan["target"] for plan in zero_plans], campaign)
    for plan in zero_plans:
        # A zero treatment is tied to unchanged relevant sources, not merely to
        # the old amount. Existing compatibility and engine evidence decide.
        plan["cr"].extend(plan["rr"])
        if plan["target"].pk in corresponding:
            plan["cr"].append(SAGE_APPEARED)
    # Seules les pièces des décisions antérieures sont chargées, une fois.
    from .business_carry import sage_identity

    old_entries, new_entries, controls = _sage_records(
        campaign, old_campaigns, refs, {p["old"].project_code for p in plans}, sources=list(sources.values())
    )
    plan_lines = {
        lines[p["target"].business_key].pk for p in plans if p["target"].business_key in lines
    }
    reserved = set(
        ref
        for entries in ControlContribution.objects.filter(control__campaign=campaign)
        .exclude(line_id__in=plan_lines)
        .values_list("entries", flat=True)
        for ref in entries
    )
    reserved.update(
        ManualAllocation.objects.filter(active=True, entry__campaign=campaign).values_list(
            "entry__entry_ref", flat=True
        )
    )
    claims = defaultdict(set)
    for i, plan in enumerate(plans):
        if plan["rr"] or plan["cr"] or not plan["requested"]:
            continue
        selected = {}
        for _, amount, references in plan["parts"]:
            mapped = []
            for ref in references:
                before = old_entries[plan["old"].campaign_id, ref]
                matches = new_entries[sage_identity(before[0])] if len(before) == 1 else []
                if (
                    len(matches) != 1
                    or not matches[0].eligible
                    or not matches[0].data["entry"].get("identity_complete")
                ):
                    plan["rr"].append("Écriture Sage absente, modifiée, exclue ou ambiguë.")
                    break
                entry = matches[0]
                control = controls.get(entry.control_key)
                if not plan["link"] and (
                    not control
                    or control.strategy != STANDARD
                    or entry.data["entry"] not in control.data["entries"]
                ):
                    plan["rr"].append("Preuve Sage incompatible avec les contrôles courants.")
                    break
                mapped.append(entry)
                selected[entry.entry_ref] = entry
                if plan["link"]:
                    plan["assigned"][entry.pk] = Decimal(amount)
            if not mapped:
                continue
            if len({entry.control_key for entry in mapped}) != 1:
                plan["rr"].append("Répartition Sage modifiée entre plusieurs pièces.")
                continue
            plan["mapped"].append((mapped[0].control_key, Decimal(amount), mapped))
        plan["entries"] = list(selected.values())
        if plan["link"]:
            plan["mapped"] = [
                (
                    entry.control_key,
                    sum(
                        (plan["assigned"][e.pk] for e in selected.values()
                         if e.control_key == entry.control_key),
                        Decimal(0),
                    ),
                    [e for e in selected.values() if e.control_key == entry.control_key],
                )
                for entry in {e.control_key: e for e in selected.values()}.values()
            ]
        if not plan["rr"]:
            for entry in selected.values():
                claims[entry.entry_ref].add(i)
                if entry.entry_ref in reserved:
                    plan["rr"].append("Écriture Sage déjà affectée dans la nouvelle campagne.")
    for owners in claims.values():
        if len(owners) > 1:
            # Un partage manuel est démontré par ses montants persistés, jamais
            # déduit d'une contribution moteur portant une ou plusieurs références.
            if any(not plans[i]["link"] for i in owners):
                for i in owners:
                    plans[i]["rr"].append("Plusieurs décisions revendiquent la même écriture Sage.")
    entry_claims, entry_owners, source_amounts = defaultdict(Decimal), defaultdict(set), {}
    for i, plan in enumerate(plans):
        if plan["link"] and not plan["rr"] and not plan["cr"]:
            for entry in plan["entries"]:
                amount = plan["assigned"][entry.pk]
                entry_claims[entry.pk] += amount
                entry_owners[entry.pk].add(i)
                source_amounts[entry.pk] = entry.amount
                if (entry.amount is None or amount == 0 or amount * entry.amount <= 0
                        or abs(amount) > abs(entry.amount)):
                    plan["rr"].append("Part Sage incompatible avec l'écriture source.")
    for pk, amount in entry_claims.items():
        source = source_amounts[pk]
        if source is None or abs(amount) > abs(source):
            for i in entry_owners[pk]:
                plans[i]["rr"].append("Capacité de l'écriture Sage dépassée par les parts à reprendre.")
    # Capacité calculée en ensemble : aucune priorité arbitraire entre membres.
    totals, owners = defaultdict(lambda: Decimal(0)), defaultdict(set)
    for i, plan in enumerate(plans):
        if not plan["rr"] and not plan["cr"]:
            for key, amount, _ in plan["mapped"]:
                totals[key] += amount
                owners[key].add(i)
    base = {
        c.key: c.current_data or c.data for c in campaign.global_controls.filter(key__in=totals)
    }
    prior_amounts = {
        row["control__key"]: row["total"]
        for row in ControlContribution.objects.filter(
            control__campaign=campaign, line_id__in=plan_lines, control__key__in=totals
        )
        .values("control__key")
        .annotate(total=Sum("amount"))
    }
    for key, amount in totals.items():
        data = base.get(key, {})
        c, e, s = (
            money(data.get(k)) for k in ("accounted_total", "confirmed_sent_total", "sage_total")
        )
        # Les décisions déjà projetées de ces lignes sont retirées ci-dessous.
        prior_amount = prior_amounts.get(key, Decimal(0))
        if (
            data.get("state") in ("INDETERMINE", "EXCLU")
            or None in (c, e, s)
            or abs(c + e - prior_amount + amount)
            > abs(s) + money(campaign.metadata.get("tolerance", "0.01"))
        ):
            for i in owners[key]:
                plans[i]["rr"].append("Capacité Sage insuffisante ou contrôle courant ambigu.")
    ControlContribution.objects.filter(control__campaign=campaign, line_id__in=plan_lines).delete()
    keys, restored, pending_count = set(), 0, 0
    for number, plan in enumerate(plans, 1):
        target, correction = plan["target"], plan["correction"]
        line = lines.get(target.business_key)
        if correction and not plan["cr"] and not plan["absorbed"]:
            target = _restore_correction(target, correction)
            plan["target"] = target
        reasons = list(dict.fromkeys(plan["cr"] + plan["rr"]))
        can_restore = plan["requested"] and not reasons
        if (
            can_restore
            and line
            and getattr(target, "adjustment", None)
            and target.adjustment.active
        ):
            allowed = {retained_amount(target)}
            if plan["link"]:
                from .decision_effects import InvalidDecisionEffect, manual_effect
                try:
                    effect = manual_effect(plan["old"], allocations[plan["link"].pk])
                    if effect.reference == retained_amount(target):
                        allowed.add(effect.sage_amount)
                except InvalidDecisionEffect:
                    pass
            if money(plan["decision"].get("effective", {}).get("amount")) not in allowed:
                reasons.append("Montant validé incompatible avec la correction Atlas retenue.")
                can_restore = False
        new_link = None
        if can_restore and plan["link"]:
            old_link = plan["link"]
            new_link = ManualReconciliation.objects.create(
                inventory=target,
                amount=old_link.amount,
                adjustment_version=adjustment_version(target),
                comment=old_link.comment,
                actor_id=old_link.actor_id,
            )
            ManualReconciliation.objects.filter(pk=new_link.pk).update(
                updated_at=old_link.updated_at
            )
            ManualAllocation.objects.bulk_create(
                [
                    ManualAllocation(link=new_link, entry=entry, amount=plan["assigned"][entry.pk])
                    for entry in plan["entries"]
                ]
            )
        if line:
            line.campaign = campaign
            if can_restore:
                _restore_line(
                    line,
                    target,
                    plan["decision"],
                    [e.data["entry"] for e in plan["entries"]],
                    new_link,
                )
                if not new_link:
                    ControlContribution.objects.bulk_create(
                        [
                            ControlContribution(
                                line=line,
                                control=controls[key],
                                amount=amount,
                                entries=[e.entry_ref for e in entries],
                            )
                            for key, amount, entries in plan["mapped"]
                        ]
                    )
                restored += 1
                ReviewEvent.objects.create(
                    line=line,
                    campaign=campaign,
                    actor=None,
                    snapshot={
                        "matching_decision": "INTERCAMPAIGN_CARRY",
                        "state": line.state,
                        "version": line.version,
                        "origin_campaign": plan["old"].campaign_id,
                        "origin_actor": plan["decision"].get("actor_id"),
                        "values": line.values,
                    },
                )
            else:
                line.state, line.source_signature = "DRAFT", ""
                line.inventory_link, line.manual_assignment, line.automatic_assignment = (
                    None,
                    [],
                    {},
                )
                line.adjustment_version = adjustment_version(target)
                if not reasons:
                    from .review import signature

                    line.source_signature = signature(line)
                line.save()
            from .campaigns import save_decision_snapshot

            save_decision_snapshot(line)
            CampaignReview.objects.filter(campaign=campaign, line=line).update(
                comparison="CARRIED" if can_restore else "CHANGED",
                reasons=reasons if reasons else source_changes.get(line.pk, []),
            )
        pending_count += bool(reasons)
        target.business_version += 1
        target.save(update_fields=["business_version"])
        _record_result(campaign, target, plan, reasons, can_restore, line)
        keys.add(target.control_key)
        keys.update(key for key, _, _ in plan["mapped"])
        if progress and number % 100 == 0:
            progress("Décisions intercampagnes contrôlées", number)
    with phase("carry_financial_finalization"):
        recalculate(campaign, keys)
    metric_count("carry_candidates", len(plans))
    metric_count("carry_validations_restored", restored)
    metric_count("carry_reexaminations", pending_count)
    if progress:
        progress(
            f"Reprise intercampagnes : {restored} validations, {pending_count} réexamens, "
            f"{perf_counter() - started:.2f} s",
            len(plans),
        )
    return handled
