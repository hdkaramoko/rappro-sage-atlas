"""Résume les diagnostics agrégés ; aucune nouvelle mesure ni connexion."""

import argparse
import json
import os
import statistics
import sys
from pathlib import Path


def interpret_indexes(data):
    """Analyse du code/migrations uniquement, sans rejouer les essais ou ouvrir une base."""
    root = Path(__file__).resolve().parents[1]
    sys.path.insert(0, str(root / "app-suivi-reconciliation"))
    os.environ["DJANGO_SETTINGS_MODULE"] = "config.import_test_settings"
    os.environ["IMPORT_TEST_POSTGRES"] = "0"
    import django

    django.setup()
    from django.apps import apps
    from django.db.migrations.loader import MigrationLoader

    state = MigrationLoader(None, ignore_no_migrations=True).project_state()
    interpreted = []
    missing_local = []
    actual_local = {index["index"] for index in data.get("local_readonly", {}).get("indexes", [])}
    for model in apps.get_models():
        if model._meta.app_label not in ("reconciliation", "imports_app", "projects"):
            continue
        key = (model._meta.app_label, model._meta.model_name)
        old = state.models[key].options.get("indexes", [])
        current = model._meta.indexes
        previous_defs = {index.name: json.loads(json.dumps(index.deconstruct(), default=str)) for index in old}
        current_defs = {index.name: json.loads(json.dumps(index.deconstruct(), default=str)) for index in current}
        if previous_defs != current_defs or [index.name for index in old] != [index.name for index in current]:
            interpreted.append({"model": ".".join(key), "semantic_difference": previous_defs != current_defs,
                                "declaration_order_only": previous_defs == current_defs})
        # Le diagnostic local ne recense pas les tables projects : pas de faux manque.
        if model._meta.app_label in ("reconciliation", "imports_app"):
            missing_local.extend(index.name for index in current if index.name not in actual_local)
    return {"model_vs_migrations": interpreted, "missing_explicit_index_names_sqlite": missing_local,
            "scope": "Index explicites ; ne prouve ni usage ni absence de doublons implicites"}


def summarize(data):
    summary = {"status": data["status"], "elapsed_seconds": data["elapsed_seconds"],
               "errors": data["errors"], "benchmarks": [], "coverage_plans": []}
    for count in (1000, 10000):
        for case in ("initial", "unchanged", "changes_5pct", "changes_50pct"):
            rows = [r for r in data["benchmarks"] if r["rows"] == count and r["case"] == case]
            if not rows:
                continue
            summary["benchmarks"].append({
                "case": case, "rows": count,
                "median_s": statistics.median(r["seconds"] for r in rows),
                "range_s": [min(r["seconds"] for r in rows), max(r["seconds"] for r in rows)],
                "queries": [r["queries"] for r in rows],
                "median_sql_execute_s": statistics.median(r["sql_execute_seconds"] for r in rows),
                "median_rows_per_s": statistics.median(r["rows_per_second"] for r in rows),
            })
        for stage in ("before_statistics", "after_statistics", "candidate_partial_index"):
            plans = [r["plan"] for r in data["plans"] if r["rows"] == count and r["stage"] == stage]
            if not plans:
                continue
            summary["coverage_plans"].append({
                "rows": count, "stage": stage,
                "median_execution_ms": statistics.median(p["Execution Time"] for p in plans),
                "range_execution_ms": [min(p["Execution Time"] for p in plans),
                                       max(p["Execution Time"] for p in plans)],
                "first_plan": plans[0],
                "nodes": plan_nodes(plans[0]["Plan"]),
            })
    summary["local_table_counts"] = data.get("local_readonly", {}).get("tables", {})
    summary["campaigns"] = data.get("local_readonly", {}).get("campaigns", [])
    summary["model_migration_index_differences"] = data.get("model_migration_index_differences")
    summary["physical_synthetic"] = data.get("physical_synthetic", [])
    summary["foreign_key_count"] = len(data.get("foreign_keys", []))
    return summary


def plan_nodes(plan):
    keys = ("Node Type", "Join Type", "Plan Rows", "Actual Rows", "Actual Loops", "Index Name",
            "Shared Hit Blocks", "Shared Read Blocks", "Temp Read Blocks", "Temp Written Blocks")
    result = [{key: plan[key] for key in keys if key in plan}]
    for child in plan.get("Plans", []):
        result.extend(plan_nodes(child))
    return result


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("results", type=Path)
    parser.add_argument("--evidence", type=Path)
    args = parser.parse_args()
    data = json.loads(args.results.read_text(encoding="utf-8"))
    summary = summarize(data)
    summary["index_interpretation"] = interpret_indexes(data)
    if args.evidence:
        budget = json.loads(args.results.with_name("budget.json").read_text(encoding="utf-8"))
        args.evidence.write_text(json.dumps({"diagnostics": data, "budget": budget, "summary": summary},
                                           ensure_ascii=False, indent=2), encoding="utf-8")
    # Les plans et définitions détaillés sont dans le fichier, pas dans la console.
    console = {**summary, "coverage_plans": [{k: v for k, v in p.items() if k != "first_plan"}
                                             for p in summary["coverage_plans"]],
               "physical_synthetic": [{k: v for k, v in p.items() if k != "actual_postgresql_indexes"}
                                       for p in summary["physical_synthetic"]]}
    print(json.dumps(console, ensure_ascii=True, indent=2))


if __name__ == "__main__":
    main()
