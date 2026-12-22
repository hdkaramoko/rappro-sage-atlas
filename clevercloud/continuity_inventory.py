"""À fournir à manage.py shell ; inventaire en transaction PostgreSQL read-only."""

import json

from django.apps import apps
from django.db import connection, transaction


def inventory():
    with transaction.atomic():
        with connection.cursor() as cursor:
            cursor.execute("SET TRANSACTION READ ONLY")
            cursor.execute("SHOW server_version")
            version = cursor.fetchone()[0]
            cursor.execute("SELECT extname, extversion FROM pg_extension ORDER BY extname")
            extensions = cursor.fetchall()
        result = {
            "database": connection.settings_dict["NAME"], "postgresql": version,
            "extensions": extensions,
            "counts": {model._meta.db_table: model._base_manager.count()
                       for model in apps.get_models() if model._meta.managed},
            "imports": list(apps.get_model("imports_app", "MatchingJob").objects.values(
                "id", "state", "active", "storage_backend", "storage_bucket",
                "file_hash", "source_size", "next_offset", "committed_batches")),
            "exports": list(apps.get_model("reconciliation", "ExportRequest").objects.values(
                "id", "state", "backend", "location", "size", "expires_at")),
        }
        print(json.dumps(result, default=str, sort_keys=True))


inventory()
