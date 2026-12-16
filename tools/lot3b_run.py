"""Recette 3B : références immuables, PostgreSQL jetables, aucune cible applicative."""

import argparse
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
WORK = ROOT / ".work_app/lot3b"
REFERENCE = "cb787fa9ccc2944751201597ff5133ba84455d64"
COMMON = [
    "tools.lot2_cases.AutonomousHistoryTests.test_absence_return_same_then_real_change_without_old_sources",
    "tools.lot2_cases.ODGHistory.test_manual_replacement_protected_before_cascade",
    "reconciliation.test_collective_validation.CollectiveTests.test_savepoint_rolls_back_first_decision_if_second_fails",
    "tools.lot3b_cases.HistoricalReaders.test_campaign_review_export_and_exact_source",
]


def write(path, data):
    path.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")


def verified_target(variant):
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
    if ports.get("5432/tcp") != [
        {"HostIp": "127.0.0.1", "HostPort": str(disposable.PORT)}
    ]:
        raise RuntimeError("Port du conteneur différent de la cible Django")
    state.update(variant=variant, port=disposable.PORT)
    write(disposable.FOLDER / "container.json", state)
    return state


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("action", choices=("prepare", "start", "stop", "test"))
    parser.add_argument("--variant", choices=("A", "B"), default="B")
    parser.add_argument(
        "--suite", choices=("common", "guards", "restore", "all"), default="all"
    )
    parser.add_argument("--name", default="final")
    args = parser.parse_args()
    WORK.mkdir(parents=True, exist_ok=True)
    if args.action == "prepare":
        target = WORK / "A"
        target.mkdir(exist_ok=False)
        archive = subprocess.check_output(
            ["git", "archive", "--format=zip", REFERENCE], cwd=ROOT
        )
        with zipfile.ZipFile(io.BytesIO(archive)) as bundle:
            bundle.extractall(target)
        write(
            WORK / "reference.json",
            {
                "commit": REFERENCE,
                "branch": "dev-feature-export",
                "initial_status": "clean",
            },
        )
        link = str(target / ".venv").replace("'", "''")
        venv = str(ROOT / "app-suivi-reconciliation/.venv").replace("'", "''")
        subprocess.run(
            [
                "powershell",
                "-NoProfile",
                "-Command",
                f"New-Item -ItemType Junction -Path '{link}' -Target '{venv}' | Out-Null",
            ],
            check=True,
            capture_output=True,
        )
        return
    disposable.FOLDER = WORK / f"server-{args.variant}"
    disposable.PORT = 55442 if args.variant == "A" else 55443
    if args.action == "start":
        state_path = disposable.FOLDER / "container.json"
        if state_path.exists() and json.loads(
            state_path.read_text(encoding="utf-8")
        ).get("removed_epoch"):
            state_path.rename(state_path.with_name(f"retired-{time.time_ns()}.json"))
        disposable.start()
        verified_target(args.variant)
        return
    state = verified_target(args.variant)
    if args.action == "stop":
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
    if args.variant == "A":
        shutil.copyfile(ROOT / "tools/lot3b_cases.py", root / "tools/lot3b_cases.py")
    os.environ["LOT3ABIS_VARIANT"] = args.variant
    os.environ["LOT3B_CONTAINER"] = state["name"]
    os.environ["LOT3B_VARIANT"] = args.variant
    labels = list(COMMON) if args.suite in ("common", "all") else []
    if args.variant == "B":
        if args.suite in ("guards", "all"):
            labels += [
                "tools.lot3b_cases.GuardSafety.test_readonly_plans_and_refusals",
                "tools.lot3b_cases.GuardSafety.test_revision_consumer_and_interruption",
            ]
        if args.suite in ("restore", "all"):
            labels += [
                "tools.lot3b_cases.Restoration.test_native_backup_restore_in_another_database"
            ]
    if not labels:
        raise ValueError("Aucun test ciblé sélectionné")
    raise SystemExit(
        child(
            root,
            labels,
            WORK / f"{args.name}-{args.variant}",
            300,
            test_runner="tools.lot3abis_runner.PairedRunner",
        )
    )


if __name__ == "__main__":
    main()
