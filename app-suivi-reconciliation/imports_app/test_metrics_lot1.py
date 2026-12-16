"""Télémétrie exclusive et diagnostic léger, sans stockage de requêtes."""

from unittest.mock import patch

from django.test import SimpleTestCase, override_settings

from .metrics import current, import_metrics, phase, profile_import


class LightMetricsTests(SimpleTestCase):
    def test_child_sql_is_excluded_from_parent_own_counters(self):
        clock = [0.0]

        def execute(*args):
            clock[0] += 1
            return 1

        with (
            patch("imports_app.metrics.time.perf_counter", side_effect=lambda: clock[0]),
            patch("imports_app.metrics.peak_rss_bytes", return_value=None),
            self.assertLogs("imports_app.metrics", level="INFO"),
        ):
            with import_metrics("synthetic") as stats:
                with phase("parent"), phase("child"):
                    stats.execute(execute, "not-retained", (), False, {})
        self.assertEqual(stats.phases["parent"]["queries"], 1)
        self.assertEqual(stats.phases["parent"]["self_queries"], 0)
        self.assertEqual(stats.phases["parent"]["self_sql_seconds"], 0)
        self.assertEqual(stats.phases["child"]["self_queries"], 1)
        self.assertEqual(stats.phases["child"]["self_sql_seconds"], 1)

    def test_nested_exclusive_times_do_not_double_count(self):
        clock = [0.0]
        with (
            patch("imports_app.metrics.time.perf_counter", side_effect=lambda: clock[0]),
            patch("imports_app.metrics.peak_rss_bytes", return_value=123),
            self.assertLogs("imports_app.metrics", level="INFO"),
        ):
            with import_metrics("synthetic") as stats:
                with phase("parent"):
                    clock[0] = 1
                    with phase("child"):
                        clock[0] = 3
                    clock[0] = 4
        self.assertEqual(stats.phases["parent"]["seconds"], 4)
        self.assertEqual(stats.phases["child"]["seconds"], 2)
        self.assertEqual(stats.phases["parent"]["self_seconds"], 2)
        self.assertEqual(stats.phases["child"]["self_seconds"], 2)
        self.assertEqual(stats.queries, 0)
        self.assertIsNone(current.get())

    @override_settings(MATCHING_IMPORT_DIAGNOSTICS=False)
    def test_profile_disabled_does_not_install_sql_wrapper_or_measure_rss(self):
        @profile_import
        def action():
            with phase("synthetic_phase"):
                return current.get()

        with (
            patch(
                "imports_app.metrics.connection.execute_wrapper",
                side_effect=AssertionError("SQL wrapper"),
            ),
            patch("imports_app.metrics.peak_rss_bytes", side_effect=AssertionError("RSS")),
            self.assertLogs("imports_app.metrics", level="INFO") as logs,
        ):
            stats = action()
        self.assertFalse(stats.snapshot()["diagnostic"])
        self.assertIsNone(stats.snapshot()["peak_rss_bytes"])
        self.assertEqual(stats.phases["synthetic_phase"]["calls"], 1)
        self.assertNotIn("SELECT", " ".join(logs.output))

    def test_outside_import_phase_does_not_read_clock(self):
        self.assertIsNone(current.get())
        with patch("imports_app.metrics.time.perf_counter", side_effect=AssertionError("clock")):
            with phase("not_active"):
                pass

    def test_exception_keeps_metrics_and_restores_context(self):
        with self.assertLogs("imports_app.metrics", level="INFO"), self.assertRaises(RuntimeError):
            with import_metrics("synthetic", diagnostic=False) as stats:
                with phase("parent"), phase("child"):
                    raise RuntimeError("synthetic")
        self.assertEqual(stats.phases["parent"]["calls"], 1)
        self.assertEqual(stats.phases["child"]["calls"], 1)
        self.assertGreaterEqual(stats.phases["parent"]["self_seconds"], 0)
        self.assertIsNone(current.get())
