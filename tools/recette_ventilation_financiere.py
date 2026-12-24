"""Recette isolée : SQLite jetable, petits JSONL synthétiques uniquement."""

import os
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT / "app-suivi-reconciliation"), str(ROOT)]
os.environ.update(
    DJANGO_SETTINGS_MODULE="config.import_test_settings",
    IMPORT_TEST_POSTGRES="0",
    MATCHING_STORAGE_BACKEND="filesystem",
    EXPORT_STORAGE_BACKEND="filesystem",
    AWS_EC2_METADATA_DISABLED="true",
)
import django

django.setup()
from django.conf import settings
from django.test.runner import DiscoverRunner

settings.PASSWORD_HASHERS = ["django.contrib.auth.hashers.MD5PasswordHasher"]
assert settings.DATABASES["default"]["ENGINE"] == "django.db.backends.sqlite3"

if __name__ == "__main__":
    sys.exit(
        bool(
            DiscoverRunner(verbosity=2, interactive=False).run_tests(
                [
                    "reconciliation.test_financial_allocation.FinancialAllocationTests",
                    "reconciliation.test_financial_allocation.FinancialImportTests",
                    "reconciliation.test_financial_actions.FinancialActionsTests.test_multiple_amount_corrections_atomic_retry_and_source_preserved",
                    "reconciliation.test_financial_actions.FinancialActionsTests.test_batch_conflict_rolls_back_first_correction_and_link",
                    "reconciliation.test_financial_actions.FinancialActionsTests.test_multi_line_generation_retry_financial_totals_and_ods_unchanged",
                    "reconciliation.test_financial_actions.FinancialActionsTests.test_permissions_closed_campaign_and_other_piece",
                ]
            )
        )
    )
