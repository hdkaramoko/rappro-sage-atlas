"""Tests et mesures du lot 1, exclusivement en environnements jetables.

start crée un PostgreSQL Docker sans volume ; stop retire ce seul conteneur.
test utilise des bases Django de test et fichiers temporaires isolés.
before/after partagent un budget unique de 900 s, jamais réinitialisé.
"""

import argparse
import json
import os
import subprocess
import sys
import tempfile
import time
import uuid
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
APP = ROOT / "app-suivi-reconciliation"
FOLDER = ROOT / ".work_app/lot1-imports"
PORT = 55441


def environment(engine):
    return {**os.environ, "DJANGO_SETTINGS_MODULE": "config.import_test_settings",
            "IMPORT_TEST_POSTGRES": "1" if engine == "postgresql" else "0",
            "IMPORT_TEST_HOST": "127.0.0.1", "IMPORT_TEST_PORT": str(PORT),
            "IMPORT_TEST_DB": "lot1_import_test", "IMPORT_TEST_USER": "lot1_import_test",
            "IMPORT_TEST_PASSWORD": "disposable_local_only", "MATCHING_JOB_RUNNER": "local",
            "MATCHING_STORAGE_BACKEND": "filesystem", "AWS_EC2_METADATA_DISABLED": "true",
            "PYTHONIOENCODING": "utf-8", "PYTHONHASHSEED": "0", "DJANGO_DEBUG": "false"}


def write(path, value):
    path.write_text(json.dumps(value, ensure_ascii=False, indent=2, default=str), encoding="utf-8")


def verify():
    import psycopg

    state = json.loads((FOLDER / "container.json").read_text(encoding="utf-8"))
    if not state["name"].startswith("lot1-import-"):
        raise ValueError("Conteneur non reconnu")
    result = subprocess.run(["docker", "inspect", "--format", '{{index .Config.Labels "purpose"}}',
                             state["name"]], capture_output=True, text=True, timeout=5, check=True)
    if result.stdout.strip() != "lot1-import-disposable":
        raise ValueError("Isolation non vérifiée")
    with psycopg.connect(host="127.0.0.1", port=PORT, dbname="lot1_import_test", user="lot1_import_test",
                         password="disposable_local_only", connect_timeout=3) as conn:
        assert conn.execute("SELECT current_database()").fetchone()[0] == "lot1_import_test"
    return state


def start():
    FOLDER.mkdir(parents=True, exist_ok=True)
    state_path = FOLDER / "container.json"
    if state_path.exists():
        verify()
        return
    name = "lot1-import-" + uuid.uuid4().hex[:12]
    subprocess.run(["docker", "run", "--detach", "--rm", "--pull=never", "--name", name,
                    "--label", "purpose=lot1-import-disposable", "--memory=2g", "--cpus=2",
                    "--tmpfs", "/var/lib/postgresql:rw,size=1073741824",
                    "-p", f"127.0.0.1:{PORT}:5432", "-e", "POSTGRES_DB=lot1_import_test",
                    "-e", "POSTGRES_USER=lot1_import_test",
                    "-e", "POSTGRES_PASSWORD=disposable_local_only", "postgres:18"],
                   check=True, capture_output=True, timeout=30)
    write(state_path, {"name": name, "created_epoch": time.time()})
    until = time.monotonic() + 30
    while True:
        try:
            verify()
            break
        except Exception:
            if time.monotonic() > until:
                raise
            time.sleep(.5)
    print("PostgreSQL jetable vérifié sur 127.0.0.1:55441", flush=True)


def test(args):
    if args.engine == "postgresql":
        verify()
    FOLDER.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(prefix="lot1-files-", dir=FOLDER) as files:
        env = {**environment(args.engine), "MATCHING_JOB_ROOT": files,
               "LOT1_ORIGINAL_INVENTORY": "1" if args.original else "0",
               "LOT1_ARTIFACT_DIR": str((FOLDER / args.log).resolve())}
        (FOLDER / args.log).mkdir(exist_ok=True)
        command = [sys.executable, str(APP / "manage.py"), "test", *args.labels,
                   "--settings=config.import_test_settings", "--noinput", "--verbosity=2",
                   "--testrunner=tools.lot1_test_runner.Lot1Runner"]
        path = FOLDER / (args.log + ".log")
        with path.open("w", encoding="utf-8") as log:
            result = subprocess.run(command, cwd=APP, env=env, stdout=log, stderr=subprocess.STDOUT,
                                    timeout=600, check=False)
        lines = path.read_text(encoding="utf-8").splitlines()
        print("\n".join(lines[-35:]), flush=True)
        print(json.dumps({"exit_code": result.returncode, "log": path.name}), flush=True)
        return result.returncode


def benchmark(args):
    verify()
    budget_path = FOLDER / "budget.json"
    now = time.time()
    if args.action == "before":
        with budget_path.open("x", encoding="utf-8") as target:
            json.dump({"start_epoch": now, "deadline_epoch": now + 900, "limit_seconds": 900}, target)
    budget = json.loads(budget_path.read_text(encoding="utf-8"))
    if args.action in budget:
        raise ValueError("Phase déjà mesurée : compteur conservé")
    remaining = budget["deadline_epoch"] - time.time() - 15
    if remaining <= 0:
        raise TimeoutError("Budget cumulé épuisé ; ne pas relancer")
    begin = time.time()
    code = 124
    try:
        for engine in ("postgresql", "sqlite"):
            env = {**environment(engine), "LOT1_BENCH_ENGINE": engine, "LOT1_RUN_FOLDER": str(FOLDER)}
            command = [sys.executable, str(ROOT / "tools/lot1_import_benchmark.py"), args.action]
            remaining = budget["deadline_epoch"] - time.time() - 15
            if remaining <= 0:
                raise TimeoutError("Budget global atteint")
            code = subprocess.run(command, cwd=ROOT, env=env, timeout=remaining, check=False).returncode
            if code:
                break
    finally:
        budget[args.action] = {"seconds": time.time() - begin, "exit_code": code}
        budget["elapsed_wall_seconds"] = time.time() - budget["start_epoch"]
        write(budget_path, budget)
    return code


def main():
    global FOLDER
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("action", choices=("start", "stop", "test", "before", "after", "confirm"))
    parser.add_argument("labels", nargs="*")
    parser.add_argument("--engine", choices=("postgresql", "sqlite"), default="postgresql")
    parser.add_argument("--log", default="functional")
    parser.add_argument("--original", action="store_true", help="Témoin HEAD en mémoire, tests uniquement")
    parser.add_argument("--output", type=Path, default=FOLDER, help="Dossier d'une étude indépendante")
    args = parser.parse_args()
    FOLDER = args.output.resolve()
    if args.action == "start":
        start()
    elif args.action == "stop":
        state = verify()
        subprocess.run(["docker", "rm", "--force", state["name"]], check=True,
                       capture_output=True, timeout=10)
        state["removed_epoch"] = time.time()
        write(FOLDER / "container.json", state)
    elif args.action == "test":
        raise SystemExit(test(args))
    else:
        raise SystemExit(benchmark(args))


if __name__ == "__main__":
    main()
