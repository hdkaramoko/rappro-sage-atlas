"""Recette et mesures exclusivement sur PostgreSQL local jetable vérifié."""

import argparse
import hashlib
import io
import json
import shutil
import subprocess
import sys
import tempfile
import time
import zipfile
from pathlib import Path

from tools import lot1_import_runner as disposable

ROOT = Path(__file__).resolve().parents[1]
WORK = ROOT / ".work_app/lot3a"
REFERENCES = {
    "reference": "6f33a78e5ce6cddd9384cbcfd80c1e3a392b2613",
    "prehistory": "b21ee6740362a57a09f2a32562610dba9538d682",
}
COMMON = [
    "tools.lot3a_cases.DuplicateHistory.test_witness_history_permissions_rollback_and_carry",
    "tools.lot3a_cases.DuplicateHistory.test_duplicate_absence_return_same_then_changed",
    "tools.lot2_cases.AutonomousHistoryTests.test_absence_return_same_then_real_change_without_old_sources",
    "tools.lot2_cases.ODGHistory.test_manual_replacement_protected_before_cascade",
]


def write(path, data):
    path.write_text(
        json.dumps(data, ensure_ascii=False, indent=2, default=str), encoding="utf-8"
    )


def child(root, labels, output, timeout, *, test_runner="tools.lot1bis_runner.DiagnosticRunner"):
    disposable.verify()
    output.mkdir(parents=True, exist_ok=False)
    with tempfile.TemporaryDirectory(prefix="synthetic-", dir=output) as files:
        env = {
            **disposable.environment("postgresql"),
            "PYTHONPATH": str(root),
            "MATCHING_JOB_ROOT": files,
            "LOT1BIS_ARTIFACTS": str(output),
            "LOT1BIS_CLOCK": "1",
            "LOT1BIS_OBSERVE": "0",
            "DJANGO_SECRET_KEY": "synthetic-lot3a-only",
            "MATCHING_S3_BUCKET": "",
            "CELLAR_ADDON_HOST": "",
            "CELLAR_ADDON_KEY_ID": "",
            "CELLAR_ADDON_KEY_SECRET": "",
            "PGOPTIONS": "-c statement_timeout=20000 -c lock_timeout=2000 -c idle_in_transaction_session_timeout=60000",
        }
        command = [
            sys.executable,
            str(root / "app-suivi-reconciliation/manage.py"),
            "test",
            *labels,
            "--settings=config.import_test_settings",
            "--noinput",
            "--verbosity=2",
            f"--testrunner={test_runner}",
        ]
        write(
            output / "command.json",
            {
                "labels": labels,
                "root": root,
                "timeout_seconds": timeout,
                "history_source_hashes": {
                    filename: hashlib.sha256(
                        (
                            root / "app-suivi-reconciliation/reconciliation" / filename
                        ).read_bytes()
                    ).hexdigest()
                    for filename in (
                        "history.py",
                        "history_sources.py",
                        "history_duplicates.py",
                    )
                    if (
                        root / "app-suivi-reconciliation/reconciliation" / filename
                    ).exists()
                },
            },
        )
        started = time.monotonic()
        with (output / "run.log").open("w", encoding="utf-8") as log:
            process = subprocess.Popen(
                command,
                cwd=root / "app-suivi-reconciliation",
                env=env,
                stdout=log,
                stderr=subprocess.STDOUT,
            )
            try:
                code = process.wait(timeout=timeout)
            except subprocess.TimeoutExpired:
                subprocess.run(
                    ["taskkill", "/PID", str(process.pid), "/T", "/F"],
                    capture_output=True,
                    check=False,
                )
                code = 124
        write(
            output / "result.json",
            {"exit_code": code, "seconds": time.monotonic() - started},
        )
    print((output / "run.log").read_text(encoding="utf-8")[-3500:])
    return code


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "action", choices=("prepare", "start", "stop", "test", "measure")
    )
    parser.add_argument("--reference", action="store_true")
    parser.add_argument("--simulation-only", action="store_true")
    parser.add_argument("--name", default="final")
    parser.add_argument(
        "--variant", choices=("paired", "before", "after"), default="paired"
    )
    args = parser.parse_args()
    disposable.FOLDER = WORK / "server"
    WORK.mkdir(parents=True, exist_ok=True)
    if args.action == "prepare":
        started = time.monotonic()
        for name, commit in REFERENCES.items():
            target = WORK / name
            target.mkdir(exist_ok=False)
            data = subprocess.check_output(
                ["git", "archive", "--format=zip", commit], cwd=ROOT
            )
            with zipfile.ZipFile(io.BytesIO(data)) as archive:
                archive.extractall(target)
            for filename in ("lot3a_cases.py", "lot2_cases.py"):
                shutil.copyfile(ROOT / "tools" / filename, target / "tools" / filename)
            # Les fixtures historiques lancent le Python de .venv à la racine.
            link = str(target / ".venv").replace("'", "''")
            environment = str(ROOT / "app-suivi-reconciliation/.venv").replace(
                "'", "''"
            )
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
            WORK / "measurement-budget.json",
            {"limit_seconds": 900, "spent_seconds": time.monotonic() - started},
        )
        write(WORK / "references.json", REFERENCES)
        return
    if args.action == "start":
        state_path = disposable.FOLDER / "container.json"
        if state_path.exists() and json.loads(
            state_path.read_text(encoding="utf-8")
        ).get("removed_epoch"):
            state_path.rename(state_path.with_name(f"retired-{time.time_ns()}.json"))
        disposable.start()
        return
    if args.action == "stop":
        state = disposable.verify()
        subprocess.run(
            ["docker", "rm", "--force", state["name"]],
            check=True,
            capture_output=True,
            timeout=10,
        )
        state["removed_epoch"] = time.time()
        write(disposable.FOLDER / "container.json", state)
        return
    if args.action == "measure":
        budget_path = WORK / "measurement-budget.json"
        budget = json.loads(budget_path.read_text(encoding="utf-8"))
        if not budget.get("container_preparation_allowance_seconds"):
            # Couvre démarrage, vérification et arrêt du conteneur, y compris
            # les délais de démarrage (aucune attente humaine imputée aux essais).
            budget["container_preparation_allowance_seconds"] = 60
            budget["spent_seconds"] += 60
            write(budget_path, budget)
        for name, root in (("before", WORK / "prehistory"), ("after", ROOT)):
            if args.variant not in ("paired", name):
                continue
            remaining = budget["limit_seconds"] - budget["spent_seconds"] - 15
            if remaining < 20:
                raise RuntimeError("Budget cumulé de mesure épuisé ; aucune relance.")
            started = time.monotonic()
            try:
                code = child(
                    root,
                    ["tools.lot3a_cases.StorageStudy.test_measure"],
                    WORK / f"{args.name}-{name}",
                    min(remaining, 400),
                )
            finally:
                budget["spent_seconds"] += time.monotonic() - started
                write(budget_path, budget)
            if code:
                raise SystemExit(code)
        return
    labels = list(COMMON)
    if not args.reference:
        labels.extend(
            [
                "tools.lot3a_cases.RetentionSafety.test_readonly_global_dependencies_and_damaged_coverage",
                "tools.lot3a_cases.RetentionSafety.test_interruption_and_ambiguous_publication_never_authorize",
                "reconciliation.test_collective_validation.CollectiveTests.test_savepoint_rolls_back_first_decision_if_second_fails",
            ]
        )
    if args.simulation_only:
        labels = [label for label in labels if ".RetentionSafety." in label]
        if not labels:
            raise ValueError("La simulation n'existe pas dans la référence.")
    root = WORK / "reference" if args.reference else ROOT
    raise SystemExit(child(root, labels, WORK / args.name, 240))


if __name__ == "__main__":
    main()
