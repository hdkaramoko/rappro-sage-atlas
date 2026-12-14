"""Une seule transaction cohérente, imposée READ ONLY par PostgreSQL."""

import json

from django.core.management.base import BaseCommand, CommandError
from django.db import DatabaseError, connection, transaction

from reconciliation.retention import simulate


class Command(BaseCommand):
    help = "Diagnostique la conservation sans modification ni mode d'application."
    requires_system_checks = []
    requires_migrations_checks = False

    def add_arguments(self, parser):
        parser.add_argument("--campaign", type=int)
        parser.add_argument("--format", choices=("text", "json"), default="text")
        parser.add_argument("--timeout-ms", type=int, default=10000)

    def handle(self, *args, **options):
        if connection.vendor != "postgresql":
            raise CommandError(
                "Diagnostic indéterminé : PostgreSQL requis ; aucune écriture exécutée."
            )
        if connection.in_atomic_block:
            raise CommandError("Diagnostic indéterminé : une transaction indépendante est requise.")
        timeout = options["timeout_ms"]
        if not 100 <= timeout <= 60000:
            raise CommandError("Le délai doit être compris entre 100 et 60000 ms.")
        try:
            with transaction.atomic():
                with connection.cursor() as cursor:
                    cursor.execute("SET TRANSACTION ISOLATION LEVEL REPEATABLE READ, READ ONLY")
                    cursor.execute(
                        "SELECT set_config('statement_timeout', %s, true)", [str(timeout)]
                    )
                    cursor.execute("SELECT set_config('lock_timeout', '2000', true)")
                    cursor.execute(
                        "SELECT txid_current_snapshot()::text, "
                        "current_setting('transaction_read_only')"
                    )
                    revision, read_only = cursor.fetchone()
                    if read_only != "on":
                        raise CommandError("Lecture seule non établie : diagnostic indéterminé.")
                result = simulate(selected=options["campaign"])
                result["snapshot_revision"] = revision
        except (DatabaseError, ValueError, KeyError, TypeError, AttributeError) as exc:
            raise CommandError(
                "Diagnostic interrompu ou incohérent : indéterminé ; aucun verdict positif."
            ) from exc
        if options["format"] == "json":
            self.stdout.write(json.dumps(result, ensure_ascii=False))
        else:
            self.stdout.write("Simulation en lecture seule — aucune autorisation de suppression")
            for campaign in result["campaigns"]:
                self.stdout.write(f"Campagne {campaign['campaign_id']} : {campaign['status']}")
                if campaign["selected_detail"]:
                    for family in campaign["families"]:
                        self.stdout.write(
                            f"  {family['table']} : {family['rows']} lignes, "
                            f"~{family['estimated_allocated_bytes']} octets, {family['status']}"
                        )
                self.stdout.write("  " + ", ".join(campaign["reasons"]))
            self.stdout.write(
                "Total physique dédupliqué : "
                f"{result['global_physical_bytes_deduplicated']} octets ; "
                "preuves partagées comptées une fois."
            )
            self.stdout.write(
                "Lecteurs historiques et consommateurs non observables : "
                "blocages à traiter au lot 3B."
            )
