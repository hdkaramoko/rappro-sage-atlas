"""Comparaison des faits du parcours N+2, sans normaliser les dates ou montants."""

import argparse
import json
from pathlib import Path

WORK = Path(__file__).resolve().parents[1] / ".work_app/lot3c"


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--reference", default="reference-two-A")
    parser.add_argument("--candidate", default="candidate-two-B")
    args = parser.parse_args()
    reference_folder = (WORK / args.reference).resolve()
    candidate_folder = (WORK / args.candidate).resolve()
    if not all(
        folder.is_relative_to(WORK.resolve())
        for folder in (reference_folder, candidate_folder)
    ):
        raise ValueError("Captures hors du dossier de recette")
    reference = json.loads(
        (reference_folder / "journey.json").read_text(encoding="utf-8")
    )
    candidate = json.loads(
        (candidate_folder / "journey.json").read_text(encoding="utf-8")
    )
    differences = {
        key: {"reference": reference.get(key), "candidate": candidate.get(key)}
        for key in set(reference) | set(candidate)
        if key != "removed" and reference.get(key) != candidate.get(key)
    }
    result = {
        "facts_equal": not differences,
        "raw_differences": differences,
        "reference_removed": reference["removed"],
        "candidate_removed": candidate["removed"],
        "initial_inventory_counts": candidate["old_counts"],
    }
    label = (
        "tools.lot3c_cases.ReductionJourney.test_committed_reduction_history_n2_restore"
    )
    raw_a = json.loads(
        (reference_folder / "raw-snapshots.json").read_text(encoding="utf-8")
    )[label]
    raw_b = json.loads(
        (candidate_folder / "raw-snapshots.json").read_text(encoding="utf-8")
    )[label]
    operation = raw_b["reconciliation.CampaignReduction"][0]
    result["operation_state"] = operation["state"]
    result["committed_batches"] = len(raw_b["reconciliation.ReductionBatch"])
    result["transport_differences"] = []
    result["unexpected_reconciliation_differences"] = []
    for table in sorted(set(raw_a) | set(raw_b)):
        if not table.startswith("reconciliation.") or table in (
            "reconciliation.CampaignReduction",
            "reconciliation.ReductionBatch",
        ):
            continue

        def keyed(rows):
            return {
                str(row.get("id", row.get("key", row.get("campaign_id")))): dict(row)
                for row in rows
            }

        left, right = keyed(raw_a.get(table, [])), keyed(raw_b.get(table, []))
        missing = set(left) - set(right)
        if table in (
            "reconciliation.CampaignInventory",
            "reconciliation.CampaignSageEntry",
        ):
            name = "reconciliation_" + table.split(".")[1].lower()
            if missing != {str(pk) for pk in operation["completed"].get(name, [])}:
                result["unexpected_reconciliation_differences"].append(
                    {"table": table, "missing": sorted(missing)}
                )
        elif missing:
            result["unexpected_reconciliation_differences"].append(
                {"table": table, "missing": sorted(missing)}
            )
        if set(right) - set(left):
            result["unexpected_reconciliation_differences"].append(
                {"table": table, "extra": sorted(set(right) - set(left))}
            )
        for pk in set(left) & set(right):
            if table == "reconciliation.Campaign":
                state = right[pk].pop("inventory_state")
                if state != (
                    "REDUCED" if int(pk) == operation["campaign_id"] else "FULL"
                ):
                    result["unexpected_reconciliation_differences"].append(
                        {"table": table, "state": state}
                    )
            fields = {
                field: [left[pk].get(field), right[pk].get(field)]
                for field in set(left[pk]) | set(right[pk])
                if left[pk].get(field) != right[pk].get(field)
            }
            if (
                fields
                and table == "reconciliation.CampaignAction"
                and set(fields) == {"request_id"}
            ):
                result["transport_differences"].append({"id": pk, "fields": fields})
            elif fields:
                result["unexpected_reconciliation_differences"].append(
                    {"table": table, "id": pk, "fields": fields}
                )
    result["facts_equal"] = (
        result["facts_equal"] and not result["unexpected_reconciliation_differences"]
    )
    (WORK / "comparison.json").write_text(
        json.dumps(result, indent=2, ensure_ascii=False), encoding="utf-8"
    )
    print(
        json.dumps(
            {key: value for key, value in result.items() if key != "raw_differences"}
        )
    )
    if not result["facts_equal"]:
        raise SystemExit(1)


if __name__ == "__main__":
    main()
