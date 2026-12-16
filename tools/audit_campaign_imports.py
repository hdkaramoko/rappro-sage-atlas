"""Diagnostics anonymes et micro-mesures isolées, sans import de campagne.

Le superviseur possède un budget unique de 900 s incluant toute préparation.
Il refuse toute relance dans le même dossier. --docker crée uniquement un
PostgreSQL local jetable sans volume ; sans lui, pas d'essai d'écriture.
"""

import argparse
import copy
import json
import os
import sqlite3
import subprocess
import sys
import time
import uuid
from decimal import Decimal
from pathlib import Path
from types import SimpleNamespace

ROOT = Path(__file__).resolve().parents[1]
APP = ROOT / "app-suivi-reconciliation"


def encode(value):
    return json.dumps(value, ensure_ascii=False, indent=2, default=str)


class Audit:
    def __init__(self, args):
        self.args = args
        self.budget = json.loads((args.output / "budget.json").read_text(encoding="utf-8"))
        self.start = time.perf_counter()
        self.data = {"status": "running", "errors": [], "observations": {},
                     "benchmarks": [], "plans": [], "synthetic": True,
                     "distinct_atlas_limit": 10000, "distinct_sage_limit": 2000}

    def check(self):
        if time.time() >= self.budget["deadline_epoch"] - 15:
            raise TimeoutError("Fin du budget global")

    def save(self, phase):
        self.data.update(phase=phase, elapsed_seconds=time.perf_counter() - self.start)
        target = self.args.output / "results.json"
        temporary = target.with_suffix(".tmp")
        temporary.write_text(encode(self.data), encoding="utf-8")
        temporary.replace(target)
        print(json.dumps({"phase": phase, "elapsed_seconds": self.data["elapsed_seconds"]}), flush=True)

    def models(self):
        from django.apps import apps
        from django.db.migrations.loader import MigrationLoader
        from django.db.migrations.state import ProjectState

        models, relations = {}, []
        for model in apps.get_models():
            if model._meta.app_label not in ("reconciliation", "imports_app", "projects"):
                continue
            meta = model._meta
            models[meta.db_table] = {
                "model": meta.label,
                "explicit_indexes": [index.deconstruct() for index in meta.indexes],
                "constraints": [constraint.deconstruct() for constraint in meta.constraints],
                "indexed_fields": [field.name for field in meta.local_fields if field.db_index],
                "unique_fields": [field.name for field in meta.local_fields if field.unique],
            }
            for field in meta.local_fields:
                if field.is_relation:
                    relations.append({"from_table": meta.db_table, "field": field.column,
                                      "to_table": field.remote_field.model._meta.db_table,
                                      "django_on_delete": field.remote_field.on_delete.__name__,
                                      "nullable": field.null, "unique": field.unique})
        # Charge les migrations du disque ; aucune connexion, aucun DDL.
        loader = MigrationLoader(None, ignore_no_migrations=True)
        state = loader.project_state()
        current = ProjectState.from_apps(apps)
        differences = []
        for key, model in current.models.items():
            if key[0] not in ("reconciliation", "imports_app", "projects"):
                continue
            previous = state.models.get(key)
            if previous is None:
                differences.append({"model": ".".join(key), "difference": "absent des migrations"})
                continue
            for option in ("indexes", "constraints"):
                left = [item.deconstruct() for item in previous.options.get(option, [])]
                right = [item.deconstruct() for item in model.options.get(option, [])]
                # L'ordre de déclaration des index n'est pas leur définition SQL.
                if sorted(left, key=repr) != sorted(right, key=repr):
                    differences.append({"model": ".".join(key), "difference": option})
        self.data["model_metadata"] = models
        self.data["foreign_keys"] = relations
        self.data["model_migration_index_differences"] = differences
        self.save("model_and_migration_metadata")

    def local_readonly(self):
        path = APP / "db.sqlite3"
        if not path.exists() or Path(str(path) + "-wal").exists():
            self.data["local_readonly"] = {"available": False, "reason": "Absent ou WAL présent"}
            return
        source = sqlite3.connect(path.as_uri() + "?mode=ro&immutable=1", uri=True)
        try:
            names = [row[0] for row in source.execute(
                "SELECT name FROM sqlite_master WHERE type='table' AND "
                "(name LIKE 'reconciliation_%' OR name LIKE 'imports_app_%') ORDER BY name"
            )]
            result = {"vendor": "sqlite", "used_to_predict_postgresql_space": False,
                      "tables": {}, "indexes": [], "campaigns": []}
            for name in names:
                self.check()
                cutoff = time.monotonic() + 15
                source.set_progress_handler(lambda deadline=cutoff: int(time.monotonic() >= deadline), 10000)
                result["tables"][name] = source.execute(f'SELECT count(*) FROM "{name}"').fetchone()[0]
                for row in source.execute(f'PRAGMA index_list("{name}")'):
                    index = row[1]
                    columns = source.execute(f'PRAGMA index_info("{index}")').fetchall()
                    definition = source.execute(
                        "SELECT sql FROM sqlite_master WHERE type='index' AND name=?", (index,)
                    ).fetchone()
                    result["indexes"].append({"table": name, "index": index, "unique": bool(row[2]),
                                              "columns": [column[2] for column in columns],
                                              "sql": definition[0] if definition else None})
            result["campaigns"] = [
                {"id": row[0], "published": bool(row[1]), "current": bool(row[2]),
                 "stored_atlas": row[3], "present_atlas": row[4]}
                for row in source.execute(
                    "SELECT c.id,c.published,c.is_current,count(i.id),sum(i.present) "
                    "FROM reconciliation_campaign c LEFT JOIN reconciliation_campaigninventory i "
                    "ON i.campaign_id=c.id GROUP BY c.id ORDER BY c.id"
                )
            ]
            result["migration_count"] = source.execute("SELECT count(*) FROM django_migrations").fetchone()[0]
            result["sqlite_stat1_present"] = bool(source.execute(
                "SELECT 1 FROM sqlite_master WHERE name='sqlite_stat1'"
            ).fetchone())
            self.data["local_readonly"] = result
        except sqlite3.Error as exc:
            self.data["errors"].append({"local_metadata": type(exc).__name__})
        finally:
            source.close()
        self.save("existing_sqlite_readonly_counts_and_indexes")

    def pure_scenarios(self):
        from reconciliation.carry_compatibility import compatibility
        from reconciliation.control_index import context_values
        from reconciliation.review import effective

        base = {"source_id": "0001", "project_code": "P", "fiscal_year": 2026,
                "bap_status": "Envoyé SAGE", "currency": "EUR", "total_project_charges": "100.00",
                "total_sage_charges": None, "sage_document_number": "", "accounting_date": None,
                "sage_third_party_code": "T", "atlas_label": "Libellé", "display_bap": "B1"}
        campaign = SimpleNamespace(metadata={"amount_field": "total_sage_charges",
                                             "sage_amount_currency": "EUR"})
        old = SimpleNamespace(data=base, campaign=campaign)
        cases = []
        for label, change, expect in (
            ("unchanged", {}, False),
            ("amount_changed", {"total_project_charges": "110.00"}, True),
            ("reference_changed", {"display_bap": "B2"}, True),
            ("descriptive_extension", {"descriptive_probe": {"version": 1}}, False),
        ):
            current = SimpleNamespace(data={**base, **change}, campaign=campaign)
            corrections, reviews, absorbed = compatibility(old, current)
            assert bool(reviews) == expect
            cases.append({"scenario": label, "correction_reasons": len(corrections),
                          "review_reasons": len(reviews), "absorbed": absorbed})
        flags = {}
        for state, current in (("VALIDATED", True), ("VALIDATED", False),
                               ("DRAFT", True), ("REJECTED", True)):
            _, pending = context_values({"state": state, "current": current})
            flags[f"{state}_{current}"] = pending
            assert pending is not (state == "VALIDATED" and current)
        line = SimpleNamespace(transaction=SimpleNamespace(
            bap_status="Envoyé SAGE", sage_document_number="F1", accounting_date=None,
            total_sage_charges=Decimal(100)), values={
                "amount": {"mode": "SET", "value": "0"}, "document": {"mode": "CLEAR"}})
        resolved = effective(line)
        assert resolved["amount"] == 0 and resolved["document"] is None
        self.data["pure_scenarios"] = {"compatibility": cases, "pending_flags": flags,
                                       "zero_and_clear_preserved": True,
                                       "not_a_workflow_replay": True}
        self.save("pure_compatibility_and_effective_values")

    @staticmethod
    def size(connection, table):
        with connection.cursor() as cursor:
            cursor.execute("SELECT pg_total_relation_size(%s::regclass),pg_table_size(%s::regclass),"
                           "pg_indexes_size(%s::regclass)", [table, table, table])
            total, data, indexes = cursor.fetchone()
        return {"total_bytes": total, "table_including_toast": data, "indexes": indexes}

    def postgres(self):
        from django.db import connection, transaction
        from django.db.models import Count, Exists, OuterRef
        from reconciliation.campaigns import insert_inventory
        from reconciliation.models import (
            Campaign,
            CampaignInventory,
            CampaignSageEntry,
            MultipleControl,
        )

        from reconciliation_contract import digest

        connection.ensure_connection()
        with connection.cursor() as cursor:
            cursor.execute("SELECT current_database(),version()")
            name, version = cursor.fetchone()
            if name != "campaign_audit_disposable":
                raise ValueError("Cible non jetable")
            cursor.execute("SET statement_timeout='10000ms'")
            cursor.execute("SET lock_timeout='2000ms'")
            cursor.execute("SET transaction_timeout='30000ms'")
            cursor.execute("SET idle_in_transaction_session_timeout='30000ms'")
        self.data["postgresql"] = {"version": version, "isolated": True,
                                   "storage": "tmpfs, 1 GiB RAM, 2 CPU", "target_metrics": None}
        rows = []
        for i in range(10000):
            rows.append({"source_id": f"{i:08}", "project_code": f"P{i // 100:03}",
                         "fiscal_year": 2026, "bap_status": "Comptabilisé" if i % 5 < 4 else "Envoyé SAGE",
                         "total_project_charges": "100.00", "total_sage_charges": "100.00",
                         "sage_document_number": f"FAC{i // 5:06}", "accounting_date": "2026-01-01",
                         "sage_third_party_code": "T", "atlas_label": "Synthétique",
                         "sage_label": "Synthétique", "currency": "EUR", "display_bap": "B1",
                         "rebillable_amount": None, "planned_unit_price": None, "unit_count": None})
        self.data["synthetic_distribution"] = {"atlas": 10000, "projects": 100, "group_size": 5,
                                                "accounted": 8000, "sent": 2000, "seed": "deterministic i"}
        for count in (1000, 10000):
            for repeat in range(3):
                for case, proportion in (("initial", None), ("unchanged", 0), ("changes_5pct", .05),
                                         ("changes_50pct", .5)):
                    self.check()
                    schema = f"case_{count}_{repeat}_{case}"
                    self.create_schema(connection, schema, (CampaignInventory,))
                    previous = Campaign(pk=1, metadata={"schema_version": 3}, inventory_complete=True)
                    current = Campaign(pk=2, metadata={"schema_version": 3},
                                       previous=previous if proportion is not None else None)
                    with connection.cursor() as cursor:
                        cursor.execute("INSERT INTO reconciliation_campaign(id) VALUES(1),(2)")
                    if proportion is not None:
                        for offset in range(0, count, 500):
                            insert_inventory(previous, copy.deepcopy(rows[offset:offset + 500]))
                    sample = copy.deepcopy(rows[:count])
                    changed = int(count * (proportion or 0))
                    for row in sample[:changed]:
                        row["total_project_charges"] = "110.00"
                    metrics = {"queries": 0, "sql_execute_seconds": 0}

                    def trace(execute, sql, params, many, context, counters=metrics):
                        begin = time.perf_counter()
                        try:
                            return execute(sql, params, many, context)
                        finally:
                            counters["queries"] += 1
                            counters["sql_execute_seconds"] += time.perf_counter() - begin

                    begin = time.perf_counter()
                    with connection.execute_wrapper(trace):
                        for offset in range(0, count, 500):
                            with transaction.atomic():
                                insert_inventory(current, sample[offset:offset + 500])
                    elapsed = time.perf_counter() - begin
                    states = dict(CampaignInventory.objects.filter(campaign_id=2).values_list(
                        "change").order_by("change").annotate(n=Count("pk")))
                    expected = {"NEW": count} if proportion is None else (
                        {"UNCHANGED": count - changed, "CHANGED": changed} if changed else {"UNCHANGED": count})
                    assert states == expected
                    self.data["benchmarks"].append({"case": case, "rows": count, "repeat": repeat + 1,
                                                     "changed": changed, "seconds": elapsed,
                                                     "rows_per_second": count / elapsed,
                                                     "batch_commits": count // 500, **metrics,
                                                     "result_counts": states})
                    self.drop_schema(connection, schema)
                    self.save(f"insert_{count}_{repeat + 1}_{case}")
            # Couverture exacte de finalize_controls, et index candidat testé seulement ici.
            schema = f"coverage_{count}"
            self.create_schema(connection, schema, (CampaignInventory, CampaignSageEntry, MultipleControl))
            with connection.cursor() as cursor:
                cursor.execute("INSERT INTO reconciliation_campaign(id) VALUES(1)")
            campaign = Campaign(pk=1, metadata={"schema_version": 3})
            for offset in range(0, count, 500):
                insert_inventory(campaign, copy.deepcopy(rows[offset:offset + 500]))
            controls = {}
            for data in rows[:count]:
                from reconciliation_contract import control_identity

                key = digest(control_identity(data))
                controls[key] = MultipleControl(campaign_id=1, key=key, project_code=data["project_code"],
                                                strategy="STANDARD_BY_DOCUMENT", status="OK", data={})
            MultipleControl.objects.bulk_create(list(controls.values()), batch_size=500)
            sage = []
            for group in range(count // 5):
                data = rows[group * 5]
                key = digest(control_identity(data))
                sage.append(CampaignSageEntry(campaign_id=1, record_id=digest([group]),
                            entry_ref=digest(["entry", group]), project_code=data["project_code"],
                            fiscal_year=2026, document=data["sage_document_number"], control_key=key,
                            amount=Decimal(500), eligible=True, data={"entry": {
                                "project_code": data["project_code"], "amount": "500.00",
                                "document": data["sage_document_number"], "date": "2026-01-01"}}))
            CampaignSageEntry.objects.bulk_create(sage, batch_size=500)
            query = CampaignInventory.objects.filter(campaign_id=1, present=True,
                data__bap_status="Comptabilisé").filter(~Exists(
                    MultipleControl.objects.filter(campaign_id=1, key=OuterRef("control_key"))))
            sql, params = query.query.exists().get_compiler(connection=connection).as_sql()
            for stage in ("before_statistics", "after_statistics", "candidate_partial_index"):
                self.check()
                with connection.cursor() as cursor:
                    if stage == "after_statistics":
                        cursor.execute("ANALYZE reconciliation_campaigninventory")
                        cursor.execute("ANALYZE reconciliation_multiplecontrol")
                    if stage == "candidate_partial_index":
                        cursor.execute("CREATE INDEX audit_accounted_coverage ON reconciliation_campaigninventory "
                                       "(campaign_id,control_key) WHERE present AND "
                                       "(data -> 'bap_status') = '\"Comptabilisé\"'::jsonb")
                        cursor.execute("ANALYZE reconciliation_campaigninventory")
                    for iteration in range(3):
                        cursor.execute("EXPLAIN (ANALYZE,BUFFERS,FORMAT JSON) " + sql, params)
                        plan = cursor.fetchone()[0][0]
                        self.data["plans"].append({"rows": count, "stage": stage,
                                                   "repeat": iteration + 1, "plan": plan})
            with connection.cursor() as cursor:
                cursor.execute("SELECT pg_relation_size('audit_accounted_coverage'::regclass)")
                candidate_size = cursor.fetchone()[0]
                cursor.execute("SELECT indexname,indexdef FROM pg_indexes WHERE schemaname=%s", [schema])
                indexes = [{"name": r[0], "definition": r[1]} for r in cursor.fetchall()]
            self.data.setdefault("physical_synthetic", []).append({
                "atlas_rows": count, "sage_rows": count // 5,
                "atlas_with_candidate": self.size(connection, "reconciliation_campaigninventory"),
                "sage": self.size(connection, "reconciliation_campaignsageentry"),
                "multiple_controls": self.size(connection, "reconciliation_multiplecontrol"),
                "candidate_index_bytes": candidate_size, "actual_postgresql_indexes": indexes,
            })
            self.drop_schema(connection, schema)
            self.save(f"coverage_{count}")

    @staticmethod
    def create_schema(connection, schema, models):
        with connection.cursor() as cursor:
            cursor.execute(f'CREATE SCHEMA "{schema}"')
            cursor.execute(f'SET search_path TO "{schema}"')
            cursor.execute("CREATE TABLE reconciliation_campaign(id bigint PRIMARY KEY)")
            cursor.execute("CREATE TABLE accounts_user(id bigint PRIMARY KEY)")
        for model in models:
            with connection.schema_editor() as editor:
                editor.create_model(model)

    @staticmethod
    def drop_schema(connection, schema):
        with connection.cursor() as cursor:
            cursor.execute("SET search_path TO public")
            cursor.execute(f'DROP SCHEMA "{schema}" CASCADE')

    def run(self):
        self.models()
        self.local_readonly()
        self.pure_scenarios()
        if self.args.docker:
            self.postgres()
        else:
            self.data["postgresql"] = {"available": False, "target_metrics": None}
        self.data["status"] = "completed"
        self.save("completed")


def child(args):
    sys.path.insert(0, str(ROOT))
    sys.path.insert(0, str(APP))
    os.environ.update({"DJANGO_SETTINGS_MODULE": "config.import_test_settings",
                       "IMPORT_TEST_POSTGRES": "1" if args.docker else "0",
                       "IMPORT_TEST_HOST": "127.0.0.1", "IMPORT_TEST_PORT": str(args.port),
                       "IMPORT_TEST_DB": "campaign_audit_disposable",
                       "IMPORT_TEST_USER": "campaign_audit_test",
                       "IMPORT_TEST_PASSWORD": "disposable_local_only"})
    import django

    django.setup()
    audit = Audit(args)
    try:
        audit.run()
    except Exception as exc:  # noqa: BLE001 -- ne pas publier les valeurs d'une erreur SQL
        audit.data["status"] = "partial"
        audit.data["errors"].append({"type": type(exc).__name__})
        audit.save("partial_stop")
        raise SystemExit(2) from None


def parent(args):
    args.output.mkdir(parents=True, exist_ok=True)
    path = args.output / "budget.json"
    start = time.time()
    with path.open("x", encoding="utf-8") as target:
        target.write(encode({"start_epoch": start, "deadline_epoch": start + 900,
                             "global_limit_seconds": 900}))
    name = "campaign-audit-" + uuid.uuid4().hex[:12]
    created = False
    code = 2
    try:
        if args.docker:
            process = subprocess.run([
                "docker", "run", "--detach", "--rm", "--pull=never", "--name", name,
                "--label", "purpose=campaign-audit-disposable", "--memory=1g", "--cpus=2",
                "--tmpfs", "/var/lib/postgresql:rw,size=536870912",
                "-p", f"127.0.0.1:{args.port}:5432", "-e", "POSTGRES_DB=campaign_audit_disposable",
                "-e", "POSTGRES_USER=campaign_audit_test",
                "-e", "POSTGRES_PASSWORD=disposable_local_only", "postgres:18",
            ], capture_output=True, timeout=30, check=False)
            created = process.returncode == 0
            args.docker = created
            if created:
                import psycopg

                while True:
                    if time.time() - start > 45:
                        args.docker = False
                        break
                    try:
                        with psycopg.connect(host="127.0.0.1", port=args.port,
                                             dbname="campaign_audit_disposable", user="campaign_audit_test",
                                             password="disposable_local_only", connect_timeout=2):
                            break
                    except psycopg.OperationalError:
                        time.sleep(.5)
        command = [sys.executable, str(Path(__file__).resolve()), "--child", "--output",
                   str(args.output.resolve()), "--port", str(args.port)]
        if args.docker:
            command.append("--docker")
        try:
            code = subprocess.run(command, timeout=max(.1, start + 880 - time.time()), check=False).returncode
        except subprocess.TimeoutExpired:
            code = 124
    finally:
        cleaned = None
        if created:
            cleaned = subprocess.run(["docker", "rm", "--force", name], capture_output=True,
                                     timeout=10, check=False).returncode == 0
        budget = json.loads(path.read_text(encoding="utf-8"))
        budget.update(finished_epoch=time.time(), total_wall_seconds=time.time() - start,
                      worker_exit_code=code, container_created=created, container_removed=cleaned)
        path.write_text(encode(budget), encoding="utf-8")
    return code


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--docker", action="store_true")
    parser.add_argument("--port", type=int, default=55440)
    parser.add_argument("--output", type=Path, default=ROOT / ".work_app/campaign-import-audit-20261213")
    parser.add_argument("--child", action="store_true", help=argparse.SUPPRESS)
    args = parser.parse_args()
    if args.child:
        child(args)
    else:
        raise SystemExit(parent(args))


if __name__ == "__main__":
    main()
