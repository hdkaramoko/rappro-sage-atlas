"""Recette légère du cycle de vie, fichiers réels minuscules et seuils simulés."""

import os
import uuid
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import skipUnless
from unittest.mock import patch
from zoneinfo import ZoneInfo

from django.conf import settings
from django.core.exceptions import PermissionDenied
from django.core.management import call_command
from django.db import close_old_connections, connection
from django.test import Client, TransactionTestCase, override_settings
from django.urls import reverse
from django.utils import timezone
from openpyxl import load_workbook
from reconciliation_contract.corrected_jdd import HEADERS

from . import export_jobs as jobs
from . import export_storage as storage
from . import test_campaigns as fixtures
from .export_models import ExportDownload, ExportRequest
from .jdd_export import ExportUnavailable, generate
from .models import Campaign, CampaignInventory
from .review_import import import_bundle


class ExportAsyncTests(TransactionTestCase):
    def test_interface_renders_async_controls_and_visual_fixture(self):
        from django.templatetags.static import static

        from .test_jdd_export_http import ExportHTTPTests

        ExportHTTPTests.add_project(self)
        response = self.client.get(reverse("reconciliation:exports"))
        self.assertContains(response, "data-export-form")
        self.assertContains(response, "data-export-picker", count=2)
        self.assertContains(response, reverse("reconciliation:export-create"))
        for obsolete in ("1 000", "32 Mio", "20 secondes", "data-jdd-download"):
            self.assertNotContains(response, obsolete)
        root = Path(__file__).resolve().parents[2]
        folder = root / ".work_app/export-lot-b"
        folder.mkdir(parents=True, exist_ok=True)
        html = response.content.decode().replace(
            static(""),
            (root / "app-suivi-reconciliation/static").as_uri() + "/",
        )
        (folder / "interface.html").write_text(html, encoding="utf-8")

    def test_preview_intersections_matrix_and_exported_scope(self):
        from reconciliation_contract.matrix import POLICY

        from .models import CampaignMatrixProject
        from .test_jdd_export_http import ExportHTTPTests

        ExportHTTPTests.add_project(self)
        self.campaign.metadata["matrix_policy"] = POLICY
        self.campaign.save(update_fields=["metadata"])
        CampaignMatrixProject.objects.create(campaign=self.campaign, project_code="P")
        cases = [
            ({"mode": "portfolio"}, ["P", "Q"]),
            ({"mode": "selection", "departments": ["A", "B"]}, ["P", "Q"]),
            ({"mode": "selection", "departments": ["B"], "projects": ["P", "Q"]}, ["Q"]),
            ({"mode": "portfolio", "matrix": "yes"}, ["P"]),
            ({"mode": "portfolio", "matrix": "no"}, ["Q"]),
        ]
        for params, projects in cases:
            response = self.client.get(reverse("reconciliation:export-preview"), params)
            self.assertEqual(response.status_code, 200)
            self.assertEqual(response.json()["projects"], projects)
        selection = response.json()["selection"]
        created = self.client.post(
            reverse("reconciliation:export-create"), {"selection": selection}
        )
        self.assertEqual(created.status_code, 202)
        jobs.run_next()
        job = ExportRequest.objects.get(pk=created.json()["id"])
        with storage.open_result(job) as handle:
            book = load_workbook(handle, read_only=True)
            self.assertEqual({row[0] for row in list(book.active.values)[1:]}, {"Q"})
            book.close()

    def test_status_metadata_and_reconnection_use_persisted_result(self):
        job = self.ready()
        self.client.logout()
        self.client.force_login(self.user)
        current = self.client.get(reverse("reconciliation:export-current")).json()["export"]
        self.assertEqual(current["filename"], job.filename)
        self.assertEqual(current["projects"], ["P"])
        self.assertEqual(current["generated_at"], job.heartbeat_at.isoformat())
        self.assertIsNotNone(current["download_url"])

    def setUp(self):
        fixtures.CampaignTests.setUp(self)
        self.user.is_superuser = True
        self.user.save(update_fields=["is_superuser"])
        import_bundle(Path(__file__).resolve().parents[2] / "examples/lot4a/mini_jdd.jsonl")
        self.campaign = Campaign.objects.get(is_current=True)
        self.files = TemporaryDirectory()
        self.addCleanup(self.files.cleanup)
        self.config = override_settings(
            EXPORT_ROOT=Path(self.files.name) / "results",
            EXPORT_TEMP_ROOT=Path(self.files.name) / "temp",
            EXPORT_STORAGE_BACKEND="filesystem",
            EXPORT_TEMP_BYTES=1024**2,
            EXPORT_MAX_BYTES=100000,
            EXPORT_STORAGE_BYTES=300000,
        )
        self.config.enable()
        self.addCleanup(self.config.disable)

    def create(self):
        return jobs.create(self.user.pk, self.campaign.pk, ("P",))

    def test_reconstruction_diagnostic_survives_actual_formatter_and_correlates_job(self):
        import json
        import logging
        from decimal import Decimal
        from .corrected_jdd import ReconstructionBlocked

        job = self.create()
        error = ReconstructionBlocked("individual_distribution", "Parts incompatibles",
            project="P", source_id="A", observation=123,
            retained=Decimal("100"), assigned=Decimal("99.98"))
        with patch.object(jobs, "generate", side_effect=error), self.assertLogs(jobs.logger, level="ERROR") as captured:
            jobs.run_next()
        formatter = logging.Formatter(settings.LOGGING["formatters"]["standard"]["format"], style="{")
        rendered = "\n".join(formatter.format(record) for record in captured.records)
        proof = Path(__file__).resolve().parents[2] / "output/recette-fiabilisation-jdd/lot-c/observabilite-worker.log"
        proof.parent.mkdir(exist_ok=True)
        proof.write_text(rendered + "\n", encoding="utf-8")
        payload = json.loads(rendered.split("export_reconstruction_blocked ", 1)[1])
        self.assertEqual(payload, {"job": str(job.pk), "campaign": self.campaign.pk,
            "project": "P", "source_id": "A", "observation": 123,
            "generated_line": None,
            "code": "individual_distribution", "reason": "Parts incompatibles",
            "reference": "100", "assigned": "99.98"})
        job.refresh_from_db()
        self.assertEqual(job.state, "FAILED")
        self.assertIn(str(job.pk), job.error)
        self.assertNotIn("99.98", job.error)
        from .corrected_jdd import DecisionBatch, Reconstruction
        from .reexamination import with_pending_flag
        inventory = with_pending_flag(self.campaign.inventory.all()).select_related("adjustment", "inventory_match").first()
        inventory.campaign = self.campaign
        context = DecisionBatch(self.campaign, [inventory])
        missing = ReconstructionBlocked("ambiguous_entry", "Référence ambiguë", project="P")
        with patch.object(context, "effects", side_effect=missing), self.assertRaises(ReconstructionBlocked) as raised:
            Reconstruction(self.campaign, ["P"])._atlas_row(inventory, context)
        self.assertEqual((raised.exception.observation, raised.exception.source_id), (inventory.pk, inventory.source_id))

    def ready(self):
        job = self.create()
        self.assertEqual(jobs.run_next(), job.pk)
        job.refresh_from_db()
        self.assertEqual(job.state, "READY", job.error)
        return job

    def test_roundtrip_matches_existing_engine_and_allows_next_request(self):
        job = self.ready()
        original, _ = generate(self.user.pk, self.campaign.pk, ("P",))
        self.addCleanup(original.close)
        with storage.open_result(job) as actual:
            expected_book = load_workbook(original, read_only=True)
            actual_book = load_workbook(actual, read_only=True)
            try:
                expected = list(expected_book.active.values)
                self.assertEqual(tuple(expected[0]), HEADERS)
                self.assertEqual(list(actual_book.active.values), expected)
            finally:
                expected_book.close()
                actual_book.close()
        self.assertFalse(any(Path(settings.EXPORT_TEMP_ROOT).iterdir()))
        # Le résultat précédent reste disponible et ne bloque pas une génération.
        self.assertEqual(self.create().state, "WAITING")

    def test_concurrent_admission_is_refused_and_quota_reserves_maximum(self):
        first = self.create()
        with self.assertRaises(ExportUnavailable):
            self.create()
        self.assertEqual(first.reserved_bytes, settings.EXPORT_MAX_BYTES)
        job = self.ready_after(first)
        with override_settings(EXPORT_STORAGE_BYTES=job.size + settings.EXPORT_MAX_BYTES - 1):
            with self.assertRaisesMessage(ExportUnavailable, "Stockage"):
                self.create()

    def ready_after(self, job):
        jobs.run_next()
        job.refresh_from_db()
        self.assertEqual(job.state, "READY")
        return job

    def test_large_selection_uses_async_limits_without_changing_old_limits(self):
        with patch.object(jobs, "counts", return_value={"total": 300001}):
            self.assertEqual(self.create().state, "WAITING")
        self.assertEqual(settings.JDD_EXPORT_MAX_ROWS, 1000)
        self.assertEqual(settings.JDD_EXPORT_MAX_SECONDS, 20)

    def test_row_and_free_disk_limits_are_explicit(self):
        with override_settings(EXPORT_MAX_ROWS=1):
            with self.assertRaises(ExportUnavailable):
                self.create()
        with patch.object(jobs.shutil, "disk_usage") as usage:
            usage.return_value.free = 0
            with self.assertRaisesMessage(ExportUnavailable, "Espace temporaire"):
                self.create()
        self.assertFalse(ExportRequest.objects.exists())

    def test_size_timeout_and_generation_failure_release_admission(self):
        cases = [
            override_settings(EXPORT_MAX_BYTES=1),
            override_settings(EXPORT_MAX_SECONDS=-1),
            patch.object(jobs, "generate", side_effect=OSError("synthetic failure")),
        ]
        for context in cases:
            job = self.create()
            with context, self.assertLogs(jobs.logger, level="ERROR"):
                jobs.run_next()
            job.refresh_from_db()
            self.assertEqual(job.state, "FAILED")
            self.assertIsNone(job.active_slot)
            self.assertEqual(job.reserved_bytes, 0)
            self.assertFalse(storage.directory(job).exists())
        self.assertEqual(self.create().state, "WAITING")

    def test_temporary_space_overrun_during_writer_is_cleaned(self):
        job = self.create()

        def overflow(*args, check, **kwargs):
            temp = storage.temporary_directory(job)
            (temp / "oversize.xml").write_bytes(b"x" * 20)
            check()

        with (
            override_settings(EXPORT_TEMP_BYTES=10),
            patch.object(jobs, "generate", side_effect=overflow),
            self.assertLogs(jobs.logger, level="ERROR"),
        ):
            jobs.run_next()
        job.refresh_from_db()
        self.assertEqual(job.state, "FAILED")
        self.assertFalse(storage.temporary_directory(job).exists())

    def test_worker_rechecks_revoked_rights(self):
        job = self.create()
        type(self.user).objects.filter(pk=self.user.pk).update(is_superuser=False)
        with self.assertLogs(jobs.logger, level="ERROR"):
            jobs.run_next()
        job.refresh_from_db()
        self.assertEqual(job.state, "FAILED")
        self.assertFalse(storage.directory(job).exists())

    def test_revocation_after_upload_prevents_publication_and_deletes_result(self):
        job = self.create()
        publish = storage.publish

        def revoke(*args):
            publish(*args)
            type(self.user).objects.filter(pk=self.user.pk).update(is_superuser=False)

        with patch.object(storage, "publish", side_effect=revoke), self.assertLogs(jobs.logger):
            jobs.run_next()
        job.refresh_from_db()
        self.assertEqual(job.state, "FAILED")
        self.assertFalse(storage.directory(job).exists())

    def test_failed_cleanup_keeps_quota_until_successful_purge(self):
        job = self.create()
        with (
            patch.object(jobs, "generate", side_effect=OSError("failure")),
            patch.object(storage, "delete", side_effect=OSError("storage down")),
            self.assertLogs(jobs.logger),
        ):
            jobs.run_next()
        job.refresh_from_db()
        self.assertEqual(job.reserved_bytes, settings.EXPORT_MAX_BYTES)
        jobs.purge()
        job.refresh_from_db()
        self.assertEqual(job.reserved_bytes, 0)

    def test_interrupted_and_stale_waiting_requests_can_be_replaced(self):
        job = self.create()
        ExportRequest.objects.filter(pk=job.pk).update(state="RUNNING")
        folder = storage.temporary_directory(job)
        folder.mkdir(parents=True)
        (folder / "sheet.xml").write_text("interrupted")
        jobs.purge()
        job.refresh_from_db()
        self.assertEqual(job.state, "FAILED")
        self.assertFalse(folder.exists())
        second = self.create()
        ExportRequest.objects.filter(pk=second.pk).update(
            created_at=timezone.now() - timedelta(seconds=settings.EXPORT_STALE_SECONDS + 1),
        )
        jobs.purge()
        second.refresh_from_db()
        self.assertEqual(second.state, "FAILED")
        self.create()

    def test_repeated_download_and_purge_after_last_active_transfer(self):
        job = self.ready()
        first = jobs.DownloadStream(job, self.user.pk)
        second = jobs.DownloadStream(job, self.user.pk)
        expected = first.read(100000)
        self.assertEqual(second.read(100000), expected)
        ExportRequest.objects.filter(pk=job.pk).update(
            expires_at=timezone.now() - timedelta(seconds=1)
        )
        jobs.purge()
        self.assertTrue(storage.directory(job).exists())
        first.close()
        self.assertTrue(storage.directory(job).exists())
        second.close()
        self.assertFalse(storage.directory(job).exists())
        self.assertFalse(ExportRequest.objects.filter(pk=job.pk).exists())

    def test_expired_result_cannot_start_new_download(self):
        job = self.ready()
        ExportRequest.objects.filter(pk=job.pk).update(
            expires_at=timezone.now() - timedelta(seconds=1)
        )
        with self.assertRaises(ExportUnavailable):
            jobs.DownloadStream(job, self.user.pk)
        self.assertFalse(ExportDownload.objects.exists())

    def test_retention_ends_at_local_midnight(self):
        now = datetime(2026, 12, 18, 23, 45, tzinfo=ZoneInfo(settings.TIME_ZONE))
        self.assertEqual(timezone.localtime(jobs.expiry(now)).hour, 0)
        self.assertEqual((jobs.expiry(now) - now).total_seconds(), 900)

    def test_endpoints_signed_selection_csrf_status_and_security(self):
        preview = self.client.get(reverse("reconciliation:export-preview"), {"mode": "portfolio"})
        self.assertEqual(preview.status_code, 200)
        response = self.client.post(
            reverse("reconciliation:export-create"),
            {
                "selection": preview.json()["selection"],
            },
        )
        self.assertEqual(response.status_code, 202)
        data = response.json()
        jobs.run_next()
        self.assertEqual(self.client.get(data["status_url"]).json()["state"], "READY")
        url = reverse("reconciliation:export-download", args=[data["id"]])
        for _ in range(2):
            response = self.client.get(url)
            self.assertEqual(response.status_code, 200)
            self.assertTrue(b"".join(response.streaming_content).startswith(b"PK"))
            response.close()
        csrf = Client(enforce_csrf_checks=True)
        csrf.force_login(self.user)
        self.assertEqual(csrf.post(reverse("reconciliation:export-create")).status_code, 403)
        self.assertEqual(
            self.client.post(
                reverse("reconciliation:export-create"),
                {
                    "selection": "tampered",
                },
            ).status_code,
            409,
        )
        type(self.user).objects.filter(pk=self.user.pk).update(is_superuser=False)
        self.assertEqual(self.client.get(data["status_url"]).status_code, 403)
        self.assertEqual(self.client.get(url).status_code, 403)
        self.assertEqual(self.client.get(reverse("reconciliation:export-preview")).status_code, 403)

    def test_owner_and_active_superuser_required(self):
        job = self.ready()
        other = type(self.user).objects.create_user("other", is_superuser=True)
        with self.assertRaises(PermissionDenied):
            jobs.DownloadStream(job, other.pk)
        type(self.user).objects.filter(pk=self.user.pk).update(is_active=False)
        with self.assertRaises(PermissionDenied):
            jobs.access(self.user.pk, job)

    def test_subsequent_corrections_do_not_invalidate_existing_result(self):
        job = self.ready()
        stream = jobs.DownloadStream(job, self.user.pk)
        before = stream.read(100000)
        stream.close()
        CampaignInventory.objects.filter(campaign=self.campaign).update(business_version=12)
        stream = jobs.DownloadStream(job, self.user.pk)
        self.assertEqual(stream.read(100000), before)
        stream.close()

    def test_orphan_files_and_expired_metadata_are_purged(self):
        folder = Path(settings.EXPORT_ROOT) / str(uuid.uuid4())
        folder.mkdir(parents=True)
        (folder / "result.xlsx").write_bytes(b"orphan")
        with override_settings(EXPORT_STALE_SECONDS=-1):
            jobs.purge()
        self.assertFalse(folder.exists())

    def test_s3_private_storage_roundtrip_and_purge(self):
        from moto import mock_aws

        with (
            mock_aws(),
            override_settings(
                EXPORT_STORAGE_BACKEND="s3",
                EXPORT_S3_BUCKET="exports-test",
                CELLAR_ADDON_HOST="s3.amazonaws.com",
                CELLAR_ADDON_KEY_ID="test",
                CELLAR_ADDON_KEY_SECRET="test",
            ),
        ):
            client = storage.s3_client(source=True)
            client.create_bucket(Bucket="exports-test")
            job = self.ready()
            first = jobs.DownloadStream(job, self.user.pk)
            body = first.read(100000)
            first.close()
            self.assertTrue(body.startswith(b"PK"))
            acl = client.get_object_acl(Bucket=job.location, Key=storage.key(job))
            self.assertEqual(len(acl["Grants"]), 1)
            ExportRequest.objects.filter(pk=job.pk).update(
                expires_at=timezone.now() - timedelta(seconds=1)
            )
            jobs.purge()
            self.assertEqual(client.list_objects_v2(Bucket=job.location)["KeyCount"], 0)

    @skipUnless(connection.vendor == "postgresql", "PostgreSQL requis pour les verrous réels")
    def test_postgres_generation_lock_is_global_and_blocks_recovery(self):
        job = self.create()
        ExportRequest.objects.filter(pk=job.pk).update(state="RUNNING")
        with jobs.GenerationGuard() as guard:
            guard.verify()
            with self.assertRaises(BlockingIOError), jobs.GenerationGuard():
                pass
            jobs.purge()
            job.refresh_from_db()
            self.assertEqual(job.state, "RUNNING")
        jobs.purge()
        job.refresh_from_db()
        self.assertEqual(job.state, "FAILED")

    @skipUnless(
        connection.vendor == "postgresql", "PostgreSQL requis pour les demandes concurrentes"
    )
    def test_postgres_two_concurrent_requests_only_one_is_accepted(self):
        def attempt():
            try:
                close_old_connections()
                try:
                    return str(self.create().pk)
                except ExportUnavailable:
                    return None
            finally:
                connection.close()

        with ThreadPoolExecutor(max_workers=2) as pool:
            results = list(pool.map(lambda _: attempt(), range(2)))
        self.assertEqual(sum(value is not None for value in results), 1)

    @skipUnless(connection.vendor == "postgresql", "PostgreSQL requis pour la perte de session")
    def test_postgres_lost_lock_session_is_detected_before_publication(self):
        with jobs.GenerationGuard() as guard:
            with connection.cursor() as cursor:
                cursor.execute(
                    "SELECT pg_terminate_backend(pid) FROM pg_locks WHERE locktype='advisory' "
                    "AND objid=%s AND granted",
                    [jobs.GENERATION_KEY],
                )
            with self.assertRaises(ExportUnavailable):
                guard.verify()

    @skipUnless(
        connection.vendor == "postgresql", "PostgreSQL requis pour un transfert dont le bail expire"
    )
    def test_postgres_download_lock_outlives_expired_lease(self):
        job = self.ready()
        stream = jobs.DownloadStream(job, self.user.pk)
        self.addCleanup(stream.close)
        ExportDownload.objects.filter(export=job).update(
            expires_at=timezone.now() - timedelta(seconds=1)
        )
        ExportRequest.objects.filter(pk=job.pk).update(
            expires_at=timezone.now() - timedelta(seconds=1)
        )
        jobs.purge()
        self.assertTrue(storage.directory(job).exists())
        stream.close()
        self.assertFalse(storage.directory(job).exists())

    @skipUnless(connection.vendor == "postgresql", "PostgreSQL requis pour le sous-processus")
    def test_supervisor_runs_real_child_against_isolated_test_database(self):
        job = self.create()
        database = connection.settings_dict
        environment = {
            "IMPORT_TEST_POSTGRES": "1",
            "IMPORT_TEST_DB": database["NAME"],
            "IMPORT_TEST_HOST": database["HOST"],
            "IMPORT_TEST_PORT": str(database["PORT"]),
            "IMPORT_TEST_USER": database["USER"],
            "IMPORT_TEST_PASSWORD": database["PASSWORD"],
            "EXPORT_STORAGE_BACKEND": "filesystem",
            "EXPORT_ROOT": str(settings.EXPORT_ROOT),
            "EXPORT_TEMP_ROOT": str(settings.EXPORT_TEMP_ROOT),
            "EXPORT_TEMP_BYTES": str(settings.EXPORT_TEMP_BYTES),
            "EXPORT_MAX_BYTES": str(settings.EXPORT_MAX_BYTES),
            "EXPORT_STORAGE_BYTES": str(settings.EXPORT_STORAGE_BYTES),
        }
        with patch.dict(os.environ, environment):
            call_command("export_worker", once=True)
        job.refresh_from_db()
        self.assertEqual(job.state, "READY", job.error)
        self.assertTrue((storage.directory(job) / "result.xlsx").exists())
