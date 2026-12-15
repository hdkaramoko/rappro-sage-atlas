"""Recette 4A sur une nouvelle base SQLite privée, jamais une base existante."""

import json
import os
import sys
from pathlib import Path


def main(folder):
    import django
    from django.conf import settings

    os.environ["DJANGO_SETTINGS_MODULE"] = "config.import_test_settings"
    database = folder / "lot4a.sqlite3"
    if database.exists():
        raise ValueError("La base de recette doit être nouvelle")
    settings.DATABASES = {"default": {"ENGINE": "django.db.backends.sqlite3", "NAME": database}}
    settings.MATCHING_JOB_ROOT = folder / "jobs"
    django.setup()

    from django.core.management import call_command
    from django.db import connection
    from reconciliation.models import Campaign

    from reconciliation_contract.jdd_source import read_source

    from .sqlite_staging import staged_import

    call_command("migrate", verbosity=0)
    try:
        count = staged_import(
            folder / "mini_jdd.jsonl", directory=folder, progress=lambda *a, **k: None
        )
        campaign = Campaign.objects.get(is_current=True)
        assert campaign.inventory.count() == 2
        for row in campaign.inventory.all():
            values, missing = read_source(row.data, row.jdd_source, campaign.metadata)
            assert not missing
            assert values["Commentaires"] == "=texte littéral"
            assert str(values["Total charges projet (€)"]) == "100.123456"
        print(json.dumps({"sqlite_private_publication": "ok", "proposals": count, "rows": 2}))
    finally:
        connection.close()


if __name__ == "__main__":
    main(Path(sys.argv[1]))
