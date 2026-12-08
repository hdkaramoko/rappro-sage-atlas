"""Durable import artifacts; S3 reads are bounded and seek uses HTTP Range."""

import hashlib
import io
import json
import logging
import random
import threading
import time
import uuid
from collections import deque
from datetime import timedelta
from functools import wraps
from pathlib import Path

from django.conf import settings
from django.utils import timezone
from .metrics import count, measured, phase, profile_import

logger = logging.getLogger(__name__)


def storage_errors(function):
    """Classify provider/network errors for the existing bounded retry policy."""

    @wraps(function)
    def wrapped(*args, **kwargs):
        from botocore.exceptions import (
            BotoCoreError, ClientError, HTTPClientError, ConnectionClosedError,
            IncompleteReadError, EndpointConnectionError,
        )
        from django.core.exceptions import ValidationError

        try:
            return function(*args, **kwargs)
        except ClientError as exc:
            code = exc.response["Error"]["Code"]
            if code in {"404", "NoSuchKey", "NotFound"}:
                raise FileNotFoundError("Source S3 introuvable") from exc
            if code in {
                "PreconditionFailed",
                "412",
                "AccessDenied",
                "InvalidAccessKeyId",
                "SignatureDoesNotMatch",
            }:
                raise ValidationError("Source modifiée ou accès S3 refusé : " + code) from exc
            status = exc.response.get("ResponseMetadata", {}).get("HTTPStatusCode", 0)
            if code in {
                "RequestTimeout", "SlowDown", "InternalError", "ServiceUnavailable",
                "500", "502", "503", "504", "429",
            } or status in {408, 429, 500, 502, 503, 504}:
                raise OSError("Stockage S3 indisponible : " + code) from exc
            raise ValidationError("Erreur S3 permanente : " + code) from exc
        except (HTTPClientError, ConnectionClosedError, IncompleteReadError, EndpointConnectionError) as exc:
            raise OSError("Connexion S3 interrompue") from exc
        except BotoCoreError as exc:
            raise ValidationError("Configuration S3 invalide : " + type(exc).__name__) from exc

    return wrapped


def s3_enabled(job=None):
    return (job.storage_backend if job is not None else settings.MATCHING_STORAGE_BACKEND) == "s3"


def s3_client(*, source=False):
    import boto3
    from botocore.config import Config

    host = settings.CELLAR_ADDON_HOST
    return boto3.client(
        "s3",
        endpoint_url=host if host.startswith("https://") else "https://" + host,
        aws_access_key_id=settings.CELLAR_ADDON_KEY_ID,
        aws_secret_access_key=settings.CELLAR_ADDON_KEY_SECRET,
        region_name="us-east-1",
        config=Config(
            signature_version="s3v4",
            s3={"addressing_style": "path"},
            request_checksum_calculation="when_required",
            response_checksum_validation="when_required",
            connect_timeout=settings.MATCHING_S3_CONNECT_TIMEOUT if source else 10,
            read_timeout=settings.MATCHING_S3_READ_TIMEOUT if source else 60,
            retries={"mode": "standard", "total_max_attempts": 1 if source else 4},
        ),
    )


class StorageRetriesExhausted(OSError):
    """The independent storage budget is exhausted; manual resume is required."""


class StorageRetryBudget:
    """One cumulative budget per import attempt, shared by every source opening."""

    def __init__(self, check=lambda: None, max_retries=None, report=lambda status: None):
        self.check = check
        self.report = report
        self.max_retries = settings.MATCHING_S3_MAX_RETRIES if max_retries is None else max_retries
        self.attempts = 0
        self.spent = 0.0
        self.status = {}
        self.waiter = threading.Event()

    def set_status(self, status):
        self.status = status
        self.report(status)

    def call(self, operation, reset=lambda: None):
        while True:
            self.check()
            started = time.monotonic()
            try:
                result = storage_errors(operation)()
            except OSError as exc:
                if isinstance(exc, FileNotFoundError):
                    raise
                self.spent += time.monotonic() - started
                reset()
                remaining = settings.MATCHING_S3_RETRY_MAX_SECONDS - self.spent
                if self.attempts >= self.max_retries or remaining <= 0:
                    self.set_status({})
                    raise StorageRetriesExhausted(
                        "Reconnexion S3 épuisée ; les checkpoints sont conservés. "
                        "Reprenez cet import depuis l’interface après rétablissement du stockage."
                    ) from exc
                delay = min(remaining, random.uniform(0, min(
                    settings.MATCHING_S3_RETRY_MAX_DELAY,
                    settings.MATCHING_S3_RETRY_BASE_DELAY * 2 ** min(self.attempts, 30),
                )))
                self.attempts += 1
                self.set_status({"attempts": self.attempts, "next_retry_at": (
                    timezone.now() + timedelta(seconds=delay)
                ).isoformat()})
                deadline = time.monotonic() + delay
                waited = time.monotonic()
                while time.monotonic() < deadline:
                    self.check()
                    self.waiter.wait(min(0.25, max(0, deadline - time.monotonic())))
                self.spent += time.monotonic() - waited
            else:
                self.set_status({})
                return result


class RangeReader(io.RawIOBase):
    @storage_errors
    def __init__(self, client, params, expected_etag=None, retry=None):
        super().__init__()
        self.body = None
        self.client, self.params = client, params
        self.retry = retry or StorageRetryBudget(max_retries=0)
        with phase("cellar_source_head"):
            meta = self.retry.call(lambda: client.head_object(**params))
        count("source_opens")
        self.size, self.etag = meta["ContentLength"], meta["ETag"]
        if expected_etag is not None and expected_etag != self.etag:
            from django.core.exceptions import ValidationError

            raise ValidationError("La source S3 a changé pendant l'import")
        self.position, self.body = 0, None

    def readable(self):
        return True

    def seekable(self):
        return True

    def tell(self):
        return self.position

    def seek(self, offset, whence=0):
        position = offset + (self.position if whence == 1 else self.size if whence == 2 else 0)
        if whence not in (0, 1, 2) or position < 0:
            raise ValueError("Invalid source offset")
        if self.body is not None:
            self.body.close()
            self.body = None
        self.position = position
        return position

    def _reset_body(self):
        body, self.body = self.body, None
        if body is not None:
            try:
                body.close()
            except OSError:
                pass

    @measured("cellar_source_reads")
    def readinto(self, buffer):
        if self.position >= self.size:
            return 0

        def read():
            if self.body is None:
                count("source_get_requests")
                self.body = self.client.get_object(
                    **self.params, Range=f"bytes={self.position}-", IfMatch=self.etag
                )["Body"]
            data = self.body.read(min(len(buffer), self.size - self.position))
            count("source_bytes_read", len(data))
            if not data:
                raise OSError("Source S3 tronquée pendant la lecture")
            return data

        data = self.retry.call(read, self._reset_body)
        buffer[:len(data)] = data
        self.position += len(data)
        return len(data)

    def close(self):
        if self.body is not None:
            self.body.close()
        super().close()


class S3Artifact:
    def __init__(self, job, name):
        self.key = f"matching/{job.pk}/{name}"
        self.bucket = job.storage_bucket or settings.MATCHING_S3_BUCKET
        self.etag = None
        self.retry = None

    @property
    def params(self):
        return {"Bucket": self.bucket, "Key": self.key}

    def open(self, mode="r", encoding=None):
        if mode not in ("r", "rb"):
            raise ValueError("Use put for object writes")
        raw = RangeReader(s3_client(source=True), self.params, self.etag, self.retry)
        self.etag = raw.etag
        stream = io.BufferedReader(raw)
        return stream if mode == "rb" else io.TextIOWrapper(stream, encoding=encoding or "utf-8")

    def is_file(self):
        try:
            with self.open("rb"):
                return True
        except FileNotFoundError:
            return False

    def put(self, content):
        s3_client(source=True).put_object(**self.params, Body=content)


def artifact(job, name):
    if s3_enabled(job):
        return S3Artifact(job, name)
    return Path(settings.MATCHING_JOB_ROOT) / str(job.pk) / name


@storage_errors
@profile_import
@measured("upload")
def store_upload(job, uploaded):
    """Object upload finishes before the job can become QUEUED."""
    target = artifact(job, "propositions.jsonl")
    uploaded.seek(0, 2)
    size = uploaded.tell()
    uploaded.seek(0)
    digest = getattr(uploaded, "sha256", "") or hashlib.file_digest(uploaded, "sha256").hexdigest()
    uploaded.seek(0)
    client = s3_client()
    client.upload_fileobj(
        uploaded, target.bucket, target.key, ExtraArgs={"Metadata": {"sha256": digest}}
    )
    meta = client.head_object(**target.params)
    if meta["ContentLength"] != size or meta.get("Metadata", {}).get("sha256") != digest:
        raise OSError("Le fichier S3 transféré ne correspond pas à la source")
    job.file_hash, job.source_size = digest, size


class ObjectProgress:
    def __init__(self, job):
        self.job = job

    @measured("cellar_progress")
    def __call__(self, phase, completed=None, **details):
        from datetime import UTC, datetime

        data = {
            "phase": phase,
            "completed": completed or 0,
            "generation": str(self.job.generation),
            "updated_at": datetime.now(UTC).isoformat(),
            **details,
        }
        try:
            count("progress_put_attempts")
            artifact(self.job, "progress.json").put(json.dumps(data).encode())
            # Immutable events avoid an ever-growing read/overwrite of a shared log.
            count("event_put_attempts")
            artifact(self.job, f"events/{data['updated_at']}-{uuid.uuid4()}.json").put(
                json.dumps(data).encode()
            )
        except Exception:
            logger.exception("Écriture du suivi S3 impossible pour %s", self.job.pk)


@storage_errors
def _read_mutable_progress(job):
    """Read one complete revision; only concurrent replacements get a fresh ETag.

    Immutable sources and persisted segments must keep using RangeReader, whose
    pinned ETag deliberately rejects changes across reads and resume attempts.
    """
    from botocore.exceptions import ClientError

    target = artifact(job, "progress.json")
    client = s3_client(source=True)
    for attempt in range(3):
        meta = client.head_object(**target.params)
        try:
            response = client.get_object(**target.params, IfMatch=meta["ETag"])
        except ClientError as exc:
            if exc.response["Error"]["Code"] not in {"PreconditionFailed", "412"}:
                raise
            if attempt == 2:
                raise
            continue
        body = response["Body"]
        try:
            data = body.read()
            if len(data) != meta["ContentLength"]:
                raise OSError("Incomplete S3 progress snapshot")
            progress = json.loads(data)
            if not isinstance(progress, dict):
                raise ValueError("S3 progress must be a JSON object")
            return progress
        finally:
            body.close()


def object_progress(job):
    try:
        return _read_mutable_progress(job)
    except FileNotFoundError:
        return {}
    except Exception:
        logger.exception("Progression S3 inaccessible pour %s", job.pk)
        return {}


def object_log(job):
    client = s3_client()
    bucket = job.storage_bucket or settings.MATCHING_S3_BUCKET
    recent = deque(maxlen=40)
    for page in client.get_paginator("list_objects_v2").paginate(
        Bucket=bucket, Prefix=f"matching/{job.pk}/events/"
    ):
        recent.extend(item["Key"] for item in page.get("Contents", []))
    lines = []
    for key in recent:
        body = client.get_object(Bucket=bucket, Key=key)["Body"]
        try:
            lines.append(body.read(24000).decode("utf-8", errors="replace"))
        finally:
            body.close()
    return "\n".join(lines + [job.error])[-24000:]


def delete_objects(job, preserve_logs=False):
    """Only this UUID's prefix; paginated and safe to repeat."""
    client = s3_client()
    bucket = job.storage_bucket or settings.MATCHING_S3_BUCKET
    prefix = f"matching/{job.pk}/"
    for page in client.get_paginator("list_objects_v2").paginate(Bucket=bucket, Prefix=prefix):
        keys = [{"Key": item["Key"]} for item in page.get("Contents", [])
                if not preserve_logs or not (item["Key"].startswith(prefix + "events/")
                    or item["Key"] == prefix + "import.log")]
        if keys:
            result = client.delete_objects(Bucket=bucket, Delete={"Objects": keys})
            if result.get("Errors"):
                raise OSError("Suppression S3 partielle : " + str(result["Errors"]))
