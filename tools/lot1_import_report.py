"""Comparaison sans nouvelle exécution des essais ni exposition des valeurs métier."""

import base64
import copy
import hashlib
import json
import re
import statistics
import subprocess
import zlib
from collections import Counter
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
FOLDER = ROOT / ".work_app/lot1-imports"


def lint_comparison():
    name = "app-suivi-reconciliation/reconciliation/campaigns.py"
    old = subprocess.check_output(["git", "show", f"1339ddd41dc0ff51b4db3a946629c83b1f91a00d:{name}"], cwd=ROOT)
    new = (ROOT / name).read_bytes()
    summaries = []
    for source in (old, new):
        result = subprocess.run([str(ROOT / "app-suivi-reconciliation/.venv/Scripts/ruff.exe"),
                                 "check", "--stdin-filename", name, "--output-format", "json", "-"],
                                input=source, cwd=ROOT, capture_output=True, check=False)
        diagnostics = json.loads(result.stdout)
        lines = source.decode("utf-8").splitlines()
        summaries.append(Counter((item["code"], item["message"], lines[item["location"]["row"] - 1].strip())
                                 for item in diagnostics))
    return {"campaigns_before": sum(summaries[0].values()), "campaigns_after": sum(summaries[1].values()),
            "new_diagnostics": sum((summaries[1] - summaries[0]).values())}


def load(name):
    return json.loads((FOLDER / name).read_text(encoding="utf-8"))


def difference_paths(left, right, prefix=""):
    if type(left) is not type(right):
        return [prefix + ":type"]
    if isinstance(left, dict):
        result = []
        for key in sorted(left.keys() | right.keys()):
            path = prefix + "/" + key
            if key not in left or key not in right:
                result.append(path + ":missing")
            else:
                result.extend(difference_paths(left[key], right[key], path))
        return result
    if isinstance(left, list):
        if len(left) != len(right):
            return [prefix + ":length"]
        return [path for index, (a, b) in enumerate(zip(left, right, strict=True))
                for path in difference_paths(a, b, prefix + f"/{index}")]
    return [prefix] if left != right else []


def canonical_snapshot(original):
    """Normalise des identifiants de transport ; aucune valeur/date/signature métier supprimée."""
    data = copy.deepcopy(original)
    # Une PK UUID donne un ordre aléatoire : les aperçus ont un ordre stable de création.
    for label, rows in data.items():
        if label in ("reconciliation.SalaryPreview", "imports_app.MatchingJob"):
            rows.sort(key=lambda row: row["created_at"])
        if label == "reconciliation.ReviewControlContext":
            # Projection reconstruite, aucune FK entrante : sa PK n'est pas une identité métier.
            for row in rows:
                row.pop("id", None)
            rows.sort(key=lambda row: (row["campaign_id"], row["review_id"], row["key"]))
    inventories = {row["id"]: row for row in data.get("reconciliation.CampaignInventory", [])}

    def digest(value):
        return hashlib.sha256(json.dumps(value, sort_keys=True, ensure_ascii=False, allow_nan=False).encode()).hexdigest()

    for action in data.get("reconciliation.CampaignAction", []):
        request = action.get("before", {}).get("request", {})
        token = request.get("token")
        if action.get("kind") != "REVIEW_OPERATION" or not isinstance(token, str):
            continue
        campaign = inventories[action["inventory_id"]]["campaign_id"]
        payload = {**request, "actor": action["actor_id"], "campaign": campaign}
        if digest(payload) != action["request_hash"]:
            raise ValueError("Empreinte de requête de test non vérifiée")
        body, _timestamp, _signature = token.rsplit(":", 2)
        compressed = body.startswith(".")
        encoded = body[1:] if compressed else body
        raw = base64.urlsafe_b64decode(encoded + "=" * (-len(encoded) % 4))
        claim = json.loads(zlib.decompress(raw) if compressed else raw)
        request["token"] = {"signed_claim": claim, "technical_timestamp_hmac": "<normalized>"}
        action["request_hash"] = digest({**request, "actor": action["actor_id"], "campaign": campaign})
    requests = {}
    for event in data.get("reconciliation.ReviewEvent", []):
        value = event.get("snapshot", {}).get("collective_request")
        if value is not None:
            requests.setdefault(value, f"<technical-collective-request-{len(requests) + 1}>")
            event["snapshot"]["collective_request"] = requests[value]
    ids = {}

    def remap(value):
        if isinstance(value, dict):
            return {key: remap(item) for key, item in sorted(value.items())}
        if isinstance(value, list):
            return [remap(item) for item in value]
        if isinstance(value, str) and re.fullmatch(r"<technical-uuid-\d+>", value):
            ids.setdefault(value, f"<stable-technical-uuid-{len(ids) + 1}>")
            return ids[value]
        return value

    return remap(data)


def main():
    report = {"performance": {}, "functional": {}, "budget": load("budget.json"), "lint": lint_comparison()}
    for engine in ("postgresql", "sqlite"):
        before = load(f"before-{engine}-performance.json")
        after = load(f"after-{engine}-performance.json")
        cases = []
        for rows in (1000, 10000):
            for workload in ("current", "history"):
                for case in ("initial", "unchanged", "changes_5pct", "changes_50pct"):
                    a = [r for r in before["measurements"] if (r["rows"], r["workload"], r["case"]) == (rows, workload, case)]
                    b = [r for r in after["measurements"] if (r["rows"], r["workload"], r["case"]) == (rows, workload, case)]
                    if not a or not b:
                        continue
                    av, bv = statistics.median(r["seconds"] for r in a), statistics.median(r["seconds"] for r in b)
                    cases.append({"rows": rows, "workload": workload, "case": case,
                                  "before_median_s": av, "after_median_s": bv,
                                  "before_range": [min(r["seconds"] for r in a), max(r["seconds"] for r in a)],
                                  "after_range": [min(r["seconds"] for r in b), max(r["seconds"] for r in b)],
                                  "change_percent": (bv / av - 1) * 100,
                                  "queries_before": [r["queries"] for r in a],
                                  "queries_after": [r["queries"] for r in b],
                                  "equivalent": all(x["business_sha256"] == y["business_sha256"]
                                                    for x, y in zip(a, b, strict=True))})
        report["performance"][engine] = {"cases": cases, "allocations_before": before["allocations"],
                                         "allocations_after": after["allocations"],
                                         "previous_columns_before": next(r["previous_select_columns"] for r in before["measurements"] if r["case"] == "unchanged"),
                                         "previous_columns_after": next(r["previous_select_columns"] for r in after["measurements"] if r["case"] == "unchanged"),
                                         "rss_before": before["peak_rss_process_bytes"],
                                         "rss_after": after["peak_rss_process_bytes"]}
        if not (FOLDER / f"after-{engine}/business-snapshots.json").exists():
            report["functional"][engine] = {"status": "pending"}
            continue
        old = load(f"reference-{engine}/business-snapshots.json")
        new = load(f"after-{engine}/business-snapshots.json")
        shared = sorted(old.keys() & new.keys())
        differences = []
        for test in shared:
            paths = difference_paths(canonical_snapshot(old[test]), canonical_snapshot(new[test]))
            if paths:
                differences.append({"test": test, "different_fields_count": len(paths),
                                    "field_paths": paths[:30]})
        report["functional"][engine] = {"compared_tests": len(shared),
                                       "identical_tests": len(shared) - len(differences),
                                       "differences": differences,
                                       "missing_after": sorted(old.keys() - new.keys()),
                                       "added_after": sorted(new.keys() - old.keys())}
        confirm_path = FOLDER / f"confirm-{engine}-performance.json"
        if confirm_path.exists():
            confirm = json.loads(confirm_path.read_text(encoding="utf-8"))
            confirmations = []
            for workload in ("current", "history"):
                original = [row for row in confirm["measurements"] if row["workload"] == workload
                            and row["operation"] == "baseline"]
                candidate = [row for row in confirm["measurements"] if row["workload"] == workload
                             and row["operation"] == "candidate"]
                av = statistics.median(row["seconds"] for row in original)
                bv = statistics.median(row["seconds"] for row in candidate)
                confirmations.append({"workload": workload, "original_median_s": av,
                                      "candidate_median_s": bv, "change_percent": (bv / av - 1) * 100,
                                      "original_range": [min(r["seconds"] for r in original), max(r["seconds"] for r in original)],
                                      "candidate_range": [min(r["seconds"] for r in candidate), max(r["seconds"] for r in candidate)],
                                      "equivalent": all(a["business_sha256"] == b["business_sha256"]
                                                        for a, b in zip(original, candidate, strict=True))})
            report.setdefault("paired_performance", {})[engine] = confirmations
    pending = any(value.get("status") == "pending" for value in report["functional"].values())
    target = FOLDER / "summary-pending.json" if pending else ROOT / "docs/lot_1_performance_imports_mesures.json"
    target.write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
    original_pair = FOLDER / "paired-original-postgresql/business-snapshots.json"
    candidate_pair = FOLDER / "paired-candidate-postgresql/business-snapshots.json"
    if original_pair.exists() and candidate_pair.exists():
        old_pair = json.loads(original_pair.read_text(encoding="utf-8"))
        new_pair = json.loads(candidate_pair.read_text(encoding="utf-8"))
        pair_differences = []
        for test in sorted(old_pair):
            paths = difference_paths(canonical_snapshot(old_pair[test]), canonical_snapshot(new_pair[test]))
            if paths:
                pair_differences.append({"test": test, "different_fields_count": len(paths), "fields": paths[:30]})
        report["functional_paired_postgresql"] = {"compared_tests": len(old_pair), "differences": pair_differences}
        target.write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
    print(json.dumps({"performance_10000": {
        engine: {"cases": [case for case in data["cases"] if case["rows"] == 10000],
                 "allocations_before": data["allocations_before"], "allocations_after": data["allocations_after"],
                 "previous_columns_before": data["previous_columns_before"],
                 "previous_columns_after": data["previous_columns_after"]}
        for engine, data in report["performance"].items()},
        "performance_equivalent": {engine: all(c["equivalent"] for c in value["cases"])
                                                for engine, value in report["performance"].items()},
                      "functional": report["functional"]}, ensure_ascii=True, indent=2))


if __name__ == "__main__":
    main()
