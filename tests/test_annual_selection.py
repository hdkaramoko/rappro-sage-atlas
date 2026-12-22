"""Recette courte de la cascade et de la capture descriptive normalisée."""

import hashlib
import json

import pandas as pd
import pytest

from reconciliation.annual_selection import document_year, select_annual
from reconciliation.loaders.atlas import load_atlas
from reconciliation_contract.jdd_source import RAW_COLUMN


def test_validated_identifier_formats_and_invalid_months():
    documents = pd.Series(["FAF0126041292", "FAF012604001292", "FAF0012604001292", "FAF0126001292"])
    years = document_year(documents)
    assert years.iloc[:3].tolist() == [2026, 2026, 2026]
    assert pd.isna(years.iloc[3])
    baps = pd.Series([prefix + "270601234" for prefix in ("BAPPJT", "BAPETR", "BAPAVA", "AVOPJT", "AVOETR")])
    assert document_year(baps, bap=True).tolist() == [2027] * 5


def test_cascade_priority_fallbacks_and_unchanged_fields():
    base = {"Année": 2025, "Statut BAP": "Comptabilisé", "Code projet": "P",
            "Total charges projet (€)": "188438.29", "N° BAP (SAGE)": "BAPPJT251206726"}
    changes = [
        {"Date comptable": "27/04/2026"},
        {"Date comptable": "invalide", "N° pièce SAGE": "FAF0126041292"},
        {"N° pièce SAGE": "FAF0126131292", "N° BAP (SAGE)": "BAPPJT260601234"},
        {"Statut BAP": "Envoyé SAGE", "Date comptable": "2025-01-01",
         "N° pièce SAGE": "FAF0125011292", "N° BAP (SAGE)": "BAPPJT260601234"},
        {"Année": 2026, "N° BAP (SAGE)": "invalide"},
        {"Date comptable": "2025-01-01", "N° pièce SAGE": "FAF0126041292"},
        {"Année": None, "N° BAP (SAGE)": None},
        {"N° pièce SAGE": "FAF0125011292", "N° BAP (SAGE)": "BAPPJT260601234"},
        {"Date comptable": "12:30", "N° BAP (SAGE)": "BAPPJT260601234"},
    ]
    frame = pd.DataFrame([{**base, **change, "Id": str(i)} for i, change in enumerate(changes)])
    before = frame.copy(deep=True)
    selected, criteria, trace, summary = select_annual(frame, 2026, sheet="Sheet1")
    assert selected.Id.tolist() == ["0", "1", "2", "3", "4", "8"]
    assert criteria.tolist() == ["date_comptable", "piece_sage", "bap_sage", "bap_sage", "annee_jdd", "bap_sage"]
    assert selected["Année"].eq(2026).all()
    assert len(trace) == 5
    assert summary["undetermined"] == 1
    pd.testing.assert_frame_equal(frame, before)
    pd.testing.assert_frame_equal(selected.drop(columns="Année"), before.loc[selected.index].drop(columns="Année"))
    other, *_ = select_annual(pd.DataFrame([{**base, "Date comptable": "2027-01-02"}]), 2027, sheet="Other")
    assert other["Année"].tolist() == [2027]


def test_loader_normalizes_before_capture_preserves_source_and_dedup(tmp_path):
    path = tmp_path / "atlas.xlsx"
    classic = {"Id": "C", "Code projet": "P", "Année": 2026, "Statut BAP": "Envoyé SAGE"}
    recovered = {"Id": "R", "Code projet": "P", "Année": 2025, "Statut BAP": "Comptabilisé",
                 "N° BAP (SAGE)": "BAPPJT260601234", "Total charges projet (€)": 20,
                 "Date comptable": None, "N° pièce SAGE": None}
    with pd.ExcelWriter(path) as writer:
        pd.DataFrame([classic, recovered]).to_excel(writer, sheet_name="Sheet1", index=False)
        pd.DataFrame([{**recovered, "Total charges projet (€)": 99}]).to_excel(writer, sheet_name="Sheet2", index=False)
    digest = hashlib.sha256(path.read_bytes()).digest()
    raw = load_atlas(path)
    csv = tmp_path / "atlas_normalisation_annee_2026.csv"
    selected = load_atlas(path, year=2026, normalization_output=csv)
    assert hashlib.sha256(path.read_bytes()).digest() == digest
    assert selected.Id.tolist() == ["C", "R"]
    assert selected.attrs["load_summary"]["duplicates_removed"] == 1
    assert len(selected.attrs["year_normalization_trace"]) == 1
    assert len(pd.read_csv(csv, sep=";")) == 1
    assert selected.iloc[0].to_dict() == raw.iloc[0].to_dict()
    normalized = selected.iloc[1]
    assert json.loads(normalized[RAW_COLUMN])["Année"] == {"type": "number", "value": "2026"}
    assert pd.isna(normalized["Date comptable"])
    assert pd.isna(normalized["N° pièce SAGE"])
    assert normalized["Total charges projet (€)"] == 20
    with pytest.raises(ValueError):
        select_annual(pd.DataFrame(), 999, sheet="test")
