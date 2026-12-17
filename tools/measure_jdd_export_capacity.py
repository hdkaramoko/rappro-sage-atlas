"""Mesures HTTP 4C isolées, sans modification du service ni création de worker.

PostgreSQL 18 jetable ; vrais processus WSGI locaux ; deux processus séparés
pour deux exports simultanés. Les limites sont modifiées uniquement en mémoire
dans les processus de mesure et explicitement enregistrées dans les résultats.
"""

import argparse
import ctypes
import hashlib
import html
import json
import os
import platform
import re
import socket
import subprocess
import sys
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
import uuid
import zipfile
from concurrent.futures import ThreadPoolExecutor
from ctypes import wintypes
from http.cookies import SimpleCookie
from pathlib import Path
from types import SimpleNamespace
from xml.etree import ElementTree

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
APP = ROOT / "app-suivi-reconciliation"
CASE = APP / "tools/jdd_capacity_case.py"


def write(path, value):
    path.write_text(json.dumps(value, ensure_ascii=False, indent=2), encoding="utf-8")


class Memory(ctypes.Structure):
    _fields_ = [("cb", wintypes.DWORD), ("PageFaultCount", wintypes.DWORD)] + [
        (name, ctypes.c_size_t)
        for name in (
            "PeakWorkingSetSize",
            "WorkingSetSize",
            "QuotaPeakPagedPoolUsage",
            "QuotaPagedPoolUsage",
            "QuotaPeakNonPagedPoolUsage",
            "QuotaNonPagedPoolUsage",
            "PagefileUsage",
            "PeakPagefileUsage",
            "PrivateUsage",
        )
    ]


def process_sample(process):
    info = Memory()
    info.cb = ctypes.sizeof(info)
    psapi = ctypes.WinDLL("psapi", use_last_error=True)
    psapi.GetProcessMemoryInfo.argtypes = [wintypes.HANDLE, ctypes.POINTER(Memory), wintypes.DWORD]
    if not psapi.GetProcessMemoryInfo(int(process._handle), ctypes.byref(info), info.cb):
        raise ctypes.WinError(ctypes.get_last_error())
    creation, exit_time, kernel, user = [wintypes.FILETIME() for _ in range(4)]
    api = ctypes.WinDLL("kernel32", use_last_error=True)
    api.GetProcessTimes.argtypes = [wintypes.HANDLE, *[ctypes.POINTER(wintypes.FILETIME)] * 4]
    if not api.GetProcessTimes(
        int(process._handle), *[ctypes.byref(t) for t in (creation, exit_time, kernel, user)]
    ):
        raise ctypes.WinError(ctypes.get_last_error())
    cpu = sum((t.dwHighDateTime << 32) + t.dwLowDateTime for t in (kernel, user)) / 10_000_000
    return {
        "rss": info.WorkingSetSize,
        "private_commit": info.PrivateUsage,
        "lifetime_peak_rss": info.PeakWorkingSetSize,
        "cpu_seconds": cpu,
    }


def actual_process(pid):
    api = ctypes.WinDLL("kernel32", use_last_error=True)
    api.OpenProcess.argtypes = [wintypes.DWORD, wintypes.BOOL, wintypes.DWORD]
    api.OpenProcess.restype = wintypes.HANDLE
    handle = api.OpenProcess(0x1F0FFF, False, pid)
    if not handle:
        raise ctypes.WinError(ctypes.get_last_error())
    return SimpleNamespace(_handle=handle, pid=pid)


def affinity(process):
    api = ctypes.WinDLL("kernel32", use_last_error=True)
    api.GetProcessAffinityMask.argtypes = [
        wintypes.HANDLE,
        ctypes.POINTER(ctypes.c_size_t),
        ctypes.POINTER(ctypes.c_size_t),
    ]
    mask, system = ctypes.c_size_t(), ctypes.c_size_t()
    if not api.GetProcessAffinityMask(
        int(process._handle), ctypes.byref(mask), ctypes.byref(system)
    ):
        raise ctypes.WinError(ctypes.get_last_error())
    selected = [1 << i for i in range(64) if mask.value & 1 << i][:2]
    api.SetProcessAffinityMask.argtypes = [wintypes.HANDLE, ctypes.c_size_t]
    if not api.SetProcessAffinityMask(int(process._handle), sum(selected)):
        raise ctypes.WinError(ctypes.get_last_error())
    return selected


def temporary_bytes(folder):
    total = 0
    for path in (folder / "temp").glob("*"):
        try:
            total += path.stat().st_size
        except FileNotFoundError:
            pass
    return total


def endpoint(port):
    return f"http://127.0.0.1:{port}/rapprochements/exports/"


def request(port, cookie_name, cookie, codes, target, barrier=None):
    if barrier:
        barrier.wait()
    started = time.perf_counter()
    data = urllib.parse.urlencode([("mode", "selection"), *[("projects", p) for p in codes]])
    req = urllib.request.Request(
        endpoint(port) + "?" + data, headers={"Cookie": f"{cookie_name}={cookie}"}
    )
    try:
        with urllib.request.urlopen(req, timeout=900) as response:
            preview = response.read().decode()
            csrf = SimpleCookie()
            for value in response.headers.get_all("Set-Cookie", []):
                csrf.load(value)
        values = {
            name: html.unescape(
                re.search(r'name="' + name + r'" value="([^"]+)"', preview).group(1)
            )
            for name in ("selection", "campaign", "csrfmiddlewaretoken")
        }
        body = urllib.parse.urlencode([*values.items(), *[("projects", p) for p in codes]]).encode()
        cookies = f"{cookie_name}={cookie}; " + "; ".join(
            f"{key}={value.value}" for key, value in csrf.items()
        )
        req = urllib.request.Request(endpoint(port), data=body, headers={"Cookie": cookies})
        with urllib.request.urlopen(req, timeout=900) as response:
            header_time = time.perf_counter() - started
            size = 0
            sha = hashlib.sha256()
            with target.open("xb") as output:
                while chunk := response.read(64 * 1024):
                    output.write(chunk)
                    sha.update(chunk)
                    size += len(chunk)
            return {
                "status": response.status,
                "end_to_end_seconds": time.perf_counter() - started,
                "headers_seconds": header_time,
                "xlsx_bytes": size,
                "sha256": sha.hexdigest(),
            }
    except urllib.error.HTTPError as error:
        text = error.read().decode()
        message = re.search(r'role="alert">(.*?)</div>', text, re.S)
        return {
            "status": error.code,
            "end_to_end_seconds": time.perf_counter() - started,
            "error": html.unescape(message.group(1)).strip() if message else "HTTP refusal",
        }


def validate(path, expected):
    from reconciliation_contract.corrected_jdd import HEADERS

    with zipfile.ZipFile(path) as book:
        assert book.testzip() is None
        sheets = [n for n in book.namelist() if re.fullmatch(r"xl/worksheets/sheet\d+\.xml", n)]
        assert len(sheets) == 1
        rows = 0
        headers = []
        with book.open(sheets[0]) as source:
            for _, node in ElementTree.iterparse(source, events=("end",)):
                if node.tag.endswith("}row"):
                    rows += 1
                    if rows == 1:
                        headers = [n.text or "" for n in node.iter() if n.tag.endswith("}t")]
                    node.clear()
        assert tuple(headers) == HEADERS
        assert rows == expected + 1, (rows, expected)
    return {"zip_crc": "ok", "headers": 31, "data_rows": expected}


def child_environment(port, folder):
    return {
        **os.environ,
        "DJANGO_SETTINGS_MODULE": "config.import_test_settings",
        "IMPORT_TEST_POSTGRES": "1",
        "IMPORT_TEST_HOST": "127.0.0.1",
        "IMPORT_TEST_PORT": str(port),
        "IMPORT_TEST_DB": "jdd_export_capacity",
        "IMPORT_TEST_USER": "jdd_export_bench",
        "IMPORT_TEST_PASSWORD": "synthetic_local_only",
        "DJANGO_SECRET_KEY": "synthetic-jdd-capacity-only",
        "DJANGO_DEBUG": "false",
        "MATCHING_JOB_RUNNER": "local",
        "MATCHING_STORAGE_BACKEND": "filesystem",
        "MATCHING_S3_BUCKET": "",
        "CELLAR_ADDON_HOST": "",
        "CELLAR_ADDON_KEY_ID": "",
        "CELLAR_ADDON_KEY_SECRET": "",
        "AWS_EC2_METADATA_DISABLED": "true",
        "JDD_CAPACITY_ISOLATED": "1",
        "PYTHONIOENCODING": "utf-8",
        "JDD_EXPORT_MAX_ROWS": "1000",
        "JDD_EXPORT_MAX_SECONDS": "20",
        "JDD_EXPORT_MAX_BYTES": "33554432",
        "TEMP": str(folder),
        "TMP": str(folder),
        "TMPDIR": str(folder),
    }


def case(work, fixture, env, scope, profile, parallel, number):
    directory = work / f"{number:02}-{scope}-{profile}-x{parallel}"
    directory.mkdir()
    processes = []
    measured = []
    folders = []
    logs = []
    samples = []
    stop = threading.Event()
    result = {
        "scope": scope,
        "rows_per_export": fixture["rows"][scope],
        "profile": profile,
        "parallel": parallel,
        "pid_metrics": [],
        "sampling_period_seconds": 0.05,
    }
    try:
        for index in range(parallel):
            folder = directory / f"web-{index}"
            folder.mkdir()
            folders.append(folder)
            log = (folder / "server.log").open("w", encoding="utf-8")
            logs.append(log)
            with socket.socket() as listener:
                listener.bind(("127.0.0.1", 0))
                port = listener.getsockname()[1]
            process = subprocess.Popen(
                [
                    sys.executable,
                    str(CASE),
                    "serve",
                    "--folder",
                    str(folder),
                    "--port",
                    str(port),
                    "--profile",
                    profile,
                ],
                cwd=APP,
                env=env,
                stdout=log,
                stderr=subprocess.STDOUT,
                creationflags=subprocess.CREATE_NO_WINDOW,
            )
            processes.append(process)
            cpus = affinity(process)
            until = time.monotonic() + 60
            while not (folder / "ready.json").exists():
                if process.poll() is not None or time.monotonic() > until:
                    raise RuntimeError(f"Serveur non prêt : {folder}")
                time.sleep(0.1)
            # Chauffe uniquement la page, jamais le flux de reconstitution.
            req = urllib.request.Request(
                endpoint(port),
                headers={"Cookie": f"{fixture['cookie_name']}={fixture['cookies'][index]}"},
            )
            with urllib.request.urlopen(req, timeout=15) as response:
                response.read()
            ready = json.loads((folder / "ready.json").read_text())
            actual = actual_process(ready["pid"])
            measured.append(actual)
            cpus = affinity(actual)
            ready.update(process_sample(actual))
            ready.update(port=port, logical_cpu_bits=cpus, launcher_pid=process.pid)
            result["pid_metrics"].append(
                {
                    "baseline": ready,
                    "peak_rss": ready["rss"],
                    "peak_private_commit": ready["private_commit"],
                    "peak_temp_bytes": 0,
                    "temp_after_bytes": None,
                }
            )

        def monitor():
            while not stop.is_set():
                instant = []
                for i, process in enumerate(measured):
                    info = process_sample(process)
                    temp = temporary_bytes(folders[i])
                    stat = result["pid_metrics"][i]
                    stat["peak_rss"] = max(stat["peak_rss"], info["rss"])
                    stat["peak_private_commit"] = max(
                        stat["peak_private_commit"], info["private_commit"]
                    )
                    stat["peak_temp_bytes"] = max(stat["peak_temp_bytes"], temp)
                    instant.append({**info, "temp": temp})
                samples.append(
                    {
                        "t": time.perf_counter(),
                        "rss_sum": sum(s["rss"] for s in instant),
                        "private_sum": sum(s["private_commit"] for s in instant),
                        "temp_sum": sum(s["temp"] for s in instant),
                    }
                )
                stop.wait(0.05)

        thread = threading.Thread(target=monitor)
        thread.start()
        try:
            barrier = threading.Barrier(parallel)
            started = time.perf_counter()
            with ThreadPoolExecutor(max_workers=parallel) as pool:
                futures = [
                    pool.submit(
                        request,
                        metric["baseline"]["port"],
                        fixture["cookie_name"],
                        fixture["cookies"][i],
                        fixture["scopes"][scope],
                        directory / f"download-{i}.xlsx",
                        barrier,
                    )
                    for i, metric in enumerate(result["pid_metrics"])
                ]
                result["requests"] = [future.result(timeout=900) for future in futures]
            result["pair_wall_seconds"] = time.perf_counter() - started
        finally:
            stop.set()
            thread.join(timeout=10)
        for index, process in enumerate(measured):
            info = process_sample(process)
            result["pid_metrics"][index]["final"] = info
            result["pid_metrics"][index]["cpu_seconds"] = (
                info["cpu_seconds"] - result["pid_metrics"][index]["baseline"]["cpu_seconds"]
            )
            result["pid_metrics"][index]["temp_after_bytes"] = temporary_bytes(folders[index])
            if (folders[index] / "generated.json").exists():
                result["requests"][index]["generated"] = json.loads(
                    (folders[index] / "generated.json").read_text()
                )
        result["aggregate_peak_rss"] = max(s["rss_sum"] for s in samples)
        result["aggregate_peak_private_commit"] = max(s["private_sum"] for s in samples)
        result["aggregate_peak_temp_bytes"] = max(s["temp_sum"] for s in samples)
        result["cpu_seconds"] = sum(s["cpu_seconds"] for s in result["pid_metrics"])
        write(directory / "samples.json", samples)
        for index, response in enumerate(result["requests"]):
            if response["status"] == 200:
                response["validation"] = validate(
                    directory / f"download-{index}.xlsx", fixture["rows"][scope]
                )
        write(directory / "result.json", result)
        print(
            json.dumps(
                {
                    "case": directory.name,
                    "status": [r["status"] for r in result["requests"]],
                    "seconds": [round(r["end_to_end_seconds"], 2) for r in result["requests"]],
                    "rss_mib": round(result["aggregate_peak_rss"] / 2**20, 1),
                    "temp_mib": round(result["aggregate_peak_temp_bytes"] / 2**20, 1),
                }
            ),
            flush=True,
        )
        return result
    finally:
        stop.set()
        api = ctypes.WinDLL("kernel32", use_last_error=True)
        api.TerminateProcess.argtypes = [wintypes.HANDLE, wintypes.UINT]
        api.CloseHandle.argtypes = [wintypes.HANDLE]
        for process in measured:
            api.TerminateProcess(process._handle, 0)
            api.CloseHandle(process._handle)
        for process in processes:
            process.terminate()
        for process in processes:
            try:
                process.wait(timeout=10)
            except subprocess.TimeoutExpired:
                process.kill()
                process.wait()
        for log in logs:
            log.close()


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--projects", type=int, default=30)
    parser.add_argument("--rows-per-project", type=int, default=10000)
    parser.add_argument("--case-limit", type=int, default=0)
    args = parser.parse_args()
    work = args.output.resolve()
    if not work.is_relative_to((ROOT / ".work_app").resolve()) or os.name != "nt":
        raise ValueError("Ce protocole natif Windows est réservé à .work_app")
    work.mkdir(parents=True, exist_ok=False)
    name = "jdd-capacity-" + uuid.uuid4().hex[:12]
    port = 55445
    write(
        work / "protocol.json",
        {
            "started_epoch": time.time(),
            "platform": platform.platform(),
            "python": sys.version,
            "logical_cpus": os.cpu_count(),
            "projects": args.projects,
            "sample_seconds": 0.05,
            "container": name,
            "database_resources": {"cpus": 2, "memory_gib": 4, "tmpfs_gib": 3},
            "deadline_seconds": 2400,
        },
    )
    subprocess.run(
        [
            "docker",
            "run",
            "--detach",
            "--rm",
            "--pull=never",
            "--name",
            name,
            "--label",
            "purpose=jdd-capacity-disposable",
            "--cpus=2",
            "--memory=4g",
            "--tmpfs",
            "/var/lib/postgresql:rw,size=3221225472",
            "-p",
            f"127.0.0.1:{port}:5432",
            "-e",
            "POSTGRES_DB=jdd_export_capacity",
            "-e",
            "POSTGRES_USER=jdd_export_bench",
            "-e",
            "POSTGRES_PASSWORD=synthetic_local_only",
            "postgres:18",
        ],
        check=True,
        capture_output=True,
        timeout=30,
    )
    results = []
    try:
        import psycopg

        until = time.monotonic() + 40
        while True:
            try:
                with psycopg.connect(
                    host="127.0.0.1",
                    port=port,
                    dbname="jdd_export_capacity",
                    user="jdd_export_bench",
                    password="synthetic_local_only",
                    connect_timeout=2,
                ) as conn:
                    version = conn.execute("SHOW server_version").fetchone()[0]
                    assert version.startswith("18.")
                break
            except psycopg.OperationalError:
                if time.monotonic() > until:
                    raise
                time.sleep(0.5)
        purpose = subprocess.check_output(
            ["docker", "inspect", "--format", '{{index .Config.Labels "purpose"}}', name], text=True
        ).strip()
        assert purpose == "jdd-capacity-disposable"
        write(
            work / "isolation.json",
            {"name": name, "purpose": purpose, "port": port, "version": version},
        )
        env = child_environment(port, work)
        with (work / "prepare.log").open("w", encoding="utf-8") as log:
            subprocess.run(
                [
                    sys.executable,
                    str(CASE),
                    "prepare",
                    "--folder",
                    str(work),
                    "--projects",
                    str(args.projects),
                    "--rows-per-project",
                    str(args.rows_per_project),
                ],
                cwd=APP,
                env=env,
                stdout=log,
                stderr=subprocess.STDOUT,
                check=True,
                timeout=900,
            )
        fixture = json.loads((work / "fixture.json").read_text())
        write(
            work / "fixture-summary.json",
            {k: v for k, v in fixture.items() if k not in ("cookies",)},
        )
        started = time.monotonic()
        number = 0
        # Contrôle des plafonds actuels, puis mesures complètes et concurrence.
        matrix = [
            (scope, profile, parallel)
            for profile in ("default", "strict", "completion")
            for scope in ("10k", "30k", "portfolio")
            for parallel in ((1,) if profile == "default" else (1, 2))
        ]
        matrix += [
            ("1k", "default", 1),
            ("1k", "default", 2),
            ("5k", "strict", 1),
            ("5k", "strict", 2),
        ]
        for scope, profile, parallel in matrix:
            if args.case_limit and number >= args.case_limit:
                break
            if time.monotonic() - started > 2400:
                raise TimeoutError(
                    "Budget global atteint ; résultats conservés, aucune relance automatique"
                )
            number += 1
            results.append(case(work, fixture, env, scope, profile, parallel, number))
            write(work / "results.json", results)
        write(work / "completed.json", {"cases": len(results), "completed_epoch": time.time()})
    finally:
        subprocess.run(
            ["docker", "rm", "--force", name], capture_output=True, check=True, timeout=15
        )
        write(work / "cleanup.json", {"container_removed": name, "epoch": time.time()})


if __name__ == "__main__":
    main()
