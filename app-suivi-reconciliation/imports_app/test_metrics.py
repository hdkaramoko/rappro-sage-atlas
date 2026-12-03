"""Telemetry must stay bounded, compose with nested imports and survive failure."""

from django.db import connection
from django.test import TestCase

from .metrics import count, current, import_metrics, phase


class ImportMetricsTests(TestCase):
    def test_nested_scope_counts_sql_once_without_retaining_statements(self):
        with self.assertLogs("imports_app.metrics", level="INFO") as logs:
            with import_metrics("test") as stats:
                with phase("verification"), import_metrics("nested") as nested:
                    with connection.cursor() as cursor:
                        cursor.execute("SELECT 1")
                    count("source_bytes_read", 12)
                self.assertIs(stats, nested)
        self.assertEqual(stats.queries, 1)
        self.assertEqual(stats.phases["verification"]["queries"], 1)
        self.assertEqual(stats.counters["source_bytes_read"], 12)
        self.assertEqual(len(logs.output), 1)
        self.assertNotIn("SELECT", logs.output[0])
        self.assertIsNone(current.get())

    def test_failed_phase_is_reported_without_swallowing_the_error(self):
        with self.assertLogs("imports_app.metrics", level="INFO"):
            with self.assertRaisesRegex(RuntimeError, "interrupted"):
                with import_metrics("test") as stats, phase("publication"):
                    raise RuntimeError("interrupted")
        self.assertEqual(stats.phases["publication"]["calls"], 1)
        self.assertIsNone(current.get())
