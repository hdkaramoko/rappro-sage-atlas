"""Une seule recette 300 000 lignes, PostgreSQL local jetable, limites applicatives réelles.

À lancer après préparation avec jdd_capacity_case.py --portfolio-only.
Le serveur HTTP est WSGI local, sans proxy distant ; aucune certification Linux.
"""

import argparse
import hashlib
import json
import os
import subprocess
import sys
import threading
import time
import urllib.parse
import urllib.request
import zipfile
from datetime import timedelta
from pathlib import Path
from xml.etree import ElementTree as ET

ROOT = Path(__file__).resolve().parents[1]
APP = ROOT / "app-suivi-reconciliation"
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(APP))


def main(folder, serve=False):
    os.environ["DJANGO_SETTINGS_MODULE"] = "config.export_capacity_settings"
    import django

    django.setup()
    from django.conf import settings
    from django.contrib.auth import get_user_model
    from django.core.management import call_command
    from django.utils import timezone
    from reconciliation.export_models import ExportRequest

    if serve:
        from socketserver import ThreadingMixIn
        from wsgiref.simple_server import WSGIRequestHandler, WSGIServer, make_server

        from django.core.wsgi import get_wsgi_application

        class Server(ThreadingMixIn, WSGIServer):
            daemon_threads = True

        class Quiet(WSGIRequestHandler):
            def log_message(self, *args):
                pass

        with make_server(
            "127.0.0.1",
            18548,
            get_wsgi_application(),
            server_class=Server,
            handler_class=Quiet,
        ) as server:
            (folder / "web-ready").write_text(str(os.getpid()))
            server.serve_forever()
        return

    from django.test import Client

    from reconciliation_contract.corrected_jdd import HEADERS
    from tools.measure_jdd_export_capacity import (
        actual_process,
        affinity,
        process_sample,
    )

    fixture = json.loads((folder / "fixture.json").read_text("utf-8"))
    assert fixture["rows"]["portfolio"] == 300000
    assert not ExportRequest.objects.exists(), "Base de recette déjà utilisée"
    user = get_user_model().objects.get(username="capacity-0")
    user.is_superuser = True
    user.save(update_fields=["is_superuser"])
    client = Client()
    client.force_login(user)
    cookie = f"{settings.SESSION_COOKIE_NAME}={client.cookies[settings.SESSION_COOKIE_NAME].value}"
    web = subprocess.Popen(
        [sys.executable, __file__, str(folder), "--serve"],
        stdout=(folder / "web.log").open("w"),
        stderr=subprocess.STDOUT,
    )
    worker = purger = None
    report = {
        "platform": sys.platform,
        "python": sys.version.split()[0],
        "django": django.get_version(),
        "rows": 300000,
        "scope": "30 projets synthétiques ; une génération ; HTTP WSGI local",
        "max_rows": settings.EXPORT_MAX_ROWS,
        "max_bytes": settings.EXPORT_MAX_BYTES,
        "max_seconds": settings.EXPORT_MAX_SECONDS,
        "rss_peak_bytes": 0,
        "private_commit_peak_bytes": 0,
        "temp_peak_bytes": 0,
        "cpu_seconds": 0,
    }

    def request(path, data=None):
        req = urllib.request.Request(
            "http://127.0.0.1:18548" + path,
            data=data,
            headers={"Cookie": cookie, "X-Session-Automatic": "1"},
        )
        return urllib.request.urlopen(req, timeout=30)

    try:
        deadline = time.monotonic() + 20
        while not (folder / "web-ready").exists():
            if web.poll() is not None or time.monotonic() > deadline:
                raise RuntimeError("Serveur de recette indisponible")
            time.sleep(0.1)
        params = urllib.parse.urlencode(
            [
                ("mode", "selection"),
                *[("projects", p) for p in fixture["scopes"]["portfolio"]],
            ]
        )
        with request("/rapprochements/exports/async/preview/?" + params) as response:
            preview = json.load(response)
        assert preview["counts"]["total"] == 300000
        call_command("export_preflight")
        # Le Client applique le même POST avec vérification CSRF effective.
        secure = Client(enforce_csrf_checks=True)
        secure.force_login(user)
        secure.get("/rapprochements/exports/")
        response = secure.post(
            "/rapprochements/exports/async/requests/",
            {
                "selection": preview["selection"],
                "csrfmiddlewaretoken": secure.cookies["csrftoken"].value,
            },
        )
        assert response.status_code == 202, response.content
        job_id = response.json()["id"]
        started = time.monotonic()
        worker = subprocess.Popen(
            [sys.executable, str(APP / "manage.py"), "export_worker", "--once"],
            stdout=(folder / "worker.log").open("w"),
            stderr=subprocess.STDOUT,
        )
        purger = subprocess.Popen(
            [sys.executable, str(APP / "manage.py"), "purge_exports", "--loop"],
            stdout=(folder / "purger.log").open("w"),
            stderr=subprocess.STDOUT,
        )
        handle, stop = None, threading.Event()

        def monitor():
            nonlocal handle
            while not stop.wait(0.25):
                pid = folder / "generation-pid.txt"
                if handle is None and pid.exists():
                    try:
                        handle = actual_process(int(pid.read_text()))
                        report["logical_cpu_bits"] = affinity(handle)
                    except (OSError, ValueError):
                        continue
                if handle:
                    try:
                        sample = process_sample(handle)
                        report["rss_peak_bytes"] = max(
                            report["rss_peak_bytes"], sample["rss"]
                        )
                        report["private_commit_peak_bytes"] = max(
                            report["private_commit_peak_bytes"],
                            sample["private_commit"],
                        )
                        report["cpu_seconds"] = max(
                            report["cpu_seconds"], sample["cpu_seconds"]
                        )
                    except OSError:
                        pass
                size = 0
                for path in Path(settings.EXPORT_TEMP_ROOT).rglob("*"):
                    try:
                        if path.is_file():
                            size += path.stat().st_size
                    except FileNotFoundError:
                        pass
                report["temp_peak_bytes"] = max(report["temp_peak_bytes"], size)

        observer = threading.Thread(target=monitor, daemon=True)
        observer.start()
        try:
            while worker.poll() is None:
                if time.monotonic() - started > 3900:
                    raise TimeoutError("Budget de recette dépassé")
                with request(f"/rapprochements/exports/async/{job_id}/") as r:
                    state = json.load(r)
                with request("/rapprochements/exports/") as r:
                    assert r.status == 200
                print(
                    json.dumps(
                        {
                            "seconds": round(time.monotonic() - started),
                            "state": state["state"],
                            "phase": state["phase"],
                            "done": state["processed_rows"],
                            "total": state["total_rows"],
                        }
                    ),
                    flush=True,
                )
                time.sleep(10)
        finally:
            stop.set()
            observer.join(3)
            if handle:
                import ctypes

                ctypes.windll.kernel32.CloseHandle(handle._handle)
        assert worker.returncode == 0
        with request(f"/rapprochements/exports/async/{job_id}/") as r:
            state = json.load(r)
        assert state["state"] == "READY", state
        assert state["processed_rows"] == state["total_rows"] == 300000
        report["generation_seconds"] = state["elapsed_seconds"]
        report["web_available_during_generation"] = True
        report["independent_purger_alive"] = purger.poll() is None
        assert report["independent_purger_alive"]
        report["progress_percent"] = state["progress_percent"]
        before = time.monotonic()
        digest, size = hashlib.sha256(), 0
        output = folder / "jdd-300000.xlsx"
        with request(state["download_url"]) as response, output.open("wb") as target:
            while chunk := response.read(64 * 1024):
                target.write(chunk)
                digest.update(chunk)
                size += len(chunk)
        report.update(
            download_seconds=time.monotonic() - before,
            xlsx_bytes=size,
            sha256=digest.hexdigest(),
        )
        assert size == state["size"]
        ns = "{http://schemas.openxmlformats.org/spreadsheetml/2006/main}"
        count, sheet_data = 0, None
        with (
            zipfile.ZipFile(output) as archive,
            archive.open("xl/worksheets/sheet1.xml") as source,
        ):
            for event, elem in ET.iterparse(source, events=("start", "end")):
                if event == "start" and elem.tag == ns + "sheetData":
                    sheet_data = elem
                if event == "end" and elem.tag == ns + "row":
                    if count == 0:
                        headers = tuple(
                            c.find(ns + "is/" + ns + "t").text for c in elem
                        )
                        assert headers == HEADERS
                    else:
                        assert (
                            elem[0].find(ns + "is/" + ns + "t").text
                            in fixture["scopes"]["portfolio"]
                        )
                    count += 1
                    sheet_data.clear()
        assert count - 1 == 300000
        report["verified_data_rows"] = count - 1
        ExportRequest.objects.filter(pk=job_id).update(
            expires_at=timezone.now() - timedelta(seconds=1)
        )
        call_command("purge_exports")
        assert not ExportRequest.objects.filter(pk=job_id).exists()
        assert not any(Path(settings.EXPORT_TEMP_ROOT).iterdir())
        report["purge_after_expiry"] = True
        (folder / "result.json").write_text(
            json.dumps(report, ensure_ascii=False, indent=2), "utf-8"
        )
        print(json.dumps(report, ensure_ascii=False), flush=True)
    finally:
        for process in (worker, purger, web):
            if process and process.poll() is None:
                process.terminate()
                process.wait(timeout=10)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("folder", type=Path)
    parser.add_argument("--serve", action="store_true")
    args = parser.parse_args()
    main(args.folder.resolve(), args.serve)
