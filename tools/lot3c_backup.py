"""Vérificateur séparé : uniquement les cibles PostgreSQL jetables de la recette 3C."""

import argparse
import hashlib
import hmac
import json
import os
import subprocess
import time
import uuid
from contextlib import ExitStack
from pathlib import Path

import psycopg
from psycopg import sql


def fingerprint(db):
    result = {}
    for (table,) in db.execute(
        "SELECT tablename FROM pg_tables WHERE schemaname='public' ORDER BY tablename"
    ):
        state, count = hashlib.sha256(), 0
        for (raw,) in db.execute(
            sql.SQL(
                "SELECT to_jsonb(t)::text FROM {} t ORDER BY to_jsonb(t)::text"
            ).format(sql.Identifier(table))
        ):
            state.update(raw.encode() + b"\n")
            count += 1
        result[table] = [count, state.hexdigest()]
    constraints = db.execute(
        "SELECT conrelid::regclass::text, conname, pg_get_constraintdef(oid), convalidated FROM pg_constraint WHERE connamespace='public'::regnamespace ORDER BY 1,2"
    ).fetchall()
    return {"tables": result, "constraints": constraints}


def verified_container():
    from tools import lot1_import_runner as disposable
    from tools.lot3b_run import verified_target

    disposable.FOLDER = Path(__file__).resolve().parents[1] / ".work_app/lot3c/server-B"
    disposable.PORT = 55443
    return verified_target("B")["name"]


def restore(container, dump):
    destination = "lot3c_restore_" + uuid.uuid4().hex[:12]
    subprocess.run(
        [
            "docker",
            "exec",
            container,
            "createdb",
            "-U",
            "lot1_import_test",
            "-T",
            "template0",
            destination,
        ],
        capture_output=True,
        check=True,
        timeout=10,
    )
    with Path(dump).open("rb") as stream:
        subprocess.run(
            [
                "docker",
                "exec",
                "-i",
                container,
                "pg_restore",
                "-U",
                "lot1_import_test",
                "--single-transaction",
                "--exit-on-error",
                "--no-owner",
                "--no-acl",
                "--dbname=" + destination,
            ],
            stdin=stream,
            capture_output=True,
            check=True,
            timeout=30,
        )
    return destination


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--plan", required=True)
    parser.add_argument("--folder", required=True)
    parser.add_argument("--key-file")
    parser.add_argument("--restore-again", action="store_true")
    args = parser.parse_args()
    os.environ.setdefault("DJANGO_SETTINGS_MODULE", "config.import_test_settings")
    import django

    django.setup()
    from django.db import connection, transaction
    from django.test import override_settings
    from reconciliation.retention_gate import exclusive
    from reconciliation.retention_plan import canonical, target_identity
    from reconciliation.retention_receipt import file_sha256, key_bytes
    from reconciliation.retention_service import read_report
    from reconciliation.retention_writer import lock_tables, revision

    target = connection.settings_dict
    if (
        target["NAME"] != "test_lot1_import_test"
        or target["HOST"] != "127.0.0.1"
        or str(target["PORT"]) != "55443"
    ):
        raise ValueError("Vérificateur réservé à la cible synthétique B")
    container = verified_container()
    plan = json.loads(Path(args.plan).read_text(encoding="utf-8"))
    folder = Path(args.folder)
    folder.mkdir(exist_ok=True, parents=True)
    dump = folder / "before-reduction.dump"
    params = {
        "host": "127.0.0.1",
        "port": 55443,
        "user": "lot1_import_test",
        "password": "disposable_local_only",
        "connect_timeout": 3,
    }
    with (
        override_settings(
            CAMPAIGN_RETENTION_ENVIRONMENT_ID=plan["target"]["environment"]
        ),
        ExitStack() as locks,
    ):
        if not args.restore_again:
            locks.enter_context(exclusive())
            if (
                read_report(selected=plan["selected_campaign_id"])["plan"][
                    "plan_sha256"
                ]
                != plan["plan_sha256"]
            ):
                raise ValueError("Révision source différente avant sauvegarde")
            locks.enter_context(transaction.atomic())
            lock_tables()
            if revision() != plan["data_revision_sha256"]:
                raise ValueError("Source modifiée avant les verrous de sauvegarde")
            data = subprocess.run(
                [
                    "docker",
                    "exec",
                    container,
                    "pg_dump",
                    "-U",
                    "lot1_import_test",
                    "-Fc",
                    "--dbname=test_lot1_import_test",
                ],
                capture_output=True,
                check=True,
                timeout=30,
            ).stdout
            dump.write_bytes(data)  # fichier externe au conteneur source
        restored_name = restore(container, dump)
        with psycopg.connect(dbname=restored_name, **params) as restored:
            actual = fingerprint(restored)
            restored_id = target_identity(database_connection=restored)[
                "identity_sha256"
            ]
        if args.restore_again:
            expected = json.loads(
                (folder / "verification.json").read_text(encoding="utf-8")
            )
            if json.loads(json.dumps(actual)) != expected:
                raise ValueError(
                    "Restauration après réduction différente de l'état initial"
                )
            (folder / "restored-after.json").write_text(
                json.dumps(
                    {
                        "database": restored_name,
                        "tables_equal": True,
                        "constraints_equal": True,
                        "table_count": len(actual["tables"]),
                    }
                ),
                encoding="utf-8",
            )
            return
        with psycopg.connect(dbname="test_lot1_import_test", **params) as source:
            if fingerprint(source) != actual:
                raise ValueError("Sauvegarde et restauration différentes de la source")
        (folder / "verification.json").write_text(
            json.dumps(actual, sort_keys=True), encoding="utf-8"
        )
        body = {
            "version": 2,
            "campaign_id": plan["selected_campaign_id"],
            "source_target_sha256": target_identity()["identity_sha256"],
            "source_revision_sha256": plan["data_revision_sha256"],
            "source_plan_sha256": plan["plan_sha256"],
            "code_revision_sha256": plan["code_revision_sha256"],
            "dump_file": str(dump.resolve()),
            "dump_sha256": file_sha256(dump),
            "verified_epoch": time.time(),
            "restored_target_sha256": restored_id,
            "tables_equal": True,
            "constraints_equal": True,
            "verification_sha256": hashlib.sha256(canonical(actual)).hexdigest(),
        }
        if (
            body["source_target_sha256"] != plan["target"]["identity_sha256"]
            or body["source_target_sha256"] == restored_id
        ):
            raise ValueError("Cibles de sauvegarde et restauration invalides")
        receipt = {
            "body": body,
            "signature": hmac.new(
                key_bytes(args.key_file), canonical(body), hashlib.sha256
            ).hexdigest(),
        }
        (folder / "receipt.json").write_text(json.dumps(receipt), encoding="utf-8")


if __name__ == "__main__":
    main()
