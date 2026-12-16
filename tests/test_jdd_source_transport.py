"""Disponibilité et conflits sur la mini-chaîne moteur réelle, sans base."""

import json

import pytest

from reconciliation_contract.jdd_source import (
    FIELD,
    POLICY,
    inventory_projection,
    manifest,
    read_source,
    validate_complement,
)
from tools.lot4a_fixtures import generate


def test_complement_accepts_legacy_date_text_without_changing_jsonl():
    data = {"project_code": "SYNTH", "fiscal_year": 2026, "source_id": "synthetic"}
    value = {
        "version": POLICY,
        "identity": ["SYNTH", 2026, "synthetic"],
        "values": {"Date fin": {"type": "text", "value": "2263-01-01"}},
    }
    before = json.dumps(value, ensure_ascii=False)
    availability = manifest(["Code projet", "Année", "Id", "Date fin"])

    assert validate_complement(value, data, availability) is value
    assert json.dumps(value, ensure_ascii=False) == before


def test_complement_rejects_text_reinterpreted_as_number():
    data = {"project_code": "SYNTH", "fiscal_year": 2026, "source_id": "synthetic"}
    value = {
        "version": POLICY,
        "identity": ["SYNTH", 2026, "synthetic"],
        "values": {"Nb unités prévues": {"type": "text", "value": "2"}},
    }
    availability = manifest(["Code projet", "Année", "Id", "Nb unités prévues"])

    with pytest.raises(ValueError, match="Type descriptif incohérent.*type reçu='text'.*type réencodé='number'"):
        validate_complement(value, data, availability)


def test_unavailable_column_is_not_a_known_blank(tmp_path):
    path, _ = generate(tmp_path, omitted=("Commentaires",))
    records = [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines()]
    header = records[0]
    assert header[FIELD]["unavailable"] == ["Commentaires"]
    row = next(r for r in records if r.get("type") == "inventory")
    values, missing = read_source(inventory_projection(row["atlas"]), row[FIELD], header)
    assert missing == ("Commentaires",)
    assert "Commentaires" not in values
    assert values["Date fin"] is None
    assert values["Montant refacturable (€)"] == 0


def test_upstream_conflict_keeps_engine_deduplication_but_blocks_future_export(tmp_path):
    path, _ = generate(tmp_path, conflicting=True)
    records = [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines()]
    header = records[0]
    rows = [r for r in records if r.get("type") == "inventory"]
    assert len(rows) == 1
    assert header[FIELD]["identity_conflicts"] == 1
    assert header[FIELD]["conflict_scope"] == "unknown"
    with pytest.raises(ValueError, match="périmètre inconnu"):
        read_source(inventory_projection(rows[0]["atlas"]), rows[0][FIELD], header)


def test_native_identity_type_conflict_does_not_change_engine_diagnostics(tmp_path):
    from openpyxl import Workbook

    from reconciliation.loaders.atlas import load_atlas

    workbook = Workbook()
    workbook.active.append(["Code projet", "Année", "Id"])
    workbook.active.append(["P", 2026, "2"])
    workbook.active.append(["P", 2026, 2])
    path = tmp_path / "typed_ids.xlsx"
    workbook.save(path)
    atlas = load_atlas(path)
    assert atlas["Id"].tolist() == ["2"]
    assert atlas.attrs["load_summary"]["conflicting_ids"] == 0
    assert atlas.attrs["load_summary"]["technical_duplicates_removed"] == 1
    assert atlas.attrs["jdd_identity_conflicts"] == 1
