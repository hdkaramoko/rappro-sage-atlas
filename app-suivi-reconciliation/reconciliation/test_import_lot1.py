"""Caractérisation du lot 1 sur bases de test uniquement, avant toute optimisation."""

import copy
from datetime import UTC, datetime
from types import SimpleNamespace
from unittest import skipUnless
from unittest.mock import patch

from django.core.exceptions import ValidationError
from django.db import DatabaseError, connection, transaction
from django.test import TestCase
from django.test.utils import CaptureQueriesContext

from .campaigns import add_absences, insert_inventory, inventory_key
from .import_statistics import MIN_ANALYZE_ROWS, analyze_import_tables
from .models import Campaign, CampaignInventory


def source(identifier="0001", **changes):
    return {
        "project_code": "P",
        "fiscal_year": 2026,
        "source_id": identifier,
        "bap_status": "Comptabilisé",
        "sage_document_number": "FAC1",
        "accounting_date": "2026-01-01",
        "total_project_charges": "100.00",
        "total_sage_charges": "100.00",
        "sage_third_party_code": "001",
        "atlas_label": "Recette",
        "sage_label": "Recette",
        "currency": "EUR",
        **changes,
    }


class InventoryReadCharacterization(TestCase):
    def campaign(self, previous=None):
        with patch("django.utils.timezone.now", return_value=datetime(2026, 12, 13, tzinfo=UTC)):
            return Campaign.objects.create(
                name="Synthétique",
                scope="lot1",
                previous=previous,
                fiscal_year=2026,
                metadata={"schema_version": 3},
            )

    def snapshot(self, campaign):
        return list(
            campaign.inventory.order_by("business_key").values(
                "business_key",
                "project_code",
                "source_id",
                "fiscal_year",
                "data",
                "present",
                "change",
                "differences",
                "control_key",
                "ods_scope",
                "sage_missing_mask",
                "business_version",
            )
        )

    def test_exact_changes_absence_return_null_zero_and_source_preservation(self):
        first = self.campaign()
        rows = [source("0001"), source("0002", total_sage_charges=None), source("0003")]
        original = copy.deepcopy(rows)
        insert_inventory(first, rows)
        before = self.snapshot(first)
        second = self.campaign(first)
        insert_inventory(second, [source("0001"), source("0002", total_sage_charges="0.00")])
        add_absences(second)
        actual = {row["source_id"]: row for row in self.snapshot(second)}
        self.assertEqual(actual["0001"]["change"], "UNCHANGED")
        self.assertEqual(actual["0001"]["differences"], {})
        self.assertEqual(
            actual["0002"]["differences"], {"total_sage_charges": {"before": None, "after": "0.00"}}
        )
        self.assertEqual((actual["0003"]["present"], actual["0003"]["change"]), (False, "ABSENT"))
        third = self.campaign(second)
        insert_inventory(third, [source("0003")])
        returned = third.inventory.get()
        self.assertEqual(returned.change, "RETURNED")
        self.assertEqual(returned.data, source("0003"))
        self.assertEqual(returned.differences, {})
        self.assertEqual(
            returned.control_key, next(r["control_key"] for r in before if r["source_id"] == "0003")
        )
        self.assertEqual(self.snapshot(first), before)
        self.assertEqual(rows, original)

    def test_same_id_other_project_or_year_never_reuses_previous_values(self):
        first = self.campaign()
        insert_inventory(first, [source()])
        second = self.campaign(first)
        insert_inventory(second, [source(project_code="Q"), source(fiscal_year=2025)])
        self.assertEqual(list(second.inventory.values_list("change", flat=True)), ["NEW", "NEW"])
        self.assertNotEqual(inventory_key(source()), inventory_key(source(project_code="Q")))

    def test_duplicate_input_rolls_back_batch_and_keeps_previous(self):
        first = self.campaign()
        insert_inventory(first, [source()])
        before = self.snapshot(first)
        second = self.campaign(first)
        with self.assertRaises(ValidationError):
            insert_inventory(second, [source(), source()])
        self.assertFalse(second.inventory.exists())
        self.assertEqual(self.snapshot(first), before)

    def test_read_query_count_does_not_grow_per_line(self):
        for size in (2, 20):
            with self.subTest(size=size):
                first = self.campaign()
                rows = [source(str(i)) for i in range(size)]
                insert_inventory(first, rows)
                second = self.campaign(first)
                with CaptureQueriesContext(connection) as queries:
                    insert_inventory(second, rows)
                reads = [
                    q["sql"] for q in queries if q["sql"].lstrip().upper().startswith("SELECT")
                ]
                self.assertEqual(len(reads), 1)
                self.assertEqual(second.inventory.filter(change="UNCHANGED").count(), size)


class ImportStatisticsCharacterization(TestCase):
    def test_sqlite_and_below_threshold_do_not_execute_maintenance(self):
        if connection.vendor == "sqlite":
            with CaptureQueriesContext(connection) as queries:
                analyze_import_tables((CampaignInventory, MIN_ANALYZE_ROWS))
            self.assertEqual(len(queries), 0)
        else:
            with CaptureQueriesContext(connection) as queries:
                analyze_import_tables((CampaignInventory, MIN_ANALYZE_ROWS - 1))
            self.assertEqual(len(queries), 0)

    @skipUnless(connection.vendor == "postgresql", "PostgreSQL jetable requis")
    def test_nominal_analyze_sees_uncommitted_rows_and_preserves_outer_transaction(self):
        with connection.cursor() as cursor:
            cursor.execute("CREATE TABLE lot1_statistics_probe(value integer)")
            cursor.execute("INSERT INTO lot1_statistics_probe SELECT generate_series(1,20)")
        model = SimpleNamespace(_meta=SimpleNamespace(db_table="lot1_statistics_probe"))
        with self.assertLogs("reconciliation.import_statistics", level="INFO"):
            analyze_import_tables((model, MIN_ANALYZE_ROWS))
        with connection.cursor() as cursor:
            cursor.execute(
                "SELECT reltuples FROM pg_class WHERE oid='lot1_statistics_probe'::regclass"
            )
            self.assertEqual(cursor.fetchone()[0], 20)
        self.assertFalse(connection.needs_rollback)

    @skipUnless(connection.vendor == "postgresql", "PostgreSQL jetable requis")
    def test_warning_skipped_table_is_not_reported_as_success(self):
        with connection.cursor() as cursor:
            cursor.execute("CREATE ROLE lot1_statistics_reader")
            cursor.execute("CREATE TABLE lot1_statistics_probe(value integer)")
            cursor.execute("INSERT INTO lot1_statistics_probe VALUES(1)")
            cursor.execute("GRANT SELECT ON lot1_statistics_probe TO lot1_statistics_reader")
            cursor.execute("SET LOCAL ROLE lot1_statistics_reader")
        model = SimpleNamespace(_meta=SimpleNamespace(db_table="lot1_statistics_probe"))
        try:
            with self.assertLogs("reconciliation.import_statistics", level="WARNING") as logs:
                analyze_import_tables((model, MIN_ANALYZE_ROWS))
            self.assertTrue(
                any("warning" in line.lower() or "skipped" in line.lower() for line in logs.output)
            )
            self.assertFalse(connection.needs_rollback)
        finally:
            with connection.cursor() as cursor:
                cursor.execute("SET LOCAL ROLE NONE")

    @skipUnless(connection.vendor == "postgresql", "PostgreSQL jetable requis")
    def test_optional_permission_error_is_caught_after_savepoint_and_unexpected_error_propagates(
        self,
    ):
        with connection.cursor() as cursor:
            cursor.execute("CREATE ROLE lot1_statistics_reader")
            cursor.execute("CREATE SCHEMA lot1_statistics_private")
            cursor.execute("CREATE TABLE lot1_statistics_private.probe(value integer)")
            cursor.execute("SET LOCAL ROLE lot1_statistics_reader")
        model = SimpleNamespace(_meta=SimpleNamespace(db_table='"lot1_statistics_private"."probe"'))
        try:
            with self.assertLogs("reconciliation.import_statistics", level="WARNING"):
                analyze_import_tables((model, MIN_ANALYZE_ROWS))
            self.assertFalse(connection.needs_rollback)
            with connection.cursor() as cursor:
                cursor.execute("SELECT 1")
                self.assertEqual(cursor.fetchone()[0], 1)
        finally:
            with connection.cursor() as cursor:
                cursor.execute("SET LOCAL ROLE NONE")
        absent = SimpleNamespace(_meta=SimpleNamespace(db_table="lot1_missing_table"))
        with self.assertRaises(DatabaseError):
            analyze_import_tables((absent, MIN_ANALYZE_ROWS))
        self.assertFalse(connection.needs_rollback)
        with transaction.atomic(), connection.cursor() as cursor:
            cursor.execute("SELECT 1")
