"""Contrat et sécurité de restitution, sur des sources exclusivement synthétiques."""

from datetime import date, datetime
from decimal import Decimal
from unittest import mock

from django.test import SimpleTestCase
from openpyxl import load_workbook
from reconciliation_contract.corrected_jdd import (
    HEADERS,
    MAX_DATA_ROWS,
    MONETARY_COLUMNS,
    SHEET_NAME,
    IncompleteJdd,
    missing_columns,
    typed_row,
)

from .corrected_jdd_excel import write_corrected_jdd


def example_row():
    """Une clé vide est explicitement connue, aucune colonne n'est perdue."""
    return {
        **dict.fromkeys(HEADERS),
        "Code projet": "001",
        "Année": 2026,
        "Id": "00042",
        "Date comptable": "2026-12-13",
        "Date d'import": "2026-12-01T10:11:12",
        "Nom du tiers": "Société été",
        "Total charges projet (€)": "-100.00",
        "Total charges SAGE (€)": "0",
        "Prix unitaire prévu": "1.123456",
        "Nb unités prévues": "2.5",
        "Commentaires sur écart": '=HYPERLINK("https://example.org","x")',
        "Commentaires": "+source préservée",
    }


class CorrectedJddExcelTests(SimpleTestCase):
    def test_source_time_in_date_column_is_preserved_without_rounding(self):
        source = example_row()
        source["Date début"] = datetime(2026, 1, 2, 12, 34, 56, 123000)
        with write_corrected_jdd([source], row_count=1) as output:
            workbook = load_workbook(output)
            self.assertEqual(workbook.active["C2"].value, source["Date début"])
            self.assertIn("hh:mm:ss", workbook.active["C2"].number_format)
            workbook.close()
        source["Date début"] = datetime(2026, 1, 2, 12, 34, 56, 123456)
        with self.assertRaisesMessage(IncompleteJdd, "Précision temporelle"):
            write_corrected_jdd([source], row_count=1)

    def test_roundtrip_exact_contract_types_and_literal_text(self):
        source = example_row()
        before = source.copy()
        with write_corrected_jdd(iter([source]), row_count=1) as output:
            workbook = load_workbook(output)
            self.assertEqual(workbook.sheetnames, [SHEET_NAME])
            sheet = workbook.active
            self.assertEqual(tuple(c.value for c in sheet[1]), HEADERS)
            self.assertEqual((sheet.max_column, sheet.max_row), (31, 2))
            self.assertEqual(sheet.freeze_panes, "A2")
            self.assertEqual(sheet.auto_filter.ref, "A1:AE2")
            self.assertEqual(sheet["A2"].value, "001")
            self.assertEqual(sheet["AE2"].value, "00042")
            self.assertEqual(sheet["Q2"].value, -100)
            self.assertEqual(sheet["R2"].value, 0)
            self.assertIsNone(sheet["S2"].value)
            self.assertEqual(sheet["Z2"].value, 1.12)
            self.assertEqual(sheet["Y2"].value, 2.5)
            self.assertEqual(sheet["N2"].value, datetime(2026, 12, 13))
            self.assertEqual(sheet["AB2"].value, datetime(2026, 12, 1, 10, 11, 12))
            self.assertEqual(sheet["G2"].value, "Société été")
            for address in ("U2", "AA2"):
                self.assertEqual(sheet[address].data_type, "s")
                self.assertIsNone(sheet[address].hyperlink)
            self.assertEqual(workbook._external_links, [])
            self.assertIsNone(workbook.vba_archive)
            workbook.close()
        self.assertEqual(source, before)

    def test_absence_is_distinct_from_known_empty_and_no_calculation_is_invented(self):
        source = example_row()
        self.assertFalse(missing_columns(source))
        self.assertIsNone(typed_row(source)[18])
        del source["Commentaires"]
        self.assertEqual(missing_columns(source), ("Commentaires",))
        with self.assertRaisesMessage(IncompleteJdd, "Commentaires"):
            write_corrected_jdd([source], row_count=1)

    def test_numeric_zero_identifiers_dates_and_invalid_values(self):
        source = example_row()
        source["Id"] = "0"
        source["Date début"] = date(2026, 1, 1)
        row = typed_row(source)
        self.assertEqual(row[-1], "0")
        self.assertEqual(row[2], date(2026, 1, 1))
        self.assertIsInstance(row[17], Decimal)
        for column, value in (
            ("Marge (€)", "NaN"),
            ("Année", "2026.1"),
            ("Date fin", "invalid"),
            ("Commentaires", "x" * 32768),
        ):
            with self.subTest(column=column), self.assertRaises(IncompleteJdd):
                typed_row({**source, column: value})

    def test_excel_limit_is_checked_before_iterating_or_creating_workbook(self):
        with mock.patch("reconciliation.corrected_jdd_excel.Workbook") as workbook:
            with self.assertRaises(IncompleteJdd):
                write_corrected_jdd(iter(()), row_count=MAX_DATA_ROWS + 1)
            workbook.assert_not_called()

    def test_interruption_and_count_change_never_return_partial_file(self):
        for rows, count in (([], 1), ([example_row()], 0)):
            with self.subTest(count=count), self.assertRaises(IncompleteJdd):
                write_corrected_jdd(rows, row_count=count)

        def interrupted():
            yield example_row()
            raise InterruptedError("interruption synthétique")

        with self.assertRaises(InterruptedError):
            write_corrected_jdd(interrupted(), row_count=2)

    def test_empty_workbook_has_headers_and_no_technical_columns(self):
        with write_corrected_jdd([], row_count=0) as output:
            workbook = load_workbook(output)
            self.assertEqual(workbook.active.max_row, 1)
            self.assertEqual(workbook.active.max_column, 31)
            workbook.close()

    def test_precision_still_incompatible_after_rounding_is_rejected(self):
        for amount in ("12345678901234.56", "1e999"):
            with self.subTest(amount=amount), self.assertRaisesMessage(IncompleteJdd, "Précision"):
                write_corrected_jdd(
                    [{**example_row(), "Total charges projet (€)": amount}],
                    row_count=1,
                )

    def test_monetary_rounding_numeric_cells_and_nonmonetary_precision(self):
        cases = (
            ("332.6705", "332.67"), ("125.123456789123456789", "125.12"),
            ("100.005", "100.01"), ("-100.005", "-100.01"),
            ("1700", "1700"), ("0", "0"), ("1e-999", "0"),
            (None, None), ("", None),
        )
        sources = [
            {**example_row(), **dict.fromkeys(MONETARY_COLUMNS, value),
             "Nb unités prévues": "1.12345678912345"}
            for value, _ in cases
        ]
        snapshots = [source.copy() for source in sources]
        with write_corrected_jdd(iter(sources), row_count=len(sources)) as output:
            workbook = load_workbook(output)
            sheet = workbook.active
            for index, (_, expected) in enumerate(cases, 2):
                for header in MONETARY_COLUMNS:
                    cell = sheet.cell(index, HEADERS.index(header) + 1)
                    self.assertEqual(cell.number_format, "0.00")
                    if expected is None:
                        self.assertIsNone(cell.value)
                    else:
                        self.assertEqual(Decimal(str(cell.value)), Decimal(expected))
                        self.assertEqual(cell.data_type, "n")
                self.assertEqual(sheet.cell(index, 25).value, 1.12345678912345)
            workbook.close()
        self.assertEqual(sources, snapshots)
        with self.assertRaisesMessage(IncompleteJdd, "Précision"):
            write_corrected_jdd(
                [{**example_row(), "Nb unités prévues": "1.123456789123456789"}], row_count=1
            )
