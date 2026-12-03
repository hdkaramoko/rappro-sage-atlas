"""Benchmark the real worker in a NEW disposable PostgreSQL test database.

Run with config.import_test_settings and IMPORT_TEST_POSTGRES=1. Never imports
into the configured application database. Each invocation uses a fresh process
and database. --file accepts a real JSONL; generated v3 data includes Sage,
collective controls, automatic decisions and a manual renewal scenario.
"""

import argparse
import hashlib
import importlib
import json
import logging
import os
import shutil
import subprocess
import sys
import uuid
from contextlib import nullcontext
from pathlib import Path
from tempfile import TemporaryDirectory

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "app-suivi-reconciliation"))


def generate(path, count):
    from reconciliation.test_campaigns import atlas, proposal

    from reconciliation_contract import control_identity, entry_from_sage, snapshot
    from reconciliation_contract.sage_inventory import (
        CAPABILITY,
        exclusion_policy,
        inventory_record,
    )

    policy = exclusion_policy()
    header = {
        "type": "campaign",
        "schema_version": 3,
        "scope": "benchmark",
        "name": "Benchmark",
        "controls_available": True,
        "amount_field": "total_sage_charges",
        "sage_amount_currency": "EUR",
        "tolerance": "0.01",
        "capabilities": [CAPABILITY],
        "sage_exclusions": policy,
    }
    digest = hashlib.sha256()

    def source(i):
        return atlas(
            str(i),
            **{"Code tiers SAGE": "T", "Devise": "EUR", "N° BAP (SAGE)": f"B{i}"},
        )

    def proof(i):
        return {
            "Projet": "P",
            "Numéro pièce": f"D{i // 4}",
            "Date comptable": "2026-01-01",
            "Journal": "ACH",
            "N° de ligne comptable": str(i),
            "N° de ligne Analytique": "1",
            "Charges (Dépenses)": "100",
            "Libellé pièce": "Mission",
            "Code Tiers - Tiers doc Orig": "T",
            "Devise": "EUR",
            "Référence": f"B{i}",
        }

    with path.open("w", encoding="utf-8", newline="\n") as stream:

        def write(record):
            text = json.dumps(record, ensure_ascii=False, allow_nan=False) + "\n"
            if "complete" not in record:
                digest.update(text.encode())
            stream.write(text)

        write(header)
        for i in range(count):
            write({"type": "inventory", "atlas": source(i)})
        for i in range(count):
            raw = proof(i)
            write(
                {
                    "type": "sage_inventory",
                    "data": inventory_record(
                        entry_from_sage(raw),
                        policy,
                        attributes={"Référence": raw["Référence"]},
                    ),
                }
            )
        for i in range(count):
            raw = proof(i)
            raw["entry_ref"] = entry_from_sage(raw)["ref"]
            write(
                proposal(
                    [source(i)],
                    key=f"g{i}",
                    schema_version=3,
                    rule="MATCH_EXACT",
                    evidence=[{"rows": [raw]}],
                    auto_validation={
                        "source": "AUTO",
                        "rule": "MATCH_EXACT",
                        "state": "VALIDATED",
                    },
                )
            )
        statuses = {}
        controls = 0
        for start in range(0, count, 4):
            entries = [entry_from_sage(proof(i)) for i in range(start, min(start + 4, count))]
            control = snapshot(
                control_identity(entries[0], sage=True),
                [],
                entries,
                amount_field="total_sage_charges",
            )
            write({"type": "control", "data": control})
            statuses[control["status"]] = statuses.get(control["status"], 0) + 1
            controls += 1
        write(
            {
                "complete": count,
                "inventory_count": count,
                "sage_inventory_count": count,
                "control_count": controls,
                "control_statuses": statuses,
                "stream_sha256": digest.hexdigest(),
            }
        )


def install_baseline(revision):
    """Use committed business functions; retain identical worker instrumentation."""
    import ast

    from imports_app.metrics import measured

    def load(relative, package):
        source = subprocess.check_output(
            ["git", "show", f"{revision}:{relative}"], cwd=ROOT
        ).decode()
        namespace = {
            "__name__": package + ".benchmark_baseline",
            "__package__": package,
        }
        exec(compile(source, relative, "exec"), namespace)
        return namespace, source

    campaigns, _ = load("app-suivi-reconciliation/reconciliation/campaigns.py", "reconciliation")
    review, _ = load("app-suivi-reconciliation/reconciliation/review_import.py", "reconciliation")
    # PersistentSet needs its original globals but no replacement of the worker.
    _, source = load("app-suivi-reconciliation/imports_app/resumable.py", "imports_app")
    resumable = importlib.import_module("imports_app.resumable")
    node = next(
        n
        for n in ast.parse(source).body
        if isinstance(n, ast.ClassDef) and n.name == "PersistentSet"
    )
    namespace = dict(vars(resumable))
    exec(
        compile(ast.Module(body=[node], type_ignores=[]), "baseline_set", "exec"),
        namespace,
    )
    resumable.PersistentSet = namespace["PersistentSet"]
    importlib.import_module("reconciliation.campaigns").import_campaign = measured(
        "campaign_publication"
    )(campaigns["import_campaign"])
    importlib.import_module("reconciliation.review_import").upsert_group = measured(
        "projection_writes"
    )(review["upsert_group"])
    multiple, _ = load(
        "app-suivi-reconciliation/reconciliation/multiple_import.py", "reconciliation"
    )
    importlib.import_module("reconciliation.multiple_import").finalize_controls = multiple[
        "finalize_controls"
    ]
    collective, _ = load(
        "app-suivi-reconciliation/reconciliation/collective_validation.py", "reconciliation"
    )
    importlib.import_module("reconciliation.collective_validation").validate_piece = collective[
        "validate_piece"
    ]
    automatic, _ = load(
        "app-suivi-reconciliation/reconciliation/auto_validation.py", "reconciliation"
    )
    automatic_module = importlib.import_module("reconciliation.auto_validation")
    automatic_module.automatic_blockers = automatic["automatic_blockers"]
    automatic_module.apply_automatic_validations = automatic["apply_automatic_validations"]
    global_controls, _ = load(
        "app-suivi-reconciliation/reconciliation/global_control.py", "reconciliation"
    )
    global_module = importlib.import_module("reconciliation.global_control")
    global_module.campaign_controls = global_controls["campaign_controls"]
    global_module.initialize_controls = global_controls["initialize_controls"]
    business, _ = load(
        "app-suivi-reconciliation/reconciliation/business_calculation.py", "reconciliation"
    )
    importlib.import_module("reconciliation.business_calculation").business_inputs = business[
        "business_inputs"
    ]
    for module, name, label in (
        ("multiple_import", "finalize_controls", "validation_carry"),
        (
            "auto_validation",
            "apply_automatic_validations",
            "automatic_collective_validations",
        ),
        ("global_control", "initialize_controls", "global_controls"),
        ("business_carry", "carry_business_actions", "business_carry"),
        ("odg", "apply_odg_cascade", "odg_cascade"),
        ("control_index", "rebuild_campaign", "control_index"),
        ("accounting", "prepare_campaign", "accounting"),
    ):
        target = importlib.import_module("reconciliation." + module)
        setattr(target, name, measured(label)(getattr(target, name)))


def renewal_source(source, target, *, change_labels=True):
    digest = hashlib.sha256()
    with (
        source.open(encoding="utf-8") as incoming,
        target.open("w", encoding="utf-8", newline="\n") as outgoing,
    ):
        for number, text in enumerate(incoming):
            record = json.loads(text)
            if number == 0:
                record["name"] = record["name"][:190] + " renewal"
            rows = (
                [record["atlas"]]
                if record.get("type") == "inventory"
                else record.get("atlas", [])
                if record.get("type") == "proposal"
                else []
            )
            for row in rows:
                if change_labels and str(row.get("Id", "")).isdigit() and int(row["Id"]) % 10 == 0:
                    row["Libellé ATLAS"] = str(row.get("Libellé ATLAS", "")) + " changed"
            if "complete" in record and "stream_sha256" in record:
                record["stream_sha256"] = digest.hexdigest()
            encoded = json.dumps(record, ensure_ascii=False, allow_nan=False) + "\n"
            if "complete" not in record:
                digest.update(encoded.encode())
            outgoing.write(encoded)


def business_snapshot(dump_stream=None):
    """Stream table digests; timestamps excluded, decisions and signatures retained.

    Fresh databases use identical sequences. Numeric relation IDs are deliberately
    retained: changed write order must be investigated, never silently normalized.
    """
    from django.apps import apps
    from django.core.serializers.json import DjangoJSONEncoder

    def stable(value):
        if isinstance(value, dict):
            return {
                k: stable(v)
                for k, v in value.items()
                if not k.endswith("_at") and k not in {"job_id", "file_hash", "request_id"}
            }
        if isinstance(value, list):
            return [stable(v) for v in value]
        return value

    result = {}
    for model in apps.get_app_config("reconciliation").get_models():
        manager = getattr(model, "all_objects", model._base_manager)
        digest, count = hashlib.sha256(), 0
        for row in manager.order_by("pk").values().iterator(chunk_size=500):
            canonical = json.dumps(stable(row), sort_keys=True, cls=DjangoJSONEncoder)
            digest.update(canonical.encode())
            if dump_stream is not None:
                dump_stream.write(
                    json.dumps({"model": model.__name__, "row": json.loads(canonical)}) + "\n"
                )
            count += 1
        result[model.__name__] = {"count": count, "sha256": digest.hexdigest()}
    return result


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--variant", choices=("baseline", "optimized"), default="optimized")
    parser.add_argument("--baseline", default="7519948b33657a945b77fb16af7371e0f5621780")
    parser.add_argument("--rows", type=int, default=1000)
    parser.add_argument("--file", type=Path)
    parser.add_argument("--report", type=Path, required=True)
    parser.add_argument(
        "--dump-business", action="store_true", help="Stream normalized rows for debugging"
    )
    args = parser.parse_args()
    os.environ.setdefault("DJANGO_SETTINGS_MODULE", "config.import_test_settings")
    import django

    django.setup()
    from accounts.models import User
    from django.conf import settings
    from django.db import connection
    from django.db.models import Count
    from django.test import override_settings
    from django.test.runner import DiscoverRunner
    from imports_app.jobs import run_job
    from imports_app.metrics import import_metrics, phase
    from imports_app.models import MatchingJob
    from imports_app.storage import store_upload
    from reconciliation.models import LineReview
    from reconciliation.review import decide, signature

    if connection.vendor != "postgresql":
        parser.error("PostgreSQL required (IMPORT_TEST_POSTGRES=1)")
    settings.DATABASES["default"].setdefault("TEST", {})["NAME"] = (
        "bench_import_" + uuid.uuid4().hex[:12]
    )
    settings.DEBUG = False
    logging.getLogger("django.db.backends").setLevel(logging.WARNING)
    if args.variant == "baseline":
        install_baseline(args.baseline)
    runner = DiscoverRunner(verbosity=0, interactive=False)
    databases = runner.setup_databases()
    report = {
        "complete": False,
        "variant": args.variant,
        "baseline": args.baseline,
        "pg_version": connection.pg_version,
        "scenarios": {},
    }
    try:
        with (
            TemporaryDirectory() as folder,
            override_settings(MATCHING_JOB_ROOT=Path(folder)),
        ):
            source = args.file
            if source is None:
                source = Path(folder) / "fixture.jsonl"
                generate(source, args.rows)
            report["source_bytes"] = source.stat().st_size
            with source.open("rb") as stream:
                report["source_sha256"] = hashlib.file_digest(stream, "sha256").hexdigest()
            for scenario in ("first", "renewal_manual"):
                job = MatchingJob.objects.create(
                    bundle_name="benchmark.jsonl",
                    state="QUEUED",
                    storage_backend=settings.MATCHING_STORAGE_BACKEND,
                    storage_bucket=settings.MATCHING_S3_BUCKET,
                )
                directory = Path(folder) / str(job.pk)
                directory.mkdir()
                try:
                    with import_metrics(scenario) as metrics:
                        if job.storage_backend == "s3":
                            with source.open("rb") as uploaded:
                                store_upload(job, uploaded)
                            job.save()
                        else:
                            with phase("upload"):
                                shutil.copyfile(source, directory / "propositions.jsonl")
                        run_job(job.pk)
                    job.refresh_from_db()
                    assert job.state == "SUCCESS", job.error
                    args.report.parent.mkdir(parents=True, exist_ok=True)
                    dump_path = args.report.with_name(
                        args.report.stem + "-" + scenario + ".rows.jsonl"
                    )
                    with (
                        dump_path.open("w", encoding="utf-8")
                        if args.dump_business
                        else nullcontext(None)
                    ) as dump_stream:
                        report["scenarios"][scenario] = {
                            "metrics": metrics.snapshot(),
                            "business": business_snapshot(dump_stream),
                        }
                    args.report.write_text(json.dumps(report, indent=2), encoding="utf-8")
                finally:
                    if job.storage_backend == "s3":
                        from imports_app.storage import delete_objects

                        delete_objects(job)
                if scenario == "first":
                    user = User.objects.create_user("benchmark", is_staff=True)
                    candidates = LineReview.objects.select_related("transaction__project", "group")
                    # Confirmed pieces can require an explicit manual selection;
                    # prefer individual Exact proofs for this scripted scenario.
                    validated = (
                        candidates.filter(state="VALIDATED", group__rule="MATCH_EXACT")
                        .annotate(group_members=Count("group__lines"))
                        .filter(group_members=1)
                        .order_by("pk")[:20]
                    )
                    manual_lines = list(validated)
                    can_validate = bool(manual_lines)
                    if not manual_lines:
                        manual_lines = list(candidates.order_by("pk")[:20])
                    for index, line in enumerate(manual_lines):
                        line.refresh_from_db()
                        line.group.refresh_from_db()
                        decide(
                            line.pk,
                            user,
                            state="VALIDATED"
                            if can_validate and index % 2 == 0 and line.state == "VALIDATED"
                            else "REJECTED",
                            values={
                                field: line.values.get(field, {"mode": "KEEP"})
                                for field in ("amount", "status", "document", "date")
                            },
                            comment="Benchmark manual priority",
                            multiple_confirm=True,
                            acknowledge=True,
                            manual_confirm=True,
                            expected_version=line.version,
                            expected_group_version=line.group.version,
                            expected_source=signature(line),
                        )
                    renewal = Path(folder) / "renewal.jsonl"
                    renewal_source(source, renewal, change_labels=args.file is None)
                    source = renewal
    finally:
        runner.teardown_databases(databases)
    args.report.parent.mkdir(parents=True, exist_ok=True)
    report["complete"] = True
    args.report.write_text(json.dumps(report, indent=2, ensure_ascii=False), encoding="utf-8")
    print(args.report)


if __name__ == "__main__":
    main()
