"""Comparaison exacte des faits de recette, hors seul champ additif 0035."""

import copy
import json
from pathlib import Path

WORK = Path(__file__).resolve().parents[1] / ".work_app/lot3b"


def read(folder, name):
    return json.loads((WORK / folder / (name + ".json")).read_text(encoding="utf-8"))


def main():
    reference = read("final-reference-A", "raw-snapshots")
    candidate = read("final-verified-B", "raw-snapshots")
    candidate_business = copy.deepcopy(candidate)
    for tables in candidate_business.values():
        for row in tables.get("reconciliation.HistoryCoverage", []):
            row.pop("observation_manifest", None)
    differences = {
        test: [
            table
            for table in set(reference[test]) | set(candidate_business[test])
            if reference[test].get(table) != candidate_business[test].get(table)
        ]
        for test in reference
    }
    raw_event_differences = []
    for test in reference:
        old = reference[test].get("reconciliation.CampaignAction", [])
        new = candidate_business[test].get("reconciliation.CampaignAction", [])
        for left, right in zip(old, new, strict=True):
            fields = {
                key: [left.get(key), right.get(key)]
                for key in set(left) | set(right)
                if left.get(key) != right.get(key)
            }
            if fields:
                raw_event_differences.append(
                    {"test": test, "id": left["id"], "fields": fields}
                )
    facts = {
        name: read("final-reference-A", name) == read("final-verified-B", name)
        for name in ("historical-readers", "return-business", "odg-business")
    }
    result = {
        "raw_differences_excluding_additive_manifest": differences,
        "raw_event_differences": raw_event_differences,
        "facts_equal": facts,
        "removed_rows": 0,
        "restoration": read("final-B", "restoration"),
    }
    (WORK / "comparison.json").write_text(
        json.dumps(result, indent=2), encoding="utf-8"
    )
    print(json.dumps(result, indent=2))
    unexpected_tables = any(
        set(tables) - {"reconciliation.CampaignAction"}
        for tables in differences.values()
    )
    unexpected_events = any(
        set(item["fields"]) != {"request_id"} for item in raw_event_differences
    )
    if unexpected_tables or unexpected_events or not all(facts.values()):
        raise SystemExit(1)


if __name__ == "__main__":
    main()
