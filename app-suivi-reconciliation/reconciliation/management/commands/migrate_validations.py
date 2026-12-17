"""Explicit recovery, with secrets passed through environment variables only."""

import json
from pathlib import Path

from django.conf import settings
from django.core.management.base import BaseCommand, CommandError

from reconciliation.validation_migration import MigrationError, execute


class Command(BaseCommand):
    help = "Reprendre les travaux utilisateurs depuis PostgreSQL (simulation par défaut)."

    def add_arguments(self, parser):
        parser.add_argument(
            "--source",
            required=True,
            help="env:NOM_VARIABLE ou service:NOM_LIBPQ ; jamais de mot de passe.",
        )
        parser.add_argument("--target-campaign", required=True, type=int)
        parser.add_argument("--user-map", required=True)
        mode = parser.add_mutually_exclusive_group()
        mode.add_argument("--dry-run", action="store_true")
        mode.add_argument("--apply", action="store_true")
        parser.add_argument("--report", required=True)
        parser.add_argument(
            "--manifest",
            help="Par défaut : <report>.manifest.json ; obligatoire et préexistant pour --apply.",
        )

    def handle(self, *args, **options):
        settings.DEBUG = False  # Do not accumulate SQL and large JSON snapshots in memory.
        report = Path(options["report"])
        manifest = Path(options["manifest"] or str(report) + ".manifest.json")
        completed = False
        try:
            if report.resolve() == manifest.resolve():
                raise MigrationError(
                    "Le rapport et le manifeste doivent avoir des chemins distincts."
                )
            report.parent.mkdir(parents=True, exist_ok=True)
            # Fail before any business write if the report cannot be delivered.
            with report.open("a", encoding="utf-8"):
                pass
            user_map = json.loads(Path(options["user_map"]).read_text(encoding="utf-8-sig"))
            result = execute(
                options["source"],
                options["target_campaign"],
                user_map,
                apply=options["apply"],
                manifest_path=manifest,
            )
            completed = True
            report.parent.mkdir(parents=True, exist_ok=True)
            report.write_text(json.dumps(result, ensure_ascii=False, indent=2), encoding="utf-8")
        except Exception as exc:
            # Driver errors can contain the connection string or its password.
            if completed:
                raise CommandError(
                    "Lot terminé, mais rapport non écrit. Vérifier le registre avant toute reprise."
                ) from None
            message = (
                str(exc)
                if isinstance(exc, MigrationError)
                else "Reprise interrompue ; transaction annulée. "
                "Vérifier configuration et recette locale."
            )
            raise CommandError(message) from None
        self.stdout.write(f"{result['mode']} : {json.dumps(result['counts'], ensure_ascii=False)}")
