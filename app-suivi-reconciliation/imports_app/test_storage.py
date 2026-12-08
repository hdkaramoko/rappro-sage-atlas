"""Boto3 against a simulated S3 service, plus real database staging/publication."""

import hashlib
import io
import json
import os
import uuid
from unittest import skipUnless
from unittest.mock import Mock, patch

import boto3
from django.core.exceptions import ValidationError
from django.db import connection
from django.test import SimpleTestCase, TransactionTestCase, override_settings
from moto import mock_aws

from reconciliation.models import Campaign

from . import test_resumable
from .jobs import run_job
from .models import MatchingJob
from .storage import RangeReader, artifact, delete_objects, object_progress, store_upload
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
    def test_metrics_count_source_reads_and_existing_progress_writes_only(self):
        from .metrics import import_metrics
        from .storage import ObjectProgress

        job = MatchingJob(storage_backend="s3")
        source = artifact(job, "propositions.jsonl")
        source.put(b"immutable source")
        with patch.object(self.client_s3, "put_object", wraps=self.client_s3.put_object) as put:
            with self.assertLogs("imports_app.metrics", level="INFO"):
                with import_metrics("cellar") as metrics:
                    with source.open("rb") as stream:
                        self.assertEqual(stream.read(), b"immutable source")
                    ObjectProgress(job)("Staging", 1)
            self.assertEqual(put.call_count, 2)
        self.assertEqual(metrics.counters["progress_put_attempts"], 1)
        self.assertEqual(metrics.counters["event_put_attempts"], 1)
        self.assertEqual(metrics.counters["source_opens"], 1)
        self.assertEqual(metrics.counters["source_get_requests"], 1)
        self.assertEqual(metrics.counters["source_bytes_read"], len(b"immutable source"))

    def test_progress_retries_concurrent_replacement_with_fresh_etag(self):
        job = MatchingJob(storage_backend="s3")
        target = artifact(job, "progress.json")
        target.put(b'{"completed": 1}')
        original_get = self.client_s3.get_object
        bodies = []

        def get(**kwargs):
            if not bodies:
                target.put(b'{"completed": 200}')
                bodies.append(None)
            response = original_get(**kwargs)
            response["Body"].close = Mock(wraps=response["Body"].close)
            bodies.append(response["Body"])
            return response

        with patch.object(self.client_s3, "get_object", side_effect=get) as mocked:
            self.assertEqual(object_progress(job), {"completed": 200})
        self.assertEqual(mocked.call_count, 2)
        self.assertNotEqual(mocked.call_args_list[0].kwargs["IfMatch"],
                            mocked.call_args_list[1].kwargs["IfMatch"])
        bodies[-1].close.assert_called_once_with()

    def test_progress_contention_is_bounded_and_falls_back_to_checkpoint(self):
        from .jobs import read_progress

        job = MatchingJob(storage_backend="s3", protocol_version=1,
                          state="IMPORTING", generation=uuid.uuid4(),
                          phase="Staging", checkpoint={"counts": {"inventory": 7}})
        target = artifact(job, "progress.json")
        target.put(b'{"completed": 1}')
        original_get = self.client_s3.get_object
        revision = 0

        def get(**kwargs):
            nonlocal revision
            revision += 1
            target.put(json.dumps({"completed": revision + 1}).encode())
            return original_get(**kwargs)

        with patch.object(self.client_s3, "get_object", side_effect=get) as mocked:
            with self.assertLogs("imports_app.storage", level="ERROR"):
                self.assertEqual(read_progress(job),
                                 {"phase": "Staging", "completed": 7, "durable": True})
        self.assertEqual(mocked.call_count, 3)

    def test_progress_other_errors_are_not_retried(self):
        from botocore.exceptions import ClientError

        job = MatchingJob(storage_backend="s3")
        artifact(job, "progress.json").put(b'{}')
        for code in ("AccessDenied", "ServiceUnavailable"):
            with self.subTest(code=code):
                failure = ClientError({"Error": {"Code": code}}, "GetObject")
                with patch.object(self.client_s3, "get_object", side_effect=failure) as get:
                    with self.assertLogs("imports_app.storage", level="ERROR"):
                        self.assertEqual(object_progress(job), {})
                self.assertEqual(get.call_count, 1)

    def test_immutable_object_rejects_replacement_between_head_and_get(self):
        for name in ("propositions.jsonl", "segments/batch.jsonl"):
            with self.subTest(name=name):
                target = artifact(MatchingJob(storage_backend="s3"), name)
                target.put(b"original")
                with target.open("rb") as stream:
                    target.put(b"replacement")
                    with self.assertRaises(ValidationError):
                        stream.read()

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

    def test_progress_read_failure_does_not_interrupt_import(self):
        from .storage import ObjectProgress

        job, path = self.job()
        original_get = self.client_s3.get_object
        failures = []

        def get(**kwargs):
            if kwargs["Key"].endswith("progress.json"):
                failures.append(True)
                raise OSError("Progress unavailable")
            return original_get(**kwargs)

        def progress(*args, **kwargs):
            ObjectProgress(job)(*args, **kwargs)
            self.assertEqual(object_progress(job), {})

        with patch.object(self.client_s3, "get_object", side_effect=get):
            with self.assertLogs("imports_app.storage", level="ERROR"):
                self.execute(job, path, progress)
        self.assertTrue(failures)
        job.refresh_from_db()
        self.assertEqual(job.state, "SUCCESS")
        self.assertEqual(Campaign.objects.get(job=job).inventory.count(), 5)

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

    def test_reconnect_status_is_visible_without_reading_s3(self):
        from datetime import timedelta
        from django.urls import reverse
        from django.utils import timezone
        job = MatchingJob.objects.create(
            state="IMPORTING", storage_backend="s3", storage_bucket=self.bucket,
            storage_retry={"attempts": 2, "next_retry_at": (timezone.now() + timedelta(seconds=10)).isoformat()},
        )
        with patch("imports_app.jobs.object_progress") as progress, patch("imports_app.jobs.object_log") as log:
            response = self.client.get(reverse("imports:detail", args=[job.pk]))
        self.assertContains(response, "Reconnexion au stockage en cours")
        self.assertGreater(response.context["storage_retry_seconds"], 0)
        self.assertLessEqual(response.context["storage_retry_seconds"], 10)
        progress.assert_not_called()
        log.assert_not_called()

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


@override_settings(DEBUG=False, MATCHING_S3_RETRY_BASE_DELAY=0.001, MATCHING_S3_RETRY_MAX_DELAY=0.001)
class S3RecoveryTests(SimpleTestCase):
    def test_reconnection_display_does_not_contact_s3(self):
        from .jobs import read_progress, log_tail
        job = MatchingJob(storage_backend="s3", storage_retry={"attempts": 1})
        with patch("imports_app.jobs.object_progress") as progress, patch("imports_app.jobs.object_log") as log:
            self.assertTrue(read_progress(job)["durable"])
            self.assertIn("Reconnexion", log_tail(job))
            progress.assert_not_called()
            log.assert_not_called()

    def test_worker_continues_after_unexpected_exception(self):
        import threading
        from django.core.management import call_command
        from unittest.mock import Mock
        stop = threading.Event()
        calls = []
        def consume(**kwargs):
            calls.append(True)
            if len(calls) == 1:
                raise RuntimeError("unexpected import failure")
            stop.set()
        with patch("imports_app.management.commands.matching_worker.connection", Mock(vendor="postgresql")), patch(
            "imports_app.management.commands.matching_worker.threading.Event", return_value=stop
        ), patch("imports_app.management.commands.matching_worker.run_job", side_effect=consume), patch.object(stop, "wait"):
            call_command("matching_worker")
        self.assertEqual(len(calls), 2)

    def test_midstream_reconnect_preserves_exact_unicode_bytes_and_etag(self):
        from unittest.mock import Mock
        from .storage import StorageRetryBudget
        content = "été\nfin\n".encode()
        client = Mock()
        client.head_object.return_value = {"ContentLength": len(content), "ETag": "original"}
        broken = Mock()
        broken.read.side_effect = [content[:2], OSError("network lost")]
        client.get_object.side_effect = [{"Body": broken}, {"Body": io.BytesIO(content[2:])}]
        budget = StorageRetryBudget()
        with io.BufferedReader(RangeReader(client, {"Bucket": "bucket", "Key": "source"}, retry=budget)) as stream:
            self.assertEqual(stream.read(), content)
        self.assertEqual(client.get_object.call_args.kwargs["Range"], "bytes=2-")
        self.assertEqual(client.get_object.call_args.kwargs["IfMatch"], "original")
        self.assertEqual(budget.attempts, 1)

    @override_settings(MATCHING_S3_MAX_RETRIES=2)
    def test_budget_is_shared_across_successful_operations(self):
        from unittest.mock import Mock
        from .storage import StorageRetryBudget, StorageRetriesExhausted
        budget = StorageRetryBudget()
        operation = Mock(side_effect=[OSError("lost"), 1, OSError("lost"), 2, OSError("lost")])
        self.assertEqual(budget.call(operation), 1)
        self.assertEqual(budget.call(operation), 2)
        with self.assertRaises(StorageRetriesExhausted):
            budget.call(operation)
        self.assertEqual(operation.call_count, 5)

    def test_cancellation_interrupts_backoff(self):
        from unittest.mock import Mock
        from .cancellation import ImportCancelled
        from .storage import StorageRetryBudget
        budget = StorageRetryBudget()
        def check():
            if budget.status:
                raise ImportCancelled("cancelled")
        budget.check = check
        with self.assertRaises(ImportCancelled):
            budget.call(Mock(side_effect=OSError("lost")))

    def test_permanent_error_is_not_retried(self):
        from unittest.mock import Mock
        from botocore.exceptions import ClientError
        from .storage import StorageRetryBudget
        for code in ("AccessDenied", "InvalidToken", "NoSuchBucket"):
            operation = Mock(side_effect=ClientError({"Error": {"Code": code}}, "GetObject"))
            with self.subTest(code=code), self.assertRaises(ValidationError):
                StorageRetryBudget().call(operation)
            self.assertEqual(operation.call_count, 1)

    @override_settings(MATCHING_S3_RETRY_MAX_SECONDS=0.01)
    def test_elapsed_budget_stops_retrying(self):
        from unittest.mock import Mock
        from .storage import StorageRetryBudget, StorageRetriesExhausted
        operation = Mock(side_effect=OSError("timeout"))
        with patch("imports_app.storage.time.monotonic", side_effect=[0, 1]):
            with self.assertRaises(StorageRetriesExhausted):
                StorageRetryBudget().call(operation)
        self.assertEqual(operation.call_count, 1)

    def test_import_failure_stop_does_not_stop_worker(self):
        import threading
        from .jobs import AttemptStop
        parent = threading.Event()
        attempt = AttemptStop(parent)
        attempt.set()
        self.assertTrue(attempt.is_set())
        self.assertFalse(parent.is_set())
        next_attempt = AttemptStop(parent)
        self.assertFalse(next_attempt.is_set())
        parent.set()
        self.assertTrue(next_attempt.is_set())


@skipUnless(connection.vendor == "postgresql", "Requires PostgreSQL")
@override_settings(MATCHING_S3_RETRY_BASE_DELAY=0.001, MATCHING_S3_RETRY_MAX_DELAY=0.001)
class S3PostgresRecoveryTests(S3Fixture, TransactionTestCase):
    records = ResumableImportTests.records
    job = ResumableImportTests.job

    def setUp(self):
        super().setUp()
        from tempfile import TemporaryDirectory
        from pathlib import Path
        folder = TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.root = Path(folder.name)
        override = override_settings(MATCHING_JOB_ROOT=self.root, MATCHING_IMPORT_BATCH_SIZE=2)
        override.enable()
        self.addCleanup(override.disable)

    def remote_job(self):
        job, path = self.job()
        job.storage_backend, job.storage_bucket = "s3", self.bucket
        with path.open("rb") as source:
            store_upload(job, source)
        job.save()
        return job

    @override_settings(MATCHING_S3_RETRY_BASE_DELAY=4, MATCHING_S3_RETRY_MAX_DELAY=4)
    def test_heartbeat_reports_reconnection_and_abandon_interrupts_wait(self):
        import threading
        import time
        from django.db import close_old_connections
        from django.utils import timezone
        job = self.remote_job()
        observed = []
        errors = []
        def abandon_when_visible():
            close_old_connections()
            try:
                deadline = time.monotonic() + 10
                while time.monotonic() < deadline:
                    current = MatchingJob.objects.get(pk=job.pk)
                    if current.storage_retry:
                        observed.append(current.heartbeat_at)
                        MatchingJob.objects.filter(pk=job.pk).update(cancel_requested_at=timezone.now())
                        return
                    threading.Event().wait(0.05)
            except Exception as exc:
                errors.append(exc)
            finally:
                close_old_connections()
        observer = threading.Thread(target=abandon_when_visible)
        observer.start()
        try:
            with patch.object(self.client_s3, "get_object", side_effect=OSError("offline")), patch(
                "imports_app.storage.random.uniform", return_value=4
            ):
                run_job(job.pk)
        finally:
            observer.join(timeout=12)
        self.assertFalse(observer.is_alive())
        self.assertEqual(errors, [])
        self.assertTrue(observed, "Heartbeat did not publish the reconnect status")
        job.refresh_from_db()
        self.assertEqual(job.state, "ABANDONED", job.error)
        self.assertEqual(job.attempts, 1)
        self.assertFalse(Campaign.objects.filter(job=job).exists())

    def test_publication_reconnect_keeps_one_campaign(self):
        from .resumable import PUBLICATION_PHASE
        job = self.remote_job()
        original_get = self.client_s3.get_object
        failed = []
        def get(**kwargs):
            if kwargs["Key"].endswith("propositions.jsonl") and not failed and MatchingJob.objects.get(pk=job.pk).phase == PUBLICATION_PHASE:
                failed.append(True)
                raise OSError("publication network interruption")
            return original_get(**kwargs)
        with patch.object(self.client_s3, "get_object", side_effect=get):
            run_job(job.pk)
        job.refresh_from_db()
        self.assertEqual(failed, [True])
        self.assertEqual(job.state, "SUCCESS", job.error)
        self.assertEqual(job.attempts, 1)
        self.assertEqual(Campaign.objects.filter(job=job).count(), 1)
        self.assertEqual(Campaign.objects.get(job=job).inventory.count(), 5)
        self.assertEqual(job.storage_retry, {})

    @override_settings(MATCHING_S3_MAX_RETRIES=0)
    def test_exhaustion_requires_manual_resume_then_succeeds(self):
        job = self.remote_job()
        with patch.object(self.client_s3, "get_object", side_effect=OSError("offline")):
            run_job(job.pk)
        job.refresh_from_db()
        self.assertEqual(job.state, "RETRYABLE", job.error)
        self.assertFalse(job.active)
        self.assertIsNone(job.next_attempt_at)
        self.assertIsNone(run_job())
        run_job(job.pk, resume=True)
        job.refresh_from_db()
        self.assertEqual(job.state, "SUCCESS", job.error)
        self.assertEqual(Campaign.objects.filter(job=job).count(), 1)

    def test_heartbeat_failure_does_not_shutdown_worker(self):
        import threading
        from .jobs import AttemptStop
        # Exercise the actual pulse, with its separate database connection.
        job = self.remote_job()
        parent = threading.Event()
        original_filter = MatchingJob.objects.filter
        def filter_jobs(*args, **kwargs):
            if threading.current_thread() is not threading.main_thread():
                raise OSError("heartbeat database unavailable")
            return original_filter(*args, **kwargs)
        with patch.object(MatchingJob.objects, "filter", side_effect=filter_jobs):
            run_job(job.pk, stop=parent)
        self.assertFalse(parent.is_set())
        job.refresh_from_db()
        self.assertEqual(job.state, "INTERRUPTED", job.error)
        run_job(job.pk, resume=True, stop=parent)
        job.refresh_from_db()
        self.assertEqual(job.state, "SUCCESS", job.error)

    @override_settings(MATCHING_S3_MAX_RETRIES=0)
    def test_publication_outage_rolls_back_then_resumes_checkpoint(self):
        from .resumable import PUBLICATION_PHASE
        job = self.remote_job()
        original_get = self.client_s3.get_object
        def get(**kwargs):
            if kwargs["Key"].endswith("propositions.jsonl") and MatchingJob.objects.get(pk=job.pk).phase == PUBLICATION_PHASE:
                raise OSError("publication offline")
            return original_get(**kwargs)
        with patch.object(self.client_s3, "get_object", side_effect=get):
            run_job(job.pk)
        job.refresh_from_db()
        self.assertEqual(job.state, "RETRYABLE", job.error)
        self.assertFalse(Campaign.all_objects.get(job=job).published)
        checkpoint = job.next_offset, job.committed_batches
        self.assertGreater(job.committed_batches, 0)
        run_job(job.pk, resume=True)
        job.refresh_from_db()
        self.assertEqual(job.state, "SUCCESS", job.error)
        self.assertEqual((job.next_offset, job.committed_batches), checkpoint)
        self.assertEqual(Campaign.objects.filter(job=job, published=True).count(), 1)
