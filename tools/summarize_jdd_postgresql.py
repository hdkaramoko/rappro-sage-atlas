"""Calcule des projections conditionnelles depuis les seules mesures agrégées."""

import argparse
import json
import math
import statistics
from pathlib import Path


def summarize(results):
    n = results["reference"]["atlas_present_rows"]
    size = max(row["rows"] for row in results["measurements"])
    measurements = [row for row in results["measurements"] if row["rows"] == size]
    timings = [row for row in results["timings"] if row["rows"] == size]
    summary = {"atlas_rows_per_campaign": n, "sample_size": size, "variants": {}}
    for variant in "ABC":
        rows = [row for row in measurements if row["variant"] == variant]
        times = [row for row in timings if row["variant"] == variant]
        bpr = statistics.median(row["net_bytes_per_row"] for row in rows)
        durations = [row["insert_commit_seconds"] for row in times]
        summary["variants"][variant] = {
            "physical_bytes_per_row": bpr,
            "inventory_campaign_MB_extrapolated": bpr * n / 1e6,
            "insert_seconds_10000_median": statistics.median(durations),
            "insert_seconds_10000_min_max": [min(durations), max(durations)],
            "prepare_seconds_median": statistics.median(row["prepare_seconds"] for row in times),
            "rows_per_second_median": statistics.median(row["insert_rows_per_second"] for row in times),
        }
    baseline = summary["variants"]["A"]
    for variant in "BC":
        row = summary["variants"][variant]
        delta = row["physical_bytes_per_row"] - baseline["physical_bytes_per_row"]
        row["extra_physical_bytes_per_row"] = delta
        row["extra_physical_percent_vs_A"] = delta / baseline["physical_bytes_per_row"] * 100
        row["extra_campaign_MB"] = delta * n / 1e6
        row["insert_extra_seconds_campaign_median"] = (
            row["insert_seconds_10000_median"] - baseline["insert_seconds_10000_median"]
        ) / size * n
        paired = []
        for repeat in (1, 2, 3):
            a = next(t for t in timings if t["variant"] == "A" and t["repeat"] == repeat)
            v = next(t for t in timings if t["variant"] == variant and t["repeat"] == repeat)
            paired.append((v["insert_commit_seconds"] - a["insert_commit_seconds"]) / size * n)
        row["insert_extra_seconds_campaign_paired_min_max"] = [min(paired), max(paired)]
    b, c = summary["variants"]["B"], summary["variants"]["C"]
    summary["saving_B_vs_C"] = {
        "bytes_per_row": c["physical_bytes_per_row"] - b["physical_bytes_per_row"],
        "campaign_MB": c["inventory_campaign_MB_extrapolated"] - b["inventory_campaign_MB_extrapolated"],
        "percent_total_inventory_C": (1 - b["physical_bytes_per_row"] / c["physical_bytes_per_row"]) * 100,
        "percent_JDD_overhead_C": (1 - b["extra_campaign_MB"] / c["extra_campaign_MB"]) * 100,
    }
    summary["weeks"] = []
    # S=1 Go, croissance de référence=0,8 Go/campagne, excédent temporaire P=0,25 Go.
    # Hypothèses illustratives, jamais une occupation mesurée sur Clever Cloud.
    for weeks in (1, 4, 8, 12):
        row = {"new_weekly_campaigns": weeks, "scenario_base_GB": 1,
               "normal_growth_GB_per_campaign": .8, "temporary_excess_GB": .25}
        for variant in "ABC":
            delta = summary["variants"][variant].get("extra_campaign_MB", 0) / 1000
            row[variant] = {"JDD_extra_MB": delta * 1000 * weeks,
                            "final_database_GB": 1 + weeks * (.8 + delta),
                            "peak_database_GB": 1.25 + weeks * (.8 + delta)}
        summary["weeks"].append(row)
    summary["capacity_scenarios"] = []
    for occupied, normal, temporary in ((1, .8, .25), (2, 1.2, .5)):
        scenario = {"existing_GB": occupied, "normal_growth_GB": normal,
                    "temporary_excess_GB": temporary}
        for variant in "ABC":
            delta = summary["variants"][variant].get("extra_campaign_MB", 0) / 1000
            scenario[variant] = {
                str(limit): max(0, math.floor((limit - occupied - temporary) / (normal + delta)))
                for limit in (4, 5)
            }
        summary["capacity_scenarios"].append(scenario)
    return summary


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("results", type=Path)
    parser.add_argument("--output", type=Path)
    parser.add_argument("--evidence-output", type=Path)
    args = parser.parse_args()
    results = json.loads(args.results.read_text(encoding="utf-8"))
    summary = summarize(results)
    text = json.dumps(summary, ensure_ascii=False, indent=2)
    if args.output:
        args.output.write_text(text, encoding="utf-8")
    if args.evidence_output:
        budget = json.loads(args.results.with_name("budget.json").read_text(encoding="utf-8"))
        evidence = {"measurements": results, "budget": budget, "extrapolations": summary}
        args.evidence_output.write_text(
            json.dumps(evidence, ensure_ascii=False, indent=2), encoding="utf-8"
        )
    print(text)


if __name__ == "__main__":
    main()
