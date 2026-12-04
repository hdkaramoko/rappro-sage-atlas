"""Validation locale isolée : python -m examples.run_postgresql_tests check|migrate|test.

Démarrer au préalable : docker compose -f compose.test.yml up -d --wait
Les variables de connexion du shell et le .env métier ne sont pas modifiés.
"""
import argparse
import os
from pathlib import Path
import subprocess
import sys

ROOT = Path(__file__).resolve().parents[1]
LABELS = [
    "imports_app.test_resumable", "imports_app.test_job_actions", "imports_app.test_jobs",
    "imports_app.test_postgres_import", "imports_app.test_progress", "reconciliation.test_campaigns",
    "imports_app.test_metrics", "imports_app.test_persistent_set",
    "reconciliation.test_import_batches", "reconciliation.test_collective_validation",
    "reconciliation.test_multiples", "reconciliation.test_auto_validation",
    "reconciliation.test_accounting", "reconciliation.test_business",
    "reconciliation.test_odg", "reconciliation.test_ods_labels", "reconciliation.test_ods_bap_filters",
]
CHECK = """
import json
from django.db import connection
assert connection.vendor == 'postgresql', connection.vendor
assert connection.settings_dict['HOST'] == '127.0.0.1'
assert str(connection.settings_dict['PORT']) == '55438'
assert connection.settings_dict['NAME'] == 'imports_local'
with connection.cursor() as cursor:
    cursor.execute('SELECT version(), current_database(), current_user, inet_server_port()')
    row = cursor.fetchone()
    assert connection.pg_version // 10000 == 18, row
    print(json.dumps({'vendor': connection.vendor, 'pg_version': connection.pg_version,
                      'server': row, 'host_port': connection.settings_dict['PORT']}))
"""


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("action", choices=["check", "migrate", "test", "benchmark"])
    parser.add_argument("labels", nargs="*")
    args = parser.parse_args()
    environment = {**os.environ, "DJANGO_SETTINGS_MODULE": "config.import_test_settings",
                   "IMPORT_TEST_POSTGRES": "1", "IMPORT_TEST_HOST": "127.0.0.1",
                   "IMPORT_TEST_PORT": "55438", "IMPORT_TEST_DB": "imports_local",
                   "IMPORT_TEST_USER": "imports_local", "IMPORT_TEST_PASSWORD": "imports_local_only",
                   "PYTHONIOENCODING": "utf-8", "MATCHING_STORAGE_BACKEND": "filesystem"}
    manage = [sys.executable, str(ROOT / "app-suivi-reconciliation/manage.py")]
    subprocess.run([*manage, "shell", "-c", CHECK], env=environment, cwd=ROOT, check=True)
    if args.action == "check":
        return
    if args.action == "benchmark":
        command = [sys.executable, "-m", "examples.benchmark_import_absences_postgresql", *args.labels]
    elif args.action == "migrate":
        command = [*manage, "migrate", "--noinput", "--settings=config.import_test_settings"]
    else:
        command = [*manage, "test", *(args.labels or LABELS), "--noinput", "--verbosity=2",
                   "--settings=config.import_test_settings"]
    log_path = ROOT / "prompts" / f"audit_postgresql18_{args.action}_latest.log"
    log_path.parent.mkdir(exist_ok=True)
    print(f"Exécution et journal : {log_path}", flush=True)
    with log_path.open("w", encoding="utf-8") as log:
        subprocess.run(command, env=environment, cwd=ROOT, check=True, stdout=log, stderr=subprocess.STDOUT)


if __name__ == "__main__":
    main()
