"""Plan auditable en lecture seule ; périmètre positif partiel sans détachement."""

import hashlib
import json
from pathlib import Path
from time import monotonic

from django.apps import apps
from django.conf import settings
from django.db import connection
from django.db.models import Count
from reconciliation_contract import digest

from .historical_observations import certification
from .history import ExactHistoryEncoder

PLAN_VERSION = 1
INVENTORY_FAMILIES = ("reconciliation_campaigninventory", "reconciliation_campaignsageentry")
# Une liste positive de tables ne suffit jamais : chaque ligne est vérifiée.
WRITE_FAMILIES = frozenset(INVENTORY_FAMILIES)
BLOCKING_READERS = {
    INVENTORY_FAMILIES[0]: (
        "inventory_detail",
        "global_control_detail_atlas",
        "accounting_legacy_refresh",
        "database_export_full_inventory",
    ),
    INVENTORY_FAMILIES[1]: (
        "global_control_detail_sage",
        "manual_allocations",
        "salary_readers",
        "database_export_full_inventory",
    ),
}
DOMAIN_APPS = ("accounts", "projects", "reconciliation", "imports_app", "maintenance")


def canonical(value):
    return json.dumps(
        value,
        cls=ExactHistoryEncoder,
        ensure_ascii=False,
        sort_keys=True,
        allow_nan=False,
        separators=(",", ":"),
    ).encode("utf-8")


def domain_revision(*, deadline, protected_campaign=None):
    """Empreinte globale bornée en mémoire ; aucune donnée individuelle en sortie."""
    state = hashlib.sha256()
    for label in DOMAIN_APPS:
        for model in sorted(apps.get_app_config(label).get_models(), key=lambda m: m._meta.label):
            if model._meta.model_name in ("campaignreduction", "reductionbatch"):
                continue
            if protected_campaign is not None and model._meta.model_name == "importrevision":
                continue
            state.update(canonical(model._meta.label))
            fields = [
                field.attname
                for field in model._meta.concrete_fields
                if field.name != "password"
                and not (
                    protected_campaign is not None
                    and model._meta.model_name == "campaign"
                    and field.name == "inventory_state"
                )
            ]
            manager = getattr(model, "all_objects", model._default_manager)
            if protected_campaign is not None and model._meta.db_table in INVENTORY_FAMILIES:
                manager = manager.exclude(campaign_id=protected_campaign)
            for row in manager.order_by("pk").values(*fields).iterator(chunk_size=100):
                if monotonic() > deadline:
                    raise TimeoutError("Révision indéterminée : délai global dépassé")
                encoded = canonical(row)
                state.update(len(encoded).to_bytes(8, "big"))
                state.update(encoded)
    return state.hexdigest()


def code_revision():
    root = Path(settings.BASE_DIR)
    folders = [root / name for name in (*DOMAIN_APPS, "config", "templates")]
    folders.append(root.parent / "reconciliation_contract")
    files = sorted(
        {
            path
            for folder in folders
            for path in folder.rglob("*")
            if path.is_file() and path.suffix in (".py", ".html")
        }
    )
    return digest(
        {
            str(path.relative_to(root.parent)).replace("\\", "/"): hashlib.sha256(
                path.read_bytes()
            ).hexdigest()
            for path in files
        }
    )


def target_identity(*, database_connection=None):
    db = connection if database_connection is None else database_connection
    with db.cursor() as cursor:
        cursor.execute(
            "SELECT current_database(), oid, current_setting('server_version_num'), "
            "pg_postmaster_start_time()::text, inet_server_addr()::text, inet_server_port() "
            "FROM pg_database WHERE datname=current_database()"
        )
        database, oid, version, started, address, port = cursor.fetchone()
    environment = getattr(settings, "CAMPAIGN_RETENTION_ENVIRONMENT_ID", "")
    return {
        "database": database,
        "environment": environment or "non_configure",
        "environment_configured": bool(environment),
        "server_version_num": version,
        "identity_sha256": digest([database, oid, version, started, address, port, environment]),
    }


def build_plan(report, *, selected, max_seconds=60):
    from imports_app.models import MatchingJob
    from maintenance.models import MaintenanceState

    from .models import Campaign

    deadline = monotonic() + max_seconds
    with connection.cursor() as cursor:
        cursor.execute("SELECT current_setting('transaction_read_only')")
        if not connection.in_atomic_block or cursor.fetchone()[0] != "on":
            raise ValueError("Le plan exige une transaction READ ONLY indépendante")
    target = target_identity()
    maintenance = MaintenanceState.objects.filter(pk=1).values("state", "version").first()
    jobs = {
        row["state"]: row["n"]
        for row in MatchingJob.objects.order_by().values("state").annotate(n=Count("pk"))
    }
    campaigns = []
    for item in report["campaigns"]:
        campaign = Campaign.all_objects.get(pk=item["campaign_id"])
        observed = certification(campaign, deadline=deadline)
        families = []
        for family in item["families"]:
            if family["table"] not in INVENTORY_FAMILIES:
                continue
            reasons = list(
                dict.fromkeys(
                    [
                        *family["reasons"],
                        *BLOCKING_READERS[family["table"]],
                        "consommateurs_non_prouves_inactifs",
                        "famille_non_ouverte_a_ecriture",
                    ]
                )
            )
            if not observed["certified"]:
                reasons.append(observed["reason"])
            if family["physical_dependencies"]:
                reasons.append("relations_physiques_a_conserver")
            uncertain = report["status"] == "indéterminé"
            keep = (
                item["is_current"]
                or not campaign.published
                or item["status"] == "temporairement nécessaire"
            )
            families.append(
                {
                    "table": family["table"],
                    "rows": family["rows"],
                    "retained_rows": family["rows"] if keep and not uncertain else 0,
                    "candidate_rows": 0,
                    "blocked_rows": family["rows"] if not keep and not uncertain else 0,
                    "indeterminate_rows": family["rows"] if uncertain else 0,
                    "estimated_candidate_bytes": 0,
                    "reasons": reasons,
                    "physical_dependencies": family["physical_dependencies"],
                }
            )
        campaigns.append(
            {
                "campaign_id": campaign.pk,
                "is_current": item["is_current"],
                "published": campaign.published,
                "previous_id": campaign.previous_id,
                "observation_certification": observed,
                "families": families,
            }
        )
        if monotonic() > deadline:
            raise TimeoutError("Plan indéterminé : délai global dépassé")
    revision = domain_revision(deadline=deadline)
    body = {
        "version": PLAN_VERSION,
        "target": target,
        "code_revision_sha256": code_revision(),
        "data_revision_sha256": revision,
        "selected_campaign_id": selected,
        "current_campaign_ids": report["current_campaign_ids"],
        "staging_campaign_ids": report["staging_campaign_ids"],
        "maintenance": maintenance,
        "job_states": jobs,
        "active_or_resumable_jobs": report["active_or_resumable_jobs"],
        "failed_jobs_uncertain": jobs.get("FAILED", 0),
        "abandoned_jobs": jobs.get("ABANDONED", 0),
        "campaigns": campaigns,
        "sql_inventory_foreign_keys": report["sql_inventory_foreign_keys"],
        "exact_deletion_scope": [],
        "candidate_rows": 0,
        "estimated_candidate_bytes": 0,
        "writer_ready": False,
        "deletion_authorized": False,
        "write_blockers": [
            "lecteurs_et_contrats_historiques_restants",
            "protections_physiques_preservees",
            "inactivite_des_consommateurs_non_demontree",
            "verification_post_publication_non_attestee",
            "restauration_operationnelle_non_attestee",
        ],
    }
    from .retention_candidates import augment_plan

    body = augment_plan(body, report, deadline=deadline)
    return {**body, "plan_sha256": digest(body)}
