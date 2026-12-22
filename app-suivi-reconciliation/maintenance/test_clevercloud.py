"""Recette courte de la relocalisation hors ligne, avec S3 simulé et fichiers minuscules."""

import hashlib
import io
import os
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import skipUnless
from unittest.mock import patch

import boto3
from django.core.management import call_command
from django.core.management.base import CommandError
from django.db import connection
from django.test import TransactionTestCase
from moto import mock_aws

from imports_app.models import MatchingJob
from maintenance.models import MaintenanceState
from reconciliation.export_models import ExportRequest


@skipUnless(connection.vendor == "postgresql", "Verrous de restauration PostgreSQL requis")
class RelocateFilesTests(TransactionTestCase):
    def setUp(self):
        self.mock = mock_aws()
        self.mock.start()
        self.addCleanup(self.mock.stop)
        self.client_s3 = boto3.client("s3", region_name="us-east-1")
        self.client_s3.create_bucket(Bucket="continuity-test")
        self.folder = TemporaryDirectory()
        self.addCleanup(self.folder.cleanup)
        self.root = Path(self.folder.name)
        MaintenanceState.objects.update_or_create(pk=1, defaults={"state": "ACTIVE"})
        self.job = MatchingJob.objects.create(
            state="INTERRUPTED", checkpoint={"marker": "preserved"}, next_offset=3,
            file_hash=hashlib.sha256(b"{}\n").hexdigest(), source_size=3,
        )
        folder = self.root / str(self.job.pk)
        folder.mkdir()
        (folder / "propositions.jsonl").write_bytes(b"{}\n")
        (folder / "progress.json").write_bytes(b"{}")
        self.client_patch = patch(
            "maintenance.management.commands.relocate_clevercloud_files.s3_client",
            return_value=self.client_s3,
        )
        self.mock_client = self.client_patch.start()
        self.addCleanup(self.client_patch.stop)
        self.environment = patch.dict(os.environ, CLEVERCLOUD_RESTORE_MODE="1")
        self.environment.start()
        self.addCleanup(self.environment.stop)

    def execute(self, **options):
        call_command("relocate_clevercloud_files", kind="import", id=self.job.pk,
                     source_root=self.root, bucket="continuity-test",
                     target_database=connection.settings_dict["NAME"],
                     stdout=io.StringIO(), **options)

    def test_dry_run_never_connects_to_s3_or_changes_reference(self):
        self.execute()
        self.mock_client.assert_not_called()
        self.job.refresh_from_db()
        self.assertEqual(self.job.storage_backend, "filesystem")

    def test_transfer_and_retry_preserve_checkpoint_and_local_source(self):
        self.execute(apply=True)
        self.execute(apply=True)
        self.job.refresh_from_db()
        self.assertEqual((self.job.storage_backend, self.job.storage_bucket), ("s3", "continuity-test"))
        self.assertEqual(self.job.checkpoint, {"marker": "preserved"})
        self.assertEqual(self.job.next_offset, 3)
        self.assertTrue((self.root / str(self.job.pk) / "propositions.jsonl").is_file())
        self.assertEqual(self.client_s3.get_object(Bucket="continuity-test",
            Key=f"matching/{self.job.pk}/propositions.jsonl")["Body"].read(), b"{}\n")

    def test_different_existing_object_keeps_database_reference(self):
        self.client_s3.put_object(Bucket="continuity-test",
            Key=f"matching/{self.job.pk}/propositions.jsonl", Body=b"other")
        with self.assertRaisesMessage(CommandError, "Objet S3 différent"):
            self.execute(apply=True)
        self.job.refresh_from_db()
        self.assertEqual(self.job.storage_backend, "filesystem")

    def test_wrong_database_or_normal_mode_is_refused(self):
        with self.assertRaisesMessage(CommandError, "cible déclarée"):
            call_command("relocate_clevercloud_files", kind="import", id=self.job.pk,
                source_root=self.root, bucket="continuity-test", target_database="wrong", apply=True)
        MaintenanceState.objects.filter(pk=1).update(state="NORMAL")
        with self.assertRaisesMessage(CommandError, "maintenance ACTIVE"):
            self.execute(apply=True)
        self.mock_client.assert_not_called()

    def test_ready_export_is_copied_without_changing_expiry_or_content(self):
        job = ExportRequest.objects.create(projects=[], state="READY", active_slot=None,
            backend="filesystem", location="/old/pvc", size=5)
        folder = self.root / str(job.pk)
        folder.mkdir()
        (folder / "result.xlsx").write_bytes(b"small")
        call_command("relocate_clevercloud_files", kind="export", id=job.pk,
            source_root=self.root, bucket="continuity-test",
            target_database=connection.settings_dict["NAME"], apply=True, stdout=io.StringIO())
        job.refresh_from_db()
        self.assertEqual((job.backend, job.location), ("s3", "continuity-test"))
        self.assertIsNone(job.expires_at)
        self.assertEqual(self.client_s3.get_object(Bucket="continuity-test",
            Key=f"exports/{job.pk}/result.xlsx")["Body"].read(), b"small")
