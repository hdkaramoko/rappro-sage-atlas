"""Replay two real JSONL campaigns through the worker in a disposable local DB.

No generated data or repeated benchmark runs. Reports survive failures; the
application database and original JSONL files are never modified.
"""

import argparse
import json
import os
import shutil
import sys
import time
import uuid
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "app-suivi-reconciliation"))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--first", type=Path, required=True)
    parser.add_argument("--second", type=Path, required=True)
    parser.add_argument("--report", type=Path, required=True)
    args = parser.parse_args()
    sources = [args.first.resolve(strict=True), args.second.resolve(strict=True)]
    os.environ.update(
        DJANGO_SETTINGS_MODULE="config.import_test_settings",
        IMPORT_TEST_POSTGRES="1", IMPORT_TEST_HOST="127.0.0.1",
        IMPORT_TEST_PORT="55438", IMPORT_TEST_DB="imports_local",
        IMPORT_TEST_USER="imports_local", IMPORT_TEST_PASSWORD="imports_local_only",
        MATCHING_STORAGE_BACKEND="filesystem",
    )
    import django
    django.setup()
    from django.conf import settings
    from django.db import connection
    from django.db.models import Count, Exists, OuterRef
    from django.test import override_settings
    from django.test.runner import DiscoverRunner
    from imports_app.jobs import run_job
    from imports_app.metrics import import_metrics
    from imports_app.models import MatchingJob
    from reconciliation.models import Campaign, CampaignInventory

    name = "replay_pair_" + uuid.uuid4().hex[:12]
    settings.DATABASES["default"].setdefault("TEST", {})["NAME"] = name
    settings.DEBUG = False
    args.report = args.report.resolve()
    args.report.parent.mkdir(parents=True, exist_ok=True)
    folder = args.report.parent / name
    folder.mkdir()
    runner = DiscoverRunner(verbosity=0, interactive=False)
    databases = runner.setup_databases()
    report = {"complete": False, "database": name, "campaigns": []}

    def save():
        args.report.write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")

    last_output = 0

    def coverage_plan():
        campaign = Campaign.all_objects.order_by("-pk").first()
        query = CampaignInventory.objects.filter(
            campaign=campaign, present=True, data__bap_status="Comptabilisé"
        ).filter(~Exists(campaign.controls.filter(key=OuterRef("control_key"))))
        sql, params = query.query.exists().sql_with_params()
        with connection.cursor() as cursor:
            cursor.execute("EXPLAIN (FORMAT JSON) " + sql, params)
            return cursor.fetchone()[0]

    def trace(execute, sql, params, many, context):
        nonlocal last_output
        if sql == 'ANALYZE "reconciliation_multiplecontrol"':
            record = report["campaigns"][-1]
            record["coverage_plan_before_analyze"] = coverage_plan()
            result = execute(sql, params, many, context)
            record["coverage_plan_after_analyze"] = coverage_plan()
            save()
            return result
        # Capture the suspected coverage plan in the worker's own transaction,
        # where uncommitted controls are visible (unlike pg_stat_activity).
        if sql.startswith("SELECT") and "NOT EXISTS" in sql and "multiplecontrol" in sql:
            with connection.cursor() as cursor:
                cursor.execute("EXPLAIN (FORMAT JSON) " + sql, params)
                report["campaigns"][-1].setdefault("coverage_plans", []).append(cursor.fetchone()[0])
            save()
        started = time.monotonic()
        try:
            return execute(sql, params, many, context)
        finally:
            elapsed = time.monotonic() - started
            if elapsed > 5:
                print(f"SQL {elapsed:.2f}s {sql[:220]}", flush=True)
            if time.monotonic() - last_output > 30:
                last_output = time.monotonic()
                job = MatchingJob.objects.order_by("-created_at").first()
                if job:
                    progress = folder / str(job.pk) / "progress.json"
                    detail = json.loads(progress.read_text(encoding="utf-8")) if progress.exists() else {}
                    report["live"] = {"phase": job.phase, "line_number": job.line_number, **detail}
                    save()
                print(f"Worker: {report.get('live', {})}", flush=True)

    try:
        with override_settings(MATCHING_JOB_ROOT=folder), connection.execute_wrapper(trace):
            for source in sources:
                record = {"source": str(source), "source_bytes": source.stat().st_size}
                report["campaigns"].append(record)
                job = MatchingJob.objects.create(bundle_name=source.name, state="QUEUED", storage_backend="filesystem")
                directory = folder / str(job.pk)
                directory.mkdir()
                shutil.copyfile(source, directory / "propositions.jsonl")
                record["job_id"] = str(job.pk)
                save()
                print(f"Import: {source.name}", flush=True)
                with import_metrics(source.name) as metrics:
                    run_job(job.pk)
                job.refresh_from_db()
                record.update(state=job.state, error=job.error, metrics=metrics.snapshot())
                save()
                if job.state != "SUCCESS":
                    raise RuntimeError(f"{source.name}: {job.state}: {job.error}")
                campaign = Campaign.objects.get(job=job)
                record.update(
                    campaign_id=campaign.pk, previous_id=campaign.previous_id,
                    published=campaign.published, is_current=campaign.is_current,
                    inventory=list(campaign.inventory.values("change", "present").annotate(count=Count("pk"))),
                    reviews=list(campaign.reviews.values("comparison").annotate(count=Count("pk"))),
                    changed_reasons=list(campaign.reviews.filter(comparison="CHANGED")
                                         .values("reasons").annotate(count=Count("pk"))),
                )
                with source.open("rb") as stream:
                    stream.seek(max(0, source.stat().st_size - 65536))
                    ending = json.loads(next(line for line in reversed(stream.read().splitlines()) if line.strip()))
                record["sage_entries"] = campaign.sage_inventory.count()
                record["controls"] = campaign.controls.count()
                record["groups"] = campaign.campaigngroup_set.count()
                assert sum(r["count"] for r in record["inventory"] if r["present"]) == ending["inventory_count"]
                assert record["sage_entries"] == ending["sage_inventory_count"]
                assert record["controls"] == ending["control_count"]
                assert record["groups"] == ending["complete"]
                if len(report["campaigns"]) == 2:
                    first = Campaign.objects.get(pk=report["campaigns"][0]["campaign_id"])
                    assert campaign.previous_id == first.pk, "Second campaign not linked to first"
                    assert campaign.is_current and campaign.published
                    assert not first.is_current and first.published
                    assert Campaign.objects.filter(is_current=True).count() == 1
                save()
        report["complete"] = True
    finally:
        save()
        runner.teardown_databases(databases)
        # Only the two disposable uploaded copies, never the source files.
        for copy in folder.glob("*/propositions.jsonl"):
            copy.unlink()
    print(args.report, flush=True)


if __name__ == "__main__":
    main()
