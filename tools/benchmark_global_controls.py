"""Benchmark ciblé du second passage, exclusivement dans une base locale dédiée.

Usage : app-suivi-reconciliation/.venv/Scripts/python.exe tools/benchmark_global_controls.py
Crée les tables via les migrations ; aucune connexion au .env applicatif.
Les mesures utilisent les QuerySets Django, leurs curseurs et les index réels.
"""

import argparse
import hashlib
import json
import os
from pathlib import Path
import sys
import time

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT / "app-suivi-reconciliation"), str(ROOT)]
os.environ.update(
    DJANGO_SETTINGS_MODULE="config.import_test_settings",
    IMPORT_TEST_POSTGRES="1", IMPORT_TEST_HOST="127.0.0.1",
    IMPORT_TEST_PORT="55455", IMPORT_TEST_DB="controls_bench",
    IMPORT_TEST_USER="controls_bench", IMPORT_TEST_PASSWORD="benchmark_local_only",
    DJANGO_DEBUG="false", MATCHING_STORAGE_BACKEND="filesystem",
)

import django
django.setup()
from django.core.management import call_command
from django.db import connection, transaction
from reconciliation.global_control import residual_control_keys
from reconciliation.models import Campaign


def read_plan(cursor):
    value = cursor.fetchone()[0]
    return json.loads(value) if isinstance(value, str) else value


def key_queries(campaign):
    stored = campaign.global_controls.values("key")
    sage = campaign.sage_inventory.all()
    atlas = campaign.inventory.filter(present=True, data__bap_status="Comptabilisé")
    before = sage.exclude(control_key__in=stored).values_list("control_key", flat=True).union(
        atlas.exclude(control_key__in=stored).values_list("control_key", flat=True)).order_by("control_key")
    after = residual_control_keys(campaign)
    return {"before": before, "after": after}


def seed(size):
    campaign = Campaign.objects.create(name=f"Global benchmark {size}", scope="global-benchmark")
    with connection.cursor() as c:
        c.execute("""INSERT INTO reconciliation_campaignsageentry
            (campaign_id,record_id,entry_ref,project_code,fiscal_year,document,control_key,ods_scope,amount,eligible,data)
            SELECT %s,md5(i::text),md5(i::text),'P'||(i %% 100),2026,'FAC'||i,
              repeat(md5((i %% %s)::text),2),'',100,true,jsonb_build_object('padding',repeat(md5(i::text),8))
            FROM generate_series(1,%s) i""", [campaign.pk, size, size * 2])
        c.execute("""INSERT INTO reconciliation_campaigninventory
            (campaign_id,business_key,project_code,source_id,fiscal_year,data,jdd_source,control_key,
             ods_scope,present,change,differences,business_version,sage_missing_mask)
            SELECT %s,i::text,'P'||(i %% 100),i::text,2026,
              jsonb_build_object('bap_status',CASE WHEN i %% 10=0 THEN 'Envoyé SAGE' ELSE 'Comptabilisé' END,
                'padding',repeat(md5(i::text),8)),'{}',repeat(md5((i %% %s)::text),2),'',i %% 20<>0,'NEW','{}',0,0
            FROM generate_series(1,%s) i""", [campaign.pk, size, size * 2])
        for table in ("campaignsageentry", "campaigninventory", "campaignglobalcontrol"):
            c.execute("ANALYZE reconciliation_" + table)
    return campaign


def materialize(campaign, size):
    with connection.cursor() as c:
        c.execute("""INSERT INTO reconciliation_campaignglobalcontrol
            (campaign_id,key,project_code,state,data,current_data,current_updated_at,current_version,
             current_state,has_pending,sage_incomplete_count,odg_rule,odg_retired)
            SELECT %s,repeat(md5(i::text),2),'P'||(i %% 100),'EXACT','{}',NULL,NULL,0,'EXACT',false,0,NULL,false
            FROM generate_series(0,%s-1) i""", [campaign.pk, size * 9 // 10])


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--keys", type=int, default=400_000)
    parser.add_argument("--timeout", type=int, default=15)
    parser.add_argument("--repetitions", type=int, default=3)
    parser.add_argument("--campaign-id", type=int, help="Réutiliser les sources synthétiques déjà chargées")
    parser.add_argument("--statistics", choices=("both", "fresh"), default="both")
    parser.add_argument("--memories", type=int, nargs="+", default=[4, 32, 64])
    parser.add_argument("--skip-actual-plans", action="store_true", help="Chronométrer les FETCH même si EXPLAIN ANALYZE expire")
    parser.add_argument("--output", type=Path, default=ROOT / "docs/global_controls_benchmark.json")
    args = parser.parse_args()
    assert args.keys > 0 and args.repetitions > 0 and 0 < args.timeout <= 300
    assert connection.settings_dict["NAME"] == "controls_bench"
    assert connection.settings_dict["HOST"] == "127.0.0.1"
    call_command("migrate", verbosity=0, interactive=False)
    output = args.output
    report = {"keys": args.keys, "inventory_rows_per_source": args.keys * 2,
              "stored_keys": args.keys * 9 // 10, "timeout_seconds": args.timeout,
              "synthetic": True, "key_characters": 64, "measurements": []}
    def save():
        output.write_text(json.dumps(report, indent=2, ensure_ascii=False, default=str), encoding="utf-8")
    with connection.cursor() as c:
        c.execute("SELECT version(),current_setting('work_mem'),current_setting('shared_buffers')")
        report["server"] = c.fetchone()
    if args.campaign_id:
        campaign = Campaign.objects.get(pk=args.campaign_id, scope="global-benchmark")
        assert campaign.sage_inventory.count() == args.keys * 2
        assert campaign.inventory.count() == args.keys * 2
        assert not campaign.global_controls.exists()
    else:
        campaign = seed(args.keys)
    report["campaign_id"] = campaign.pk
    # Existing rows are inserted inside the same transaction, as in publication.
    # All variants see identical rows; a savepoint isolates each timeout.
    with transaction.atomic():
        materialize(campaign, args.keys)
        for fresh in ((False, True) if args.statistics == "both" else (True,)):
            if fresh:
                with connection.cursor() as c:
                    c.execute("ANALYZE reconciliation_campaignglobalcontrol")
            for memory in args.memories:
                assert memory in (4, 32, 64)
                with connection.cursor() as c:
                    c.execute(f"SET LOCAL work_mem='{memory}MB'")
                    c.execute(f"SET LOCAL statement_timeout='{args.timeout}s'")
                for repetition in range(args.repetitions):
                    variants = list(key_queries(campaign).items())
                    if repetition % 2:
                        variants.reverse()
                    for label, query in variants:
                        record = {"variant": label, "fresh_statistics": fresh,
                                  "work_mem_mib": memory, "repetition": repetition}
                        report["measurements"].append(record)
                        sql, params = query.query.sql_with_params()
                        record.update(sql=sql, params=params)
                        started = time.perf_counter()
                        try:
                            with transaction.atomic():
                                with connection.cursor() as c:
                                    c.execute("EXPLAIN (FORMAT JSON) " + sql, params)
                                    record["estimated_plan"] = read_plan(c)
                                    c.execute("EXPLAIN (FORMAT JSON) DECLARE controls_bench_plan CURSOR FOR " + sql, params)
                                    record["cursor_plan"] = read_plan(c)
                                    if not args.skip_actual_plans:
                                        c.execute("EXPLAIN (ANALYZE, BUFFERS, SETTINGS, FORMAT JSON) " + sql, params)
                                        record["actual_plan"] = read_plan(c)
                                stream = query.iterator(chunk_size=100)
                                digest, count = hashlib.sha256(), 0
                                fetch_started = time.perf_counter()
                                for key in stream:
                                    if count == 0:
                                        record["first_key_seconds"] = time.perf_counter() - fetch_started
                                    digest.update(key.encode())
                                    count += 1
                                record.update(keys=count, signature=digest.hexdigest(),
                                              stream_seconds=time.perf_counter() - fetch_started)
                        except Exception as exc:
                            if getattr(exc.__cause__, "sqlstate", None) != "57014":
                                raise
                            record.update(error=type(exc).__name__, detail=str(exc)[:300])
                        record["wall_seconds"] = time.perf_counter() - started
                        save()
                        print(json.dumps({k: v for k, v in record.items() if k not in (
                            "sql", "params", "estimated_plan", "actual_plan", "cursor_plan")}), flush=True)
        transaction.set_rollback(True)
    completed = [r for r in report["measurements"] if "signature" in r]
    assert len({r["signature"] for r in completed}) == 1, "Résultats divergents"
    assert all(r["keys"] == args.keys - args.keys * 9 // 10 for r in completed)
    report["equivalence_verified"] = bool(completed)
    save()


if __name__ == "__main__":
    main()
