"""Admission, exécution et nettoyage des exports ; aucun couplage aux jobs d'import."""

import logging
import os
import shutil
import tempfile
import threading
import uuid
from contextlib import contextmanager
from datetime import timedelta
from pathlib import Path
from time import monotonic

from django.conf import settings
from django.core.exceptions import PermissionDenied
from django.db import IntegrityError, connection, transaction
from django.db.models import Sum
from django.utils import timezone
from django.utils.translation import gettext as _

from . import export_storage as storage
from .export_models import ExportDownload, ExportRequest
from .jdd_export import (
    ExportUnavailable,
    authorize,
    check_capacity,
    counts,
    final_authorization,
    generate,
)
from .models import Campaign

logger = logging.getLogger(__name__)
ADMISSION_KEY = 734129840
GENERATION_KEY = 734129841
_local_lock = threading.Lock()  # SQLite : fixtures uniquement, worker réel exige PG.


class ExportCancelled(ExportUnavailable):
    pass


def request_cancel(user_id, job):
    # L'arrêt reste possible si la campagne a changé ; aucune donnée n'est délivrée.
    with admission():
        job.refresh_from_db()
        owner_access(user_id, job)
        if job.state == ExportRequest.State.CANCELLED:
            return job
        if job.state not in {ExportRequest.State.WAITING, ExportRequest.State.RUNNING}:
            raise ExportUnavailable(_("Cet export est déjà terminé ; il ne peut plus être annulé."))
        if job.cancel_requested_at is None:
            job.cancel_requested_at = timezone.now()
        if job.state == ExportRequest.State.WAITING:
            job.state = ExportRequest.State.CANCELLED
            job.finished_at = timezone.now()
            job.active_slot, job.reserved_bytes = None, 0
            job.expires_at = expiry()
        job.save(
            update_fields=[
                "cancel_requested_at",
                "state",
                "finished_at",
                "active_slot",
                "reserved_bytes",
                "expires_at",
            ]
        )
        return job


def finish_cancelled_locked(job):
    """Après arrêt de la génération, sous verrous de génération et d'admission."""
    temp = storage.temporary_directory(job)
    if temp.exists():
        shutil.rmtree(temp)
    deleted = False
    try:
        storage.delete(job)
        deleted = True
    except Exception:
        logger.exception("Nettoyage différé de l'export annulé %s", job.pk)
    ExportRequest.objects.filter(pk=job.pk).update(
        state=ExportRequest.State.CANCELLED,
        active_slot=None,
        finished_at=timezone.now(),
        expires_at=expiry(),
        error="",
        size=0 if deleted else job.size,
        reserved_bytes=0 if deleted else job.reserved_bytes,
    )


def private_connection(alias):
    db = connection.copy(alias=alias)
    options = dict(db.settings_dict.get("OPTIONS", {}))
    options["connect_timeout"] = 3
    options["options"] = (
        options.get("options", "") + " -c statement_timeout=5000 -c idle_session_timeout=0"
    ).strip()
    db.settings_dict["OPTIONS"] = options
    return db


@contextmanager
def admission():
    with transaction.atomic():
        if connection.vendor == "postgresql":
            with connection.cursor() as cursor:
                cursor.execute("SELECT pg_advisory_xact_lock(%s)", [ADMISSION_KEY])
        yield


def expiry(now=None):
    now = now or timezone.now()
    local = timezone.localtime(now)
    midnight = (local + timedelta(days=1)).replace(hour=0, minute=0, second=0, microsecond=0)
    return min(now + timedelta(seconds=settings.EXPORT_RETENTION_SECONDS), midnight)


def access(user_id, job):
    # Même règle superadmin que le moteur et même garde indépendante hors snapshot.
    authorize(user_id, tuple(job.projects))
    if job.owner_id != user_id:
        raise PermissionDenied
    final_authorization(user_id, job.campaign_id, tuple(job.projects))


def owner_access(user_id, job):
    """État technique/arrêt : propriétaire superadmin actif, même après changement de campagne."""
    authorize(user_id, ())
    if job.owner_id != user_id:
        raise PermissionDenied


def disk_check():
    root = Path(settings.EXPORT_TEMP_ROOT)
    root.mkdir(mode=0o700, parents=True, exist_ok=True)
    if shutil.disk_usage(root).free < settings.EXPORT_TEMP_BYTES:
        raise ExportUnavailable("Espace temporaire insuffisant pour un export.")
    if settings.EXPORT_STORAGE_BACKEND == "filesystem":
        target = Path(settings.EXPORT_ROOT)
        target.mkdir(mode=0o700, parents=True, exist_ok=True)
        # Les deux espaces peuvent partager un disque : réserver les deux budgets.
        same_disk = root.stat().st_dev == target.stat().st_dev
        needed = settings.EXPORT_MAX_BYTES + (settings.EXPORT_TEMP_BYTES if same_disk else 0)
        if shutil.disk_usage(target).free < needed:
            raise ExportUnavailable("Espace de stockage insuffisant pour un export.")


def create(user_id, campaign_id, codes):
    codes = tuple(sorted(set(codes)))
    authorize(user_id, codes)
    final_authorization(user_id, campaign_id, codes)
    campaign = Campaign.all_objects.get(pk=campaign_id)
    check_capacity(counts(campaign, codes)["total"], limit=settings.EXPORT_MAX_ROWS)
    with admission():
        if ExportRequest.objects.filter(active_slot=1).exists():
            raise ExportUnavailable("Une génération est déjà en attente ou en cours.")
        used = ExportRequest.objects.aggregate(value=Sum("reserved_bytes"))["value"] or 0
        if used + settings.EXPORT_MAX_BYTES > settings.EXPORT_STORAGE_BYTES:
            raise ExportUnavailable("Stockage des exports plein ; attendre la purge.")
        disk_check()
        try:
            # La réservation est maximale avant génération, réelle après publication.
            return ExportRequest.objects.create(
                owner_id=user_id,
                campaign_id=campaign_id,
                projects=list(codes),
                backend=settings.EXPORT_STORAGE_BACKEND,
                location=(
                    settings.EXPORT_S3_BUCKET
                    if settings.EXPORT_STORAGE_BACKEND == "s3"
                    else str(Path(settings.EXPORT_ROOT).resolve())
                ),
                reserved_bytes=settings.EXPORT_MAX_BYTES,
            )
        except IntegrityError as exc:
            raise ExportUnavailable("Une génération est déjà en cours.") from exc


class GenerationGuard:
    """Session PG dédiée : verrou global et heartbeat hors snapshot de lecture.

    Le thread possède sa connexion. Une perte de session arrête immédiatement
    le sous-processus de production, y compris pendant la compression ZIP.
    """

    def __init__(self, *, fatal=False):
        self.fatal = fatal
        self.ready = threading.Event()
        self.stop = threading.Event()
        self.lost = threading.Event()
        self.probe = threading.Event()
        self.verified = threading.Event()
        self.error = None
        self.job_id = None
        self.cancelled = threading.Event()
        self.progress = (0, None, "PREPARING")

    def __enter__(self):
        if connection.vendor != "postgresql":
            if not _local_lock.acquire(blocking=False):
                raise BlockingIOError("Un export est déjà actif.")
            self.thread = None
            return self
        self.db = private_connection("export_heartbeat")
        self.db.inc_thread_sharing()  # La copie est utilisée uniquement par le moniteur.
        self.thread = threading.Thread(target=self.monitor, daemon=True)
        self.thread.start()
        self.ready.wait()
        if self.error:
            self.thread.join()
            raise self.error
        return self

    def monitor(self):
        acquired = False
        try:
            with self.db.cursor() as cursor:
                cursor.execute(
                    "SELECT pg_try_advisory_lock(%s), pg_backend_pid()", [GENERATION_KEY]
                )
                acquired, pid = cursor.fetchone()
                if not acquired:
                    raise BlockingIOError("Un export est déjà actif.")
            self.ready.set()
            while not self.stop.is_set():
                self.probe.wait(settings.EXPORT_HEARTBEAT_SECONDS)
                self.probe.clear()
                if self.stop.is_set():
                    break
                with self.db.cursor() as cursor:
                    cursor.execute("SELECT pg_backend_pid()")
                    if cursor.fetchone()[0] != pid:
                        raise RuntimeError("Session du verrou export perdue")
                    if self.job_id:
                        processed, total, phase = self.progress
                        cursor.execute(
                            "UPDATE reconciliation_exportrequest SET heartbeat_at=%s, "
                            "processed_rows=%s, total_rows=%s, phase=%s "
                            "WHERE id=%s AND state='RUNNING' RETURNING cancel_requested_at",
                            [timezone.now(), processed, total, phase, self.job_id],
                        )
                        row = cursor.fetchone()
                        if row and row[0]:
                            self.cancelled.set()
                self.verified.set()
        except BaseException as exc:
            self.error = exc
            self.lost.set()
            if acquired and self.fatal:
                logger.exception("Session export perdue : arrêt du processus de génération")
                os._exit(70)
        finally:
            self.ready.set()
            self.verified.set()
            self.db.close()

    def check(self):
        if self.cancelled.is_set():
            raise ExportCancelled(_("Annulation demandée."))
        if self.lost.is_set() or self.stop.is_set():
            raise ExportUnavailable("Génération interrompue ou session du verrou perdue.")

    def verify(self):
        self.check()
        if self.thread:
            self.verified.clear()
            self.probe.set()
            if not self.verified.wait(settings.EXPORT_STALE_SECONDS):
                raise ExportUnavailable("Le verrou export ne répond plus.")
            self.check()

    def report(self, processed, total, phase):
        changed_phase = phase != self.progress[2]
        self.progress = (processed, total, phase)
        if self.thread and changed_phase:
            self.verify()  # Une écriture par changement d'étape, pas par ligne.
        elif not self.thread and self.job_id:
            ExportRequest.objects.filter(pk=self.job_id).update(
                processed_rows=processed,
                total_rows=total,
                phase=phase,
            )
            if ExportRequest.objects.filter(
                pk=self.job_id, cancel_requested_at__isnull=False
            ).exists():
                self.cancelled.set()
        self.check()

    def __exit__(self, *exc):
        self.stop.set()
        self.probe.set()
        if self.thread:
            self.thread.join()
        else:
            _local_lock.release()


def fail(job, message):
    """Libérer l'admission ; conserver la réservation jusqu'au nettoyage réussi."""
    ExportRequest.objects.filter(pk=job.pk).update(
        state=ExportRequest.State.FAILED,
        active_slot=None,
        error=message,
        expires_at=expiry(),
        heartbeat_at=timezone.now(),
        finished_at=timezone.now(),
    )
    try:
        storage.delete(job)
    except Exception:
        logger.exception("Nettoyage différé nécessaire pour l'export %s", job.pk)
    else:
        ExportRequest.objects.filter(pk=job.pk).update(size=0, reserved_bytes=0)


def recover_locked():
    """Appeler seulement avec le verrou de génération : aucun worker vivant."""
    cutoff = timezone.now() - timedelta(seconds=settings.EXPORT_STALE_SECONDS)
    for job in ExportRequest.objects.filter(state=ExportRequest.State.RUNNING):
        if job.cancel_requested_at:
            finish_cancelled_locked(job)
        else:
            fail(job, "Génération interrompue. Vous pouvez faire une nouvelle demande.")
    for job in ExportRequest.objects.filter(
        state=ExportRequest.State.WAITING, created_at__lt=cutoff
    ):
        fail(job, "Demande non prise en charge. Vous pouvez la relancer.")


def run_next(*, fatal=False, job_id=None):
    """Une tentative complète. En production, uniquement dans le processus supervisé."""
    with GenerationGuard(fatal=fatal) as guard:
        with admission():
            recover_locked()
            waiting = ExportRequest.objects.filter(state=ExportRequest.State.WAITING)
            if job_id is not None:
                waiting = waiting.filter(pk=job_id)
            job = waiting.order_by("created_at").first()
            if job is None:
                return None
            job.state = ExportRequest.State.RUNNING
            job.heartbeat_at = timezone.now()
            job.started_at = job.heartbeat_at
            job.save(update_fields=["state", "heartbeat_at", "started_at"])
            guard.job_id = job.pk
        output = None
        temp = storage.temporary_directory(job)
        old_temp = tempfile.tempdir
        started = monotonic()
        last_disk_check = 0.0
        try:
            access(job.owner_id, job)
            disk_check()
            temp.mkdir(mode=0o700, parents=True, exist_ok=False)
            # Sous-processus dédié : dirige aussi les XML internes d'openpyxl.
            tempfile.tempdir = str(temp.resolve())

            def check():
                nonlocal last_disk_check
                guard.check()
                if monotonic() - started > settings.EXPORT_MAX_SECONDS:
                    raise ExportUnavailable("Durée maximale de génération dépassée.")
                if monotonic() - last_disk_check >= 0.25:
                    last_disk_check = monotonic()
                    used = sum(p.stat().st_size for p in temp.iterdir() if p.is_file())
                    if used > settings.EXPORT_TEMP_BYTES:
                        raise ExportUnavailable("Capacité du disque temporaire dépassée.")

            output, filename = generate(
                job.owner_id,
                job.campaign_id,
                tuple(job.projects),
                asynchronous=True,
                check=check,
                progress=guard.report,
            )
            check()
            output.seek(0, 2)
            job.size, job.filename = output.tell(), filename
            if job.size > settings.EXPORT_MAX_BYTES or job.size > job.reserved_bytes:
                raise ExportUnavailable("Taille maximale du fichier dépassée.")
            job.save(update_fields=["size", "filename"])
            published = monotonic()

            def publish_check():
                guard.check()
                if monotonic() - published > settings.EXPORT_STORAGE_SECONDS:
                    raise ExportUnavailable("Délai de publication dépassé.")

            guard.verify()
            guard.report(*guard.progress[:2], "PUBLISHING")
            storage.publish(job, output, publish_check)
            with admission():
                guard.verify()
                if ExportRequest.objects.filter(
                    pk=job.pk, cancel_requested_at__isnull=False
                ).exists():
                    raise ExportCancelled(_("Annulation demandée."))
                access(job.owner_id, job)
                job.state, job.active_slot = ExportRequest.State.READY, None
                job.reserved_bytes, job.expires_at = job.size, expiry()
                completed = timezone.now()
                changed = ExportRequest.objects.filter(
                    pk=job.pk,
                    state=ExportRequest.State.RUNNING,
                    active_slot=1,
                    cancel_requested_at__isnull=True,
                ).update(
                    size=job.size,
                    filename=job.filename,
                    state=job.state,
                    active_slot=None,
                    reserved_bytes=job.size,
                    expires_at=job.expires_at,
                    heartbeat_at=completed,
                    finished_at=completed,
                    phase="DONE",
                    processed_rows=guard.progress[0],
                    total_rows=guard.progress[1],
                )
                if not changed:
                    raise ExportUnavailable("Tentative export abandonnée.")
        except BaseException as exc:
            with admission():
                cancelling = ExportRequest.objects.filter(
                    pk=job.pk,
                    cancel_requested_at__isnull=False,
                ).exists()
                if not cancelling:
                    from .corrected_jdd import ReconstructionBlocked
                    if isinstance(exc, ReconstructionBlocked):
                        from .export_diagnostics import log_blocked
                        log_blocked(logger, exc, campaign_id=job.campaign_id, job_id=job.pk)
                        message = f"L'export a été interrompu par un contrôle d'intégrité. Référence : {job.pk}."
                    else:
                        logger.exception("Échec de l'export %s", job.pk)
                        message = (
                            str(exc)
                            if isinstance(exc, ExportUnavailable)
                            else (
                                "L'export a échoué. Vérifiez le périmètre et les limites, "
                                "puis relancez."
                            )
                        )
                    fail(job, message)
                # Annulation : le superviseur attend la fin réelle du processus avant
                # de libérer le créneau via recover_locked().
            if not isinstance(exc, Exception):
                raise
        finally:
            if output is not None:
                output.close()
            tempfile.tempdir = old_temp
            if temp.exists():
                shutil.rmtree(temp)
        return job.pk


def file_lock_key(job):
    return -1 - (job.pk.int % (2**62))


@contextmanager
def artifact_lock(job, *, shared=False):
    """Connexion dédiée pendant tout le transfert, hors requête transactionnelle."""
    if connection.vendor != "postgresql":
        yield
        return
    db = private_connection("export_transfer")
    try:
        with db.cursor() as cursor:
            fn = "pg_try_advisory_lock_shared" if shared else "pg_try_advisory_lock"
            cursor.execute(f"SELECT {fn}(%s)", [file_lock_key(job)])
            if not cursor.fetchone()[0]:
                raise BlockingIOError("Téléchargement actif.")
        yield
    finally:
        db.close()


def purge(*, recover=True):
    """Également utilisable par un ordonnanceur indépendant du worker long."""
    if recover:
        try:
            with GenerationGuard():
                with admission():
                    recover_locked()
        except BlockingIOError:
            pass
    now = timezone.now()
    with admission():
        ExportDownload.objects.filter(expires_at__lte=now).delete()
        for job in ExportRequest.objects.filter(active_slot__isnull=True):
            expired = job.expires_at is not None and job.expires_at <= now
            if not expired and job.state not in {
                ExportRequest.State.FAILED,
                ExportRequest.State.CANCELLED,
            }:
                continue
            try:
                with artifact_lock(job):
                    if job.downloads.exists():
                        continue
                    storage.delete(job)
                    ExportRequest.objects.filter(pk=job.pk).update(reserved_bytes=0, size=0)
                    if expired:
                        job.delete()
            except BlockingIOError:
                continue  # Transfert actif : situation normale, pas une erreur de purge.
            except Exception:
                logger.exception("Purge export différée : %s", job.pk)

        # Nettoyer les temporaires sans toucher une tentative en attente/en cours.
        root = Path(settings.EXPORT_TEMP_ROOT)
        if root.exists():
            for folder in root.iterdir():
                if folder.is_symlink() or not folder.is_dir():
                    continue
                try:
                    identifier = uuid.UUID(folder.name)
                except ValueError:
                    continue
                if not ExportRequest.objects.filter(pk=identifier, active_slot=1).exists():
                    shutil.rmtree(folder)

        locations = {
            (
                settings.EXPORT_STORAGE_BACKEND,
                settings.EXPORT_S3_BUCKET
                if settings.EXPORT_STORAGE_BACKEND == "s3"
                else str(Path(settings.EXPORT_ROOT).resolve()),
            )
        }
        locations.update(ExportRequest.objects.values_list("backend", "location"))
        for backend, location in locations:
            try:
                for name, modified in storage.artifacts(backend, location):
                    parts = name.split("/")
                    try:
                        identifier = uuid.UUID(parts[1] if backend == "s3" else name)
                    except (ValueError, IndexError):
                        continue
                    if ExportRequest.objects.filter(pk=identifier).exists():
                        continue
                    if modified > now - timedelta(seconds=settings.EXPORT_STALE_SECONDS):
                        continue
                    orphan = ExportRequest(id=identifier, backend=backend, location=location)
                    storage.delete(orphan)
            except Exception:
                logger.exception("Purge des orphelins impossible pour %s", backend)


class DownloadStream:
    """Protection de transfert libérée même si FileResponse est fermé sans lecture."""

    def __init__(self, job, user_id):
        self.job, self.closed, self.body, self.lease = job, False, None, None
        self.deadline = monotonic() + settings.EXPORT_TRANSFER_SECONDS
        self.lock = artifact_lock(job, shared=True)
        self.lock.__enter__()
        try:
            with admission():
                job.refresh_from_db()
                access(user_id, job)
                if job.state != ExportRequest.State.READY or job.expires_at <= timezone.now():
                    raise ExportUnavailable("Ce fichier n'est plus disponible.")
                self.lease = ExportDownload.objects.create(
                    export=job,
                    expires_at=timezone.now() + timedelta(seconds=settings.EXPORT_TRANSFER_SECONDS),
                )
                self.body = storage.open_result(job)
        except BaseException:
            self.close()
            raise

    def read(self, size=-1):
        if monotonic() > self.deadline:
            self.close()
            raise OSError("Durée maximale de téléchargement dépassée")
        # Ne jamais matérialiser un objet S3 entier avec read(-1).
        return self.body.read(min(size, 1024 * 1024) if size >= 0 else 1024 * 1024)

    def close(self):
        if self.closed:
            return
        self.closed = True
        try:
            if self.body:
                self.body.close()
            if self.lease:
                ExportDownload.objects.filter(pk=self.lease.pk).delete()
        finally:
            self.lock.__exit__(None, None, None)
        self.job.refresh_from_db()
        if self.job.expires_at and self.job.expires_at <= timezone.now():
            # Purge immédiate après le dernier transfert ; pas de récupération ici.
            purge(recover=False)
