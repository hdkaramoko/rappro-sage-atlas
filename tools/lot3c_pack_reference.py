"""Emballe uniquement le delta source 3B capturé, jamais les données ou le venv."""

import hashlib
import json
import zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def main():
    work = ROOT / ".work_app/lot3c"
    manifest = json.loads((work / "reference.json").read_text(encoding="utf-8"))
    output = ROOT / "tools/fixtures/lot3c_reference_3b.zip"
    output.parent.mkdir(exist_ok=True, parents=True)
    files = {}
    for name, expected in manifest["local_files"].items():
        path = (work / "A" / name).resolve(strict=True)
        if not path.is_relative_to((work / "A").resolve()):
            raise ValueError("Source hors référence")
        raw = path.read_bytes()
        if hashlib.sha256(raw).hexdigest() != expected:
            raise ValueError("Source 3B modifiée depuis sa capture : " + name)
        files[name] = raw
    with zipfile.ZipFile(output, "w", compression=zipfile.ZIP_DEFLATED) as bundle:
        for name, raw in sorted(files.items()):
            info = zipfile.ZipInfo(name)
            info.compress_type = zipfile.ZIP_DEFLATED
            bundle.writestr(info, raw)
        bundle.writestr("manifest.json", json.dumps(manifest, sort_keys=True))
    print(
        json.dumps(
            {
                "files": len(files),
                "bytes": output.stat().st_size,
                "sha256": hashlib.sha256(output.read_bytes()).hexdigest(),
            }
        )
    )


if __name__ == "__main__":
    main()
