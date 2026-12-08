"""Recette Edge/CDP des interactions du groupe sur une page synthétique locale.

Usage : python app-suivi-reconciliation/tools/check_group_review_browser.py chemin/preview.html
Ne se connecte à aucune application ni base métier. Aucun paquet tiers requis.
"""

import base64
import json
import os
import socket
import struct
import subprocess
import sys
import tempfile
import time
import urllib.request
from pathlib import Path
from urllib.parse import urlsplit


def run(page):
    browser_path = Path("C:/Program Files (x86)/Microsoft/Edge/Application/msedge.exe")
    with tempfile.TemporaryDirectory(prefix="group-review-cdp-") as profile:
        browser = subprocess.Popen([
            str(browser_path), "--headless", "--disable-gpu", "--disable-extensions",
            "--disable-background-networking", "--no-first-run",
            "--remote-debugging-port=9343", "--user-data-dir=" + profile, "about:blank",
        ], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
            creationflags=subprocess.CREATE_NO_WINDOW)
        try:
            for _ in range(100):
                try:
                    with urllib.request.urlopen("http://127.0.0.1:9343/json", timeout=1) as response:
                        tab = next(tab for tab in json.load(response) if tab["type"] == "page")
                    break
                except OSError:
                    time.sleep(0.1)
            else:
                raise RuntimeError("Edge CDP indisponible")
            address = urlsplit(tab["webSocketDebuggerUrl"])
            with socket.create_connection((address.hostname, address.port), timeout=20) as channel:
                key = base64.b64encode(os.urandom(16)).decode()
                channel.sendall((f"GET {address.path} HTTP/1.1\r\nHost: {address.netloc}\r\n"
                    f"Upgrade: websocket\r\nConnection: Upgrade\r\nSec-WebSocket-Key: {key}\r\n"
                    "Sec-WebSocket-Version: 13\r\n\r\n").encode())
                response = b""
                while b"\r\n\r\n" not in response:
                    response += channel.recv(1)
                assert response.startswith(b"HTTP/1.1 101 "), response

                def receive(size):
                    data = b""
                    while len(data) < size:
                        block = channel.recv(size - len(data))
                        if not block:
                            raise RuntimeError("CDP fermé")
                        data += block
                    return data

                sequence = 0

                def request(method, params=None):
                    nonlocal sequence
                    sequence += 1
                    payload = json.dumps({"id": sequence, "method": method, "params": params or {}}).encode()
                    mask = os.urandom(4)
                    size = len(payload)
                    header = bytes([0x81, 0x80 | size]) if size < 126 else bytes([0x81, 0xfe]) + struct.pack("!H", size)
                    channel.sendall(header + mask + bytes(value ^ mask[i % 4] for i, value in enumerate(payload)))
                    while True:
                        first, size = receive(2)
                        size &= 0x7f
                        if size == 126:
                            size = struct.unpack("!H", receive(2))[0]
                        elif size == 127:
                            size = struct.unpack("!Q", receive(8))[0]
                        data = receive(size)
                        if first & 0x0f != 1:
                            continue
                        result = json.loads(data)
                        if result.get("id") == sequence:
                            if "error" in result:
                                raise RuntimeError(result["error"])
                            return result["result"]

                def evaluate(expression):
                    result = request("Runtime.evaluate", {"expression": expression, "returnByValue": True})
                    if "exceptionDetails" in result:
                        raise AssertionError(result["exceptionDetails"])
                    return result["result"].get("value")

                request("Runtime.enable")
                request("Emulation.setFocusEmulationEnabled", {"enabled": True})
                request("Page.navigate", {"url": page.resolve().as_uri()})
                for _ in range(100):
                    if evaluate("document.readyState === 'complete' && document.getElementById('decision-workspace')?.dataset.simulationPending === 'false'"):
                        break
                    time.sleep(0.05)
                else:
                    raise AssertionError("Le JavaScript de groupe ne s'est pas initialisé")
                checks = evaluate(Path(__file__).with_name("review_workspace_checks.js").read_text(encoding="utf-8"))
                print(json.dumps(checks), flush=True)
                for width in (390, 1024, 1440):
                    request("Emulation.setDeviceMetricsOverride", {"width": width, "height": 1200,
                        "deviceScaleFactor": 1, "mobile": False})
                    evaluate("window.scrollTo(0, scrollY)")
                    layout = evaluate("({width: innerWidth, page: document.documentElement.scrollWidth})")
                    if layout["page"] > width:
                        print(evaluate("JSON.stringify([...document.querySelectorAll('.decision-tabs,.group-toolbar,.group-table-scroll,.group-footer,.simulation-actions,.group-confirmation')].map(e => {const old=e.style.display;e.style.setProperty('display','none','important');const width=document.documentElement.scrollWidth;e.style.display=old;return {cls:e.className,width,scroll:e.scrollWidth,client:e.clientWidth};}))"), flush=True)
                        print(evaluate("JSON.stringify([...document.querySelectorAll('.review-page > *, .main-content > header, dialog, .svg-sprite')].map(e => {const old=e.style.display;e.style.setProperty('display','none','important');const width=document.documentElement.scrollWidth;e.style.display=old;return {tag:e.tagName,cls:e.className,width};}))"), flush=True)
                        print(evaluate("JSON.stringify({x:scrollX,body:document.body.scrollWidth,elements:[...document.querySelectorAll('body *')].filter(e => e.getBoundingClientRect().right > innerWidth).map(e => ({tag:e.tagName,cls:e.className,text:e.textContent.slice(0,60),right:e.getBoundingClientRect().right})).slice(0,15)})"), flush=True)
                    assert layout["page"] <= width, layout
                    evaluate("document.getElementById('decision-workspace').scrollIntoView({block: 'start', inline: 'nearest'})")
                    screenshot = request("Page.captureScreenshot", {"format": "png"})
                    page.with_name(f"{page.stem}-{width}.png").write_bytes(base64.b64decode(screenshot["data"]))
                    print(f"Layout {width}px OK", flush=True)
                    dropdown = evaluate("""(() => {
                      const trigger = document.querySelector('[data-group-row]:not([hidden]) [data-picker-trigger]');
                      if (!trigger) return true;
                      trigger.click();
                      const menu = document.getElementById(trigger.getAttribute('aria-controls'));
                      const rect = menu.getBoundingClientRect();
                      const valid = !menu.hidden && rect.left >= 0 && rect.right <= document.documentElement.clientWidth;
                      menu.querySelector('[data-picker-close]').click();
                      return valid;
                    })()""")
                    assert dropdown, f"Dropdown overflows at {width}px"
        finally:
            browser.terminate()
            browser.wait(timeout=10)


if __name__ == "__main__":
    page = Path(sys.argv[1])
    pages = [page, *sorted(page.parent.glob("review-ui-*.html"))] if "--suite" in sys.argv else [page]
    for current in pages:
        print(current.name, flush=True)
        run(current)
