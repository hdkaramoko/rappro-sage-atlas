"""Limites réelles PostgreSQL, staging durable et reprise sans rejouer les lots."""
from io import StringIO
from unittest import skipUnless
from unittest.mock import patch

from django.core.management import call_command
from django.db import connection, DataError
from django.test import TransactionTestCase, SimpleTestCase

from reconciliation.models import Campaign, ReconciliationTransaction
from reconciliation.test_campaigns import atlas
from reconciliation_contract.projection_lengths import validate_projection_text
from .services import _parse_new, ImportValidationError
from . import test_resumable as fixtures
from .resumable import IncompatibleImport


class ProjectionLengthTests(SimpleTestCase):
    def test_long_budget_code_preserved_and_real_limits_rejected(self):
        raw = atlas(**{"Code ligne budgétaire": "X" * 313, "Libellé ATLAS": "L" * 255})
        self.assertEqual(_parse_new(raw, 7)["budget_line_code"], "X" * 313)
        validate_projection_text(raw, number=7)
        raw["Libellé ATLAS"] += "L"
        with self.assertRaisesRegex(ImportValidationError, "champ label.*256.*255"):
            _parse_new(raw, 7)
        with self.assertRaisesRegex(ValueError, "champ label.*256.*255"):
            validate_projection_text(raw, number=7)
        self.assertNotIn("L" * 20, str(self._failure(raw)))

    def _failure(self, raw):
        try:
            _parse_new(raw, 7)
        except ImportValidationError as error:
            return error


@skipUnless(connection.vendor == "postgresql", "Reproduction varchar sur PostgreSQL isolé")
class ProjectionResumeTests(TransactionTestCase):
    setUp = fixtures.ResumableImportTests.setUp
    records = fixtures.ResumableImportTests.records
    job = fixtures.ResumableImportTests.job
    execute = fixtures.ResumableImportTests.execute

    def test_old_schema_failure_migration_and_resume_without_repeating_batches(self):
        records = self.records(2)
        for record in records:
            for row in ([record["atlas"]] if record.get("type") == "inventory" else record.get("atlas", [])):
                row["Code ligne budgétaire"] = "X" * 313
        job, path = self.job(records)
        # Reproduire le schéma effectivement antérieur, puis appliquer la vraie
        # migration. Seule la base de test créée par Django est concernée.
        call_command("migrate", "reconciliation", "0042", verbosity=0)
        self.addCleanup(call_command, "migrate", "reconciliation", "0043", verbosity=0)
        with self.assertRaisesRegex(DataError, "character varying\\(255\\)"):
            self.execute(job, path)
        job.refresh_from_db()
        checkpoint = (job.next_offset, job.line_number, job.committed_batches, job.file_hash)
        self.assertEqual(job.checkpoint["section"], "complete")
        self.assertEqual(job.next_offset, path.stat().st_size)
        self.assertFalse(Campaign.objects.exists())
        self.assertEqual(ReconciliationTransaction.objects.count(), 0)
        call_command("migrate", "reconciliation", "0043", verbosity=0)
        call_command("check_import_schema", stdout=StringIO())
        with patch("imports_app.resumable._stage_batch", side_effect=AssertionError("Lot rejoué")):
            self.execute(job, path)
        job.refresh_from_db()
        self.assertEqual(job.state, "SUCCESS")
        self.assertEqual((job.next_offset, job.line_number, job.committed_batches, job.file_hash), checkpoint)
        self.assertEqual(ReconciliationTransaction.objects.count(), 2)
        self.assertTrue(all(row.budget_line_code == "X" * 313 for row in ReconciliationTransaction.objects.all()))
        self.assertEqual(Campaign.objects.count(), 1)
        with self.assertRaises(IncompatibleImport):
            self.execute(job, path)
        self.assertEqual(ReconciliationTransaction.objects.count(), 2)

    def test_invalid_projection_stops_before_publication(self):
        records = self.records(1)
        for record in records:
            for row in ([record["atlas"]] if record.get("type") == "inventory" else record.get("atlas", [])):
                row["Libellé ATLAS"] = "L" * 256
        job, path = self.job(records)
        with self.assertRaisesRegex(Exception, "champ label.*256.*255"):
            self.execute(job, path)
        self.assertFalse(Campaign.objects.exists())
        self.assertEqual(ReconciliationTransaction.objects.count(), 0)
