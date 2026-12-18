"""Compteurs réels et annulations concurrentes sur de minuscules exports."""

import os
import subprocess
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from unittest import skipUnless
from unittest.mock import patch

from django.conf import settings
from django.core.exceptions import PermissionDenied
from django.core.management import call_command
from django.db import connection
from django.test import Client, TransactionTestCase, override_settings
from django.urls import reverse

from . import export_jobs as jobs
from . import export_storage as storage
from . import test_export_async as base_fixtures
from .export_models import ExportRequest


class ProgressCancelTests(TransactionTestCase):
    setUp = base_fixtures.ExportAsyncTests.setUp
    create = base_fixtures.ExportAsyncTests.create
    ready = base_fixtures.ExportAsyncTests.ready

    def test_real_counters_phases_and_terminal_statistics(self):
        phases = []
        report = jobs.GenerationGuard.report

        def observe(guard, done, total, phase):
            phases.append((done, total, phase))
            report(guard, done, total, phase)

        with patch.object(jobs.GenerationGuard, "report", observe):
            job = self.ready()
        written = [done for done, _, phase in phases if phase == "WRITING"]
        self.assertEqual(written, [0, 1, 2])
        self.assertIn((2, 2, "FINALIZING"), phases)
        self.assertIn((2, 2, "PUBLISHING"), phases)
        self.assertEqual((job.processed_rows, job.total_rows, job.phase), (2, 2, "DONE"))
        self.assertLessEqual(job.started_at, job.finished_at)
        status = self.client.get(reverse("reconciliation:export-status", args=[job.pk])).json()
        self.assertEqual(status["progress_percent"], 100)
        self.assertGreaterEqual(status["elapsed_seconds"], 0)
        self.assertIsNone(status["cancel_url"])

    def test_waiting_cancellation_releases_slot_and_old_worker_cannot_claim_next(self):
        job = self.create()
        jobs.request_cancel(self.user.pk, job)
        self.assertEqual(job.state, "CANCELLED")
        self.assertIsNone(job.active_slot)
        self.assertEqual(job.reserved_bytes, 0)
        next_job = self.create()
        self.assertIsNone(jobs.run_next(job_id=job.pk))
        next_job.refresh_from_db()
        self.assertEqual(next_job.state, "WAITING")

    def test_cancel_endpoint_owner_active_csrf_idempotence_and_reconnection(self):
        job = self.create()
        url = reverse("reconciliation:export-cancel", args=[job.pk])
        csrf = Client(enforce_csrf_checks=True)
        csrf.force_login(self.user)
        self.assertEqual(csrf.post(url).status_code, 403)
        other = type(self.user).objects.create_user("other-admin", is_superuser=True)
        self.client.force_login(other)
        self.assertEqual(self.client.post(url).status_code, 404)
        with self.assertRaises(PermissionDenied):
            jobs.request_cancel(other.pk, job)
        self.client.force_login(self.user)
        type(self.user).objects.filter(pk=self.user.pk).update(is_superuser=False)
        self.assertEqual(self.client.post(url).status_code, 403)
        type(self.user).objects.filter(pk=self.user.pk).update(is_superuser=True)
        self.assertEqual(self.client.post(url).json()["state"], "CANCELLED")
        self.assertEqual(self.client.post(url).json()["state"], "CANCELLED")
        self.client.logout()
        self.client.force_login(self.user)
        current = self.client.get(reverse("reconciliation:export-current")).json()["export"]
        self.assertEqual(current["state"], "CANCELLED")

    def test_ready_file_cannot_be_cancelled(self):
        job = self.ready()
        response = self.client.post(reverse("reconciliation:export-cancel", args=[job.pk]))
        self.assertEqual(response.status_code, 409)
        self.assertTrue(storage.directory(job).exists())

    def test_campaign_change_does_not_hide_cancellation_or_bypass_download_guards(self):
        job = self.create()
        type(self.campaign).objects.filter(pk=self.campaign.pk).update(is_current=False)
        response = self.client.post(reverse("reconciliation:export-cancel", args=[job.pk]))
        self.assertEqual(response.json()["state"], "CANCELLED")
        current = self.client.get(reverse("reconciliation:export-current")).json()["export"]
        self.assertEqual(current["state"], "CANCELLED")
        response = self.client.get(reverse("reconciliation:export-download", args=[job.pk]))
        self.assertEqual(response.status_code, 409)

    def test_running_cancellation_stays_active_until_generation_stops(self):
        job = self.create()
        ExportRequest.objects.filter(pk=job.pk).update(state="RUNNING")
        with jobs.GenerationGuard():
            response = self.client.post(reverse("reconciliation:export-cancel", args=[job.pk]))
            self.assertEqual(response.status_code, 202)
            self.assertIsNotNone(response.json()["cancel_requested_at"])
            jobs.purge()
            job.refresh_from_db()
            self.assertEqual(job.state, "RUNNING")
            self.assertEqual(job.active_slot, 1)
            self.assertGreater(job.reserved_bytes, 0)
        jobs.purge()
        job.refresh_from_db()
        self.assertEqual(job.state, "CANCELLED")
        self.assertIsNone(job.active_slot)
        self.create()

    def test_cancelled_cleanup_failure_preserves_quota_until_purge_succeeds(self):
        job = self.create()
        ExportRequest.objects.filter(pk=job.pk).update(state="RUNNING")
        jobs.request_cancel(self.user.pk, job)
        with (
            patch.object(storage, "delete", side_effect=OSError("synthetic storage outage")),
            self.assertLogs(jobs.logger),
        ):
            jobs.purge()
        job.refresh_from_db()
        self.assertEqual(job.state, "CANCELLED")
        self.assertEqual(job.reserved_bytes, settings.EXPORT_MAX_BYTES)
        with override_settings(EXPORT_STORAGE_BYTES=settings.EXPORT_MAX_BYTES):
            with self.assertRaises(jobs.ExportUnavailable):
                self.create()
        jobs.purge()
        job.refresh_from_db()
        self.assertEqual(job.reserved_bytes, 0)
        self.create()

    @skipUnless(connection.vendor == "postgresql", "Concurrence PostgreSQL requise")
    def test_cancel_during_publication_wins_before_ready_and_cleans_uploaded_file(self):
        job = self.create()
        uploaded, release = threading.Event(), threading.Event()
        publish = storage.publish

        def blocking_publish(*args):
            publish(*args)
            uploaded.set()
            if not release.wait(5):
                raise TimeoutError("Test de concurrence non libéré")

        def execute():
            try:
                return jobs.run_next(job_id=job.pk)
            finally:
                connection.close()

        with patch.object(storage, "publish", blocking_publish), ThreadPoolExecutor(1) as pool:
            running = pool.submit(execute)
            try:
                self.assertTrue(uploaded.wait(5))
                jobs.request_cancel(self.user.pk, job)
                self.assertEqual(job.state, "RUNNING")
            finally:
                release.set()
            running.result(timeout=5)
        jobs.purge()
        job.refresh_from_db()
        self.assertEqual(job.state, "CANCELLED")
        self.assertFalse(storage.directory(job).exists())
        self.assertFalse(storage.temporary_directory(job).exists())

    @skipUnless(connection.vendor == "postgresql", "Concurrence PostgreSQL requise")
    def test_cancel_and_claim_race_does_not_publish_or_reclaim_cancelled_request(self):
        job = self.create()
        cancelled = threading.Event()
        original = jobs.generate

        def wait_for_cancel(*args, **kwargs):
            self.assertTrue(cancelled.wait(5))
            return original(*args, **kwargs)

        def cancel():
            try:
                jobs.request_cancel(self.user.pk, job)
                cancelled.set()
            finally:
                connection.close()

        def run():
            try:
                jobs.run_next(job_id=job.pk)
            finally:
                connection.close()

        with patch.object(jobs, "generate", wait_for_cancel), ThreadPoolExecutor(2) as pool:
            futures = [pool.submit(run), pool.submit(cancel)]
            for future in futures:
                future.result(timeout=7)
        jobs.purge()
        job.refresh_from_db()
        self.assertEqual(job.state, "CANCELLED")
        self.assertFalse(storage.directory(job).exists())

    @skipUnless(connection.vendor == "postgresql", "Arrêt réel du processus : PostgreSQL requis")
    def test_supervisor_really_stops_child_in_writing_and_finalization(self):
        module = Path(self.files.name) / "export_cancel_test_settings.py"
        module.write_text(
            """from config.import_test_settings import *
from django.apps import AppConfig
EXPORT_HEARTBEAT_SECONDS = 0.05
class CancelFixtureConfig(AppConfig):
    name = "export_cancel_test_settings"
    def ready(self):
        import os, time
        from pathlib import Path
        from reconciliation import jdd_export
        original = jdd_export.write_corrected_jdd
        def blocked(*args, progress, **kwargs):
            def observe(done, total, phase):
                progress(done, total, phase)
                if phase == os.environ["EXPORT_TEST_BLOCK_PHASE"]:
                    Path(os.environ["EXPORT_TEST_MARKER"]).write_text(phase)
                    time.sleep(60)
            return original(*args, progress=observe, **kwargs)
        jdd_export.write_corrected_jdd = blocked
INSTALLED_APPS = [*INSTALLED_APPS, "export_cancel_test_settings.CancelFixtureConfig"]
""",
            encoding="utf-8",
        )
        db = connection.settings_dict
        environment = {
            "DJANGO_SETTINGS_MODULE": "export_cancel_test_settings",
            "PYTHONPATH": str(module.parent) + os.pathsep + os.environ.get("PYTHONPATH", ""),
            "IMPORT_TEST_POSTGRES": "1",
            "IMPORT_TEST_DB": db["NAME"],
            "IMPORT_TEST_HOST": db["HOST"],
            "IMPORT_TEST_PORT": str(db["PORT"]),
            "IMPORT_TEST_USER": db["USER"],
            "IMPORT_TEST_PASSWORD": db["PASSWORD"],
            "EXPORT_STORAGE_BACKEND": "filesystem",
            "EXPORT_ROOT": str(settings.EXPORT_ROOT),
            "EXPORT_TEMP_ROOT": str(settings.EXPORT_TEMP_ROOT),
            "EXPORT_TEMP_BYTES": str(settings.EXPORT_TEMP_BYTES),
            "EXPORT_MAX_BYTES": str(settings.EXPORT_MAX_BYTES),
            "EXPORT_STORAGE_BYTES": str(settings.EXPORT_STORAGE_BYTES),
            "EXPORT_MAX_SECONDS": "10",
            "EXPORT_STORAGE_SECONDS": "5",
        }
        real_popen = subprocess.Popen
        for phase in ("WRITING", "FINALIZING"):
            with self.subTest(phase=phase):
                marker = Path(self.files.name) / f"{phase}.marker"
                job = self.create()
                processes, errors = [], []

                def popen(*args, processes=processes, **kwargs):
                    process = real_popen(*args, **kwargs)
                    processes.append(process)
                    return process

                def cancel_when_blocked(marker=marker, job=job, processes=processes, errors=errors):
                    try:
                        deadline = time.monotonic() + 8
                        while not marker.exists() and time.monotonic() < deadline:
                            time.sleep(0.02)
                        if not marker.exists():
                            raise AssertionError("Le processus n'a pas atteint l'étape attendue")
                        jobs.request_cancel(self.user.pk, job)
                        job.refresh_from_db()
                        self.assertEqual(job.active_slot, 1)
                        self.assertEqual(job.state, "RUNNING")
                        self.assertIsNone(processes[0].poll())
                    except BaseException as exc:
                        errors.append(exc)
                    finally:
                        connection.close()

                environment.update(EXPORT_TEST_BLOCK_PHASE=phase, EXPORT_TEST_MARKER=str(marker))
                observer = threading.Thread(target=cancel_when_blocked)
                with (
                    patch.dict(os.environ, environment),
                    patch(
                        "reconciliation.management.commands.export_worker.subprocess.Popen",
                        popen,
                    ),
                ):
                    observer.start()
                    call_command("export_worker", once=True)
                    observer.join(timeout=10)
                self.assertFalse(observer.is_alive())
                self.assertEqual(errors, [])
                self.assertIsNotNone(processes[0].poll())
                job.refresh_from_db()
                self.assertEqual(job.state, "CANCELLED")
                self.assertEqual(job.reserved_bytes, 0)
                self.assertIsNone(job.active_slot)
                self.assertFalse(storage.directory(job).exists())
                self.assertFalse(storage.temporary_directory(job).exists())
