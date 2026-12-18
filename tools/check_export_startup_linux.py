"""Smoke Linux isolé : erreurs reproduites puis vrais démarrages sous UID/GID 1000.

À exécuter dans une image de test locale avec PostgreSQL jetable, jamais sur un pod distant.
"""

import json
import os
import platform
import subprocess
import sys
import time
import urllib.request
from pathlib import Path

import yaml

PYTHON = "/app/.venv/bin/python"
MANAGE = "/app/app-suivi-reconciliation/manage.py"


def main():
    assert sys.platform == "linux" and os.getuid() == 0
    assert os.environ.get("EXPORT_STARTUP_ISOLATED") == "1"
    assert os.environ.get("STARTUP_PG_HOST") == "equinoxe-export-startup-db"
    manifest = yaml.safe_load(Path("/manifests/dev/deployment.yaml").read_text())
    config = yaml.safe_load(Path("/manifests/dev/exports-config.yaml").read_text())[
        "data"
    ]
    containers = {
        c["name"]: c for c in manifest["spec"]["template"]["spec"]["containers"]
    }
    fake = {
        "DJANGO_SECRET_KEY": "startup-local-only",
        "POSTGRESQL_ADDON_HOST": os.environ["STARTUP_PG_HOST"],
        "POSTGRESQL_ADDON_PORT": "5432",
        "POSTGRESQL_ADDON_DB": "export_startup",
        "POSTGRESQL_ADDON_USER": "startup",
        "POSTGRESQL_ADDON_PASSWORD": "startup_local_only",
    }

    def environment(container):
        env = dict(
            os.environ, HOME="/", PYTHONUNBUFFERED="1", PYTHONDONTWRITEBYTECODE="1"
        )
        env.pop("XDG_RUNTIME_DIR", None)
        if container.get("envFrom"):
            env.update(config)
        for item in container["env"]:
            env[item["name"]] = item["value"] if "value" in item else fake[item["name"]]
        env.update(fake)  # Aucune adresse de la plateforme réelle dans cette recette.
        return env

    # Ces chemins sont confinés au conteneur/volumes de test. Émule le fsGroup du pod.
    for name in (
        config["EXPORT_TEMP_ROOT"],
        config["EXPORT_ROOT"],
        "/var/lib/rappro/imports",
        "/tmp/clever-home",
    ):
        path = Path(name)
        path.mkdir(parents=True, exist_ok=True)
        os.chown(path, 1000, 1000)
        os.chmod(path, 0o770)
    # Clever Cloud construit son venv comme bas : même propriété pour tester uv sans le simuler.
    for root, dirs, files in os.walk("/app/.venv"):
        os.chown(root, 1000, 1000)
        for name in files:
            os.chown(Path(root) / name, 1000, 1000)
    os.chown("/app", 1000, 1000)
    os.setgid(1000)
    os.setuid(1000)
    assert not Path("/var/lib/rappro/imports/tmp").exists()
    worker = environment(containers["export-worker"])
    purger = environment(containers["export-purger"])
    results = {"platform": platform.platform(), "uid": os.getuid(), "gid": os.getgid()}

    def run(args, env, timeout=15):
        return subprocess.run(
            args, cwd="/app", env=env, capture_output=True, text=True, timeout=timeout, check=False
        )

    for name, args, env in (
        ("worker_old_error", [PYTHON, MANAGE, "export_worker", "--once"], worker),
        ("purger_old_error", [PYTHON, MANAGE, "purge_exports", "--loop"], purger),
    ):
        broken = dict(env, FILE_UPLOAD_TEMP_DIR="/var/lib/rappro/imports/tmp")
        reply = run(args, broken)
        assert reply.returncode != 0 and "files.E001" in reply.stderr, reply.stderr
        results[name] = "files.E001 reproduit avant entrée dans la commande"

    for args in (
        [PYTHON, MANAGE, "migrate", "--noinput", "--verbosity", "0"],
        [PYTHON, MANAGE, "check"],
        [PYTHON, MANAGE, "export_worker", "--once"],
        [PYTHON, MANAGE, "purge_exports"],
    ):
        reply = run(args, worker, timeout=60)
        assert reply.returncode == 0, reply.stdout + reply.stderr
    results["django_commands"] = (
        "migrate, check, export_worker --once, purge_exports : succès"
    )
    assert not Path("/var/lib/rappro/imports/tmp").exists()
    results["exports_without_import_mount"] = True

    def start(args, env, name):
        log = Path("/tmp") / (name + ".log")
        with log.open("w") as stream:
            process = subprocess.Popen(
                args, cwd="/app", env=env, stdout=stream, stderr=subprocess.STDOUT
            )
        return process, log

    def stop(process):
        if process.poll() is None:
            process.terminate()
            try:
                process.wait(timeout=10)
            except subprocess.TimeoutExpired:
                process.kill()
                process.wait()
                raise AssertionError("Le processus n'a pas terminé sur SIGTERM")

    process, log = start([PYTHON, MANAGE, "purge_exports", "--loop"], purger, "purger")
    try:
        deadline = time.monotonic() + 10
        while (
            "Purge exports terminée" not in log.read_text()
            and time.monotonic() < deadline
        ):
            assert process.poll() is None, log.read_text()
            time.sleep(0.1)
        assert "Purge exports terminée" in log.read_text(), log.read_text()
        assert process.poll() is None
    finally:
        stop(process)
    assert process.returncode == 0, log.read_text()
    results["purger_loop"] = "première purge exécutée, processus vivant, SIGTERM propre"

    # Le web conserve son répertoire d'upload import, préparé par l'initContainer existant.
    Path("/var/lib/rappro/imports/tmp").mkdir()
    web_spec = containers["rappro-sage-atlas-dev"]
    web_env = environment(web_spec)
    command = web_spec["command"]
    process, log = start(
        [arg for arg in command if arg != "--no-control-socket"],
        web_env,
        "gunicorn-before",
    )
    try:
        deadline = time.monotonic() + 6
        while "/.gunicorn" not in log.read_text() and time.monotonic() < deadline:
            time.sleep(0.1)
        assert (
            "Permission denied" in log.read_text() and "/.gunicorn" in log.read_text()
        ), log.read_text()
    finally:
        stop(process)
    results["gunicorn_old_error"] = "Permission denied: '/.gunicorn' reproduit"
    process, log = start(command, web_env, "gunicorn-after")
    try:
        deadline = time.monotonic() + 10
        while time.monotonic() < deadline:
            try:
                request = urllib.request.Request(
                    "http://127.0.0.1:8000/health/live/",
                    headers={"Host": web_env["DJANGO_ALLOWED_HOSTS"]},
                )
                with urllib.request.urlopen(request, timeout=1) as response:
                    assert response.status == 200 and json.load(response) == {
                        "status": "alive"
                    }
                break
            except OSError:
                assert process.poll() is None, log.read_text()
                time.sleep(0.1)
        else:
            raise AssertionError(log.read_text())
        assert "/.gunicorn" not in log.read_text()
    finally:
        stop(process)
    results["gunicorn_fixed"] = "commande du manifeste : HTTP 200 sous UID 1000, HOME=/"

    clever = dict(
        worker,
        HOME="/tmp/clever-home",
        EXPORT_TEMP_ROOT="/tmp/equinoxe-export-tmp",
        FILE_UPLOAD_TEMP_DIR="/imports-non-montes/tmp",
        TMPDIR="/imports-non-montes/tmp",
        UV_CACHE_DIR="/tmp/clever-home/uv-cache",
    )
    reply = run(["sh", "clevercloud/export-process.sh", "check"], clever, timeout=60)
    assert reply.returncode == 0, reply.stdout + reply.stderr
    reply = run(
        ["sh", "clevercloud/export-process.sh", "purge_exports"], clever, timeout=30
    )
    assert reply.returncode == 0, reply.stdout + reply.stderr
    assert Path(clever["EXPORT_TEMP_ROOT"]).is_dir()
    results["clever_wrapper"] = (
        "check et purge exécutés ; temporaire dédié créé avant Django/uv"
    )
    import django
    import gunicorn

    results.update(
        python=platform.python_version(),
        django=django.get_version(),
        gunicorn=gunicorn.__version__,
    )
    print(json.dumps(results, ensure_ascii=False, indent=2), flush=True)


if __name__ == "__main__":
    main()
