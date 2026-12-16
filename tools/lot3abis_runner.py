"""Mêmes captures 3A, avec vérification des deux cibles locales indépendantes."""

import json
import os
from pathlib import Path

from django.db import connection
from django.test.runner import DiscoverRunner

from tools.lot1bis_runner import DiagnosticRunner


class PairedRunner(DiagnosticRunner):
    def setup_databases(self, **kwargs):
        variant = os.environ["LOT3ABIS_VARIANT"]
        expected = {"A": "55442", "B": "55443"}[variant]
        target = connection.settings_dict
        if (
            connection.vendor != "postgresql"
            or target["HOST"] != "127.0.0.1"
            or str(target["PORT"]) != expected
            or target["NAME"] != "lot1_import_test"
        ):
            raise RuntimeError("Cible de recette non vérifiée")
        result = DiscoverRunner.setup_databases(self, **kwargs)
        with connection.cursor() as cursor:
            cursor.execute(
                "SELECT current_database(), current_setting('server_version_num')"
            )
            database, version = cursor.fetchone()
        if database != "test_lot1_import_test" or not 180000 <= int(version) < 190000:
            raise RuntimeError("Recette hors PostgreSQL 18 jetable")
        (Path(os.environ["LOT1BIS_ARTIFACTS"]) / "database.json").write_text(
            json.dumps(
                {
                    "variant": variant,
                    "host": "127.0.0.1",
                    "port": expected,
                    "database": database,
                    "server_version_num": version,
                }
            ),
            encoding="utf-8",
        )
        return result
