"""Diagnostic conservateur ; aucune mutation ni calcul métier persistant."""

from collections import Counter
from itertools import islice

from django.apps import apps
from django.db import connection
from django.db.models import Q
from reconciliation_contract import digest

from .history import event_body, valid_context
from .history_content import InvalidHistory, logical_payload, projection_keys
from .history_duplicates import concerns_duplicate, valid_duplicate, valid_event_duplicate
from .history_sources import restore, valid_projection
from .models import (
    Campaign,
    CampaignAction,
    CampaignInventory,
    HistoryCoverage,
    HistoryEvidence,
    HistorySource,
    ReviewEvent,
    SalaryEvent,
)

BATCH = 250
KEEP = "à conserver"
TEMPORARY = "temporairement nécessaire"
BLOCKED = "bloqué"
UNKNOWN = "indéterminé"
CANDIDATE = "candidat théorique au lot 3B"
TERMINAL_JOBS = ("SUCCESS", "DUPLICATE", "ABANDONED")
# Ces lecteurs acceptent explicitement les campagnes historiques. Leur retrait
# ou adaptation nécessite une décision produit, pas une supposition de purge.
INVENTORY_READERS = (
    "inventory_detail",
    "global_control_detail",
    "accounting_legacy_refresh",
    "database_export_full_inventory",
)


def chunks(query):
    stream = query.iterator(chunk_size=BATCH)
    while batch := list(islice(stream, BATCH)):
        yield batch


def proof_batch(keys):
    keys = set(keys) - {None, ""}
    proofs = HistoryEvidence.objects.in_bulk(keys)
    return {key: proof.payload for key, proof in proofs.items() if digest(proof.payload) == key}


def event_coverage(campaign):
    result = Counter()
    for model, query in (
        (CampaignAction, CampaignAction.objects.filter(inventory__campaign=campaign)),
        (ReviewEvent, ReviewEvent.objects.filter(campaign=campaign)),
        (SalaryEvent, SalaryEvent.objects.filter(campaign=campaign)),
    ):
        for batch in chunks(query.order_by("pk")):
            proofs = proof_batch(
                event.historical_context.get(field)
                for event in batch
                if isinstance(event.historical_context, dict)
                for field in ("evidence", "duplicate_evidence")
            )
            for event in batch:
                result["events"] += 1
                context = event.historical_context
                if not isinstance(context, dict) or not valid_context(event):
                    result["invalid_or_legacy"] += 1
                    continue
                if not context.get("complete"):
                    result["incomplete"] += 1
                    continue
                source = context.get("source") or {}
                if (context.get("campaign") or {}).get("id") != campaign.pk or not source.get(
                    "project_code"
                ):
                    result["incoherent"] += 1
                    continue
                required = [
                    context[field]
                    for field in ("evidence", "duplicate_evidence")
                    if context.get(field)
                ]
                if any(key not in proofs for key in required):
                    result["missing_or_corrupt_proof"] += 1
                    continue
                if model is CampaignAction and concerns_duplicate(event_body(event)):
                    proof = proofs.get(context.get("duplicate_evidence"), {})
                    if not valid_event_duplicate(proof, context):
                        result["duplicate_gap"] += 1
                        continue
                result["autonomous"] += 1
    result["complete"] = result["events"] == result["autonomous"]
    return dict(result)


def projection_coverage(campaign):
    result = Counter()
    query = HistorySource.objects.filter(campaign=campaign).order_by("pk")
    for batch in chunks(query):
        proofs = proof_batch(key for record in batch for key in projection_keys(record.payload))
        for record in batch:
            result["sources"] += 1
            if not valid_projection(record):
                result["invalid"] += 1
                continue
            try:
                payload = logical_payload(record, proofs)
            except (InvalidHistory, ValueError, KeyError, TypeError):
                result["missing_or_corrupt_proof"] += 1
                continue
            required = [*payload.get("sage", {}).values()]
            if any(key not in proofs for key in required):
                result["missing_or_corrupt_proof"] += 1
                continue
            if (payload.get("adjustment") or {}).get("reason") == "DUPLICATE":
                duplicate = proofs.get(payload.get("duplicate_evidence"))
                row = restore(CampaignInventory, payload["inventory"])
                if not valid_duplicate(duplicate, row):
                    result["duplicate_gap"] += 1
                    continue
            allocation_ids = {a["entry_id"] for a in payload.get("allocations", [])}
            if not allocation_ids.issubset({int(pk) for pk in payload.get("sage", {})}):
                result["allocation_gap"] += 1
                continue
            if record.inventory_id != payload["inventory"].get(
                "id"
            ) or record.project_code != payload["inventory"].get("project_code"):
                result["incoherent"] += 1
                continue
            result["valid"] += 1
    marker = HistoryCoverage.objects.filter(campaign=campaign).first()
    required = (
        campaign.inventory.filter(
            Q(business_version__gt=0)
            | Q(adjustment__active=True)
            | Q(inventory_match__active=True)
            | Q(business_events__kind="CARRY_PENDING")
            | Q(
                business_key__in=campaign.reviews.filter(decision__state="VALIDATED").values(
                    "line__transaction__business_key"
                )
            )
        )
        .exclude(pk__in=query.values("inventory_id"))
        .distinct()
        .count()
    )
    result["unprojected_decision_sources"] = required
    result["marker_complete"] = bool(marker and marker.complete)
    result["marker_count_consistent"] = bool(
        marker and marker.inventory_count == campaign.inventory.count()
    )
    result["complete"] = bool(
        marker
        and marker.complete
        and result["marker_count_consistent"]
        and result["sources"] == result["valid"]
        and not required
    )
    # La présence des seuls contextes d'action ne prouve pas l'autonomie de
    # toutes les observations nécessaires aux comparaisons et aux absences.
    result["all_observations_projected"] = result["sources"] == campaign.inventory.count()
    return dict(result)


def model_campaign_path(model):
    fields = {field.name for field in model._meta.fields}
    if model is Campaign:
        return "pk"
    if "campaign" in fields:
        return "campaign_id"
    if "inventory" in fields:
        return "inventory__campaign_id"
    if "origin_campaign" in fields:
        return "origin_campaign_id"
    if "link" in fields:
        return "link__inventory__campaign_id"
    if "control" in fields:
        return "control__campaign_id"
    if "review" in fields:
        return "review__campaign_id"
    return None


def relation_sizes(models):
    result = {}
    with connection.cursor() as cursor:
        for model in models:
            cursor.execute(
                "SELECT pg_total_relation_size(%s::regclass), pg_table_size(%s::regclass), "
                "pg_indexes_size(%s::regclass), c.reltoastrelid, "
                "CASE WHEN c.reltoastrelid=0 THEN 0 "
                "ELSE pg_total_relation_size(c.reltoastrelid) END "
                "FROM pg_class c WHERE c.oid=%s::regclass",
                [model._meta.db_table] * 4,
            )
            total, table, indexes, toast_oid, toast = cursor.fetchone()
            result[model._meta.label] = {
                "total_bytes": total,
                "table_bytes_including_toast": table,
                "indexes_bytes": indexes,
                "toast_bytes_already_in_table": toast,
                "has_toast": bool(toast_oid),
                "rows": getattr(model, "all_objects", model._default_manager).count(),
            }
    return result


def physical_dependencies(model, query):
    result = []
    for relation in model._meta.related_objects:
        if not relation.one_to_many and not relation.one_to_one:
            continue
        related = relation.related_model
        field = relation.field
        count = related._base_manager.filter(**{f"{field.name}__in": query.values("pk")}).count()
        if count:
            result.append(
                {
                    "table": related._meta.db_table,
                    "field": field.column,
                    "on_delete": field.remote_field.on_delete.__name__,
                    "rows": count,
                }
            )
    return result


def simulate(*, selected=None):
    """À appeler uniquement dans le snapshot PostgreSQL READ ONLY du contrôleur."""
    from imports_app.models import MatchingJob

    with connection.cursor() as cursor:
        cursor.execute("SELECT current_setting('transaction_read_only')")
        if not connection.in_atomic_block or cursor.fetchone()[0] != "on":
            raise ValueError("Un snapshot indépendant READ ONLY est requis")
        cursor.execute(
            "SELECT conrelid::regclass::text, confrelid::regclass::text, "
            "condeferrable, condeferred, pg_get_constraintdef(oid) "
            "FROM pg_constraint WHERE contype='f' "
            "AND confrelid IN ('reconciliation_campaigninventory'::regclass, "
            "'reconciliation_campaignsageentry'::regclass) ORDER BY conrelid, conname"
        )
        sql_foreign_keys = [
            {
                "from_table": row[0],
                "to_table": row[1],
                "deferrable": row[2],
                "initially_deferred": row[3],
                "definition": row[4],
            }
            for row in cursor.fetchall()
        ]
    models = list(apps.get_app_config("reconciliation").get_models())
    sizes = relation_sizes(models)
    current_ids = list(
        Campaign.all_objects.filter(is_current=True, published=True).values_list("pk", flat=True)
    )
    staging_ids = list(Campaign.all_objects.filter(published=False).values_list("pk", flat=True))
    active_jobs = MatchingJob.objects.filter(Q(active=True) | ~Q(state__in=TERMINAL_JOBS))
    active_count = active_jobs.count()
    valid_current = (
        len(current_ids) == 1
        and not Campaign.all_objects.filter(is_current=True, published=False).exists()
    )
    if selected is not None and not Campaign.all_objects.filter(pk=selected).exists():
        raise ValueError("Campagne inconnue")
    campaigns, summary = [], Counter()
    for campaign in Campaign.all_objects.order_by("pk").iterator(chunk_size=BATCH):
        events = event_coverage(campaign)
        projections = projection_coverage(campaign)
        reasons = []
        if not valid_current:
            status = UNKNOWN
            reasons.append("publication_courante_ambigue")
        elif campaign.pk in current_ids:
            status = KEEP
            reasons.append("campagne_courante_publiee")
        elif not campaign.published or active_count:
            status = TEMPORARY
            reasons.append("preparation_ou_import_actif_reprenable")
        elif not events["complete"] or not projections["complete"]:
            status = BLOCKED
            reasons.append("contexte_ou_projection_insuffisants")
        else:
            status = BLOCKED
        if campaign.published and campaign.pk not in current_ids:
            reasons.extend(
                ["lecteurs_historiques_existants", "consommateurs_differes_non_observables"]
            )
        families = []
        for model in models:
            path = model_campaign_path(model)
            if path is None:
                continue
            query = getattr(model, "all_objects", model._default_manager).filter(
                **{path: campaign.pk}
            )
            count = query.count()
            size = sizes[model._meta.label]
            is_inventory = model._meta.model_name in ("campaigninventory", "campaignsageentry")
            dependencies = physical_dependencies(model, query) if is_inventory and count else []
            family_status = status if is_inventory else KEEP
            families.append(
                {
                    "table": model._meta.db_table,
                    "rows": count,
                    "status": family_status,
                    "estimated_allocated_bytes": round(
                        size["total_bytes"] * count / max(1, size["rows"])
                    ),
                    "estimate_method": (
                        "part du nombre de lignes ; incertitude élevée si largeurs variables"
                    ),
                    "business_coverage": "autonome sur le périmètre vérifié"
                    if events["complete"] and projections["complete"]
                    else "insuffisante",
                    "physical_dependencies": dependencies,
                    "reasons": reasons
                    if is_inventory
                    else ["metadonnees_evenements_preuves_ou_dependances_durables"],
                    "required_remaining": list(INVENTORY_READERS)
                    if is_inventory
                    else ["conservation_durable"],
                }
            )
        summary[status] += 1
        campaigns.append(
            {
                "campaign_id": campaign.pk,
                "selected_detail": selected in (None, campaign.pk),
                "published": campaign.published,
                "is_current": campaign.pk in current_ids,
                "status": status,
                "reasons": reasons,
                "events": events,
                "continuity": projections,
                "families": families,
            }
        )
    return {
        "version": 1,
        "mode": "simulation_lecture_seule",
        "snapshot_only": True,
        "status": "terminé" if valid_current else UNKNOWN,
        "current_campaign_ids": current_ids,
        "staging_campaign_ids": staging_ids,
        "active_or_resumable_jobs": active_count,
        "consumer_observation": "aucun bail de lecture/export ; absence non démontrable",
        "summary": dict(summary),
        "sql_inventory_foreign_keys": sql_foreign_keys,
        "campaigns": campaigns,
        "global_relations": sizes,
        "global_physical_bytes_deduplicated": sum(size["total_bytes"] for size in sizes.values()),
        "shared_evidence": {
            "rows": sizes[HistoryEvidence._meta.label]["rows"],
            "attribution": "globale uniquement ; ne pas sommer les références par campagne",
        },
        "legacy_transition": "sources exactes conservées ; aucune reconstruction déclenchée",
        "new_production": (
            "contextes produits dès la première action ; lecteurs et FK toujours bloquants"
        ),
        "actions_required": [
            "adapter ou maintenir les lecteurs historiques",
            "vérifier les consommateurs à l'instant de l'opération",
            "traiter les FK sans affaiblissement dans ce lot",
            "sauvegarde restaurable et exclusion concurrente au lot 3B",
        ],
        "deletion_authorized": False,
    }
