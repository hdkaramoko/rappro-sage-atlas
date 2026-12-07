"""Edge recipe: immediate organization options, Apply, origin shortcuts and dates."""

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
    from reconciliation.test_cascade_filters import CascadeFilterTests
    call_command("migrate", verbosity=0)
    CascadeFilterTests.setUpTestData()
    CascadeFilterTests.user.set_password("browser-test-only")
    CascadeFilterTests.user.save()
    from wsgiref.simple_server import WSGIRequestHandler, make_server

    class Quiet(WSGIRequestHandler):
        def log_message(self, *args):
            pass

    make_server("127.0.0.1", port, get_wsgi_application(), handler_class=Quiet).serve_forever()


def main():
    folder = Path(tempfile.mkdtemp(prefix="cascade-preview-", dir=ROOT / ".work_app"))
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
        tab.evaluate("document.querySelector('[name=username]').value='filter-reader';document.querySelector('[name=password]').value='browser-test-only';document.querySelector('.login-form').requestSubmit()")
        tab.wait("!!document.querySelector('#dashboard-department')")
        tab.navigate(origin + "/rapprochements/validation/?view=controls&control_state=")
        tab.evaluate("window.cascadeMarker=1;window.initialRows=document.querySelector('tbody').innerHTML")

        def choose(name, values):
            tab.evaluate("(()=>{const name=" + json.dumps(name) + ", values=" + json.dumps(values) + ";"
                "const inputs=Array.from(document.querySelectorAll('input[name='+name+']'));"
                "inputs.forEach(i=>i.checked=values.length?values.includes(i.value):i.value==='');"
                "inputs.find(i=>i.checked).dispatchEvent(new Event('change',{bubbles:true}));})()")

        def options(name):
            return tab.evaluate("Array.from(document.querySelectorAll('input[name=" + name + "]')).map(i=>i.value).filter(Boolean)")

        choose("project", ["PRJ-2026"])
        choose("department", ["D2"])
        assert options("project") == ["B", "C"]
        assert tab.evaluate("document.querySelector('[data-organization-notice]').hidden === false")
        choose("project", ["B"])
        choose("pole", ["Shared"])
        assert options("project") == ["B"]
        choose("department", ["D1", "D2"])
        assert set(options("project")) == {"B", "PRJ-2026"}
        assert tab.evaluate("document.querySelector('input[name=project][value=B]').checked")
        choose("department", ["D1"])
        choose("department", [])
        choose("pole", [])
        assert set(options("project")) == {"B", "C", "MISSING", "PRJ-2026"}
        for department in ("D1", "D2", "D1"):
            choose("department", [department])
        assert options("project") == ["PRJ-2026"]
        assert tab.evaluate("window.cascadeMarker===1 && document.querySelector('tbody').innerHTML===window.initialRows")
        print("Cascade options, shared pole, removal, reset and rapid changes without table refresh: OK", flush=True)
        choose("department", [])
        choose("origin", ["atlas", "both"])
        assert tab.evaluate("document.querySelectorAll('[data-origin-shortcuts] [aria-current]').length===0")
        choose("origin", ["atlas"])
        assert tab.evaluate("document.querySelector('[data-origin=atlas]').hasAttribute('aria-current')")
        tab.evaluate("document.querySelector('[name=q]').value='ORIGIN-';document.querySelector('[data-origin=both]').click()")
        tab.wait("location.search.includes('origin=both') && document.readyState==='complete'")
        assert tab.evaluate("document.querySelector('input[name=origin][value=both]').checked && document.querySelectorAll('tbody tr').length===1")
        print("Origin shortcuts and form selections synchronized; draft criteria retained: OK", flush=True)
        choose("department", ["D1"])
        tab.evaluate("document.querySelector('[popovertarget=column-consolidated_gap]').click();document.querySelector('#consolidated_gap-op').value='abs_gt';document.querySelector('#consolidated_gap-value').value='0';document.querySelector('#column-consolidated_gap form').requestSubmit()")
        tab.wait("location.search.includes('consolidated_gap') && document.readyState==='complete'")
        assert tab.evaluate("document.querySelector('[data-origin=both]').hasAttribute('aria-current') && document.querySelectorAll('tbody tr').length===1")
        assert tab.evaluate("location.search.includes('department=D1') && getComputedStyle(document.querySelector('[data-origin=both]')).fontWeight==='700'")
        tab.navigate(origin + "/rapprochements/validation/?state=&bap_modified_op=eq&bap_modified_value=2026-03-02")
        assert tab.evaluate("document.querySelectorAll('tbody tr').length===2")
        tab.evaluate("document.querySelector('[popovertarget=column-bap_modified]').click()")
        assert tab.evaluate("document.querySelector('#column-bap_modified').matches(':popover-open')")
        tab.evaluate("document.querySelector('input[name=project]').closest('details').querySelector('summary').click()")
        assert tab.evaluate("!document.querySelector('#column-bap_modified').matches(':popover-open')")
        tab.evaluate("document.querySelector('[popovertarget=column-bap_modified]').click()")
        assert tab.evaluate("document.querySelectorAll('[data-multi-filter][open]').length===0")
        for width in (1440, 390):
            tab.call("Emulation.setDeviceMetricsOverride", {"width": width, "height": 1000, "deviceScaleFactor": 1, "mobile": False})
            time.sleep(.3)
            assert tab.evaluate("document.documentElement.scrollWidth <= document.documentElement.clientWidth")
            screenshot = tab.call("Page.captureScreenshot", {"format": "png"})
            (folder / f"filters-{width}.png").write_bytes(base64.b64decode(screenshot["data"]))
        print("Consolidated gap/date controls, menu exclusivity and mobile layout: OK", flush=True)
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
