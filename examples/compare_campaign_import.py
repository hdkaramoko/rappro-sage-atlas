"""Compare worker benchmark reports, enforce business equivalence, print medians."""

import argparse
import glob
import json
from pathlib import Path
from statistics import median


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--before", required=True, help="Glob of baseline JSON reports")
    parser.add_argument("--after", required=True, help="Glob of optimized JSON reports")
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    before = [
        json.loads(Path(p).read_text(encoding="utf-8")) for p in sorted(glob.glob(args.before))
    ]
    after = [json.loads(Path(p).read_text(encoding="utf-8")) for p in sorted(glob.glob(args.after))]
    if not before or len(before) != len(after):
        parser.error("The same nonzero number of before/after reports is required")
    if any(not report.get("complete", True) for report in before + after):
        parser.error("A benchmark report is incomplete")
    differences = []
    for index, (old, new) in enumerate(zip(before, after, strict=True)):
        if (old["source_sha256"], old["pg_version"]) != (new["source_sha256"], new["pg_version"]):
            differences.append([index, "input_or_postgresql"])
        for scenario in old["scenarios"]:
            for model, result in old["scenarios"][scenario]["business"].items():
                if result != new["scenarios"][scenario]["business"][model]:
                    differences.append([index, scenario, model])
    summary = {
        "repetitions": len(before),
        "source_bytes": before[0]["source_bytes"],
        "source_sha256": before[0]["source_sha256"],
        "pg_version": before[0]["pg_version"],
        "baseline_revision": before[0]["baseline"],
        "business_equivalent": not differences,
        "differences": differences,
        "scenarios": {},
    }
    for scenario in before[0]["scenarios"]:
        record = {}
        for name, reports in (("before", before), ("after", after)):
            metrics = [r["scenarios"][scenario]["metrics"] for r in reports]
            record[name] = {
                key: median(m[key] for m in metrics)
                for key in ("seconds", "queries", "sql_seconds", "peak_rss_bytes")
            }
            record[name]["seconds_range"] = [
                min(m["seconds"] for m in metrics),
                max(m["seconds"] for m in metrics),
            ]
            record[name]["phases"] = {
                phase: {
                    key: median(m["phases"][phase][key] for m in metrics)
                    for key in ("seconds", "queries", "sql_seconds")
                }
                for phase in metrics[0]["phases"]
                if all(phase in m["phases"] for m in metrics)
            }
        record["gain_percent"] = 100 * (
            1 - record["after"]["seconds"] / record["before"]["seconds"]
        )
        summary["scenarios"][scenario] = record
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(json.dumps(summary, indent=2), encoding="utf-8")
    print(json.dumps(summary, indent=2))
    if differences:
        raise SystemExit("Business snapshots differ")


if __name__ == "__main__":
    main()
