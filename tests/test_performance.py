"""Recette courte : métadonnées, traçabilité, logs et générateur paresseux."""

import hashlib
import importlib
import json
import logging

import pandas as pd

from reconciliation.matching import match_reconciliations
from reconciliation.performance import PerformanceRun, Phase
from reconciliation.transformations.matching import prepare_matching
from reconciliation_contract.jdd_source import RAW_COLUMN
from tests.matching_helpers import frames


def test_direct_projection_never_copies_detailed_trace_or_mutates_caller():
    class NoDeepcopy:
        def __deepcopy__(self, memo):
            raise AssertionError("La trace détaillée ne doit jamais être recopiée")

    atlas, _ = frames()
    marker = NoDeepcopy()
    atlas.attrs.update(year_normalization_trace=marker, load_summary={"rows_final": 1})
    prepared = prepare_matching(atlas, "ATLAS")
    assert "year_normalization_trace" not in prepared.attrs
    assert prepared.attrs["load_summary"] == {"rows_final": 1}
    assert atlas.attrs["year_normalization_trace"] is marker
    prepared.loc[0, "project_code"] = "OTHER"
    assert atlas.loc[0, "project_code"] == "P"


def test_cli_preserves_csv_capture_and_source_without_forwarding_trace(tmp_path, monkeypatch):
    cli = importlib.import_module("reconciliation.main")
    source = tmp_path / "atlas.xlsx"
    pd.DataFrame([{"Id": "R", "Code projet": "P", "Année": 2025,
        "Statut BAP": "Comptabilisé", "Date comptable": "01/02/2026",
        "N° pièce SAGE": "FAF0126020001", "N° BAP (SAGE)": "BAPPJT251200001",
        "Total charges projet (€)": 60, "Total charges SAGE (€)": 60}]).to_excel(source, index=False)
    sage = tmp_path / "sage.csv"
    pd.DataFrame([{"Projet": "P", "Numéro pièce": "FAF0126020001", "Date comptable": "01/02/2026",
                  "Charges (Dépenses)": 60}]).to_csv(sage, sep=";", index=False)
    matrix = tmp_path / "matrix.xlsx"
    pd.DataFrame({"Code projet": ["P"]}).to_excel(matrix, index=False)
    before = hashlib.sha256(source.read_bytes()).digest()
    received = []

    def checked(atlas, sage, **kwargs):
        assert "year_normalization_trace" not in atlas.attrs
        assert atlas.attrs["annual_selection_summary"]["normalized"] == 1
        assert atlas.attrs["annual_selection_summary"]["normalization_csv"]
        assert atlas.attrs["load_summary"]["fiscal_year"] == 2026
        assert json.loads(atlas.iloc[0][RAW_COLUMN])["Année"] == {"type": "number", "value": "2026"}
        received.append(True)
        return match_reconciliations(atlas, sage, **kwargs)

    monkeypatch.setattr(cli, "match_reconciliations", checked)
    assert cli.main(["--atlas", str(source), "--sage", str(sage), "--year", "2026",
                     "--matrix-projects", str(matrix), "--review-output", str(tmp_path / "campaign.jsonl")]) == 0
    trace = pd.read_csv(tmp_path / "atlas_normalisation_annee_2026.csv", sep=";")
    assert received == [True]
    assert trace["ID Atlas"].tolist() == ["R"]
    assert trace["Année JDD originale"].tolist() == [2025]
    assert trace["Année normalisée"].tolist() == [2026]
    assert trace["Numéro de pièce SAGE"].tolist() == ["FAF0126020001"]
    assert hashlib.sha256(source.read_bytes()).digest() == before


def test_progress_is_throttled_and_durations_are_measured(monkeypatch, caplog):
    clock = [0.0]
    monkeypatch.setattr("reconciliation.performance.perf_counter", lambda: clock[0])
    caplog.set_level(logging.INFO)
    with PerformanceRun() as run:
        phase = Phase("Longue boucle", total=10, unit="groupes")
        for time, count in [(14.9, 1), (15, 2), (20, 3), (29.9, 4), (30, 5)]:
            clock[0] = time
            phase.tick(count)
        clock[0] = 31
        phase.finish(10)
        assert run.durations[(1, "Longue boucle")] == 31
    progress = [message for message in caplog.messages if "%" in message]
    assert len(progress) == 2
    assert "2/10 groupes (20.0 %)" in progress[0]
    assert "5/10 groupes (50.0 %)" in progress[1]
    assert any("Bilan des performances" in message for message in caplog.messages)
    assert any("Durée totale : 31.000 s" in message for message in caplog.messages)
    unknown = Phase("Total inconnu")
    clock[0] = 46
    unknown.tick(3)
    assert "Total inconnu : 3 lignes, durée 15.000 s" in caplog.messages

    visited = []
    def values():
        visited.append(True)
        yield "row"
    observed = unknown.observe(values())
    assert visited == []
    assert list(observed) == ["row"]


def test_controls_measure_consumption_not_generator_creation(monkeypatch, caplog):
    import reconciliation.multiples as multiples

    clock = [0.0]
    monkeypatch.setattr("reconciliation.performance.perf_counter", lambda: clock[0])
    caplog.set_level(logging.INFO)
    atlas, sage = frames()
    original = multiples.inventory_rows

    def rows(frame):
        for row in original(frame):
            clock[0] += 5
            yield row

    monkeypatch.setattr(multiples, "inventory_rows", rows)
    result = pd.DataFrame(columns=["candidate_ids"])
    result.attrs["sage_candidates"] = []
    with PerformanceRun() as run:
        controls = multiples.build_controls(atlas, sage, result)
        assert not any("Construction des index" in message for message in caplog.messages)
        clock[0] = 10
        list(controls)
        assert run.durations[(2, "Construction des index de contrôles multiples")] == 5
