"""Vérifications de fidélité et de projection, sans base ni essai de performance."""

import copy
import unittest

from tools.measure_jdd_postgresql import (
    HEADERS,
    MISSING,
    TRANSPORTED,
    equivalent,
    variants,
)
from tools.summarize_jdd_postgresql import summarize


class VolumeStudyTests(unittest.TestCase):
    def test_complement_preserves_losses_without_confusing_unit_columns(self):
        original = dict.fromkeys(HEADERS)
        original.update({"Id": "0001", "Code projet": "p1 ", "Année": 2026,
                         "Total charges projet (€)": "12.345", "Nb unités prévues": 3,
                         "Commentaires": "=source", "Date comptable": "2026-01-01T10:00:00"})
        current = dict.fromkeys(TRANSPORTED.values())
        current.update(source_id="0001", project_code="P1", fiscal_year=2026,
                       total_project_charges="12.34", unit_count=99, accounting_date="2026-01-01")
        before = copy.deepcopy((original, current))
        options, overrides = variants(original, current)
        self.assertEqual(len(MISSING), 18)
        self.assertEqual(set(overrides), {"Code projet", "Total charges projet (€)", "Date comptable"})
        self.assertEqual(options["B"]["jdd_source_v1"]["Nb unités prévues"], 3)
        self.assertEqual(options["B"]["jdd_source_v1"]["Commentaires"], "=source")
        self.assertNotIn("Id", options["B"]["jdd_source_v1"])
        self.assertEqual((original, current), before)

    def test_known_blank_is_stored_but_unavailable_column_is_not_fabricated(self):
        original = {"Id": "001", "Commentaires": None}
        options, _ = variants(original, {"source_id": "001"})
        self.assertIn("Commentaires", options["B"]["jdd_source_v1"])
        self.assertIsNone(options["B"]["jdd_source_v1"]["Commentaires"])
        self.assertNotIn("Date début", options["B"]["jdd_source_v1"])

    def test_numeric_id_cell_type_and_amount_precision_are_preserved(self):
        options, overrides = variants({"Id": 12}, {"source_id": "12"})
        self.assertEqual(overrides, ["Id"])
        self.assertEqual(options["B"]["jdd_source_v1"]["Id"], 12)
        self.assertTrue(equivalent("Total charges projet (€)", "123.4500", "123.45"))
        self.assertFalse(equivalent("Total charges projet (€)", "123.4501", "123.45"))

    def test_projection_charges_only_new_campaigns_and_accounts_for_import_peak(self):
        rows, times = [], []
        for variant, cost, seconds in (("A", 1000, 1), ("B", 1500, 1.1), ("C", 2000, 1.2)):
            for repeat in (1, 2, 3):
                rows.append({"variant": variant, "rows": 10000, "repeat": repeat,
                             "net_bytes_per_row": cost})
                times.append({"variant": variant, "rows": 10000, "repeat": repeat,
                              "insert_commit_seconds": seconds, "prepare_seconds": .1,
                              "insert_rows_per_second": 10000 / seconds})
        summary = summarize({"reference": {"atlas_present_rows": 400000},
                             "measurements": rows, "timings": times})
        self.assertEqual(summary["variants"]["B"]["extra_campaign_MB"], 200)
        week4 = summary["weeks"][1]
        self.assertEqual(week4["B"]["JDD_extra_MB"], 800)
        self.assertAlmostEqual(week4["B"]["final_database_GB"], 5)
        self.assertAlmostEqual(week4["B"]["peak_database_GB"], 5.25)
        self.assertEqual(summary["capacity_scenarios"][0]["B"]["5"], 3)


if __name__ == "__main__":
    unittest.main()
