from django.core.management.base import BaseCommand

from reconciliation.export_jobs import purge


class Command(BaseCommand):
    help = "Purger exports expirés, temporaires abandonnés et fichiers orphelins."

    def handle(self, *args, **options):
        purge()
