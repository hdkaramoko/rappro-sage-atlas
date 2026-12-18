"""Recette locale synthétique uniquement ; impossible de viser une base métier."""

import os
import sys
from pathlib import Path

from .import_test_settings import *  # noqa: F403

if (
    os.getenv("EXPORT_CAPACITY_ISOLATED") != "1"
    or os.getenv("IMPORT_TEST_DB") != "jdd_export_capacity"
    or os.getenv("IMPORT_TEST_HOST") != "127.0.0.1"
    or os.getenv("IMPORT_TEST_PORT") != "55448"
):
    raise RuntimeError("Recette export strictement isolée requise")
DEBUG = False
SECRET_KEY = "synthetic-jdd-capacity-only"
ALLOWED_HOSTS = ["127.0.0.1", "localhost", "testserver"]
FORCE_SCRIPT_NAME = None
STATIC_URL = "/static/"
SESSION_COOKIE_PATH = CSRF_COOKIE_PATH = "/"
if "run_export" in sys.argv:
    (Path(os.environ["EXPORT_CAPACITY_FOLDER"]) / "generation-pid.txt").write_text(
        str(os.getpid()),
        encoding="ascii",
    )
