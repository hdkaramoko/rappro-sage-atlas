"""Benchmark des fonctions réelles avant/après, uniquement sur PostgreSQL local 18.

Lancer par examples.run_postgresql_tests benchmark. Base benchmark_imports_local
créée avec les migrations puis supprimée, sans toucher imports_local.
"""
import ast
import hashlib
import json
import os
from pathlib import Path
import statistics
import subprocess
import sys
import threading
import time

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "app-suivi-reconciliation"))
import django
django.setup()
from django.conf import settings
from django.db import connection, transaction
from django.db.models import Exists, OuterRef, Subquery
from django.test.runner import DiscoverRunner
from reconciliation.campaigns import add_absences
from reconciliation.models import Campaign, CampaignInventory
from psycopg.errors import QueryCanceled

OUTPUT = ROOT / "prompts" / os.getenv("IMPORT_BENCHMARK_REPORT", "audit_postgresql18_benchmark.json")
SIZES = tuple(map(int, sys.argv[1:])) or (50_000, 300_000, 1_000_000, 2_000_000)
LIMIT = int(os.getenv("IMPORT_BENCHMARK_DEADLINE", "60"))
REPETITIONS = int(os.getenv("IMPORT_BENCHMARK_REPETITIONS", "3"))
BASELINE_REVISION = os.getenv("IMPORT_BENCHMARK_BASELINE", "dc9f267cd8df5728d9fd7e17d3134ee2edf69b90")


class RollbackMeasurement(Exception):
    pass


def original_function():
    source = subprocess.check_output([
        "git", "show", f"{BASELINE_REVISION}:app-suivi-reconciliation/reconciliation/campaigns.py"
    ], cwd=ROOT).decode("utf-8")
    node = next(n for n in ast.parse(source).body if isinstance(n, ast.FunctionDef) and n.name == "add_absences")
    baseline_source = ast.get_source_segment(source, node)
    assert "Subquery" in baseline_source and "Exists" not in baseline_source
    namespace = {"CampaignInventory": CampaignInventory, "Subquery": Subquery, "BATCH_SIZE": 500}
    exec(compile(ast.Module(body=[node], type_ignores=[]), "baseline_add_absences", "exec"), namespace)
    return namespace["add_absences"], baseline_source


def save(results):
    OUTPUT.write_text(json.dumps(results, ensure_ascii=False, indent=2), encoding="utf-8")


def process_stats():
    # /proc/self désigne le backend PostgreSQL qui exécute cette requête.
    with connection.cursor() as cursor:
        cursor.execute("SELECT pg_read_file('/proc/self/stat')")
        fields = cursor.fetchone()[0].rsplit(")", 1)[1].split()
    return {"cpu_ticks": int(fields[11]) + int(fields[12]), "rss_bytes": int(fields[21]) * 4096}


def temp_stats():
    with connection.cursor() as cursor:
        cursor.execute("SELECT pg_stat_force_next_flush()")
        cursor.execute("SELECT pg_stat_clear_snapshot()")
        cursor.execute("SELECT temp_files,temp_bytes FROM pg_stat_database WHERE datname=current_database()")
        return cursor.fetchone()


def seed(size):
    previous = Campaign.objects.create(name=f"Previous {size}", scope="benchmark")
    current = Campaign.objects.create(name=f"Current {size}", scope="benchmark", previous=previous)
    started = time.monotonic()
    with connection.cursor() as cursor:
        cursor.execute("""
            INSERT INTO reconciliation_campaigninventory
            (campaign_id,business_key,project_code,source_id,fiscal_year,data,
             control_key,ods_scope,present,change,differences,business_version,sage_missing_mask)
            SELECT campaign, 'P' || (i %% 100) || '::2026::' || i,
              'P' || (i %% 100), i::text, 2026,
              jsonb_build_object('source_id',i::text,'bap_status','Comptabilisé',
                'total_project_charges','100.00','padding',repeat(md5(i::text),16)),
              md5(i::text), '', campaign=%s OR i %% 5 <> 0,
              CASE WHEN campaign=%s AND i %% 5=0 THEN 'ABSENT' ELSE 'NEW' END,
              '{}'::jsonb,0,0
            FROM (SELECT %s::bigint AS campaign, generate_series(1,%s) AS i
                  UNION ALL SELECT %s::bigint,generate_series(1+%s,%s+%s)) source
        """, [current.pk, previous.pk, previous.pk, size, current.pk, size // 10, size, size // 10])
        cursor.execute("ANALYZE reconciliation_campaigninventory")
    return previous, current, time.monotonic() - started


def plans(previous, current):
    cur = current.inventory.filter(present=True)
    old = CampaignInventory.objects.filter(campaign=previous)
    queries = {
        "before": old.exclude(business_key__in=Subquery(cur.values("business_key"))),
        "after": old.filter(~Exists(cur.filter(business_key=OuterRef("business_key")))).values(
            "business_key", "project_code", "source_id", "fiscal_year", "data"),
    }
    result = {}
    for name, query in queries.items():
        sql, params = query.query.sql_with_params()
        with connection.cursor() as cursor:
            cursor.execute("EXPLAIN (VERBOSE, SETTINGS, FORMAT JSON) DECLARE audit_plan NO SCROLL CURSOR FOR " + sql, params)
            result[name] = cursor.fetchone()[0]
    return result


def measure(function, current, size):
    record = {}
    sql_count = 0
    raw = connection.connection
    timed_out = threading.Event()
    def cancel():
        timed_out.set()
        raw.cancel_safe(timeout=3)
    timer = threading.Timer(LIMIT, cancel)
    def count(execute, sql, params, many, context):
        nonlocal sql_count
        sql_count += 1
        return execute(sql, params, many, context)
    cpu_before = process_stats()
    temporary_before = temp_stats()
    python_cpu = time.process_time()
    started = time.monotonic()
    try:
        with transaction.atomic():
            with connection.cursor() as cursor:
                cursor.execute("SELECT set_config('statement_timeout', %s, true)", [str(LIMIT * 1000)])
                cursor.execute("SET LOCAL work_mem = '4MB'")
            timer.start()
            try:
                with connection.execute_wrapper(count):
                    function(current)
            finally:
                elapsed = time.monotonic() - started
                timer.cancel()
                timer.join()
            if timed_out.is_set():
                raise TimeoutError("Global measurement deadline reached")
            record.update(status="ok", seconds=elapsed,
                          python_cpu_seconds=time.process_time() - python_cpu, queries=sql_count)
            cpu_after = process_stats()
            record["backend_cpu_seconds"] = (cpu_after["cpu_ticks"] - cpu_before["cpu_ticks"]) / 100
            record["backend_rss_end_bytes"] = cpu_after["rss_bytes"]
            with connection.cursor() as cursor:
                cursor.execute("""
                    SELECT count(*), count(*) FILTER (WHERE old.id IS NULL OR old.data <> cur.data
                      OR old.source_id <> cur.source_id OR old.project_code <> cur.project_code
                      OR old.fiscal_year <> cur.fiscal_year OR cur.source_id::int > %s
                      OR cur.change <> 'ABSENT' OR cur.control_key <> '' OR cur.ods_scope <> ''
                      OR cur.differences <> '{}'::jsonb OR cur.business_version <> 0 OR cur.sage_missing_mask <> 0),
                      sum(hashtextextended(cur.business_key || cur.data::text,0)::numeric)::text
                    FROM reconciliation_campaigninventory cur
                    LEFT JOIN reconciliation_campaigninventory old ON old.campaign_id=%s AND old.business_key=cur.business_key
                    WHERE cur.campaign_id=%s AND NOT cur.present
                """, [size // 10, current.previous_id, current.pk])
                rows, invalid, fingerprint = cursor.fetchone()
                assert rows == size // 10 and invalid == 0, (rows, invalid)
                record.update(inserted=rows, invalid=invalid, fingerprint=fingerprint)
            raise RollbackMeasurement()
    except RollbackMeasurement:
        pass
    except Exception as exc:
        if not (isinstance(exc, TimeoutError) or isinstance(exc.__cause__, QueryCanceled)):
            raise
        record.update(status="timeout", seconds=time.monotonic()-started, limit_seconds=LIMIT,
                      queries=sql_count, exception=str(exc))
    finally:
        timer.cancel()
    # La base initiale doit être identique à la prochaine mesure.
    temporary_after = temp_stats()
    record["temp_files"] = temporary_after[0] - temporary_before[0]
    record["temp_bytes"] = temporary_after[1] - temporary_before[1]
    assert not current.inventory.filter(present=False).exists()
    return record


def main():
    assert connection.vendor == "postgresql"
    assert connection.settings_dict["HOST"] == "127.0.0.1"
    assert str(connection.settings_dict["PORT"]) == "55438"
    assert connection.settings_dict["NAME"] == "imports_local"
    settings.DEBUG = False
    settings.DATABASES["default"]["TEST"]["NAME"] = "benchmark_imports_local"
    runner = DiscoverRunner(verbosity=0, interactive=False)
    reuse_seed = os.getenv("IMPORT_BENCHMARK_REUSE") == "1"
    if reuse_seed:
        # Reprise explicite d'un benchmark local interrompu, jamais d'une base métier.
        connection.close()
        connection.settings_dict["NAME"] = "benchmark_imports_local"
        old_config = None
    else:
        old_config = runner.setup_databases()
    baseline, source = original_function()
    results = {"baseline_revision": BASELINE_REVISION,
               "baseline_source": source, "baseline_sha256": hashlib.sha256(source.encode()).hexdigest(),
               "repetitions": REPETITIONS, "work_mem": "4MB", "global_deadline_seconds": LIMIT, "volumes": []}
    try:
        with connection.cursor() as cursor:
            cursor.execute("SELECT version(),current_database()")
            results["server"], results["database"] = cursor.fetchone()
            cursor.execute("SELECT indexdef FROM pg_indexes WHERE tablename='reconciliation_campaigninventory'")
            results["indexes"] = [r[0] for r in cursor.fetchall()]
        assert results["database"] == "benchmark_imports_local"
        assert connection.pg_version // 10000 == 18
        for size in SIZES:
            if reuse_seed:
                previous = Campaign.objects.get(name=f"Previous {size}")
                current = Campaign.objects.get(name=f"Current {size}", previous=previous)
                assert previous.inventory.count() == size and current.inventory.count() == size
                assert not current.inventory.filter(present=False).exists()
                with connection.cursor() as cursor:
                    cursor.execute("VACUUM ANALYZE reconciliation_campaigninventory")
                seed_seconds = 0
                reuse_seed = False
            else:
                previous, current, seed_seconds = seed(size)
            volume = {"size_per_campaign": size, "absent_fraction": 0.1,
                      "seed_seconds": seed_seconds, "plans": plans(previous, current), "runs": []}
            results["volumes"].append(volume)
            save(results)
            print(f"SEEDED {size}: {seed_seconds:.2f}s", flush=True)
            fingerprints = set()
            for repetition in range(REPETITIONS):
                order = [("before", baseline), ("after", add_absences)]
                if repetition % 2:
                    order.reverse()
                for name, function in order:
                    record = {"variant": name, "repetition": repetition+1, **measure(function, current, size)}
                    volume["runs"].append(record)
                    if record["status"] == "ok":
                        fingerprints.add(record["fingerprint"])
                    assert len(fingerprints) <= 1, "Résultats différents avant/après"
                    save(results)
                    print(json.dumps({k:v for k,v in record.items() if k != "fingerprint"}), flush=True)
            for name in ("before", "after"):
                values = [r["seconds"] for r in volume["runs"] if r["variant"] == name and r["status"] == "ok"]
                volume[name+"_median_seconds"] = statistics.median(values) if values else None
            # La collecte Django des relations matérialiserait des millions d'objets.
            # Cette base dédiée ne contient que nos données synthétiques.
            assert connection.settings_dict["NAME"] == "benchmark_imports_local"
            with connection.cursor() as cursor:
                cursor.execute("TRUNCATE reconciliation_campaign CASCADE")
            save(results)
    finally:
        if old_config is not None:
            runner.teardown_databases(old_config)
        else:
            connection.creation.destroy_test_db("imports_local", verbosity=0)


if __name__ == "__main__":
    main()
