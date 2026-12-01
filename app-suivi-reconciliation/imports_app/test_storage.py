"""Boto3 against a simulated S3 service, plus real database staging/publication."""

import hashlib
import io
import os
import uuid
from unittest import skipUnless
from unittest.mock import patch

import boto3
from django.core.exceptions import ValidationError
from django.db import connection
from django.test import SimpleTestCase, TransactionTestCase, override_settings
from moto import mock_aws

from reconciliation.models import Campaign

from . import test_resumable
from .jobs import run_job
from .models import MatchingJob
from .storage import RangeReader, artifact, delete_objects, store_upload
from .test_resumable import KilledWorker, ResumableImportTests


class S3Fixture:
    def setUp(self):
        super().setUp()
        endpoint = os.getenv("IMPORT_TEST_S3_ENDPOINT")
        if not endpoint:
            mock = mock_aws()
            mock.start()
            self.addCleanup(mock.stop)
        self.bucket = "matching-tests-" + uuid.uuid4().hex
        self.client_s3 = boto3.client(
            "s3",
            region_name="us-east-1",
            endpoint_url=endpoint,
            aws_access_key_id="testing",
            aws_secret_access_key="testing",
        )
        self.client_s3.create_bucket(Bucket=self.bucket)
        self.addCleanup(self.remove_bucket)
        override = override_settings(MATCHING_STORAGE_BACKEND="s3", MATCHING_S3_BUCKET=self.bucket)
        override.enable()
        self.addCleanup(override.disable)
        client_patch = patch("imports_app.storage.s3_client", return_value=self.client_s3)
        client_patch.start()
        self.addCleanup(client_patch.stop)

    def remove_bucket(self):
        for page in self.client_s3.get_paginator("list_objects_v2").paginate(Bucket=self.bucket):
            keys = [{"Key": row["Key"]} for row in page.get("Contents", [])]
            if keys:
                self.client_s3.delete_objects(Bucket=self.bucket, Delete={"Objects": keys})
        self.client_s3.delete_bucket(Bucket=self.bucket)


class S3StreamsTests(S3Fixture, SimpleTestCase):
    def test_provider_errors_follow_the_runner_retry_policy(self):
        from botocore.exceptions import ClientError, EndpointConnectionError

        params = {"Bucket": self.bucket, "Key": "source"}
        for code, expected in (
            ("NoSuchKey", FileNotFoundError),
            ("AccessDenied", ValidationError),
            ("PreconditionFailed", ValidationError),
            ("ServiceUnavailable", OSError),
        ):
            with self.subTest(code=code):
                failure = ClientError({"Error": {"Code": code}}, "HeadObject")
                with patch.object(self.client_s3, "head_object", side_effect=failure):
                    with self.assertRaises(expected):
                        RangeReader(self.client_s3, params)
        with patch.object(
            self.client_s3,
            "head_object",
            side_effect=EndpointConnectionError(endpoint_url="https://unreachable.invalid"),
        ):
            with self.assertRaises(OSError):
                RangeReader(self.client_s3, params)

    def test_range_seek_preserves_byte_offsets_for_unicode(self):
        content = "entête\nété\nfin\n".encode()
        params = {"Bucket": self.bucket, "Key": "source"}
        self.client_s3.put_object(**params, Body=content)
        offset = len("entête\n".encode())
        with patch.object(self.client_s3, "get_object", wraps=self.client_s3.get_object) as get:
            with io.BufferedReader(RangeReader(self.client_s3, params)) as stream:
                stream.seek(offset)
                self.assertEqual(stream.readline(), "été\n".encode())
                self.assertEqual(stream.tell(), offset + len("été\n".encode()))
            self.assertEqual(get.call_args.kwargs["Range"], f"bytes={offset}-")
            self.assertIn("IfMatch", get.call_args.kwargs)


class S3ResumableTests(S3Fixture, ResumableImportTests):
    """Reuse the same rollback, equivalence and business-isolation assertions."""

    def execute(self, job, path, progress=lambda *args, **kwargs: None):
        job.storage_backend, job.storage_bucket = "s3", self.bucket
        job.save(update_fields=["storage_backend", "storage_bucket"])
        with path.open("rb") as stream:
            store_upload(job, stream)
        return super().execute(job, artifact(job, "propositions.jsonl"), progress)

    def test_runner_resumes_without_any_local_artifact(self):
        job, path = self.job()
        job.storage_backend, job.storage_bucket = "s3", self.bucket
        job.save()
        with path.open("rb") as stream:
            store_upload(job, stream)
        path.unlink()
        path.parent.rmdir()
        # The runner deliberately uses PostgreSQL staging on the test database
        # without enabling the PostgreSQL-only advisory lock on SQLite.
        with patch("imports_app.resumable._stage_batch", side_effect=KilledWorker):
            with self.assertRaises(KilledWorker):
                self.execute_without_local(job)
        self.execute_without_local(job)
        job.refresh_from_db()
        self.assertEqual(job.state, "SUCCESS")
        self.assertEqual(Campaign.objects.get(job=job).inventory.count(), 5)

    def execute_without_local(self, job):
        return super().execute(job, artifact(job, "propositions.jsonl"))

    def test_object_change_between_validation_and_staging_is_rejected(self):
        job, path = self.job()
        job.storage_backend = "s3"
        with path.open("rb") as stream:
            store_upload(job, stream)
        source = artifact(job, "propositions.jsonl")
        with source.open("rb") as stream:
            stream.read()
        source.put(b"modified")
        with self.assertRaises(ValidationError):
            source.open("rb")

    def test_missing_source_is_explicit(self):
        job = MatchingJob(storage_backend="s3")
        with self.assertRaises(FileNotFoundError):
            artifact(job, "propositions.jsonl").open("rb")

    def test_cleanup_is_scoped_to_job_uuid(self):
        first = MatchingJob(storage_backend="s3")
        second = MatchingJob(storage_backend="s3")
        artifact(first, "propositions.jsonl").put(b"first")
        artifact(second, "propositions.jsonl").put(b"second")
        delete_objects(first)
        self.assertFalse(artifact(first, "propositions.jsonl").is_file())
        self.assertTrue(artifact(second, "propositions.jsonl").is_file())

    def test_retention_can_preserve_remote_diagnostic_events(self):
        job = MatchingJob(storage_backend="s3")
        artifact(job, "propositions.jsonl").put(b"source")
        artifact(job, "events/diagnostic.json").put(b"diagnostic")
        delete_objects(job, preserve_logs=True)
        self.assertFalse(artifact(job, "propositions.jsonl").is_file())
        self.assertTrue(artifact(job, "events/diagnostic.json").is_file())


@skipUnless(
    connection.vendor == "postgresql" and os.getenv("IMPORT_TEST_S3_ENDPOINT"),
    "Requires PostgreSQL and a separate S3 test service",
)
class S3KilledProcessTests(S3Fixture, test_resumable.TransactionTestCase):
    # Reuse the exact real-process kill/rollback assertions against remote S3.
    records = ResumableImportTests.records

    def test_killed_worker_resumes_from_remote_source(self):
        test_resumable.PostgreSQLRunnerTests.test_process_killed_before_and_after_commit_resumes_without_duplicates(
            self
        )

    def setUp(self):
        super().setUp()
        from pathlib import Path
        from tempfile import TemporaryDirectory

        folder = TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.root = Path(folder.name)
        override = override_settings(MATCHING_JOB_ROOT=self.root, MATCHING_IMPORT_BATCH_SIZE=2)
        override.enable()
        self.addCleanup(override.disable)

    def job(self, records=None):
        job, path = ResumableImportTests.job(self, records)
        job.storage_backend, job.storage_bucket = "s3", self.bucket
        with path.open("rb") as stream:
            store_upload(job, stream)
        job.save()
        path.unlink()
        path.parent.rmdir()
        return job, path


class S3WebTests(S3Fixture, TransactionTestCase):
    def setUp(self):
        super().setUp()
        from pathlib import Path
        from tempfile import TemporaryDirectory

        from accounts.models import User

        folder = TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.root = Path(folder.name) / "unused"
        override = override_settings(MATCHING_JOB_ROOT=self.root, MATCHING_JOB_RUNNER="supervised")
        override.enable()
        self.addCleanup(override.disable)
        self.client.force_login(User.objects.create_user("admin", is_staff=True))

    def upload(self):
        from django.core.files.uploadedfile import SimpleUploadedFile
        from django.urls import reverse

        return self.client.post(
            reverse("imports:index"),
            {"bundle": SimpleUploadedFile("campaign.jsonl", b'{"complete": 0}\n')},
        )

    @skipUnless(connection.vendor == "postgresql", "S3 runner requires PostgreSQL")
    def test_upload_worker_download_and_diagnostic_without_local_artifacts(self):
        from django.core.management import call_command
        from django.urls import reverse

        response = self.upload()
        self.assertEqual(response.status_code, 302)
        job = MatchingJob.objects.get()
        self.assertEqual(job.state, "QUEUED")
        self.assertEqual(job.storage_backend, "s3")
        self.assertEqual(job.storage_bucket, self.bucket)
        self.assertEqual(job.file_hash, hashlib.sha256(b'{"complete": 0}\n').hexdigest())
        output = io.StringIO()
        call_command("matching_job_status", str(job.pk), verify_source=True, stdout=output)
        self.assertIn('"source_verified": true', output.getvalue())
        run_job(job.pk)
        job.refresh_from_db()
        self.assertEqual(job.state, "SUCCESS", job.error)
        self.assertFalse(self.root.exists())
        self.assertEqual(self.client.get(reverse("imports:detail", args=[job.pk])).status_code, 200)
        response = self.client.get(reverse("imports:download", args=[job.pk, "propositions"]))
        try:
            self.assertEqual(b"".join(response.streaming_content), b'{"complete": 0}\n')
        finally:
            response.close()

    def test_incomplete_s3_transfer_never_becomes_queued(self):
        from botocore.exceptions import EndpointConnectionError

        with (
            patch.object(
                self.client_s3,
                "upload_fileobj",
                side_effect=EndpointConnectionError(endpoint_url="https://unreachable.invalid"),
            ),
            patch("imports_app.views.launch") as launch,
        ):
            self.upload()
        job = MatchingJob.objects.get()
        self.assertEqual(job.state, "FAILED")
        self.assertFalse(job.active)
        launch.assert_not_called()
