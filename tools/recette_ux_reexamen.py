"""Recette locale ciblée ; transactions annulées, aucun accès de production."""

import json
import sys
import time
import unittest
from pathlib import Path

from simulation_preprod import setup

setup()
from django.db import connection

connection.close()
connection.settings_dict["NAME"] = "audit_reexamen_tests"
assert connection.settings_dict["HOST"] == "127.0.0.1"
assert str(connection.settings_dict["PORT"]) == "55453"

from django.test.utils import setup_test_environment
from reconciliation.test_intercampaign import IntercampaignTests
from reconciliation.test_reexamination_ui import ReexaminationUXTests

if __name__ == "__main__":
    setup_test_environment()
    names = [name for name in ReexaminationUXTests.__dict__ if name.startswith("test_")]
    suite = unittest.TestSuite(ReexaminationUXTests(name) for name in names)
    for name in (
        "test_explicit_resolution_and_http_visibility_and_replay",
        "test_resolution_failure_rolls_back_correction_and_keeps_alert",
        "test_pending_continues_and_cannot_be_bypassed_by_old_actions",
        "test_historical_details_are_hidden_outside_authorized_portfolio",
        "test_http_new_selection_resolves_with_current_user_provenance",
    ):
        suite.addTest(IntercampaignTests(name))
    start = time.monotonic()
    result = unittest.TextTestRunner(verbosity=2).run(suite)
    out = Path(__file__).resolve().parents[1] / ".work_app/recette-ux-reexamen"
    out.mkdir(parents=True, exist_ok=True)
    (out / "tests.json").write_text(
        json.dumps(
            {
                "tests": result.testsRun,
                "seconds": round(time.monotonic() - start, 2),
                "failures": [(str(t), e) for t, e in result.failures],
                "errors": [(str(t), e) for t, e in result.errors],
            },
            ensure_ascii=False,
            indent=2,
        ),
        encoding="utf-8",
    )
    sys.exit(not result.wasSuccessful())
