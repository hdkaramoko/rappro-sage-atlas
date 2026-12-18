"""Artefacts privés, nommés exclusivement par UUID sous un espace exports."""

import os
import shutil
from datetime import UTC
from pathlib import Path

from django.conf import settings

from imports_app.storage import s3_client, storage_errors

PREFIX = "exports/"


def key(job):
    return f"{PREFIX}{job.pk}/result.xlsx"


def directory(job):
    return Path(job.location) / str(job.pk)


def publish(job, stream, check):
    check()
    stream.seek(0)
    if job.backend == "s3":
        client = s3_client(source=True)
        # put_object accepte ces tailles sans multipart et évite les uploads orphelins.
        storage_errors(client.put_object)(
            Bucket=job.location,
            Key=key(job),
            Body=stream,
            ContentLength=job.size,
            ContentType="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
        )
        meta = storage_errors(client.head_object)(Bucket=job.location, Key=key(job))
        if meta["ContentLength"] != job.size:
            raise OSError("Taille du résultat publié incorrecte")
    else:
        target = directory(job)
        target.mkdir(mode=0o700, parents=True, exist_ok=True)
        partial = target / "result.part"
        with partial.open("wb") as output:
            os.chmod(partial, 0o600)
            while chunk := stream.read(1024 * 1024):
                check()
                output.write(chunk)
            output.flush()
            os.fsync(output.fileno())
        check()
        partial.replace(target / "result.xlsx")
    check()


def open_result(job):
    if job.backend == "s3":
        return storage_errors(s3_client(source=True).get_object)(
            Bucket=job.location,
            Key=key(job),
        )["Body"]
    return (directory(job) / "result.xlsx").open("rb")


def delete(job):
    if job.backend == "s3":
        storage_errors(s3_client(source=True).delete_object)(Bucket=job.location, Key=key(job))
    else:
        folder = directory(job)
        # UUID provenant de la base, racine figée à la création ; pas de chemin client.
        if folder.is_symlink():
            raise OSError("Répertoire export inattendu")
        if folder.exists():
            shutil.rmtree(folder)


def artifacts(backend, location):
    """Lister seulement l'espace exports, jamais les objets d'import."""
    if backend == "s3":
        client = s3_client(source=True)
        paginator = client.get_paginator("list_objects_v2")
        for page in paginator.paginate(Bucket=location, Prefix=PREFIX):
            for item in page.get("Contents", []):
                yield item["Key"], item["LastModified"]
    else:
        root = Path(location)
        if root.exists():
            from datetime import datetime

            for item in root.iterdir():
                if item.is_dir() and not item.is_symlink():
                    yield item.name, datetime.fromtimestamp(item.stat().st_mtime, UTC)


def temporary_directory(job):
    return Path(settings.EXPORT_TEMP_ROOT) / str(job.pk)
