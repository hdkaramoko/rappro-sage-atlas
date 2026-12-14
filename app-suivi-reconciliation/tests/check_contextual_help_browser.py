"""Browser checks for contextual help on isolated synthetic data."""
# ruff: noqa: E501

import base64
import json
import subprocess
import sys
import tempfile
import time
import urllib.request
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent))
from check_incomplete_workflow_browser import serve as fixture_serve
from check_session_browser import CDP, ROOT, free_port


def serve(folder, port):
    import wsgiref.simple_server

    original = wsgiref.simple_server.make_server

    def make_server(host, server_port, application, **kwargs):
        from django.contrib.staticfiles.handlers import StaticFilesHandler

        return original(host, server_port, StaticFilesHandler(application), **kwargs)

    wsgiref.simple_server.make_server = make_server
    fixture_serve(folder, port)


def main():
    folder = Path(tempfile.mkdtemp(prefix="help-browser-", dir=ROOT / ".work_app"))
    port, browser_port = free_port(), free_port()
    origin = f"http://127.0.0.1:{port}"
    server = subprocess.Popen(
        [sys.executable, __file__, "--serve", str(folder), str(port)],
        creationflags=subprocess.CREATE_NO_WINDOW,
    )
    browser = None
    try:
        for _ in range(200):
            try:
                urllib.request.urlopen(origin + "/health/live/", timeout=1).close()
                break
            except OSError:
                time.sleep(0.1)
        browser = subprocess.Popen(
            [
                "C:/Program Files (x86)/Microsoft/Edge/Application/msedge.exe",
                "--headless",
                "--disable-gpu",
                "--no-first-run",
                "--disable-background-networking",
                f"--remote-debugging-port={browser_port}",
                "--user-data-dir=" + str(folder / "edge"),
                "about:blank",
            ],
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            creationflags=subprocess.CREATE_NO_WINDOW,
        )
        for _ in range(100):
            try:
                tabs = json.load(
                    urllib.request.urlopen(f"http://127.0.0.1:{browser_port}/json", timeout=1)
                )
                break
            except OSError:
                time.sleep(0.1)
        tab = CDP(next(t for t in tabs if t["type"] == "page")["webSocketDebuggerUrl"])
        tab.call("Page.bringToFront")
        tab.navigate(origin + "/connexion/")
        tab.evaluate(
            "document.querySelector('[name=username]').value='incomplete-reviewer';document.querySelector('[name=password]').value='browser-test-only';document.querySelector('.login-form').requestSubmit()"
        )
        tab.wait("!!document.querySelector('#dashboard-department')")
        for width in [1440, 390]:
            tab.call(
                "Emulation.setDeviceMetricsOverride",
                {"width": width, "height": 900, "deviceScaleFactor": 1, "mobile": False},
            )
            tab.navigate(origin + "/")
            tab.wait(
                "document.querySelector('[data-help-shell]') && !document.querySelector('[data-help-shell]').hidden"
            )
            assert tab.evaluate(
                "document.querySelector('#context-help-panel').hidden && document.querySelectorAll('[data-help-toggle]').length===1 && document.querySelectorAll('[data-help-tip]').length===6"
            )
            tab.evaluate("document.querySelector('[data-help-toggle]').focus()")
            assert tab.evaluate("document.activeElement.matches('[data-help-toggle]')")
            tab.call(
                "Input.dispatchKeyEvent",
                {"type": "keyDown", "key": " ", "code": "Space", "windowsVirtualKeyCode": 32},
            )
            tab.call(
                "Input.dispatchKeyEvent",
                {"type": "keyUp", "key": " ", "code": "Space", "windowsVirtualKeyCode": 32},
            )
            tab.wait("!document.querySelector('#context-help-panel').hidden")
            assert tab.evaluate(
                "(()=>{const r=document.querySelector('#context-help-panel').getBoundingClientRect();return r.left>=0 && r.right<=innerWidth && r.top>=0 && r.bottom<=innerHeight})()"
            )
            tab.call(
                "Input.dispatchKeyEvent", {"type": "keyDown", "key": "Escape", "code": "Escape"}
            )
            assert tab.evaluate(
                "document.querySelector('#context-help-panel').hidden && document.activeElement.matches('[data-help-toggle]')"
            )
            if width == 390:
                tab.call("Emulation.setTouchEmulationEnabled", {"enabled": True})
                x, y = tab.evaluate(
                    "(()=>{const r=document.querySelector('[data-help-tip]').getBoundingClientRect();return [r.x+r.width/2,r.y+r.height/2]})()"
                )
                tab.call(
                    "Input.dispatchTouchEvent",
                    {"type": "touchStart", "touchPoints": [{"x": x, "y": y}]},
                )
                tab.call("Input.dispatchTouchEvent", {"type": "touchEnd", "touchPoints": []})
            else:
                tab.evaluate("document.querySelector('[data-help-tip]').click()")
            tab.wait("!!document.querySelector('.help-popover')")
            assert tab.evaluate(
                "(()=>{const r=document.querySelector('.help-popover').getBoundingClientRect();return r.left>=0 && r.right<=innerWidth && r.top>=0 && r.bottom<=innerHeight})()"
            )
            (folder / f"help-{width}.png").write_bytes(
                base64.b64decode(tab.call("Page.captureScreenshot", {"format": "png"})["data"])
            )
            tab.call(
                "Input.dispatchKeyEvent", {"type": "keyDown", "key": "Escape", "code": "Escape"}
            )
            assert tab.evaluate(
                "!document.querySelector('.help-popover') && document.activeElement.matches('[data-help-tip]')"
            )
        for query, kind in [
            ("", "sent"),
            ("?view=controls", "financial"),
            ("?view=controls&channel=incomplete", "incomplete"),
            ("?view=controls&channel=salary&salary_state=READY", "salary"),
            ("?view=controls&channel=salary&salary_state=REVIEW", "salary"),
            ("?view=controls&channel=salary&salary_state=ALL", "salary"),
        ]:
            tab.navigate(origin + "/rapprochements/validation/" + query)
            tab.wait("!document.querySelector('[data-help-shell]').hidden")
            assert (
                tab.evaluate("document.querySelector('[data-help-source]').dataset.helpKind")
                == kind
            )
            assert tab.evaluate("document.querySelector('#context-help-panel').hidden")
        tab.navigate(
            origin + "/rapprochements/validation/comptabilises-incomplets/projet/19DDU0C041/"
        )
        tab.navigate(
            tab.evaluate("document.querySelector('a[href*=\"campagnes/inventaire\"]').href")
        )
        tab.wait("!document.querySelector('[data-help-shell]').hidden")
        assert (
            tab.evaluate("document.querySelector('[data-help-source]').dataset.helpKind")
            == "incomplete_detail"
        )
        tab.evaluate(
            "document.querySelector('#incomplete-workspace>summary').click();document.querySelector('[data-workflow-search-form] [name=label]').value='Mapping';window.submissions=0;document.addEventListener('submit',()=>window.submissions++);document.querySelector('[data-help-toggle]').click()"
        )
        assert tab.evaluate(
            "window.submissions===0 && document.querySelector('[name=label]').value==='Mapping'"
        )
        tab.evaluate("document.querySelector('[data-workflow-mode=correct]').click()")
        tab.wait(
            "!document.querySelector('[data-help-body] [data-help-flow=correct]').hidden && document.querySelector('[data-help-body] [data-help-flow=search]').hidden"
        )
        tab.evaluate("document.querySelector('[data-workflow-mode=search]').click()")
        tab.wait("!document.querySelector('[data-help-body] [data-help-flow=search]').hidden")
        tab.evaluate("document.querySelector('[data-workflow-search-form]').requestSubmit()")
        tab.wait(
            "document.querySelector('[data-workflow-loading]').hidden && location.search.includes('Mapping')"
        )
        assert tab.evaluate(
            "document.querySelector('[name=label]').value==='Mapping' && !document.querySelector('[data-help-shell]').hidden"
        )
        # Simulate the same DOM replacement used by the existing AJAX workflow.
        tab.evaluate(
            "const old=document.querySelector('#inventory-detail-content');old.replaceWith(old.cloneNode(true))"
        )
        tab.wait("document.querySelector('#context-help-panel').hidden")
        print(
            "OK: desktop/mobile, keyboard, Escape/focus, tips, navigation/subtabs, form preservation and AJAX replacement",
            flush=True,
        )
        print("Screenshots:", folder, flush=True)
    finally:
        if browser:
            browser.terminate()
        server.terminate()


if __name__ == "__main__":
    if len(sys.argv) > 1 and sys.argv[1] == "--serve":
        serve(Path(sys.argv[2]), int(sys.argv[3]))
    else:
        main()
