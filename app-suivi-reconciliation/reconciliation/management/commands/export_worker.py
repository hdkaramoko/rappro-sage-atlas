"""Supervision au premier plan, hard timeout et purge pendant la fabrication."""

import logging
import os
import signal
import subprocess
import sys
import threading
from time import monotonic

from django.conf import settings
from django.core.management.base import BaseCommand, CommandError
from django.db import close_old_connections, connection

from reconciliation.export_jobs import purge
from reconciliation.export_models import ExportRequest

logger = logging.getLogger(__name__)


class Command(BaseCommand):
    help = "Worker export dédié ; PostgreSQL obligatoire, arrêt sur SIGTERM."

    def add_arguments(self, parser):
        parser.add_argument("--poll-seconds", type=float, default=5)
        parser.add_argument("--once", action="store_true")

    def handle(self, *args, **options):
        settings.DEBUG = False
        if connection.vendor != "postgresql":
            raise CommandError("Le worker export exige PostgreSQL.")
        stop = threading.Event()
        previous = signal.signal(signal.SIGTERM, lambda *args: stop.set())
        process = None
        last_purge = -settings.EXPORT_PURGE_SECONDS
        try:
            while not stop.is_set():
                try:
                    if monotonic() - last_purge >= settings.EXPORT_PURGE_SECONDS:
                        purge()
                        last_purge = monotonic()
                    job = ExportRequest.objects.filter(state=ExportRequest.State.WAITING).first()
                    if job:
                        flags = (
                            {"creationflags": subprocess.CREATE_NO_WINDOW}
                            if os.name == "nt"
                            else {}
                        )
                        process = subprocess.Popen(
                            [
                                sys.executable,
                                str(settings.BASE_DIR / "manage.py"),
                                "run_export",
                                "--job",
                                str(job.pk),
                            ],
                            stdin=subprocess.DEVNULL,
                            **flags,
                        )
                        started, published = monotonic(), None
                        while process.poll() is None:
                            stop.wait(0.5)
                            if stop.is_set():
                                break
                            job.refresh_from_db()
                            if job.cancel_requested_at:
                                break  # Arrêter ce sous-processus avant toute libération.
                            if job.size and published is None:
                                published = monotonic()
                            over_time = monotonic() - (published or started) > (
                                settings.EXPORT_STORAGE_SECONDS
                                if published
                                else settings.EXPORT_MAX_SECONDS
                            )
                            if over_time:
                                logger.error("Arrêt forcé : budget export dépassé %s", job.pk)
                                break
                            if monotonic() - last_purge >= settings.EXPORT_PURGE_SECONDS:
                                purge()
                                last_purge = monotonic()
                        if process.poll() is None:
                            process.terminate()
                            try:
                                process.wait(timeout=5)
                            except subprocess.TimeoutExpired:
                                process.kill()
                                process.wait()
                        process = None
                        purge()  # Récupération et nettoyage après arrêt forcé.
                    if options["once"]:
                        break
                except Exception:
                    logger.exception("Tentative du worker export interrompue")
                    if process and process.poll() is None:
                        process.kill()
                        process.wait()
                    process = None
                finally:
                    close_old_connections()
                if options["once"]:
                    break
                stop.wait(max(1, options["poll_seconds"]))
        finally:
            if process and process.poll() is None:
                process.kill()
                process.wait()
            signal.signal(signal.SIGTERM, previous)
