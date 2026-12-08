"""Edge/CDP integration recipe with two tabs and an isolated SQLite database.

Run with the application's Python from the repository root. No live database,
credentials or external service is used. Artifacts stay under .work_app.
"""

import base64
import json
import os
from pathlib import Path
import socket
import struct
import subprocess
import sys
import tempfile
import time
import urllib.request

ROOT = Path(__file__).resolve().parents[2]
APP = ROOT / "app-suivi-reconciliation"


def serve(folder, port):
    os.environ["MATCHING_STORAGE_BACKEND"] = "filesystem"
    os.environ["DJANGO_ENV"] = "development"
    os.environ["DJANGO_SETTINGS_MODULE"] = "config.import_test_settings"
    sys.path.insert(0, str(APP))
    import django
    from django.conf import settings
    settings.DATABASES["default"]["NAME"] = str(folder / "test.sqlite3")
    settings.SESSION_COOKIE_AGE = settings.SESSION_IDLE_TIMEOUT_SECONDS = 15
    settings.SESSION_IDLE_WARNING_SECONDS = 5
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
    from accounts.models import User
    from projects.models import Project, ProjectPortfolio
    from reconciliation.models import Campaign, CampaignDepartment, LineReview, ReconciliationTransaction, ReviewGroup
    call_command("migrate", verbosity=0)
    user = User.objects.create_user("browser-user", password="browser-test-only")
    campaign = Campaign.objects.create(name="Browser fixture", scope="test", is_current=True,
        metadata={"department_policy": "project-departments-v1"})
    for code, department in (("P", "SANTE"), ("Q", "EDUCATION"), ("SECRET", "PRIVATE")):
        project = Project.objects.create(code=code, label="Projet " + code)
        if code != "SECRET":
            ProjectPortfolio.objects.create(user=user, project=project)
        CampaignDepartment.objects.create(campaign=campaign, project_code=code, consolidated=department)
        group = ReviewGroup.objects.create(project=project, key=code, rule="UNMATCHED", match_status="UNMATCHED")
        transaction = ReconciliationTransaction.objects.create(project=project, business_key=code,
            reference=code, label=code, source_id=code, bap_status="Envoyé SAGE")
        LineReview.objects.create(transaction=transaction, group=group, campaign=campaign)
    from wsgiref.simple_server import WSGIRequestHandler, make_server

    class Quiet(WSGIRequestHandler):
        def log_message(self, *args):
            pass

    make_server("127.0.0.1", port, get_wsgi_application(), handler_class=Quiet).serve_forever()


def free_port():
    with socket.socket() as connection:
        connection.bind(("127.0.0.1", 0))
        return connection.getsockname()[1]


class CDP:
    def __init__(self, address):
        from urllib.parse import urlsplit
        address = urlsplit(address)
        self.connection = socket.create_connection((address.hostname, address.port), timeout=15)
        key = base64.b64encode(os.urandom(16)).decode()
        self.connection.sendall((f"GET {address.path} HTTP/1.1\r\nHost: {address.netloc}\r\n"
            f"Upgrade: websocket\r\nConnection: Upgrade\r\nSec-WebSocket-Key: {key}\r\n"
            "Sec-WebSocket-Version: 13\r\n\r\n").encode())
        response = b""
        while b"\r\n\r\n" not in response:
            response += self.connection.recv(1)
        assert response.startswith(b"HTTP/1.1 101 "), response
        self.sequence = 0

    def read(self, length):
        result = b""
        while len(result) < length:
            data = self.connection.recv(length - len(result))
            if not data:
                raise RuntimeError("CDP closed")
            result += data
        return result

    def call(self, method, params=None):
        self.sequence += 1
        data = json.dumps({"id": self.sequence, "method": method, "params": params or {}}).encode()
        mask = os.urandom(4)
        header = bytes([0x81, 0x80 | len(data)]) if len(data) < 126 else bytes([0x81, 0xfe]) + struct.pack("!H", len(data))
        self.connection.sendall(header + mask + bytes(value ^ mask[i % 4] for i, value in enumerate(data)))
        while True:
            first, size = self.read(2)
            size &= 0x7f
            if size == 126:
                size = struct.unpack("!H", self.read(2))[0]
            elif size == 127:
                size = struct.unpack("!Q", self.read(8))[0]
            payload = self.read(size)
            if first & 0x0f != 1:
                continue
            response = json.loads(payload)
            if response.get("id") == self.sequence:
                assert "error" not in response, response
                return response["result"]

    def evaluate(self, expression):
        result = self.call("Runtime.evaluate", {"expression": expression, "awaitPromise": True, "returnByValue": True})
        assert "exceptionDetails" not in result, result
        return result["result"].get("value")

    def wait(self, expression, seconds=8):
        deadline = time.monotonic() + seconds
        while time.monotonic() < deadline:
            try:
                if self.evaluate(expression):
                    return
            except AssertionError:
                pass  # The execution context can change during navigation.
            time.sleep(.1)
        raise AssertionError("Timed out waiting for: " + expression)

    def navigate(self, url):
        self.call("Page.navigate", {"url": url})
        self.wait("document.readyState === 'complete' && location.href === " + json.dumps(url))


def main():
    folder = Path(tempfile.mkdtemp(prefix="sessions-preview-", dir=ROOT / ".work_app"))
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
        one = CDP(next(tab for tab in tabs if tab["type"] == "page")["webSocketDebuggerUrl"])
        target = one.call("Target.createTarget", {"url": "about:blank"})["targetId"]
        tabs = json.load(urllib.request.urlopen(f"http://127.0.0.1:{browser_port}/json"))
        two = CDP(next(tab for tab in tabs if tab["id"] == target)["webSocketDebuggerUrl"])
        one.call("Emulation.setDeviceMetricsOverride", {"width": 1440, "height": 1000, "deviceScaleFactor": 1, "mobile": False})
        two.call("Emulation.setDeviceMetricsOverride", {"width": 390, "height": 844, "deviceScaleFactor": 1, "mobile": False})

        def login(tab):
            tab.evaluate("document.querySelector('[name=username]').value='browser-user';"
                "document.querySelector('[name=password]').value='browser-test-only';document.querySelector('.login-form').requestSubmit()")
            tab.wait("!!document.querySelector('#dashboard-department')")

        one.navigate(origin + "/connexion/")
        two.navigate(origin + "/connexion/")
        login(one)
        login(two)  # Its original CSRF form is stale after the first login.
        assert "PRIVATE" not in one.evaluate("document.querySelector('#dashboard-department').textContent")
        one.evaluate("document.querySelector('#dashboard-department').value='SANTE';document.querySelector('#dashboard-department').dispatchEvent(new Event('change'))")
        one.wait("location.search.includes('SANTE') && document.readyState==='complete'")
        assert one.evaluate("Array.from(document.querySelectorAll('a')).some(a=>a.href.includes('department=SANTE'))")
        print("Department selector and stale login form in a second tab: OK", flush=True)
        one.evaluate("document.querySelector('main').insertAdjacentHTML('beforeend','<input id=unsaved value=keep-this>')")
        one.call("Page.bringToFront")
        one.wait("!document.hidden")
        initial = one.evaluate("fetch('/session/statut/').then(r=>r.json()).then(s=>s.expiresAt)")
        one.evaluate("document.querySelector('#unsaved').focus()")
        one.call("Input.dispatchKeyEvent", {"type": "rawKeyDown", "key": "Shift", "code": "ShiftLeft"})
        one.call("Input.dispatchKeyEvent", {"type": "keyUp", "key": "Shift", "code": "ShiftLeft"})
        one.wait("fetch('/session/statut/').then(r=>r.json()).then(s=>s.expiresAt > " + str(initial) + ")")
        print("Trusted keyboard interaction renews the server deadline: OK", flush=True)
        one.wait("document.querySelector('#idle-session-dialog').open", seconds=18)
        two.wait("document.querySelector('#idle-session-dialog').open", seconds=3)
        for tab, width in ((one, 1440), (two, 390)):
            assert tab.evaluate("document.querySelector('#idle-session-dialog').getBoundingClientRect().right <= innerWidth")
            screenshot = tab.call("Page.captureScreenshot", {"format": "png"})
            (folder / f"session-warning-{width}.png").write_bytes(base64.b64decode(screenshot["data"]))
        one.evaluate("document.querySelector('[data-idle-renew]').click()")
        one.wait("!document.querySelector('#idle-session-dialog').open")
        two.wait("!document.querySelector('#idle-session-dialog').open")
        assert one.evaluate("document.querySelector('#unsaved').value === 'keep-this'")
        print("Warning, countdown, renewal in both tabs and unsaved input: OK", flush=True)
        one.wait("!!document.querySelector('.login-form')", seconds=20)
        two.wait("!!document.querySelector('.login-form')", seconds=4)
        print("Unanswered warning expires and disconnects both tabs: OK", flush=True)
        login(one)
        two.navigate(origin + "/")
        one.wait("!!document.querySelector('#idle-session-config')")
        before = one.evaluate("fetch('/session/statut/').then(r=>r.json()).then(s=>s.expiresAt)")
        for _ in range(2):
            one.navigate(origin + "/?_session_poll=1")
            time.sleep(.5)
        after = one.evaluate("fetch('/session/statut/').then(r=>r.json()).then(s=>s.expiresAt)")
        assert before == after, (before, after)
        x, y = one.evaluate("(()=>{const r=document.querySelector('[data-session-logout] button').getBoundingClientRect();return [r.x+r.width/2,r.y+r.height/2]})()")
        one.call("Input.dispatchMouseEvent", {"type": "mousePressed", "x": x, "y": y, "button": "left", "clickCount": 1})
        one.call("Input.dispatchMouseEvent", {"type": "mouseReleased", "x": x, "y": y, "button": "left", "clickCount": 1})
        two.wait("!!document.querySelector('.login-form')")
        one.wait("!!document.querySelector('.login-form')")
        print("Automatic reload does not renew; logout reaches the other tab: OK", flush=True)
        login(one)
        two.navigate(origin + "/")
        two.call("Page.setWebLifecycleState", {"state": "frozen"})
        one.wait("!!document.querySelector('.login-form')", seconds=20)
        two.call("Page.setWebLifecycleState", {"state": "active"})
        two.wait("!!document.querySelector('.login-form')", seconds=6)
        print("A frozen tab cannot revive an expired session on resume: OK", flush=True)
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
