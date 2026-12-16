"""Comparaison hors ligne des captures du lot 2, sans réécriture des preuves."""

import argparse
import copy
import json
from pathlib import Path

from tools.lot1_import_report import difference_paths
from tools.lot1bis_compare import natural_profile, secondary


def load(path):
    return json.loads(path.read_text(encoding="utf-8"))


def existing_state(data):
    return {
        label: [
            {k: v for k, v in row.items() if k != "historical_context"} for row in rows
        ]
        for label, rows in data.items()
        if not label.startswith("reconciliation.History")
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("reference", type=Path)
    parser.add_argument("candidate", type=Path)
    args = parser.parse_args()
    before = load(args.reference / "raw-snapshots.json")
    after = load(args.candidate / "raw-snapshots.json")
    result = {"business": {}, "individual_state": {}, "logical_storage_utf8_bytes": {}}
    for name in (
        "return-business",
        "odg-business",
        "partial-business",
        "salary-business",
    ):
        left, right = (
            load(args.reference / f"{name}.json"),
            load(args.candidate / f"{name}.json"),
        )
        raw = difference_paths(left, right)
        if name == "salary-business":
            # Seul l'identifiant de transport de l'aperçu varie. Son contenu
            # complet est comparé dans individual_state, sans le contexte ajouté.
            left, right = copy.deepcopy(left), copy.deepcopy(right)
            for rows in (left, right):
                for row in rows:
                    if "preview" in row["data"]:
                        row["data"]["preview"] = "<technical-preview-uuid>"
        result["business"][name] = {
            "raw_differences": raw,
            "differences": difference_paths(left, right),
        }
    for name, state in after.items():
        # Ces deux cas candidat exécutent volontairement des actes absents de
        # l'ancienne version : suppression d'auteur et reprise explicite héritée.
        if "test_action_zero_" in name or "test_legacy_backfill_" in name:
            continue
        old, new = existing_state(before[name]), existing_state(state)
        result["individual_state"][name] = {
            "raw_differences": difference_paths(old, new),
            "secondary_differences": difference_paths(secondary(old), secondary(new)),
            "business_profile_differences": difference_paths(
                natural_profile(old), natural_profile(new)
            ),
        }
        # Le scénario candidat de rollback consomme des séquences PostgreSQL
        # supplémentaires. Comparer les lignes dans leur ordre capturé, avec
        # tous leurs autres champs, sans retrier ni effacer dates/signatures.
        comparable_old, comparable_new = copy.deepcopy(old), copy.deepcopy(new)
        for data in (comparable_old, comparable_new):
            for label in (
                "reconciliation.AccountingGroup",
                "reconciliation.CampaignAction",
            ):
                for row in data.get(label, []):
                    row.pop("id", None)
        result["individual_state"][name]["identity_except_sequence_differences"] = (
            difference_paths(secondary(comparable_old), secondary(comparable_new))
        )
        sizes = {"events": 0, "proofs": 0, "sources": 0, "coverage": 0}
        for label, rows in state.items():
            if label.endswith("HistoryEvidence"):
                values, kind = [row["payload"] for row in rows], "proofs"
            elif label.endswith("HistorySource"):
                values, kind = [row["payload"] for row in rows], "sources"
            elif label.endswith("HistoryCoverage"):
                values, kind = rows, "coverage"
            else:
                values, kind = (
                    [
                        row["historical_context"]
                        for row in rows
                        if row.get("historical_context")
                    ],
                    "events",
                )
            sizes[kind] += sum(
                len(json.dumps(value, ensure_ascii=False).encode("utf-8"))
                for value in values
            )
        result["logical_storage_utf8_bytes"][name] = sizes
    output = args.candidate / "comparison.json"
    output.write_text(
        json.dumps(result, ensure_ascii=False, indent=2), encoding="utf-8"
    )
    print(output)
    print(
        json.dumps(
            {
                "business": {
                    key: value["differences"]
                    for key, value in result["business"].items()
                },
                "individual_state": {
                    key: value["secondary_differences"]
                    for key, value in result["individual_state"].items()
                },
            },
            ensure_ascii=False,
            indent=2,
        )
    )
    if any(value["differences"] for value in result["business"].values()):
        raise SystemExit(1)
    if any(
        value["identity_except_sequence_differences"]
        or value["business_profile_differences"]
        for value in result["individual_state"].values()
    ):
        raise SystemExit(1)


if __name__ == "__main__":
    main()
