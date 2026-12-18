"""Diagnostic en lecture seule : pas de création de job, de fichier ou d'objet S3."""

import json
import os
import shutil
from pathlib import Path

from django.conf import settings
from django.core.management.base import BaseCommand, CommandError
from django.db import connection
from django.db.migrations.recorder import MigrationRecorder


def disk(path):
    root = Path(path).resolve()
    while not root.exists():
        root = root.parent
    return {
        "existing_parent": str(root),
        "free_bytes": shutil.disk_usage(root).free,
        "writable": os.access(root, os.W_OK),
    }


class Command(BaseCommand):
    help = "Vérifier PostgreSQL, migrations, disque et accès au stockage export sans écriture."

    def handle(self, *args, **options):
        applied = MigrationRecorder(connection).applied_migrations()
        expected = [
            "0041_exportrequest_exportdownload_and_more",
            "0042_remove_exportrequest_export_state_matches_slot_and_more",
        ]
        temporary = disk(settings.EXPORT_TEMP_ROOT)
        result = {
            "postgresql": connection.vendor == "postgresql",
            "migrations_applied": all(("reconciliation", name) in applied for name in expected),
            "backend": settings.EXPORT_STORAGE_BACKEND,
            "temporary": temporary,
            "temporary_ok": temporary["writable"]
            and temporary["free_bytes"] >= settings.EXPORT_TEMP_BYTES,
            "max_rows": settings.EXPORT_MAX_ROWS,
            "max_bytes": settings.EXPORT_MAX_BYTES,
            "max_seconds": settings.EXPORT_MAX_SECONDS,
            "storage_quota_bytes": settings.EXPORT_STORAGE_BYTES,
        }
        if settings.EXPORT_STORAGE_BACKEND == "s3":
            from imports_app.storage import s3_client

            try:
                s3_client(source=True).head_bucket(Bucket=settings.EXPORT_S3_BUCKET)
                result["storage_ok"] = True
            except Exception:
                result["storage_ok"] = False
            result["private_bucket_policy"] = (
                "À vérifier sur la plateforme ; HEAD ne valide pas les ACL."
            )
        else:
            final = disk(settings.EXPORT_ROOT)
            result["results"] = final
            same_disk = (
                os.stat(final["existing_parent"]).st_dev
                == os.stat(temporary["existing_parent"]).st_dev
            )
            needed = settings.EXPORT_MAX_BYTES + (settings.EXPORT_TEMP_BYTES if same_disk else 0)
            result["storage_ok"] = final["writable"] and final["free_bytes"] >= needed
        self.stdout.write(json.dumps(result, ensure_ascii=False))
        if not all(
            result[key]
            for key in ("postgresql", "migrations_applied", "temporary_ok", "storage_ok")
        ):
            raise CommandError("Préconditions export non satisfaites ; consulter le diagnostic.")
