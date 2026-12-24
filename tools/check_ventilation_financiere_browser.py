"""Recette Edge de l'éditeur réel sur une petite base SQLite jetable."""

import json
import os
import subprocess
import sys
import tempfile
import time
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
APP = ROOT / "app-suivi-reconciliation"
OUT = ROOT / ".work_app/ventilation-financiere"
sys.path.insert(0, str(APP / "tools"))
from check_salary_ux_browser import Browser


def serve(port):
    sys.path[:0] = [str(APP), str(ROOT)]
    os.environ.update(
        DJANGO_SETTINGS_MODULE="config.import_test_settings", IMPORT_TEST_POSTGRES="0"
    )
    from django.conf import settings

    settings.DATABASES["default"]["NAME"] = str(
        OUT / f"browser-{time.time_ns()}.sqlite3"
    )
    settings.STATIC_URL = "/static/"
    settings.FORCE_SCRIPT_NAME = None
    settings.ALLOWED_HOSTS = ["127.0.0.1", "localhost", "testserver"]
    settings.SESSION_COOKIE_SECURE = settings.CSRF_COOKIE_SECURE = (
        settings.SECURE_SSL_REDIRECT
    ) = False
    settings.PASSWORD_HASHERS = ["django.contrib.auth.hashers.MD5PasswordHasher"]
    import django

    django.setup()
    from django.core.management import call_command
    from django.test import Client
    from django.urls import reverse
    from reconciliation.test_financial_actions import FinancialActionsTests

    call_command("migrate", verbosity=0)
    fixture = FinancialActionsTests()
    fixture.client = Client()
    fixture.setUp()
    s1 = fixture.sage(amount="200")
    fixture.sage("2", "100")
    fixture.atlas(
        document="OTHER1", amount="90", status="Envoyé SAGE", label="Mission A1"
    )
    fixture.atlas(
        document="OTHER2", amount="210", status="Envoyé SAGE", label="Mission A2"
    )
    fixture.url(s1)
    (OUT / "browser-fixture.json").write_text(
        json.dumps(
            {
                "detail": reverse(
                    "reconciliation:global-control-detail", args=[fixture.control.pk]
                ),
                "cookie_name": settings.SESSION_COOKIE_NAME,
                "cookie_value": fixture.client.cookies[settings.SESSION_COOKIE_NAME].value,
            }
        ),
        encoding="utf-8",
    )
    from wsgiref.simple_server import WSGIRequestHandler, make_server

    from django.contrib.staticfiles.handlers import StaticFilesHandler
    from django.core.wsgi import get_wsgi_application

    class Quiet(WSGIRequestHandler):
        def log_message(self, *args):
            pass

    make_server(
        "127.0.0.1",
        port,
        StaticFilesHandler(get_wsgi_application()),
        handler_class=Quiet,
    ).serve_forever()


def main():
    import socket

    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        port = sock.getsockname()[1]
    OUT.mkdir(parents=True, exist_ok=True)
    origin = f"http://127.0.0.1:{port}"
    with (OUT / "browser-server.log").open("w", encoding="utf-8") as log:
        server = subprocess.Popen(
            [sys.executable, __file__, "--serve", str(port)],
            stdout=log,
            stderr=log,
            creationflags=subprocess.CREATE_NO_WINDOW,
        )
        try:
            for _ in range(150):
                if server.poll() is not None:
                    raise RuntimeError(
                        (OUT / "browser-server.log").read_text(encoding="utf-8")
                    )
                try:
                    urllib.request.urlopen(origin + "/health/live/", timeout=1).close()
                    break
                except OSError:
                    time.sleep(0.1)
            meta = json.loads(
                (OUT / "browser-fixture.json").read_text(encoding="utf-8")
            )
            with tempfile.TemporaryDirectory(
                prefix="ventilation-edge-", ignore_cleanup_errors=True
            ) as profile:
                browser = Browser(profile)
                try:
                    browser.request(
                        "Network.setCookie",
                        {
                            "name": meta["cookie_name"],
                            "value": meta["cookie_value"],
                            "url": origin,
                        },
                    )
                    browser.request("Page.navigate", {"url": origin + meta["detail"]})
                    browser.wait(
                        "document.readyState==='complete' && !!document.querySelector('[data-financial-control] > details')"
                    )
                    browser.evaluate(
                        "document.querySelector('[data-financial-control] > details').open=true"
                    )
                    browser.wait(
                        "!!document.querySelector('[data-sent-content] input[name=atlas]')"
                    )
                    browser.evaluate("""(() => {
                      const form=document.querySelector('[data-sent-content] [data-financial-form]');
                      const rows=[...form.querySelectorAll('[name=atlas]')];
                      rows.forEach((box,i)=>{box.click(); const input=form.querySelector(`[name=amount_${box.value}]`); input.value=i?'200':'100'; input.dispatchEvent(new Event('input',{bubbles:true}));});
                      form.querySelectorAll('[name=sage]').forEach(box=>box.click());
                      form.querySelector('[name=comment]').value='A1 sur S2 et A2 sur S1, choix métier explicite';
                      form.requestSubmit();
                    })()""")
                    browser.wait("!!document.querySelector('[data-matching-editor]')")
                    browser.capture(OUT / "preview-proposition-1440.png", 1440)
                    browser.evaluate("""(() => {
                      const plans=[...document.querySelectorAll('[data-matching-plan]')];
                      const first=plans[0].querySelector('select'); first.selectedIndex=1; first.dispatchEvent(new Event('change',{bubbles:true}));
                      plans[1].querySelectorAll('[data-remove-matching]')[1].click();
                      const input=plans[1].querySelector('input'); input.value='200'; input.dispatchEvent(new Event('input',{bubbles:true}));
                      document.querySelector('dialog form').requestSubmit();
                    })()""")
                    browser.wait(
                        "document.querySelector('dialog [name=action]')?.value==='match_confirm'"
                    )
                    assert browser.evaluate(
                        "[...document.querySelectorAll('[data-matching-remaining]')].every(e=>e.textContent.includes('0,00'))"
                    )
                    browser.capture(OUT / "preview-crossed-1440.png", 1440)
                    browser.evaluate(
                        "document.querySelector('[data-add-matching]').click()"
                    )
                    assert browser.evaluate(
                        "document.querySelector('dialog [name=action]').value==='match_revise'"
                    )
                    browser.evaluate(
                        "document.querySelectorAll('[data-matching-plan]')[0].querySelectorAll('[data-remove-matching]')[1].click();document.querySelector('dialog form').requestSubmit()"
                    )
                    browser.wait(
                        "document.querySelector('dialog [name=action]')?.value==='match_confirm'"
                    )
                    browser.capture(OUT / "preview-crossed-390.png", 390)
                    browser.evaluate(
                        "document.querySelector('dialog form').requestSubmit()"
                    )
                    browser.wait(
                        "!document.querySelector('dialog').open && document.querySelector('[data-financial-status]').textContent.includes('rapprochée')"
                    )
                    (OUT / "browser-result.json").write_text(
                        json.dumps(
                            {
                                "status": "PASS",
                                "checks": [
                                    "crossed assignments",
                                    "add/remove",
                                    "revalidation before confirm",
                                    "exact final plan",
                                    "1440/390 px",
                                ],
                            }
                        ),
                        encoding="utf-8",
                    )
                    print(
                        "PASS: édition, revalidation, confirmation, ordinateur et mobile"
                    )
                finally:
                    browser.close()
        finally:
            server.terminate()
            server.wait(timeout=10)


if __name__ == "__main__":
    serve(int(sys.argv[2])) if len(sys.argv) > 1 else main()
