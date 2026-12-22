"""Smoke Linux local seulement : démarrage uv/Gunicorn, statiques et workers sans charge."""

import json
import os
from pathlib import Path
import signal
import subprocess
import sys
import time
import urllib.request

import psycopg


def main():
    if (sys.platform != "linux" or os.getenv("CLEVERCLOUD_LOCAL_SMOKE") != "1"
            or os.getenv("POSTGRESQL_ADDON_DB") != "cleverprep_smoke"):
        raise RuntimeError("Réservé au conteneur local et à la base cleverprep_smoke")
    manage = [sys.executable, "app-suivi-reconciliation/manage.py"]
    subprocess.run(manage + ["migrate", "--noinput", "--verbosity=0"], check=True, timeout=60)
    subprocess.run(manage + ["check"], check=True, timeout=20)
    subprocess.run(manage + ["collectstatic", "--noinput", "--verbosity=0"], check=True, timeout=30)
    subprocess.run(["sh", "clevercloud/export-process.sh", "export_worker", "--once"],
                   check=True, timeout=20)
    # Le worker d'import tourne au premier plan puis reçoit un vrai SIGTERM Linux.
    worker = subprocess.Popen(manage + ["matching_worker", "--poll-seconds", "1"],
                              env={**os.environ, "PGAPPNAME": "cleverprep-import-smoke"})
    try:
        # Attendre sa connexion PG (le handler est déjà installé), pas un délai
        # arbitraire susceptible d'envoyer SIGTERM pendant l'import de Django.
        with psycopg.connect(host=os.environ["POSTGRESQL_ADDON_HOST"],
                port=os.environ["POSTGRESQL_ADDON_PORT"],
                dbname=os.environ["POSTGRESQL_ADDON_DB"],
                user=os.environ["POSTGRESQL_ADDON_USER"],
                password=os.environ["POSTGRESQL_ADDON_PASSWORD"], autocommit=True) as db:
            deadline = time.monotonic() + 15
            while True:
                if db.execute("SELECT 1 FROM pg_stat_activity WHERE application_name=%s",
                              ["cleverprep-import-smoke"]).fetchone():
                    break
                if worker.poll() is not None or time.monotonic() >= deadline:
                    raise RuntimeError("Le worker import n'est pas prêt")
                time.sleep(0.2)
        worker.send_signal(signal.SIGTERM)
        if worker.wait(timeout=10) != 0:
            raise RuntimeError("Arrêt SIGTERM import non propre")
    finally:
        if worker.poll() is None:
            worker.kill()
            worker.wait()
    log = Path("/tmp/cleverprep-web.log")
    with log.open("w") as output:
        web = subprocess.Popen(["sh", "clevercloud/web-process.sh"], stdout=output, stderr=output)
        try:
            address = "http://127.0.0.1:" + os.environ["PORT"]
            deadline = time.monotonic() + 15
            while True:
                try:
                    with urllib.request.urlopen(address + "/health/live/", timeout=1) as response:
                        assert json.load(response) == {"status": "alive"}
                    break
                except OSError:
                    if web.poll() is not None or time.monotonic() >= deadline:
                        raise RuntimeError(log.read_text())
                    time.sleep(0.2)
            for path in ("/connexion/", "/static/css/app.css"):
                with urllib.request.urlopen(address + path, timeout=5) as response:
                    assert response.status == 200 and response.read(100)
        finally:
            web.terminate()
            try:
                web.wait(timeout=15)
            except subprocess.TimeoutExpired:
                web.kill()
                web.wait()
    print("OK: migrations, check, collectstatic, workers, SIGTERM, port, login et statique WhiteNoise")


if __name__ == "__main__":
    main()
