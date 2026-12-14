"""Réduction manuelle d'une campagne, désactivée par défaut."""

import json

from django.conf import settings
from django.core.management.base import BaseCommand, CommandError
from django.db import DatabaseError

from reconciliation.retention_service import read_report
from reconciliation.retention_writer import run


class Command(BaseCommand):
    help = "Simule ou réduit uniquement les inventaires sans intervention ni dépendance."
    requires_system_checks = []
    requires_migrations_checks = False

    def add_arguments(self, parser):
        parser.add_argument("--campaign", type=int, required=True)
        parser.add_argument("--apply", action="store_true")
        parser.add_argument("--expected-plan")
        parser.add_argument("--backup-manifest")
        parser.add_argument("--operator-id", type=int)
        parser.add_argument("--resume", action="store_true")
        parser.add_argument("--status", action="store_true")
        parser.add_argument("--batch-size", type=int, default=100)
        parser.add_argument("--max-batches", type=int)
        parser.add_argument("--timeout-ms", type=int, default=10000)
        parser.add_argument("--max-seconds", type=int, default=60)

    def handle(self, *args, **options):
        try:
            if options["status"]:
                if options["apply"] or options["resume"]:
                    raise ValueError("--status est strictement en lecture seule")
                from reconciliation.models import CampaignReduction

                operation = CampaignReduction.objects.filter(
                    campaign_id=options["campaign"]
                ).first()
                result = {
                    "state": operation.state if operation else "NOT_STARTED",
                    "removed_counts": {
                        table: len(ids) for table, ids in operation.completed.items()
                    }
                    if operation
                    else {},
                    "initial_plan_sha256": operation.plan["plan_sha256"] if operation else None,
                }
            elif not options["apply"]:
                if options["resume"]:
                    raise ValueError("La reprise exige --apply et les prérequis initiaux")
                result = read_report(
                    selected=options["campaign"],
                    timeout_ms=options["timeout_ms"],
                    max_seconds=options["max_seconds"],
                )["plan"]
            else:
                if not settings.CAMPAIGN_RETENTION_REDUCTION_ENABLED:
                    raise ValueError("Écriture désactivée par défaut")
                if not all(options[k] for k in ("expected_plan", "backup_manifest", "operator_id")):
                    raise ValueError("Plan, attestation et opérateur explicites requis")
                result = run(
                    campaign_id=options["campaign"],
                    expected_plan=options["expected_plan"],
                    receipt=options["backup_manifest"],
                    operator_id=options["operator_id"],
                    resume=options["resume"],
                    batch_size=options["batch_size"],
                    max_batches=options["max_batches"],
                )
        except (
            DatabaseError,
            OSError,
            ValueError,
            TypeError,
            KeyError,
            AttributeError,
            TimeoutError,
        ) as exc:
            if isinstance(exc, ValueError) and not isinstance(exc, json.JSONDecodeError):
                message = str(exc)
            else:
                message = (
                    "Précontrôle ou lot interrompu ; "
                    "consulter l'état durable et resimuler/reprendre."
                )
            raise CommandError(message) from None
        self.stdout.write(json.dumps(result, ensure_ascii=False))
