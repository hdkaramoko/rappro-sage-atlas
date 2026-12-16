"""Recette 3C exclusivement sur deux PostgreSQL 18 jetables vérifiés."""

import argparse
import hashlib
import io
import json
import os
import shutil
import subprocess
import zipfile
from pathlib import Path

from tools import lot1_import_runner as disposable
from tools.lot3a_run import child
from tools.lot3b_run import verified_target

ROOT = Path(__file__).resolve().parents[1]
WORK = ROOT / ".work_app/lot3c"


def reference_bundle():
    with zipfile.ZipFile(ROOT / "tools/fixtures/lot3c_reference_3b.zip") as bundle:
        manifest = json.loads(bundle.read("manifest.json"))
        files = {}
        for name, expected in manifest["local_files"].items():
            if not (WORK / "A" / name).resolve().is_relative_to((WORK / "A").resolve()):
                raise ValueError("Chemin de référence invalide")
            raw = bundle.read(name)
            if hashlib.sha256(raw).hexdigest() != expected:
                raise ValueError("Empreinte de référence invalide")
            files[name] = raw
    return manifest, files


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "action", choices=("prepare", "verify-reference", "start", "test", "stop")
    )
    parser.add_argument("--variant", choices=("A", "B"), default="B")
    parser.add_argument("--name", default="final")
    parser.add_argument("--suite", choices=("all", "journey", "safety"), default="all")
    args = parser.parse_args()
    WORK.mkdir(exist_ok=True, parents=True)
    if args.action == "verify-reference":
        manifest, files = reference_bundle()
        print(
            json.dumps(
                {"commit": manifest["commit"], "local_files_verified": len(files)}
            )
        )
        return
    if args.action == "prepare":
        manifest, files = reference_bundle()
        target = WORK / "A"
        target.mkdir(exist_ok=False)
        commit = manifest["commit"]
        with zipfile.ZipFile(
            io.BytesIO(
                subprocess.check_output(["git", "archive", "--format=zip", commit])
            )
        ) as archive:
            archive.extractall(target)
        for name, raw in files.items():
            (target / name).parent.mkdir(exist_ok=True, parents=True)
            (target / name).write_bytes(raw)
        (WORK / "reference.json").write_text(
            json.dumps(manifest, indent=2),
            encoding="utf-8",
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
            capture_output=True,
            check=True,
        )
        return
    disposable.FOLDER = WORK / ("server-" + args.variant)
    disposable.PORT = {"A": 55442, "B": 55443}[args.variant]
    if args.action == "start":
        disposable.start()
        verified_target(args.variant)
        return
    state = verified_target(args.variant)
    if args.action == "stop":
        subprocess.run(
            ["docker", "rm", "--force", state["name"]],
            capture_output=True,
            check=True,
            timeout=10,
        )
        return
    root = WORK / "A" if args.variant == "A" else ROOT
    if args.variant == "A":
        shutil.copyfile(ROOT / "tools/lot3c_cases.py", root / "tools/lot3c_cases.py")
    os.environ.update(
        LOT3ABIS_VARIANT=args.variant,
        LOT3C_VARIANT=args.variant,
        LOT3C_CONTAINER=state["name"],
    )
    labels = (
        [
            "tools.lot3c_cases.ReductionJourney.test_committed_reduction_history_n2_restore"
        ]
        if args.suite in ("all", "journey")
        else []
    )
    if args.variant == "B" and args.suite in ("all", "safety"):
        labels.append("tools.lot3c_cases.ReductionSafety.test_refusals_and_exclusion")
    if not labels:
        raise ValueError("Aucun scénario sélectionné")
    raise SystemExit(
        child(
            root,
            labels,
            WORK / (args.name + "-" + args.variant),
            300,
            test_runner="tools.lot3abis_runner.PairedRunner",
        )
    )


if __name__ == "__main__":
    main()
