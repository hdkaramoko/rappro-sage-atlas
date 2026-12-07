"""Render offline UI fixtures from an isolated SQLite test database (optional --suite)."""

import os
import sys
from pathlib import Path


def main():
    root = Path(__file__).resolve().parents[2]
    sys.path.insert(0, str(root))
    sys.path.insert(0, str(root / "app-suivi-reconciliation"))
    os.environ["DJANGO_SETTINGS_MODULE"] = "config.import_test_settings"
    # This renderer must never inherit a PostgreSQL test environment or a business DB.
    os.environ.pop("IMPORT_TEST_POSTGRES", None)
    import django
    django.setup()
    from django.conf import settings
    from django.db import transaction
    from django.test import Client
    from django.test.utils import setup_databases, setup_test_environment, teardown_databases
    from django.urls import reverse
    from reconciliation.test_group_review import GroupReviewTests

    setup_test_environment()
    db = setup_databases(verbosity=0, interactive=False)
    cases = {"medium": {"amounts": ("50",) * 30}}
    if "--suite" in sys.argv:
        cases.update({
            "small": {"amounts": ("50", "50")},
            "large": {"amounts": ("50",) * 120},
            "individual": {"amounts": ("50",)},
            "mismatch": {"amounts": ("26161", "140"), "proof_amounts": ("25461", "840")},
            "signed": {"amounts": ("-50", "-50")},
            "zero": {"amounts": ("0", "0")},
            "corrected": {"amounts": ("60", "50"), "proof_amounts": ("50", "50"), "lot2": True},
            "partial": {"amounts": ("50", "50", "50")},
        })
    output = root / ".work_app"
    output.mkdir(exist_ok=True)
    try:
        for name, options in cases.items():
            case = GroupReviewTests()
            case.client = Client()
            try:
                with transaction.atomic():
                    case.setUp()
                    line = case.load(**options)
                    if name == "corrected":
                        from reconciliation.business import correct_inventory
                        inventory = line.campaign.inventory.get(source_id="1")
                        correct_inventory(inventory.pk, case.user, reason="AMOUNT", amount="50",
                                          comment="Correction existante", expected_version=inventory.business_version)
                    if name == "partial":
                        from reconciliation.multiple_review import candidates_for
                        from reconciliation.review import decide, signature
                        decide(line.pk, case.user, state="VALIDATED",
                               values={key: {"mode": "SET", "value": value} for key, value in {
                                   "status": "Comptabilisé", "amount": "50", "document": "D", "date": "2026-01-01",
                               }.items()}, comment="Décision existante", expected_version=line.version,
                               expected_group_version=line.group.version, expected_source=signature(line),
                               manual_refs=[next(iter(candidates_for(line)))], manual_confirm=True, acknowledge=True)
                    html = case.client.get(reverse("reconciliation:review-detail", args=[line.pk])).content.decode()
                    html = html.replace(settings.STATIC_URL, (root / "app-suivi-reconciliation/static").as_uri() + "/")
                    html = html.replace("<body ", f'<body data-fixture="{name}" ', 1)
                    path = output / ("group-review-preview.html" if name == "medium" else f"review-ui-{name}.html")
                    path.write_text(html, encoding="utf-8")
                    print(f"Rendered {name}: {path.name}", flush=True)
                    transaction.set_rollback(True)
            finally:
                case.doCleanups()
    finally:
        teardown_databases(db, verbosity=0)


if __name__ == "__main__":
    main()
