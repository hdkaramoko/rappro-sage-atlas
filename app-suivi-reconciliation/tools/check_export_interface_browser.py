"""Recette Edge hors connexion, API simulée et captures de la vraie page Django."""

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


def run(page, output, *, tracking=False, baseline=None):
    edge = Path("C:/Program Files (x86)/Microsoft/Edge/Application/msedge.exe")
    output.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(prefix="export-ui-") as profile:
        process = subprocess.Popen(
            [
                str(edge),
                "--headless",
                "--disable-gpu",
                "--disable-extensions",
                "--disable-background-networking",
                "--no-first-run",
                "--allow-file-access-from-files",
                "--remote-debugging-port=9346",
                f"--user-data-dir={profile}",
                "about:blank",
            ],
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            creationflags=subprocess.CREATE_NO_WINDOW,
        )
        try:
            for _ in range(100):
                try:
                    with urllib.request.urlopen(
                        "http://127.0.0.1:9346/json", timeout=1
                    ) as response:
                        tab = next(t for t in json.load(response) if t["type"] == "page")
                    break
                except OSError:
                    time.sleep(0.1)
            else:
                raise RuntimeError("Edge CDP indisponible")
            address = urlsplit(tab["webSocketDebuggerUrl"])
            with socket.create_connection((address.hostname, address.port), timeout=30) as channel:
                key = base64.b64encode(os.urandom(16)).decode()
                channel.sendall(
                    (
                        f"GET {address.path} HTTP/1.1\r\nHost: {address.netloc}\r\n"
                        f"Upgrade: websocket\r\nConnection: Upgrade\r\nSec-WebSocket-Key: {key}\r\n"
                        "Sec-WebSocket-Version: 13\r\n\r\n"
                    ).encode()
                )
                response = b""
                while b"\r\n\r\n" not in response:
                    response += channel.recv(1)
                assert response.startswith(b"HTTP/1.1 101 ")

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
                    payload = json.dumps(
                        {"id": sequence, "method": method, "params": params or {}}
                    ).encode()
                    mask = os.urandom(4)
                    size = len(payload)
                    header = (
                        bytes([0x81, 0x80 | size])
                        if size < 126
                        else bytes([0x81, 0xFE]) + struct.pack("!H", size)
                    )
                    channel.sendall(
                        header + mask + bytes(v ^ mask[i % 4] for i, v in enumerate(payload))
                    )
                    while True:
                        first, size = receive(2)
                        size &= 0x7F
                        if size == 126:
                            size = struct.unpack("!H", receive(2))[0]
                        elif size == 127:
                            size = struct.unpack("!Q", receive(8))[0]
                        data = receive(size)
                        if first & 0x0F != 1:
                            continue
                        result = json.loads(data)
                        if result.get("id") == sequence:
                            if "error" in result:
                                raise RuntimeError(result["error"])
                            return result["result"]

                def evaluate(expression):
                    result = request(
                        "Runtime.evaluate",
                        {"expression": expression, "returnByValue": True, "awaitPromise": True},
                    )
                    if "exceptionDetails" in result:
                        raise AssertionError(result["exceptionDetails"])
                    return result["result"].get("value")

                source = Path(__file__).with_name("export_interface_checks.js").read_text("utf-8")
                if tracking:
                    source += (
                        Path(__file__).with_name("export_tracking_checks.js").read_text("utf-8")
                    )
                request("Page.enable")
                request("Runtime.enable")
                request("Page.addScriptToEvaluateOnNewDocument", {"source": source})
                for width in (1440, 390):
                    request(
                        "Emulation.setDeviceMetricsOverride",
                        {"width": width, "height": 1200, "deviceScaleFactor": 1, "mobile": False},
                    )
                    layout_expression = """[...document.querySelectorAll(
                        '[data-export-form] > section')].map(e => {
                        const r=e.getBoundingClientRect();return [r.x,r.y,r.width,r.height];})"""
                    before_layout = None
                    if baseline:
                        request("Page.navigate", {"url": baseline.resolve().as_uri()})
                        for _ in range(100):
                            if evaluate(
                                "document.readyState==='complete' && "
                                "!!document.querySelector('[data-export-form]')"
                            ):
                                break
                            time.sleep(0.05)
                        evaluate("""document.querySelector('[data-project-count]').textContent='2';
                            document.querySelector('[data-row-count]').textContent='2 400';
                            document.querySelector('[data-preview-message]').textContent='';
                            document.querySelector('[data-preview-scope]').textContent=
                                '2 projet(s) · P, Q';""")
                        before_layout = evaluate(layout_expression)
                    request("Page.navigate", {"url": page.resolve().as_uri()})
                    for _ in range(100):
                        if evaluate(
                            "document.readyState === 'complete' && "
                            "typeof checkExportInterface === 'function' && "
                            "!!document.querySelector('[data-export-form]')"
                        ):
                            break
                        time.sleep(0.05)
                    checks = evaluate(
                        "checkExportTracking()" if tracking else "checkExportInterface()"
                    )
                    if before_layout:
                        checks["unchangedLeftLayout"] = before_layout == evaluate(layout_expression)
                    print(json.dumps({"width": width, "checks": checks}), flush=True)
                    assert checks and all(checks.values()), checks
                    dimensions = request("Page.getLayoutMetrics")["cssContentSize"]
                    screenshot = request(
                        "Page.captureScreenshot",
                        {
                            "format": "png",
                            "captureBeyondViewport": True,
                            "clip": {
                                "x": 0,
                                "y": 0,
                                "width": width,
                                "height": dimensions["height"],
                                "scale": 1,
                            },
                        },
                    )
                    prefix = "export-b-bis" if tracking else "export-lot-b"
                    (output / f"{prefix}-{width}.png").write_bytes(
                        base64.b64decode(screenshot["data"])
                    )
                    if tracking:
                        for state in (
                            "WAITING",
                            "RUNNING",
                            "FINALIZING",
                            "PUBLISHING",
                            "CANCELLING",
                            "CANCELLED",
                            "READY",
                            "FAILED",
                        ):
                            evaluate(f"trackingState('{state}')")
                            rect = evaluate("""(() => {const r=document.querySelector(
                                '.export-tracking').getBoundingClientRect();
                                return {x:r.x+scrollX,y:r.y+scrollY,width:r.width,
                                    height:r.height,scale:1};})()""")
                            screenshot = request(
                                "Page.captureScreenshot",
                                {"format": "png", "captureBeyondViewport": True, "clip": rect},
                            )
                            (output / f"tracking-{state.lower()}-{width}.png").write_bytes(
                                base64.b64decode(screenshot["data"])
                            )
                        continue
                    evaluate(
                        "document.querySelector('[name=mode][value=selection]').click(); "
                        "document.querySelector('[data-export-picker]').open=true"
                    )
                    screenshot = request("Page.captureScreenshot", {"format": "png"})
                    (output / f"export-lot-b-filters-{width}.png").write_bytes(
                        base64.b64decode(screenshot["data"])
                    )
        finally:
            process.terminate()
            process.wait(timeout=10)


if __name__ == "__main__":
    run(
        Path(sys.argv[1]),
        Path(sys.argv[2]),
        tracking="--tracking" in sys.argv,
        baseline=Path(sys.argv[4]) if "--tracking" in sys.argv and len(sys.argv) > 4 else None,
    )
