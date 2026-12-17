"""Excel and JSONL contract acceptance without business data."""

import json

import pytest
from openpyxl import Workbook

from examples.matrix_fixture import generate
from reconciliation.loaders.common import LoaderError
from reconciliation.main import main
from reconciliation.matrix import read_matrix, report_matrix
from reconciliation_contract.matrix import (
    POLICY,
    load_header,
    normalize_code,
    validate_matrix,
)


def workbook(path, rows):
    book = Workbook()
    for row in rows:
        book.active.append(row)
    book.save(path)
    book.close()
    return path


def test_synthetic_generation_complete_list_and_financial_counts(tmp_path, caplog):
    output = generate(tmp_path)
    records = [
        json.loads(line) for line in output.read_text(encoding="utf-8").splitlines()
    ]
    assert validate_matrix(records[0]) == ["P01", "P03", "P99"]
    assert records[-1]["inventory_count"] == 2
    assert records[-1]["sage_inventory_count"] == 2
    assert "dupliqués" in caplog.text and "P99" in caplog.text
    assert all("est_matrice" not in str(row) for row in records[1:])
    assert not any(
        row.get("atlas", {}).get("Code projet") == "P99"
        for row in records
        if row.get("type") == "inventory"
    )


def test_initial_zero_and_source_normalization(tmp_path):
    path = workbook(
        tmp_path / "matrix.xlsx",
        [["Code projet"], [" 001ab "], ["001AB"], [None], [" "]],
    )
    assert read_matrix(path) == ["001AB"]
    assert normalize_code("\u00a0001ab\u202f") == "001AB"
    book = Workbook()
    book.active.append(["Code projet"])
    book.active.append([1])
    book.active["A2"].number_format = "000"
    book.save(path)
    book.close()
    assert read_matrix(path) == ["001"]


@pytest.mark.parametrize(
    "rows",
    [
        [],
        [["Other"], ["P"]],
        [["Code projet", "Code projet"], ["P", "Q"]],
        [["Code projet"]],
        [["Code projet"], ["=1+1"]],
    ],
)
def test_invalid_excel_is_never_an_empty_list(tmp_path, rows):
    path = workbook(tmp_path / "invalid.xlsx", rows)
    with pytest.raises(LoaderError, match="Fournir"):
        read_matrix(path)


def test_missing_sheet_file_and_no_matches(tmp_path, caplog):
    path = workbook(tmp_path / "matrix.xlsx", [["Code projet"], ["P99"]])
    for missing, options in [
        (tmp_path / "absent.xlsx", {}),
        (path, {"sheet": "Absent"}),
    ]:
        with pytest.raises(LoaderError):
            read_matrix(missing, **options)
    import pandas as pd

    report_matrix(
        ["P99"],
        pd.DataFrame({"project_code": ["P"]}),
        pd.DataFrame({"project_code": ["Q"]}),
    )
    assert "AUCUN" in caplog.text


@pytest.mark.parametrize(
    "data", [None, [], ["P", "P"], ["p"], ["P", "A"], [False], [["P"]]]
)
def test_new_header_requires_valid_complete_unique_list(data):
    with pytest.raises(ValueError):
        validate_matrix(
            {"schema_version": 3, "matrix_policy": POLICY, "matrix_projects": data}
        )
    assert validate_matrix({"schema_version": 3}) is None


def test_duplicate_declaration_rejected():
    with pytest.raises(ValueError, match="dupliquée"):
        load_header('{"matrix_projects":["P"],"matrix_projects":["Q"]}')


def test_missing_excel_preserves_existing_jsonl(tmp_path):
    output = tmp_path / "existing.jsonl"
    output.write_text("previous", encoding="utf-8")
    assert (
        main(
            [
                "--atlas",
                "absent.xlsx",
                "--sage",
                "absent.csv",
                "--review-output",
                str(output),
                "--matrix-projects",
                str(tmp_path / "absent.xlsx"),
            ]
        )
        == 1
    )
    assert output.read_text() == "previous"
