"""Render synthetic review pages using an isolated in-memory test database."""
import os
import sys
from pathlib import Path

root = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(root))
sys.path.insert(0, str(root / "app-suivi-reconciliation"))
os.environ["DJANGO_SETTINGS_MODULE"] = "config.import_test_settings"
import django
django.setup()
from django.conf import settings
from django.test.utils import setup_databases, teardown_databases, setup_test_environment
from django.test import Client
from django.urls import reverse
from reconciliation.test_group_review import GroupReviewTests

setup_test_environment()
db = setup_databases(verbosity=0, interactive=False)
case = GroupReviewTests()
case.client = Client()
try:
    case.setUp()
    line = case.load(amounts=("50",) * 30)
    html = case.client.get(reverse("reconciliation:review-detail", args=[line.pk])).content.decode()
    static = (root / "app-suivi-reconciliation/static").as_uri() + "/"
    html = html.replace(settings.STATIC_URL, static)
    output = root / ".work_app/group-review-preview.html"
    output.parent.mkdir(exist_ok=True)
    output.write_text(html, encoding="utf-8")
    print("Synthetic 30-line page rendered")
finally:
    case.doCleanups()
    teardown_databases(db, verbosity=0)
