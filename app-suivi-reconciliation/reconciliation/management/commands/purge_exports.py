import logging
import signal
import threading

from django.conf import settings
from django.core.management.base import BaseCommand
from django.db import close_old_connections

from reconciliation.export_jobs import purge


class Command(BaseCommand):
    help = "Purger exports expirés, temporaires abandonnés et fichiers orphelins."

    def add_arguments(self, parser):
        parser.add_argument("--loop", action="store_true", help="Purge autonome au premier plan.")

    def handle(self, *args, **options):
        if not options["loop"]:
            purge()
            self.stdout.write(
                "Purge exports terminée ; consulter les erreurs éventuelles du journal."
            )
            return
        stop = threading.Event()
        previous = signal.signal(signal.SIGTERM, lambda *args: stop.set())
        try:
            while not stop.is_set():
                try:
                    purge()
                    self.stdout.write("Purge exports terminée.")
                except Exception:
                    logging.getLogger(__name__).exception(
                        "Purge exports indisponible ; nouvel essai prévu"
                    )
                finally:
                    close_old_connections()
                stop.wait(settings.EXPORT_PURGE_SECONDS)
        finally:
            signal.signal(signal.SIGTERM, previous)
