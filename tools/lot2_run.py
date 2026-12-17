"""Recette ciblée du lot 2, référence isolée et PostgreSQL jetable."""

import argparse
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
WORK = ROOT / ".work_app/lot2"


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("action", choices=("prepare", "start", "stop", "test"))
    parser.add_argument("--suite", choices=("main", "final"), default="main")
    parser.add_argument("--name")
    parser.add_argument("--reference", action="store_true")
    args = parser.parse_args()
    disposable.FOLDER = WORK / "server"
    if args.action == "prepare":
        target = WORK / "reference"
        target.mkdir(parents=True, exist_ok=False)
        data = subprocess.check_output(
            [
                "git",
                "archive",
                "--format=zip",
                "b21ee6740362a57a09f2a32562610dba9538d682",
            ],
            cwd=ROOT,
        )
        with zipfile.ZipFile(io.BytesIO(data)) as archive:
            archive.extractall(target)
        shutil.copyfile(ROOT / "tools/lot2_cases.py", target / "tools/lot2_cases.py")
        print("Référence isolée b21ee67 prête ; aucune modification de branche.")
        return
    if args.action == "start":
        state_path = disposable.FOLDER / "container.json"
        if state_path.exists():
            state = json.loads(state_path.read_text(encoding="utf-8"))
            if state.get("removed_epoch"):
                retired = state_path.with_name(f"container-retired-{time.time_ns()}.json")
                state_path.rename(retired)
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
        disposable.write(disposable.FOLDER / "container.json", state)
        return
    engine = "postgresql"
    disposable.verify()
    labels = ["tools.lot2_cases"]
    if args.suite == "final":
        from tools.lot1bis_diagnostic import TARGETS

        labels.extend(
            [
                *TARGETS,
                "reconciliation.test_group_review.GroupReviewTests.test_prepare_no_writes_determinism_and_confirmation_replay",
                "reconciliation.test_partial_allocation.PartialAllocationTests.test_refusal_releases_only_one_validated_part",
                "reconciliation.test_collective_validation.CollectiveTests.test_savepoint_rolls_back_first_decision_if_second_fails",
                "reconciliation.test_group_review.GroupReviewTests.test_mid_decision_failure_rolls_back_everything",
            ]
        )
    output = WORK / (args.name or args.suite)
    output.mkdir(parents=True, exist_ok=False)
    with tempfile.TemporaryDirectory(prefix="files-", dir=output) as files:
        source_root = WORK / "reference" if args.reference else ROOT
        env = {
            **disposable.environment(engine),
            "PYTHONPATH": str(source_root),
            "MATCHING_JOB_ROOT": files,
            "LOT1BIS_ARTIFACTS": str(output),
            "LOT1BIS_CLOCK": "1",
            "LOT1BIS_OBSERVE": "0",
            "DJANGO_SECRET_KEY": "synthetic-lot2-only",
            "MATCHING_S3_BUCKET": "",
            "CELLAR_ADDON_HOST": "",
            "CELLAR_ADDON_KEY_ID": "",
            "CELLAR_ADDON_KEY_SECRET": "",
            "PGOPTIONS": "-c statement_timeout=20000 -c lock_timeout=10000 -c idle_in_transaction_session_timeout=60000",
        }
        command = [
            sys.executable,
            str(source_root / "app-suivi-reconciliation/manage.py"),
            "test",
            *labels,
            "--settings=config.import_test_settings",
            "--noinput",
            "--verbosity=2",
            "--testrunner=tools.lot1bis_runner.DiagnosticRunner",
        ]
        disposable.write(
            output / "command.json",
            {
                "engine": engine,
                "labels": labels,
                "timeout_seconds": 300,
            },
        )
        started = time.monotonic()
        with (output / "run.log").open("w", encoding="utf-8") as log:
            process = subprocess.Popen(
                command,
                cwd=source_root / "app-suivi-reconciliation",
                env=env,
                stdout=log,
                stderr=subprocess.STDOUT,
            )
            try:
                code = process.wait(timeout=300)
            except subprocess.TimeoutExpired:
                subprocess.run(
                    ["taskkill", "/PID", str(process.pid), "/T", "/F"],
                    capture_output=True,
                    check=False,
                )
                code = 124
        disposable.write(
            output / "result.json",
            {"exit_code": code, "seconds": time.monotonic() - started},
        )
    print((output / "run.log").read_text(encoding="utf-8")[-5500:])
    raise SystemExit(code)


if __name__ == "__main__":
    main()
