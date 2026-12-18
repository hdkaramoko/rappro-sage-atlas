"""Génération privée bornée et vérification fraîche avant délivrance HTTP."""

from contextlib import contextmanager
from datetime import datetime
from time import monotonic

from django.conf import settings
from django.contrib.auth import get_user_model
from django.core.exceptions import PermissionDenied
from django.db import connection, transaction
from django.utils import timezone
from django.utils.text import slugify
from reconciliation_contract.corrected_jdd import MAX_DATA_ROWS

from .campaign_views import projects_for
from .corrected_jdd import reconstruct_jdd
from .corrected_jdd_excel import write_corrected_jdd
from .models import Campaign, CampaignInventory, SalaryContribution
from .retention_gate import assert_no_reduction, consumer


class ExportUnavailable(ValueError):
    pass


def reference_date(campaign):
    value = campaign.metadata.get("generated_at")
    try:
        stamp = datetime.fromisoformat(value) if value else campaign.created_at
        return timezone.localtime(stamp).date() if timezone.is_aware(stamp) else stamp.date()
    except (ValueError, TypeError):
        return timezone.localdate(campaign.created_at)


def capacity():
    return min(MAX_DATA_ROWS, max(1, int(getattr(settings, "JDD_EXPORT_MAX_ROWS", 1000))))


def counts(campaign, codes):
    atlas = CampaignInventory.objects.filter(
        campaign=campaign, project_code__in=codes, present=True
    ).count()
    generated = (
        SalaryContribution.objects.filter(
            campaign=campaign, project_code__in=codes, included=True, line__active=True
        )
        .exclude(state__in=("DELETED", "REPLACED", "SUSPENDED"))
        .count()
    )
    return {"atlas": atlas, "generated": generated, "total": atlas + generated}


def check_capacity(total, *, limit=None):
    if not total:
        raise ExportUnavailable("Aucune ligne exportable dans ce périmètre.")
    limit = capacity() if limit is None else limit
    if total > limit:
        raise ExportUnavailable(
            f"Ce périmètre contient {total} lignes. "
            f"La limite actuelle est de {limit} lignes ; réduisez le périmètre."
        )


def authorize(user_id, codes):
    user = get_user_model().objects.filter(pk=user_id).first()
    if (
        not user
        or not user.is_active
        or not user.is_superuser
        or set(codes)
        != set(projects_for(user).filter(code__in=codes).values_list("code", flat=True))
    ):
        raise PermissionDenied("Votre portefeuille a changé. Rechargez la sélection.")


@contextmanager
def coherent_read():
    """PG repeatable read ; SQLite BEGIN et snapshot depuis la première lecture.

    Aucun verrou de publication long. Le garde 3C bloque la réduction pendant
    toute la lecture ; la revalidation indépendante reste obligatoire ensuite.
    """
    if connection.in_atomic_block:
        raise ExportUnavailable("Génération indisponible dans cette transaction.")
    with consumer(), transaction.atomic():
        if connection.vendor == "postgresql":
            with connection.cursor() as cursor:
                cursor.execute("SET TRANSACTION ISOLATION LEVEL REPEATABLE READ READ ONLY")
                cursor.execute("SET LOCAL statement_timeout = '20s'")
        assert_no_reduction()
        yield


def final_authorization(user_id, campaign_id, codes):
    """Connexion indépendante, hors instantané, sans réutiliser le User en cache."""
    fresh = connection.copy(alias="jdd_export_guard")
    if fresh.vendor == "postgresql":
        fresh.settings_dict["OPTIONS"] = {
            **fresh.settings_dict.get("OPTIONS", {}),
            "connect_timeout": 3,
        }
    try:
        with fresh.cursor() as cursor:
            if fresh.vendor == "postgresql":
                cursor.execute("SET statement_timeout = '3s'")
            cursor.execute(
                "SELECT is_current, published, inventory_complete, inventory_state "
                "FROM reconciliation_campaign WHERE id=%s",
                [campaign_id],
            )
            row = cursor.fetchone()
            if row is None or tuple(row[:3]) != (True, True, True) or row[3] != "FULL":
                raise ExportUnavailable(
                    "La campagne a changé. Rechargez la page et relancez l'export."
                )
            cursor.execute(
                "SELECT is_active, is_staff, is_superuser FROM accounts_user WHERE id=%s", [user_id]
            )
            user = cursor.fetchone()
            if not user or not user[0] or not user[2]:
                raise PermissionDenied
            cursor.execute("SELECT state FROM maintenance_maintenancestate WHERE id=1")
            maintenance = cursor.fetchone()
            cursor.execute(
                "SELECT 1 FROM reconciliation_campaignreduction WHERE state='RUNNING' LIMIT 1"
            )
            if maintenance and maintenance[0] == "ACTIVE" or cursor.fetchone():
                raise ExportUnavailable("Maintenance en cours. Relancez l'export ultérieurement.")
    finally:
        if fresh.vendor == "sqlite" and fresh.is_in_memory_db() and fresh.connection is not None:
            fresh.connection.close()
        else:
            fresh.close()


def generate(
    user_id,
    campaign_id,
    codes,
    *,
    asynchronous=False,
    check=lambda: None,
    progress=lambda processed, total, phase: None,
):
    """Retourne un temporaire finalisé ; FileResponse prend en charge sa fermeture."""
    output = None
    seconds = (
        settings.EXPORT_MAX_SECONDS
        if asynchronous
        else min(20, float(getattr(settings, "JDD_EXPORT_MAX_SECONDS", 20)))
    )
    deadline = monotonic() + seconds

    def guard():
        check()
        if monotonic() > deadline:
            raise ExportUnavailable("Le délai de génération est dépassé ; réduisez le périmètre.")

    try:
        with coherent_read():
            campaign = Campaign.all_objects.get(pk=campaign_id)
            authorize(user_id, codes)
            service = reconstruct_jdd(campaign, codes)
            row_counts = counts(campaign, codes)
            check_capacity(
                row_counts["total"], limit=settings.EXPORT_MAX_ROWS if asynchronous else None
            )
            if asynchronous:
                progress(0, row_counts["total"], "WRITING")

            def sources():
                for row in service:
                    guard()
                    if monotonic() > deadline:
                        raise ExportUnavailable(
                            "Le délai de génération est dépassé ; réduisez le périmètre."
                        )
                    yield row.as_source()
                if not service.summary.finished or service.summary.status == "blocked":
                    raise ExportUnavailable("La génération est incomplète. Relancez l'export.")

            writer_options = (
                {"check": guard, "named_temporary": True, "progress": progress}
                if asynchronous
                else {}
            )
            output = write_corrected_jdd(sources(), row_count=row_counts["total"], **writer_options)
            guard()
            if monotonic() > deadline:
                raise ExportUnavailable(
                    "Le délai de génération est dépassé ; réduisez le périmètre."
                )
            output.seek(0, 2)
            max_bytes = (
                settings.EXPORT_MAX_BYTES
                if asynchronous
                else int(getattr(settings, "JDD_EXPORT_MAX_BYTES", 32 * 1024 * 1024))
            )
            if output.tell() > max_bytes:
                raise ExportUnavailable(
                    "Le fichier dépasse la capacité actuelle ; réduisez le périmètre."
                )
            output.seek(0)
            # Cette connexion voit les changements masqués par le snapshot PG.
            final_authorization(user_id, campaign.pk, codes)
            if monotonic() > deadline:
                raise ExportUnavailable(
                    "Le délai de génération est dépassé ; réduisez le périmètre."
                )
            scope = slugify(codes[0]).upper() if len(codes) == 1 else "portefeuille"
            partial = "_partiel" if service.summary.status == "partial" else ""
            name = f"JDD_corrige_{scope}_{reference_date(campaign):%Y%m%d}{partial}.xlsx"
        return output, name
    except BaseException:
        if output is not None:
            output.close()
        raise
