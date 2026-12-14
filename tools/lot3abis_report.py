"""Comparaison hors ligne des faits restitués et des tailles physiques A/B."""

import json
from pathlib import Path

from tools.lot1_import_report import difference_paths
from tools.lot1bis_compare import natural_profile, secondary

ROOT = Path(__file__).resolve().parents[1]
WORK = ROOT / ".work_app/lot3abis"
HISTORY = {
    "reconciliation.HistoryEvidence",
    "reconciliation.HistorySource",
    "reconciliation.HistoryCoverage",
}
JOURNALS = {
    "reconciliation.CampaignAction",
    "reconciliation.ReviewEvent",
    "reconciliation.SalaryEvent",
}
INVENTORY = {"reconciliation.CampaignInventory", "reconciliation.CampaignSageEntry"}
PROFILES = {"auto": "paired-auto", "mixed": "mixed-final-mixed"}


def load(path):
    return json.loads(path.read_text(encoding="utf-8"))


def write(path, data):
    path.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")


def total(row, scope=None):
    return sum(
        value["total"]
        for key, value in row["relations"].items()
        if scope is None or key in scope
    )


def business(objects):
    return {
        model: [
            {k: v for k, v in row.items() if k != "historical_context"} for row in rows
        ]
        for model, rows in objects.items()
        if model not in HISTORY
    }


def comparison(left, right):
    a, b = load(left / "raw-snapshots.json"), load(right / "raw-snapshots.json")
    results = {}
    for test in sorted(a.keys() & b.keys()):
        old, new = business(a[test]), business(b[test])
        results[test] = {
            "raw_differences": difference_paths(old, new),
            "business_differences": difference_paths(secondary(old), secondary(new)),
            "profile_differences": difference_paths(
                natural_profile(old), natural_profile(new)
            ),
        }
    for path in left.glob("*.json"):
        if (
            "-business-" in path.name
            or "-sources-" in path.name
            or path.stem
            in (
                "duplicate-carry",
                "duplicate-return",
                "return-business",
                "odg-business",
                "mixed-format-business",
                "mixed-format-sources",
            )
        ):
            results[path.stem] = {
                "exact_differences": difference_paths(
                    load(path), load(right / path.name)
                )
            }
    return results


def profile(name, stem):
    left, right = WORK / f"{stem}-A", WORK / f"{stem}-B"
    a, b = load(left / f"{name}-physical.json"), load(right / f"{name}-physical.json")
    rows = []
    previous_queries = {"A": 0, "B": 0}
    previous_sql = {"A": 0.0, "B": 0.0}
    for old, new in zip(a, b, strict=True):
        if old["phase"] != new["phase"]:
            raise ValueError("Phases non appariées")
        phase = {
            "phase": old["phase"],
            "gain_bytes": total(old) - total(new),
            "gain_percent_all_reconciliation": 100
            * (total(old) - total(new))
            / total(old),
            "gain_percent_history_tables": 100
            * (total(old, HISTORY) - total(new, HISTORY))
            / max(1, total(old, HISTORY)),
        }
        for variant, data in (("A", old), ("B", new)):
            phase[variant] = {
                "all_reconciliation_bytes": total(data),
                "history_tables_bytes": total(data, HISTORY),
                "journals_bytes": total(data, JOURNALS),
                "inventory_bytes": total(data, INVENTORY),
                "duration_seconds": data["duration"],
                "queries": data["queries"] - previous_queries[variant],
                "sql_seconds": data["sql_seconds"] - previous_sql[variant],
                "rss_bytes": data["rss_bytes"],
                "peak_rss_bytes": data["peak_rss_bytes"],
                "references": data["references"],
                "distinct_referenced": data["distinct_referenced"],
                "reuse_percent": 100
                * (1 - data["distinct_referenced"] / max(1, data["references"]))
                if data["references"]
                else 0,
                "proof_formats": data["proof_formats"],
                "auto_states": data["validated_auto"],
                "events": data["review_events"],
                "actions": data["actions"],
                "relations": data["relations"],
            }
            previous_queries[variant] = data["queries"]
            previous_sql[variant] = data["sql_seconds"]
        rows.append(phase)
    index = {row["phase"]: row for row in rows}
    count = 192 if name == "auto" else 256
    slopes = {
        variant: (
            index["campaign_4"][variant]["history_tables_bytes"]
            + index["campaign_4"][variant]["journals_bytes"]
            - index["campaign_2"][variant]["history_tables_bytes"]
            - index["campaign_2"][variant]["journals_bytes"]
        )
        / 2
        for variant in ("A", "B")
    }
    scenarios = []
    for n in (1, 4, 12):
        scenario = {"campaigns": n}
        for variant in ("A", "B"):
            growth = (
                index["campaign_4"][variant]["all_reconciliation_bytes"]
                - index["campaign_2"][variant]["all_reconciliation_bytes"]
            ) / 2
            initial = index["campaign_1"][variant]["all_reconciliation_bytes"]
            inventory = (
                index["campaign_4"][variant]["inventory_bytes"]
                - index["empty"][variant]["inventory_bytes"]
            ) / 4
            current = initial + (n - 1) * growth
            reduced = current - (n - 1) * inventory
            scenario[variant] = {
                "current_retention_bytes": current,
                "future_compact_hypothesis_bytes": reduced,
                "peak_N_N1_bytes": reduced + growth,
                "peak_with_consumer_bytes": reduced + growth + inventory,
            }
        scenarios.append(scenario)
    budget = load(WORK / "budget.json")
    return {
        "profile": name,
        "atlas_distinct": count,
        "phases": rows,
        "marginal_history_bytes_per_campaign_after_bootstrap": slopes,
        "marginal_history_bytes_per_unchanged_AUTO_key": {
            variant: value / count for variant, value in slopes.items()
        }
        if name == "auto"
        else None,
        "comparisons": comparison(left, right),
        "scenarios": scenarios,
        "budget_spent_including_container_allowance_seconds": budget["spent_seconds"]
        + budget["container_allowance_seconds"],
    }


def main():
    import argparse

    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--auto-stem", default=PROFILES["auto"])
    parser.add_argument("--mixed-stem", default=PROFILES["mixed"])
    parser.add_argument("--reference-tests", default="reference-A")
    parser.add_argument("--candidate-tests", default="candidate-2-B")
    args = parser.parse_args()
    results = {
        "auto": profile("auto", args.auto_stem),
        "mixed": profile("mixed", args.mixed_stem),
    }
    results["regression_tests"] = comparison(
        WORK / args.reference_tests, WORK / args.candidate_tests
    )
    results["future_JDD_B"] = {
        "per_full_campaign_Mo": 283,
        "atlas_reference_rows": 405338,
        "no_purge_1_4_12_campaigns_Mo": [283, 1132, 3396],
        "reduced_steady_Mo": 283,
        "peak_N_N1_Mo": 566,
        "peak_with_extra_consumer_Mo": 849,
        "implemented": False,
    }
    results["limits"] = [
        "tailles physiques, TOAST déjà inclus dans pg_table_size",
        "projections linéaires conditionnelles, aucun espace libéré",
        "socle cible, autres applications et pics WAL inconnus ; aucune capacité 4/5 Go garantie",
    ]
    write(ROOT / "docs/lot_3a_bis_mesures.json", results)
    failed = []
    for name in PROFILES:
        for test, data in results[name]["comparisons"].items():
            if (
                data.get("business_differences")
                or data.get("profile_differences")
                or data.get("exact_differences")
            ):
                failed.append((name, test, data))
    for test, data in results["regression_tests"].items():
        if (
            data.get("business_differences")
            or data.get("profile_differences")
            or data.get("exact_differences")
        ):
            failed.append(("regression", test, data))
    write(WORK / "unexplained-differences.json", failed)
    print(
        json.dumps(
            {
                name: {
                    "final_gain_bytes": results[name]["phases"][-1]["gain_bytes"],
                    "marginal_history": results[name][
                        "marginal_history_bytes_per_campaign_after_bootstrap"
                    ],
                }
                for name in PROFILES
            },
            indent=2,
        )
    )
    print(f"Écarts métier : {len(failed)}")
    if failed:
        raise SystemExit(1)


if __name__ == "__main__":
    main()
