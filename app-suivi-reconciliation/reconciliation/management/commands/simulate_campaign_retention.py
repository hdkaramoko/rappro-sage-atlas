"""Une seule transaction cohérente, imposée READ ONLY par PostgreSQL."""

import json

from django.core.management.base import BaseCommand, CommandError
from django.db import DatabaseError, connection

from reconciliation.retention import simulate
from reconciliation.retention_service import read_report


class Command(BaseCommand):
    help = "Diagnostique la conservation sans modification ni mode d'application."
    requires_system_checks = []
    requires_migrations_checks = False

    def add_arguments(self, parser):
        parser.add_argument("--campaign", type=int)
        parser.add_argument("--format", choices=("text", "json"), default="text")
        parser.add_argument("--timeout-ms", type=int, default=10000)
        parser.add_argument("--max-seconds", type=int, default=60)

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
            result = read_report(
                selected=options["campaign"],
                timeout_ms=timeout,
                max_seconds=options["max_seconds"],
                report_factory=simulate,
            )
        except (
            DatabaseError,
            ValueError,
            KeyError,
            TypeError,
            AttributeError,
            TimeoutError,
        ) as exc:
            raise CommandError(
                "Diagnostic interrompu ou incohérent : indéterminé ; aucun verdict positif."
            ) from exc
        if options["format"] == "json":
            self.stdout.write(json.dumps(result, ensure_ascii=False))
        else:
            self.stdout.write("Simulation en lecture seule — aucune autorisation de suppression")
            self.stdout.write(f"Cible : {result['plan']['target']['identity_sha256']}")
            self.stdout.write(f"Révision : {result['plan']['data_revision_sha256']}")
            self.stdout.write(f"Plan : {result['plan']['plan_sha256']}")
            self.stdout.write(
                "Candidats partiels identifiés ; "
                "application manuelle et sauvegarde authentifiée requises."
                if result["plan"]["writer_ready"]
                else "Écriture bloquée ; consulter les motifs du plan."
            )
            for item in result["plan"]["campaigns"]:
                for family in item["families"]:
                    self.stdout.write(
                        f"  {item['campaign_id']} / {family['table']} : "
                        f"retenues={family['retained_rows']}, "
                        f"candidates={family['candidate_rows']}, "
                        f"bloquées={family['blocked_rows']}, "
                        f"indéterminées={family['indeterminate_rows']}"
                    )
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
                "Les interventions, preuves et relations restent conservées ; "
                "seules les lignes du périmètre positif peuvent être retirées manuellement."
            )
