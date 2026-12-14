"""Phases ciblées avant/après, sous le budget partagé du superviseur du lot 1."""

import ast
import copy
import hashlib
import inspect
import json
import os
import re
import subprocess
import sys
import time
import tracemalloc
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
APP = ROOT / "app-suivi-reconciliation"
FOLDER = Path(os.environ.get("LOT1_RUN_FOLDER", ROOT / ".work_app/lot1-imports"))
sys.path.insert(0, str(APP))
sys.path.insert(1, str(ROOT))
os.environ["DJANGO_SETTINGS_MODULE"] = "config.import_test_settings"
if os.environ.get("LOT1_BENCH_ENGINE") == "postgresql":
    os.environ["IMPORT_TEST_DB"] = "lot1_import_bench"

import django

django.setup()

from django.db import connection, transaction
from imports_app.metrics import import_metrics, peak_rss_bytes
from reconciliation.campaigns import insert_inventory
from reconciliation.models import Campaign, CampaignInventory


def signature(rows):
    return hashlib.sha256(json.dumps(rows, sort_keys=True, default=str).encode()).hexdigest()


def main():
    stage = sys.argv[1]
    budget = json.loads((FOLDER / "budget.json").read_text(encoding="utf-8"))
    engine = os.environ["LOT1_BENCH_ENGINE"]
    if engine == "postgresql":
        import psycopg

        with psycopg.connect(host="127.0.0.1", port=55441, dbname="lot1_import_test",
                             user="lot1_import_test", password="disposable_local_only",
                             autocommit=True) as admin:
            if not admin.execute("SELECT 1 FROM pg_database WHERE datname='lot1_import_bench'").fetchone():
                admin.execute("CREATE DATABASE lot1_import_bench")
    connection.ensure_connection()
    if engine == "postgresql":
        assert connection.settings_dict["NAME"] == "lot1_import_bench"
        with connection.cursor() as cursor:
            cursor.execute("SET statement_timeout='10000ms'")
            cursor.execute("SET lock_timeout='2000ms'")
            cursor.execute("SET transaction_timeout='30000ms'")
            cursor.execute("SELECT version()")
            version = cursor.fetchone()[0]
    else:
        assert connection.settings_dict["NAME"] == ":memory:"
        version = "SQLite :memory:"
    source = inspect.getsource(insert_inventory)
    operations = [("candidate", insert_inventory)]
    if stage == "confirm":
        # Le témoin est compilé depuis HEAD, sans checkout ni changement du module métier.
        from reconciliation import campaigns

        old_source = subprocess.check_output([
            "git", "show", "1339ddd41dc0ff51b4db3a946629c83b1f91a00d:app-suivi-reconciliation/reconciliation/campaigns.py"
        ], cwd=ROOT, text=True, encoding="utf-8")
        tree = ast.parse(old_source)
        node = next(n for n in tree.body if isinstance(n, ast.FunctionDef) and n.name == "insert_inventory")
        namespace = dict(campaigns.__dict__)
        exec(compile(ast.Module(body=[node], type_ignores=[]), "lot1-baseline", "exec"), namespace)  # noqa: S102 -- commit figé, banc isolé
        operations = [("baseline", namespace["insert_inventory"]), ("candidate", insert_inventory)]
    result = {"stage": stage, "engine": engine, "version": version, "measurements": [],
              "allocations": [], "source_sha256": hashlib.sha256(source.encode()).hexdigest(),
              "storage": "PostgreSQL tmpfs" if engine == "postgresql" else "SQLite mémoire",
              "peak_rss_process_bytes": None}
    output = FOLDER / f"{stage}-{engine}-performance.json"

    def save():
        output.write_text(json.dumps(result, indent=2, default=str), encoding="utf-8")

    def check():
        if time.time() >= budget["deadline_epoch"] - 15:
            save()
            raise TimeoutError("Budget global atteint")

    def create(name):
        with connection.cursor() as cursor:
            if engine == "postgresql":
                cursor.execute(f'CREATE SCHEMA "{name}"')
                cursor.execute(f'SET search_path TO "{name}"')
            cursor.execute("CREATE TABLE reconciliation_campaign(id bigint PRIMARY KEY)")
            cursor.execute("INSERT INTO reconciliation_campaign VALUES(1),(2),(3)")
        with connection.schema_editor() as editor:
            editor.create_model(CampaignInventory)

    def remove(name):
        with connection.cursor() as cursor:
            if engine == "postgresql":
                cursor.execute("SET search_path TO public")
                cursor.execute(f'DROP SCHEMA "{name}" CASCADE')
            else:
                cursor.execute("DROP TABLE reconciliation_campaigninventory")
                cursor.execute("DROP TABLE reconciliation_campaign")

    rows = [{"project_code": f"P{i // 100:03}", "source_id": f"{i:08}", "fiscal_year": 2026,
             "bap_status": "Comptabilisé", "sage_document_number": f"FAC{i // 5:06}",
             "accounting_date": "2026-01-01", "total_project_charges": "100.00",
             "total_sage_charges": "100.00", "atlas_label": "Recette", "sage_label": "Recette",
             "sage_third_party_code": "T", "currency": "EUR"} for i in range(10000)]
    for size in ((10000,) if stage == "confirm" else (1000, 10000)):
        for workload in ("current", "history"):
            for case, proportion in (("initial", None), ("unchanged", 0), ("changes_5pct", .05),
                                     ("changes_50pct", .5)):
                if stage == "confirm" and case != "changes_5pct":
                    continue
                if workload == "history" and proportion is None:
                    continue
                for iteration in range(3 * len(operations)):
                    repeat = iteration // len(operations)
                    ordered = operations if repeat % 2 == 0 else list(reversed(operations))
                    operation_name, target_insert = ordered[iteration % len(operations)]
                    check()
                    name = f"lot1_{stage}_{size}_{workload}_{case}_{repeat}_{operation_name}"
                    create(name)
                    previous = Campaign(pk=1, metadata={"schema_version": 3})
                    current = Campaign(pk=2, previous=previous if proportion is not None else None,
                                       metadata={"schema_version": 3})
                    if proportion is not None:
                        for offset in range(0, size, 500):
                            insert_inventory(previous, copy.deepcopy(rows[offset:offset + 500]))
                        if workload == "history":
                            CampaignInventory.objects.filter(campaign_id=1).update(differences={
                                "historical_comment": {"before": "a" * 2048, "after": "b" * 2048}})
                    data = copy.deepcopy(rows[:size])
                    for row in data[:int(size * (proportion or 0))]:
                        row["total_project_charges"] = "110.00"
                    columns = []

                    def observe(execute, sql, params, many, context, selected=columns):
                        if sql.startswith("SELECT") and "reconciliation_campaigninventory" in sql and not selected:
                            selected.extend(re.findall(r'"reconciliation_campaigninventory"\."([^"]+)"',
                                                      sql.split(" FROM ", 1)[0]))
                        return execute(sql, params, many, context)

                    with connection.execute_wrapper(observe), import_metrics("lot1-benchmark") as metrics:
                        begin = time.perf_counter()
                        for offset in range(0, size, 500):
                            with transaction.atomic():
                                target_insert(current, data[offset:offset + 500])
                        seconds = time.perf_counter() - begin
                    actual = list(CampaignInventory.objects.filter(campaign_id=2).order_by("business_key").values(
                        "business_key", "data", "present", "change", "differences", "control_key",
                        "ods_scope", "sage_missing_mask", "business_version"))
                    result["measurements"].append({
                        "rows": size, "workload": workload, "case": case, "repeat": repeat + 1,
                        "operation": operation_name,
                        "seconds": seconds, "queries": metrics.queries,
                        "sql_seconds": metrics.sql_seconds, "previous_select_columns": columns,
                        "business_sha256": signature(actual), "rows_per_second": size / seconds})
                    # Allocations de l'appel réel, séparées des chronométrages ordinaires.
                    if size == 1000 and repeat == 0 and case == "unchanged":
                        target = Campaign(pk=3, previous=previous, metadata={"schema_version": 3})
                        tracemalloc.start()
                        for offset in range(0, size, 500):
                            insert_inventory(target, data[offset:offset + 500])
                        _, peak = tracemalloc.get_traced_memory()
                        tracemalloc.stop()
                        result["allocations"].append({"rows": size, "workload": workload,
                                                       "python_peak_bytes": peak})
                    remove(name)
                    save()
        print(json.dumps({"stage": stage, "engine": engine, "rows": size, "status": "done"}), flush=True)
    result["peak_rss_process_bytes"] = peak_rss_bytes()
    result["status"] = "completed"
    save()


if __name__ == "__main__":
    main()
