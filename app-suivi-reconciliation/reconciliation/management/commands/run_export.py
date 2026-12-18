"""Sous-processus jetable de fabrication ; utiliser export_worker en exploitation."""

import signal

from django.conf import settings
from django.core.management.base import BaseCommand, CommandError
from django.db import connection

from reconciliation.export_jobs import run_next


class Command(BaseCommand):
    help = "Exécuter une demande d'export (commande interne au superviseur)."

    def add_arguments(self, parser):
        parser.add_argument("--job", type=str)

    def handle(self, *args, **options):
        settings.DEBUG = False
        if connection.vendor != "postgresql":
            raise CommandError("Le moteur export exige PostgreSQL.")

        def terminate(*args):
            raise SystemExit(143)

        previous = signal.signal(signal.SIGTERM, terminate)
        try:
            run_next(fatal=True, job_id=options["job"])
        except BlockingIOError:
            pass  # Une autre instance possède déjà le verrou.
        finally:
            signal.signal(signal.SIGTERM, previous)
