"""Bounded import telemetry: counters only, no SQL text or storage writes.

SQL time is client execute time (not PostgreSQL CPU time or streamed fetches).
Phase durations are inclusive; cumulative_seconds is time since attempt start.
Nested phase durations must not be added together.
"""

import json
import logging
import sys
import time
from contextlib import contextmanager
from contextvars import ContextVar
from functools import wraps

from django.db import connection

logger = logging.getLogger(__name__)
current = ContextVar("import_metrics", default=None)


def peak_rss_bytes():
    """Process lifetime high-water mark, not a per-phase allocation estimate."""
    try:
        import resource

        value = resource.getrusage(resource.RUSAGE_SELF).ru_maxrss
        return value if sys.platform == "darwin" else value * 1024
    except ImportError:
        if sys.platform == "win32":
            import ctypes
            from ctypes import wintypes

            class Counters(ctypes.Structure):
                _fields_ = [
                    ("cb", wintypes.DWORD),
                    ("PageFaultCount", wintypes.DWORD),
                    *[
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
                        )
                    ],
                ]

            counters = Counters()
            counters.cb = ctypes.sizeof(counters)
            handle = ctypes.windll.kernel32.GetCurrentProcess
            handle.restype = wintypes.HANDLE
            query = ctypes.windll.psapi.GetProcessMemoryInfo
            query.argtypes = [wintypes.HANDLE, ctypes.POINTER(Counters), wintypes.DWORD]
            if query(handle(), ctypes.byref(counters), counters.cb):
                return counters.PeakWorkingSetSize
    return None


class ImportMetrics:
    def __init__(self, label):
        self.label = str(label)
        self.started = time.perf_counter()
        self.queries = 0
        self.sql_seconds = 0.0
        self.phases = {}
        self.counters = {}
        self.finished = None
        self.peak_at_finish = None
        self.job_id = None

    def execute(self, execute, sql, params, many, context):
        started = time.perf_counter()
        try:
            return execute(sql, params, many, context)
        finally:
            self.queries += 1
            self.sql_seconds += time.perf_counter() - started

    def snapshot(self):
        return {
            "label": self.label,
            "job_id": self.job_id,
            "seconds": (self.finished or time.perf_counter()) - self.started,
            "queries": self.queries,
            "sql_seconds": self.sql_seconds,
            "peak_rss_bytes": self.peak_at_finish if self.finished else peak_rss_bytes(),
            "phases": self.phases,
            "counters": self.counters,
        }


@contextmanager
def import_metrics(label):
    existing = current.get()
    if existing is not None:
        yield existing
        return
    stats = ImportMetrics(label)
    token = current.set(stats)
    try:
        with connection.execute_wrapper(stats.execute):
            yield stats
    finally:
        stats.finished = time.perf_counter()
        stats.peak_at_finish = peak_rss_bytes()
        current.reset(token)
        if stats.phases or stats.label != "queue" or stats.job_id is not None:
            logger.info("import_metrics %s", json.dumps(stats.snapshot(), ensure_ascii=False))


@contextmanager
def phase(name):
    stats = current.get()
    if stats is None:
        yield
        return
    started, queries, sql = time.perf_counter(), stats.queries, stats.sql_seconds
    try:
        yield
    finally:
        record = stats.phases.setdefault(
            name, {"calls": 0, "seconds": 0.0, "queries": 0, "sql_seconds": 0.0}
        )
        record["calls"] += 1
        record["seconds"] += time.perf_counter() - started
        record["queries"] += stats.queries - queries
        record["sql_seconds"] += stats.sql_seconds - sql
        record["cumulative_seconds"] = time.perf_counter() - stats.started


def measured(name):
    def decorate(function):
        @wraps(function)
        def wrapped(*args, **kwargs):
            with phase(name):
                return function(*args, **kwargs)

        return wrapped

    return decorate


def profile_import(function):
    @wraps(function)
    def wrapped(*args, **kwargs):
        with import_metrics(kwargs.get("job_id") or (args[0] if args else "queue")):
            return function(*args, **kwargs)

    return wrapped


def count(name, value=1):
    stats = current.get()
    if stats is not None:
        stats.counters[name] = stats.counters.get(name, 0) + value


def identify_job(job_id):
    stats = current.get()
    if stats is not None:
        stats.job_id = str(job_id)
