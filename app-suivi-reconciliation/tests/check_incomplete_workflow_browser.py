"""Edge interaction recipe for incomplete lines; synthetic DB only, no live data."""

import base64
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import time
import urllib.request

from check_session_browser import CDP, free_port, ROOT, APP


def serve(folder, port):
    os.environ["MATCHING_STORAGE_BACKEND"] = "filesystem"
    os.environ["DJANGO_ENV"] = "development"
    os.environ["DJANGO_SETTINGS_MODULE"] = "config.import_test_settings"
    sys.path.insert(0, str(APP))
    import django
    from django.conf import settings
    settings.DATABASES["default"]["NAME"] = str(folder / "test.sqlite3")
    settings.DEBUG = True
    settings.STATIC_URL = "/static/"
    settings.FORCE_SCRIPT_NAME = None
    settings.ALLOWED_HOSTS = ["127.0.0.1", "localhost"]
    settings.PASSWORD_HASHERS = ["django.contrib.auth.hashers.MD5PasswordHasher"]
    settings.LOGGING = {"version": 1, "disable_existing_loggers": True}
    django.setup()
    import config.settings
    config.settings.DEBUG = True
    from django.core.management import call_command
    from django.core.wsgi import get_wsgi_application
    from django.http import JsonResponse
    from django.test import Client
    from django.urls import path
    from reconciliation.test_incomplete_accounting import IncompleteFixture
    from reconciliation.models import AtlasAdjustment, CampaignAction, ManualAllocation
    call_command("migrate", verbosity=0)

    class Fixture(IncompleteFixture):
        client = Client()

    fixture = Fixture()
    fixture.setUp()
    fixture.user.set_password("browser-test-only")
    fixture.user.save()
    for number in range(26):
        fixture.add_entry(f"UX-SAGE-{number:02}", "1")

    def state(request):
        inventory = fixture.inventory()
        return JsonResponse({"version": inventory.business_version,
            "adjustments": AtlasAdjustment.objects.count(), "actions": CampaignAction.objects.count(),
            "allocations": ManualAllocation.objects.filter(active=True).count(),
            "source": inventory.data["total_sage_charges"], "mask": inventory.sage_missing_mask})

    import config.urls
    config.urls.urlpatterns.insert(0, path("__fixture__/state/", state))
    from wsgiref.simple_server import WSGIRequestHandler, make_server

    class Quiet(WSGIRequestHandler):
        def log_message(self, *args):
            pass

    make_server("127.0.0.1", port, get_wsgi_application(), handler_class=Quiet).serve_forever()


def main():
    folder = Path(tempfile.mkdtemp(prefix="incomplete-workflow-", dir=ROOT / ".work_app"))
    port, browser_port = free_port(), free_port()
    origin = f"http://127.0.0.1:{port}"
    server = subprocess.Popen([sys.executable, __file__, "--serve", str(folder), str(port)],
        stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, creationflags=subprocess.CREATE_NO_WINDOW)
    browser = None
    try:
        for _ in range(200):
            try:
                urllib.request.urlopen(origin + "/health/live/", timeout=1).close()
                break
            except OSError:
                time.sleep(.1)
        browser = subprocess.Popen([
            "C:/Program Files (x86)/Microsoft/Edge/Application/msedge.exe", "--headless",
            "--disable-gpu", "--disable-extensions", "--disable-background-networking", "--no-first-run",
            f"--remote-debugging-port={browser_port}", "--user-data-dir=" + str(folder / "edge"), "about:blank",
        ], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, creationflags=subprocess.CREATE_NO_WINDOW)
        for _ in range(100):
            try:
                tabs = json.load(urllib.request.urlopen(f"http://127.0.0.1:{browser_port}/json", timeout=1))
                break
            except OSError:
                time.sleep(.1)
        tab = CDP(next(tab for tab in tabs if tab["type"] == "page")["webSocketDebuggerUrl"])
        tab.call("Emulation.setDeviceMetricsOverride", {"width": 1440, "height": 1100, "deviceScaleFactor": 1, "mobile": False})
        tab.navigate(origin + "/connexion/")
        tab.evaluate("document.querySelector('[name=username]').value='incomplete-reviewer';document.querySelector('[name=password]').value='browser-test-only';document.querySelector('.login-form').requestSubmit()")
        tab.wait("!!document.querySelector('#dashboard-department')")
        tab.navigate(origin + "/rapprochements/validation/comptabilises-incomplets/projet/19DDU0C041/")
        href = tab.evaluate("document.querySelector('a[href*=\"campagnes/inventaire\"]').href")
        assert "#search" not in href
        tab.navigate(href)
        assert tab.evaluate("window.scrollY === 0 && !document.querySelector('#incomplete-workspace').open")
        tab.evaluate("window.workflowMarker='unchanged';document.querySelector('#incomplete-workspace>summary').click()")
        tab.evaluate("document.querySelector('[data-workflow-search-form] [name=label]').value='Mapping';document.querySelector('[data-workflow-search-form]').requestSubmit()")
        tab.wait("document.querySelector('[data-workflow-loading]').hidden && location.search.includes('Mapping')")
        tab.evaluate("const box=document.querySelector('[data-workflow-selection] input[name=entries][type=checkbox]');box.checked=true;box.dispatchEvent(new Event('change',{bubbles:true}))")
        chosen = tab.evaluate("document.querySelector('[data-workflow-selection] input[name=entries][type=checkbox]').value")
        tab.evaluate("document.querySelector('[data-workflow-pagination] [aria-label=\"Page suivante\"]').click()")
        tab.wait("location.search.includes('page=2') && document.querySelector('[data-workflow-loading]').hidden")
        assert tab.evaluate("document.querySelector('[data-workflow-selection-count]').textContent.startsWith('1')")
        tab.evaluate("document.querySelector('[data-workflow-pagination] [aria-label=\"Page précédente\"]').click()")
        tab.wait("location.search.includes('page=1') && document.querySelector('[data-workflow-loading]').hidden")
        assert tab.evaluate("document.querySelector(" + json.dumps('[data-workflow-selection] input[value="' + chosen + '"]') + ").checked")

        def submit(selector, action):
            tab.evaluate(f"document.querySelector('{selector}').requestSubmit(document.querySelector('{selector} [value={action}]'))")
            tab.wait("document.querySelector('[data-workflow-loading]').hidden")

        tab.call("Network.enable")
        tab.call("Network.emulateNetworkConditions", {"offline": True, "latency": 0, "downloadThroughput": -1, "uploadThroughput": -1})
        submit("[data-workflow-selection]", "workflow_preview")
        assert tab.evaluate("document.querySelector('[data-workflow-error]').textContent.includes('conservées')")
        assert tab.evaluate("document.querySelector(" + json.dumps('[data-workflow-selection] input[value="' + chosen + '"]') + ").checked")
        tab.call("Network.emulateNetworkConditions", {"offline": False, "latency": 0, "downloadThroughput": -1, "uploadThroughput": -1})
        submit("[data-workflow-selection]", "workflow_preview")
        tab.wait("!document.querySelector('[data-workflow-summary]').hidden")
        assert tab.evaluate("document.querySelector('[value=workflow_confirm]').disabled")
        tab.evaluate("document.querySelector('[data-workflow-back]').click()")
        assert tab.evaluate("document.querySelector('[data-workflow-search-form] [name=label]').value === 'Mapping'")
        assert tab.evaluate("document.querySelector(" + json.dumps('[data-workflow-selection] input[value="' + chosen + '"]') + ").checked")
        tab.evaluate("document.querySelector('[data-workflow-search-form] [name=label]').value='Critère non soumis';document.querySelector('[data-workflow-mode=correct]').click();document.querySelector('[name=amount][id^=correction]').value='invalid';document.querySelector('[name=comment][id^=correction]').value='Justification indépendante'")
        submit("[data-workflow-independent]", "correct")
        assert tab.evaluate("document.querySelector('[data-workflow-search-form] [name=label]').value === 'Critère non soumis'")
        assert tab.evaluate("document.querySelector('[name=comment][id^=correction]').value === 'Justification indépendante'")
        tab.evaluate("document.querySelector('[data-workflow-search-form] [name=label]').value='Mapping';document.querySelector('[data-workflow-mode=search]').click()")
        submit("[data-workflow-selection]", "workflow_preview")
        print("Initial top, collapsed workspace, pagination, selection and back: OK", flush=True)

        def draft():
            tab.evaluate("document.querySelector('[data-workflow-prefill]').click();document.querySelector('[name=correction_comment]').value='Conversion contrôlée';document.querySelector('[name=correction_comment]').dispatchEvent(new Event('input',{bubbles:true}))")
            submit("[data-workflow-recap]", "workflow_preview")
            tab.wait("!document.querySelector('[value=workflow_confirm]').disabled")

        draft()
        state = tab.evaluate("fetch('/__fixture__/state/').then(r=>r.json())")
        assert state["version"] == state["actions"] == state["adjustments"] == 0, state
        tab.evaluate("document.querySelector('[data-workflow-cancel-draft]').click()")
        tab.wait("document.querySelector('[data-workflow-loading]').hidden && !document.querySelector('[name=apply_correction]').checked")
        assert tab.evaluate("document.querySelector('[value=workflow_confirm]').disabled")
        draft()
        # A failed final action keeps the unsaved correction and selection.
        tab.evaluate("document.querySelector('[name=comment][id^=workflow]').value=''")
        submit("[data-workflow-recap]", "workflow_confirm")
        assert tab.evaluate("document.querySelector('[data-workflow-recap]').textContent.includes('Expliquez votre rapprochement')")
        state = tab.evaluate("fetch('/__fixture__/state/').then(r=>r.json())")
        assert state["adjustments"] == state["actions"] == 0, state
        assert tab.evaluate("document.querySelector('[name=correction_comment]').value === 'Conversion contrôlée'")
        print("Draft preview/cancel never persist; failed confirmation preserves fields: OK", flush=True)
        for width in (1440, 390):
            tab.call("Emulation.setDeviceMetricsOverride", {"width": width, "height": 1000, "deviceScaleFactor": 1, "mobile": False})
            time.sleep(.3)  # Let the existing sidebar margin transition finish.
            assert tab.evaluate("document.documentElement.scrollWidth <= document.documentElement.clientWidth")
            tab.evaluate("document.querySelector('#workflow-summary-title').scrollIntoView({block:'start'})")
            screenshot = tab.call("Page.captureScreenshot", {"format": "png"})
            (folder / f"recap-{width}.png").write_bytes(base64.b64decode(screenshot["data"]))
        tab.evaluate("document.querySelector('[name=comment][id^=workflow]').value='Facture et tiers vérifiés';const form=document.querySelector('[data-workflow-recap]');const button=form.querySelector('[value=workflow_confirm]');form.requestSubmit(button);form.requestSubmit(button)")
        tab.wait("!!document.querySelector('[data-workflow-validated]')")
        assert tab.evaluate("window.workflowMarker === 'unchanged' && window.scrollY === 0 && !document.querySelector('#incomplete-workspace').open")
        state = tab.evaluate("fetch('/__fixture__/state/').then(r=>r.json())")
        assert state == {"version": 2, "adjustments": 1, "actions": 2, "allocations": 1, "source": None, "mask": 7}, state
        tab.call("Page.reload")
        tab.wait("!!document.querySelector('[data-workflow-validated]')")
        assert tab.evaluate("!document.querySelector('#incomplete-workspace').open")
        print("Explicit confirmation, double-submit prevention, source anomalies and persistent tag: OK", flush=True)
        print("Artifacts:", folder, flush=True)
    finally:
        if browser:
            browser.terminate()
        server.terminate()


if __name__ == "__main__":
    if len(sys.argv) > 1 and sys.argv[1] == "--serve":
        serve(Path(sys.argv[2]), int(sys.argv[3]))
    else:
        main()
