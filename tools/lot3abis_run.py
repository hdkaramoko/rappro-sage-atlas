"""Copies fidèles du travail local, deux PostgreSQL jetables, budget partagé."""

import argparse
import hashlib
import io
import json
import os
import shutil
import subprocess
import time
import zipfile
from pathlib import Path

from tools import lot1_import_runner as disposable
from tools.lot3a_run import child

ROOT = Path(__file__).resolve().parents[1]
WORK = ROOT / ".work_app/lot3abis"


def write(path, value):
    path.write_text(json.dumps(value, ensure_ascii=False, indent=2), encoding="utf-8")


def verified_target(variant):
    import psycopg

    state = disposable.verify()
    ports = json.loads(
        subprocess.check_output(
            [
                "docker",
                "inspect",
                "--format",
                "{{json .NetworkSettings.Ports}}",
                state["name"],
            ],
            text=True,
            timeout=5,
        )
    )
    expected = [{"HostIp": "127.0.0.1", "HostPort": str(disposable.PORT)}]
    if ports.get("5432/tcp") != expected:
        raise RuntimeError("Port du conteneur différent de la cible Django")
    with psycopg.connect(
        host="127.0.0.1",
        port=disposable.PORT,
        dbname="lot1_import_test",
        user="lot1_import_test",
        password="disposable_local_only",
        connect_timeout=3,
    ) as conn:
        version, system_id = conn.execute(
            "SELECT current_setting('server_version_num'), system_identifier::text FROM pg_control_system()"
        ).fetchone()
    if not 180000 <= int(version) < 190000:
        raise RuntimeError("PostgreSQL 18 requis")
    other = WORK / f"server-{'B' if variant == 'A' else 'A'}/container.json"
    if (
        other.exists()
        and json.loads(other.read_text(encoding="utf-8")).get("system_identifier")
        == system_id
    ):
        raise RuntimeError("Les deux instances ne sont pas indépendantes")
    state.update(port=disposable.PORT, variant=variant, system_identifier=system_id)
    write(disposable.FOLDER / "container.json", state)
    return state


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "action", choices=("prepare", "start", "stop", "test", "measure")
    )
    parser.add_argument("--variant", choices=("A", "B"), default="B")
    parser.add_argument("--profile", choices=("auto", "mixed"), default="auto")
    parser.add_argument("--name", default="final")
    parser.add_argument("--compat-only", action="store_true")
    args = parser.parse_args()
    WORK.mkdir(parents=True, exist_ok=True)
    if args.action == "prepare":
        started = time.monotonic()
        status = subprocess.check_output(
            ["git", "status", "--short"], cwd=ROOT, text=True
        )
        head = subprocess.check_output(
            ["git", "rev-parse", "HEAD"], cwd=ROOT, text=True
        ).strip()
        target = WORK / "A"
        target.mkdir(exist_ok=False)
        archive = subprocess.check_output(
            ["git", "archive", "--format=zip", head], cwd=ROOT
        )
        with zipfile.ZipFile(io.BytesIO(archive)) as bundle:
            bundle.extractall(target)
        changed = subprocess.check_output(
            ["git", "diff", "--name-only", "HEAD"], cwd=ROOT, text=True
        ).splitlines()
        untracked = subprocess.check_output(
            ["git", "ls-files", "--others", "--exclude-standard"], cwd=ROOT, text=True
        ).splitlines()
        hashes = {}
        for name in changed + untracked:
            if name.startswith("tools/lot3abis"):
                continue
            source = ROOT / name
            if source.is_file():
                destination = target / name
                destination.parent.mkdir(parents=True, exist_ok=True)
                shutil.copyfile(source, destination)
                hashes[name] = hashlib.sha256(source.read_bytes()).hexdigest()
            else:
                raise RuntimeError(
                    "Suppression locale à examiner avant copie de référence"
                )
        link = str(target / ".venv").replace("'", "''")
        environment = str(ROOT / "app-suivi-reconciliation/.venv").replace("'", "''")
        subprocess.run(
            [
                "powershell",
                "-NoProfile",
                "-Command",
                f"New-Item -ItemType Junction -Path '{link}' -Target '{environment}' | Out-Null",
            ],
            check=True,
            capture_output=True,
        )
        write(
            WORK / "reference.json",
            {"head": head, "initial_status": status, "local_files_sha256": hashes},
        )
        write(
            WORK / "budget.json",
            {
                "limit_seconds": 900,
                "spent_seconds": time.monotonic() - started,
                "container_allowance_seconds": 60,
            },
        )
        return
    disposable.FOLDER = WORK / f"server-{args.variant}"
    disposable.PORT = 55442 if args.variant == "A" else 55443
    if args.action == "start":
        disposable.start()
        verified_target(args.variant)
        print(f"Cible {args.variant} vérifiée sur 127.0.0.1:{disposable.PORT}")
        return
    if args.action == "stop":
        state = verified_target(args.variant)
        subprocess.run(
            ["docker", "rm", "--force", state["name"]],
            check=True,
            capture_output=True,
            timeout=10,
        )
        state["removed_epoch"] = time.time()
        write(disposable.FOLDER / "container.json", state)
        return
    root = WORK / "A" if args.variant == "A" else ROOT
    verified_target(args.variant)
    os.environ["LOT3ABIS_VARIANT"] = args.variant
    if args.variant == "A":
        shutil.copyfile(
            ROOT / "tools/lot3abis_cases.py", root / "tools/lot3abis_cases.py"
        )
        shutil.copyfile(
            ROOT / "tools/lot3abis_runner.py", root / "tools/lot3abis_runner.py"
        )
    if args.action == "measure":
        budget_path = WORK / "budget.json"
        budget = json.loads(budget_path.read_text(encoding="utf-8"))
        reserve = 220 if args.variant == "A" else 15
        remaining = (
            budget["limit_seconds"]
            - budget["spent_seconds"]
            - budget["container_allowance_seconds"]
            - reserve
        )
        if remaining < 20:
            raise RuntimeError("Budget cumulé insuffisant ; aucune mesure lancée")
        started = time.monotonic()
        try:
            code = child(
                root,
                [f"tools.lot3abis_cases.StorageStudy.test_{args.profile}"],
                WORK / f"{args.name}-{args.profile}-{args.variant}",
                min(240, remaining),
                test_runner="tools.lot3abis_runner.PairedRunner",
            )
        finally:
            budget["spent_seconds"] += time.monotonic() - started
            write(budget_path, budget)
        raise SystemExit(code)
    labels = [
        "tools.lot3abis_cases.FormatCompatibility.test_occurrences_legacy_chain_replay_and_rollback",
        "tools.lot3a_cases.DuplicateHistory.test_witness_history_permissions_rollback_and_carry",
        "tools.lot3a_cases.DuplicateHistory.test_duplicate_absence_return_same_then_changed",
        "tools.lot2_cases.AutonomousHistoryTests.test_absence_return_same_then_real_change_without_old_sources",
        "tools.lot2_cases.ODGHistory.test_manual_replacement_protected_before_cascade",
    ]
    if args.variant == "B":
        labels.extend(
            [
                "tools.lot3a_cases.RetentionSafety.test_readonly_global_dependencies_and_damaged_coverage",
                "tools.lot3a_cases.RetentionSafety.test_interruption_and_ambiguous_publication_never_authorize",
                "reconciliation.test_collective_validation.CollectiveTests.test_savepoint_rolls_back_first_decision_if_second_fails",
                "tools.lot3abis_cases.ConcurrencySafety.test_identical_contents_concurrently",
            ]
        )
    if args.compat_only:
        labels = labels[:1]
    raise SystemExit(
        child(
            root,
            labels,
            WORK / f"{args.name}-{args.variant}",
            240,
            test_runner="tools.lot3abis_runner.PairedRunner",
        )
    )


if __name__ == "__main__":
    main()
