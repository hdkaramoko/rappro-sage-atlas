"""Contrôle en lecture seule du schéma PostgreSQL des projections d'import."""
import json
from django.apps import apps
from django.core.management.base import BaseCommand, CommandError
from django.db import connection, models


class Command(BaseCommand):
    help = "Comparer les colonnes texte PostgreSQL aux modèles, sans aucune écriture."

    def handle(self, *args, **options):
        if connection.vendor != "postgresql":
            raise CommandError("Ce contrôle vise PostgreSQL.")
        expected = {}
        for label in ("reconciliation", "projects"):
            for model in apps.get_app_config(label).get_models():
                for field in model._meta.local_fields:
                    if isinstance(field, (models.CharField, models.TextField)):
                        expected[model._meta.db_table, field.column] = field.max_length
        with connection.cursor() as cursor:
            cursor.execute("SELECT table_name, column_name, data_type, character_maximum_length "
                           "FROM information_schema.columns WHERE table_schema = ANY(current_schemas(false)) "
                           "AND table_name = ANY(%s)", [sorted({table for table, _ in expected})])
            actual = {(table, column): (kind, maximum) for table, column, kind, maximum in cursor.fetchall()}
        differences = []
        for (table, column), maximum in expected.items():
            kind, observed = actual.get((table, column), (None, None))
            if kind not in ("text", "character varying", "character") or observed != maximum:
                differences.append({"table": table, "column": column, "expected_limit": maximum,
                                    "actual_type": kind, "actual_limit": observed})
        self.stdout.write(json.dumps({"checked": len(expected), "differences": differences}))
        if differences:
            raise CommandError("Schéma différent des modèles : vérifier les migrations avant reprise.")
