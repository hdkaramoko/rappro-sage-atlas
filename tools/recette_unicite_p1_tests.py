"""Quelques tests PostgreSQL P1, schéma existant, transactions annulées."""
import json
import time
import unittest
from pathlib import Path
from simulation_preprod import setup

setup()
from django.db import connection
connection.close()
connection.settings_dict["NAME"] = "audit_reexamen_tests"
assert connection.settings_dict["HOST"]=="127.0.0.1" and str(connection.settings_dict["PORT"])=="55453"

from django.test.utils import setup_test_environment
from reconciliation.test_without_label_distinct import WithoutLabelDistinctTests
from reconciliation.test_autovalidation_correctif import CorrectifAutomaticTests

setup_test_environment()
suite = unittest.defaultTestLoader.loadTestsFromTestCase(WithoutLabelDistinctTests)
suite.addTest(CorrectifAutomaticTests("test_new_reuse_invalidates_carried_auto_without_rewriting_history"))
suite.addTest(CorrectifAutomaticTests("test_human_decision_remains_manual_in_successive_campaign"))
start = time.monotonic()
result = unittest.TextTestRunner(verbosity=2).run(suite)
output=Path(__file__).resolve().parents[1]/".work_app/recette-unicite-p1/postgres-tests.json"
output.write_text(json.dumps({"tests":result.testsRun,"seconds":round(time.monotonic()-start,2),
    "failures":[(str(t),e) for t,e in result.failures],"errors":[(str(t),e) for t,e in result.errors]},
    ensure_ascii=False,indent=2),encoding="utf-8")
raise SystemExit(not result.wasSuccessful())
