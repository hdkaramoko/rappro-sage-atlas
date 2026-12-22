"""Relocalisation explicite des fichiers d'une base restaurée, hors exploitation."""

import hashlib
import json
import os
from contextlib import contextmanager
from pathlib import Path
from uuid import UUID

from botocore.exceptions import ClientError
from django.core.management.base import BaseCommand, CommandError
from django.db import connection, transaction

from imports_app.models import MatchingJob
from imports_app.storage import s3_client
from maintenance.services import current_state
from reconciliation.export_jobs import ADMISSION_KEY, GENERATION_KEY, artifact_lock
from reconciliation.export_models import ExportRequest
from reconciliation.retention_gate import exclusive


def sha256(stream):
    return hashlib.file_digest(stream, "sha256").hexdigest()


def copy_verified(client, path, bucket, key):
    """Ne jamais écraser un objet différent ; relire les octets après transfert."""
    with path.open("rb") as source:
        expected = sha256(source)
    try:
        client.head_object(Bucket=bucket, Key=key)
    except ClientError as exc:
        if exc.response["Error"]["Code"] not in {"404", "NoSuchKey", "NotFound"}:
            raise
        with path.open("rb") as source:
            client.upload_fileobj(source, bucket, key, ExtraArgs={
                "ACL": "private", "Metadata": {"sha256": expected},
            })
    body = client.get_object(Bucket=bucket, Key=key)["Body"]
    try:
        actual = sha256(body)
    finally:
        body.close()
    if actual != expected:
        raise CommandError(f"Objet S3 différent : {key} ; référence en base inchangée")
    return {"key": key, "size": path.stat().st_size, "sha256": expected}


@contextmanager
def offline_locks():
    # Même connexion directe conservée pendant toute l'opération, hors pool transactionnel.
    with exclusive():
        acquired = []
        session = connection.connection
        try:
            for key in (ADMISSION_KEY, GENERATION_KEY):
                with connection.cursor() as cursor:
                    cursor.execute("SELECT pg_try_advisory_lock(%s)", [key])
                    if not cursor.fetchone()[0]:
                        raise CommandError("Export concurrent ; arrêter web, workers et cron")
                acquired.append(key)
            yield
        finally:
            if connection.connection is session:
                for key in reversed(acquired):
                    with connection.cursor() as cursor:
                        cursor.execute("SELECT pg_advisory_unlock(%s)", [key])


class Command(BaseCommand):
    help = "Préparer (--apply pour appliquer) le transfert d'un UUID filesystem vers Cellar privé."

    def add_arguments(self, parser):
        parser.add_argument("--kind", choices=("import", "export"), required=True)
        parser.add_argument("--id", type=UUID, required=True)
        parser.add_argument("--source-root", type=Path, required=True)
        parser.add_argument("--bucket", required=True)
        parser.add_argument("--target-database", required=True)
        parser.add_argument("--apply", action="store_true")

    def handle(self, *args, **options):
        if options["target_database"] != connection.settings_dict["NAME"]:
            raise CommandError("La base connectée ne correspond pas à la cible déclarée")
        model = MatchingJob if options["kind"] == "import" else ExportRequest
        job = model.objects.get(pk=options["id"])
        root = options["source_root"].resolve(strict=True)
        folder = root / str(job.pk)
        if folder.is_symlink() or not folder.is_dir():
            raise CommandError("Répertoire UUID absent ou symbolique")
        files = sorted(folder.rglob("*")) if options["kind"] == "import" else [folder / "result.xlsx"]
        if any(path.is_symlink() or not path.resolve().is_relative_to(folder) for path in files):
            raise CommandError("Lien ou chemin hors du répertoire UUID refusé")
        files = [path for path in files if path.is_file()]
        if not files:
            raise CommandError("Aucun fichier à transférer")
        prefix = "matching" if options["kind"] == "import" else "exports"
        plan = {"kind": options["kind"], "id": str(job.pk), "bucket": options["bucket"],
                "files": [f"{prefix}/{job.pk}/{p.relative_to(folder).as_posix()}" for p in files]}
        self.stdout.write(json.dumps({"apply": options["apply"], **plan}))
        if not options["apply"]:
            return  # Aucune connexion S3 ni écriture en simulation.
        if (os.getenv("CLEVERCLOUD_RESTORE_MODE") != "1" or connection.vendor != "postgresql"
                or current_state().state != "ACTIVE"):
            raise CommandError("Application restaurée hors ligne, PostgreSQL, maintenance ACTIVE et CLEVERCLOUD_RESTORE_MODE=1 requis")
        with offline_locks(), transaction.atomic():
            job = model.objects.select_for_update().get(pk=job.pk)
            if options["kind"] == "import":
                if job.storage_backend == "s3" and job.storage_bucket == options["bucket"]:
                    return  # Répétition après succès, sans réécriture.
                if job.storage_backend != "filesystem":
                    raise CommandError("Cette commande ne déplace que les sources filesystem")
                source = folder / "propositions.jsonl"
                if source.is_file():
                    with source.open("rb") as stream:
                        if job.file_hash and sha256(stream) != job.file_hash:
                            raise CommandError("Empreinte de la source différente de celle en base")
                    if job.source_size and source.stat().st_size != job.source_size:
                        raise CommandError("Taille de la source différente de celle en base")
                elif job.active or job.state not in {"SUCCESS", "DUPLICATE", "ABANDONED"}:
                    raise CommandError("Source manquante pour un import potentiellement reprenable")
                self.transfer(files, folder, options["bucket"], prefix, job)
                job.storage_backend, job.storage_bucket = "s3", options["bucket"]
                job.save(update_fields=["storage_backend", "storage_bucket"])
            else:
                if job.backend == "s3" and job.location == options["bucket"]:
                    return
                if job.backend != "filesystem" or job.state != "READY":
                    raise CommandError("Seul un résultat READY filesystem peut être relocalisé")
                if files[0].stat().st_size != job.size:
                    raise CommandError("Taille du résultat différente de celle en base")
                with artifact_lock(job):
                    self.transfer(files, folder, options["bucket"], prefix, job)
                    job.backend, job.location = "s3", options["bucket"]
                    job.save(update_fields=["backend", "location"])

    def transfer(self, files, folder, bucket, prefix, job):
        client = s3_client()
        client.head_bucket(Bucket=bucket)
        for path in files:
            key = f"{prefix}/{job.pk}/{path.relative_to(folder).as_posix()}"
            self.stdout.write(json.dumps(copy_verified(client, path, bucket, key)))
