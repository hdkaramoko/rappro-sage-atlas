"""Campaign replacement, authorization and complete JSONL acceptance."""

import copy
import json
import subprocess
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import skipUnless
from unittest.mock import patch

from django.core.exceptions import ValidationError
from django.db import connection
from django.test import TestCase
from django.test.utils import CaptureQueriesContext
from django.urls import reverse
from reconciliation_contract.matrix import POLICY

from accounts.models import User
from projects.models import Project, ProjectPortfolio

from . import test_intercampaign as history_fixtures
from . import test_salary_ux as salary_fixtures
from .matrix import apply_filter
from .models import Campaign, CampaignMatrixProject, LineReview
from .review_import import import_bundle
from .test_sage_inventory import sign_records


class MatrixTests(TestCase):
    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.folder = TemporaryDirectory()
        root = Path(__file__).resolve().parents[2]
        subprocess.run(
            [
                str(root / ".venv/Scripts/python.exe"),
                "-m",
                "examples.matrix_fixture",
                cls.folder.name,
            ],
            cwd=root,
            check=True,
            capture_output=True,
            timeout=60,
        )
        cls.records = [
            json.loads(s)
            for s in (Path(cls.folder.name) / "matrix.jsonl")
            .read_text(encoding="utf-8")
            .splitlines()
        ]

    @classmethod
    def tearDownClass(cls):
        cls.folder.cleanup()
        super().tearDownClass()

    def load(self, codes=("P01", "P03", "P99"), *, change=None):
        rows = copy.deepcopy(self.records)
        if codes is None:
            rows[0].pop("matrix_policy")
            rows[0].pop("matrix_projects")
        else:
            rows[0]["matrix_projects"] = list(codes)
        if change:
            change(rows)
        sign_records(rows)
        path = Path(self.folder.name) / "import.jsonl"
        path.write_text(
            "\n".join(json.dumps(row, ensure_ascii=False) for row in rows), encoding="utf-8"
        )
        import_bundle(path)
        return Campaign.objects.get(is_current=True)

    def setUp(self):
        self.campaign = self.load()
        self.user = User.objects.create_user("matrix-reader")
        for project in Project.objects.filter(code__in=["P01", "P02", "P03"]):
            ProjectPortfolio.objects.create(user=self.user, project=project)
        self.client.force_login(self.user)

    def codes(self, value, campaign=None):
        campaign = campaign or Campaign.objects.get(is_current=True)
        return set(
            apply_filter(Project.objects.all(), campaign, value, "code").values_list(
                "code", flat=True
            )
        )

    def test_complete_replacement_and_same_file_idempotence(self):
        self.assertEqual(self.codes("yes"), {"P01", "P03"})
        self.assertEqual(self.codes("no"), {"P02"})
        self.assertEqual(self.codes(""), {"P01", "P02", "P03"})
        self.assertFalse(Project.objects.filter(code="P99").exists())
        initial = list(
            LineReview.objects.order_by("pk").values_list(
                "pk", "state", "source_signature", "version"
            )
        )
        b = self.load(("P02",))
        self.assertNotEqual(b.pk, self.campaign.pk)
        self.assertEqual(self.codes("yes"), {"P02"})
        self.assertEqual(self.codes("no"), {"P01", "P03"})
        self.assertEqual(self.codes("yes", self.campaign), {"P01", "P03"})
        self.assertEqual(
            initial,
            list(
                LineReview.objects.order_by("pk").values_list(
                    "pk", "state", "source_signature", "version"
                )
            ),
        )
        self.load(("P02",))
        self.assertEqual(Campaign.objects.count(), 2)
        self.assertEqual(b.matrix_projects.count(), 1)

    def test_invalid_missing_duplicate_list_keeps_published_campaign(self):
        for codes in ((), ("P01", "P01"), ("p01",)):
            with self.assertRaises(ValidationError):
                self.load(codes)
            self.assertEqual(Campaign.objects.get(is_current=True).pk, self.campaign.pk)
        with self.assertRaises(ValidationError):
            self.load(change=lambda rows: rows[0].pop("matrix_projects"))
        with self.assertRaises(ValidationError):
            self.load(
                change=lambda rows: rows.insert(1, {"type": "projets_matrice", "projets": ["P02"]})
            )
        with self.assertRaises(ValidationError):
            self.load(change=lambda rows: rows[1].update(matrix_projects=["P02"]))
        self.assertEqual(self.codes("yes"), {"P01", "P03"})

    def test_legacy_is_available_without_inheritance_and_disabled_in_ui(self):
        old = self.load(None)
        self.assertFalse(old.matrix_projects.exists())
        self.assertEqual(self.codes("no"), {"P01", "P02", "P03"})
        response = self.client.get(
            reverse("reconciliation:reviews"), {"matrix": "yes", "state": ""}
        )
        menu = next(menu for menu in response.context["filter_menus"] if menu["name"] == "matrix")
        self.assertTrue(menu["disabled"])
        self.assertContains(
            response, "Liste des projets à matrice indisponible pour cette campagne"
        )
        self.assertEqual(response.context["page"].paginator.count, 2)

    def test_all_views_intersection_authorization_and_session_bascule(self):
        for url, extra in [
            (reverse("reconciliation:reviews"), {"state": ""}),
            (reverse("reconciliation:reviews"), {"view": "controls", "control_state": ""}),
            (reverse("reconciliation:accounting-list"), {}),
        ]:
            for value in ("", "yes", "no"):
                response = self.client.get(url, {**extra, "matrix": value})
                self.assertEqual(response.status_code, 200)
                self.assertContains(response, 'name="matrix"')
            response = self.client.get(url, {**extra, "matrix": "yes", "project": "P02"})
            self.assertEqual(response.context["page"].paginator.count, 0)
        url = reverse("reconciliation:reviews")
        self.client.get(url, {"matrix": "yes", "state": "", "project": ""})
        self.load(("P02",))
        response = self.client.get(url, {"matrix": "yes", "state": "", "page": "2"})
        self.assertEqual(response.context["page"].number, 1)
        self.assertEqual(
            {line.transaction.project.code for line in response.context["page"]}, {"P02"}
        )
        ProjectPortfolio.objects.filter(user=self.user, project__code="P02").delete()
        response = self.client.get(url, {"matrix": "yes", "state": ""})
        self.assertEqual(response.context["page"].paginator.count, 0)

    def test_unknown_codes_and_bounded_sql_cost(self):
        Project.objects.bulk_create(
            [
                Project(code=code, label="synthetic")
                for code in ("", "   ", "001", " p01 ", "INVALID\tCODE")
            ]
        )
        self.assertNotIn("", self.codes("no"))
        self.assertNotIn("   ", self.codes("no"))
        self.assertIn("001", self.codes("no"))
        self.assertIn(" p01 ", self.codes("yes"))
        self.assertNotIn("INVALID\tCODE", self.codes("no"))
        with CaptureQueriesContext(connection) as captured:
            self.codes("yes")
        self.assertEqual(len(captured), 2)  # campaign resolution + one set query
        Project.objects.bulk_create(
            [Project(code=f"LOAD{i:04}", label="synthetic") for i in range(1000)]
        )
        with CaptureQueriesContext(connection) as larger:
            self.codes("no")
        self.assertEqual(len(larger), len(captured))

    def test_atomic_failure_and_cascade_without_prior_inventory(self):
        with patch(
            "reconciliation.campaigns.insert_inventory", side_effect=ValidationError("failure")
        ):
            with self.assertRaises(ValidationError):
                self.load(("P02",))
        self.assertEqual(self.codes("yes"), {"P01", "P03"})
        detached = Campaign.objects.create(
            name="isolated", scope="isolated", metadata={"matrix_policy": POLICY}
        )
        CampaignMatrixProject.objects.create(campaign=detached, project_code="P01")
        detached.delete()
        self.assertFalse(CampaignMatrixProject.objects.filter(campaign_id=detached.pk).exists())
        # A current campaign uses only its own priorities, even when old inventory is unavailable.
        b = self.load(("P02",))
        Campaign.all_objects.filter(pk=self.campaign.pk).update(
            inventory_state="REDUCED", inventory_complete=False
        )
        self.assertEqual(self.codes("yes", b), {"P02"})

    def test_export_portfolio_intersects_matrix(self):
        from .export_views import SelectionForm

        for value, expected in (
            ("yes", {"P01", "P03"}),
            ("no", {"P02"}),
            ("", {"P01", "P02", "P03"}),
        ):
            form = SelectionForm(
                {"mode": "portfolio", "matrix": value}, user=self.user, campaign=self.campaign
            )
            self.assertTrue(form.is_valid(), form.errors)
            self.assertEqual(set(form.selected_codes()), expected)

    def test_department_intersection_detail_return_and_reset(self):
        from .models import CampaignDepartment

        self.campaign.metadata["department_policy"] = "project-departments-v1"
        self.campaign.save(update_fields=["metadata"])
        CampaignDepartment.objects.bulk_create(
            [
                CampaignDepartment(
                    campaign=self.campaign, project_code=code, consolidated=department
                )
                for code, department in (("P01", "D1"), ("P02", "D2"), ("P03", "D1"))
            ]
        )
        url = reverse("reconciliation:reviews")
        response = self.client.get(
            url, {"matrix": "yes", "department": "D1", "project": "P01", "state": ""}
        )
        self.assertEqual(response.context["page"].paginator.count, 1)
        line = next(iter(response.context["page"]))
        origin = response.wsgi_request.get_full_path()
        detail = self.client.get(
            reverse("reconciliation:review-detail", args=[line.pk]), {"return": origin}
        )
        self.assertEqual(detail.context["return_url"], origin)
        self.assertIn("matrix=yes", origin)
        response = self.client.get(
            url, {"matrix": "no", "department": "D1", "project": "", "state": ""}
        )
        self.assertEqual(response.context["page"].paginator.count, 0)
        response = self.client.get(url, {"department": "", "project": "", "state": ""})
        self.assertEqual(response.context["page"].paginator.count, 2)
        menu = next(menu for menu in response.context["filter_menus"] if menu["name"] == "matrix")
        self.assertEqual(menu["selected"], [])

    @skipUnless(connection.vendor == "postgresql", "PostgreSQL SQL write gates")
    def test_existing_retention_protection_covers_new_relation(self):
        from .retention_candidates import sql_blockers

        self.assertEqual(sql_blockers(), [])


class MatrixSalaryTests(TestCase):
    setUp = salary_fixtures.SalaryUxTests.setUp
    new_campaign = salary_fixtures.SalaryUxTests.new_campaign
    sage = salary_fixtures.SalaryUxTests.sage
    atlas = salary_fixtures.SalaryUxTests.atlas
    controls = salary_fixtures.SalaryUxTests.controls
    url = salary_fixtures.SalaryUxTests.url
    post_selection = salary_fixtures.SalaryUxTests.post_selection

    def test_bulk_selection_confirmation_and_generated_lines_respect_matrix(self):
        from .accounting import refresh_project
        from .models import GeneratedSalaryLine, SalaryAssessment, SalaryPreview

        self.campaign.metadata.update(matrix_policy=POLICY, matrix_projects=["P"])
        self.campaign.save(update_fields=["metadata"])
        CampaignMatrixProject.objects.create(campaign=self.campaign, project_code="P")
        other = Project.objects.create(code="Q", label="Other test")
        ProjectPortfolio.objects.create(user=self.user, project=other)
        self.sage(document="ODS-P")
        self.sage(document="ODS-Q", project="Q")
        for code in ("P", "Q"):
            refresh_project(self.campaign, code)
        yes, no = self.url(matrix="yes"), self.url(matrix="no")
        self.assertEqual(
            self.post_selection(yes, mode="all", action="selection_count").json()["count"], 1
        )
        hidden = SalaryAssessment.objects.get(project_code="Q")
        self.assertEqual(
            self.post_selection(yes, ids=[hidden.pk], action="selection_count").json()["count"], 0
        )
        response = self.post_selection(yes, mode="all")
        self.assertEqual(response.status_code, 200)
        operation = SalaryPreview.objects.get()
        data = {"action": "confirm", "confirmation": "yes", "preview": operation.pk}
        self.assertEqual(
            self.client.post(no, data, HTTP_X_REQUESTED_WITH="XMLHttpRequest").status_code, 422
        )
        self.assertFalse(GeneratedSalaryLine.objects.exists())
        result = self.client.post(yes, data, HTTP_X_REQUESTED_WITH="XMLHttpRequest")
        self.assertEqual(result.status_code, 200)
        self.assertEqual(
            set(GeneratedSalaryLine.objects.values_list("project_code", flat=True)), {"P"}
        )
        hidden.refresh_from_db()
        self.assertEqual(hidden.state, "READY")
        self.assertFalse(GeneratedSalaryLine.objects.filter(project_code="Q").exists())
        self.assertIn("matrix=yes", result.json()["generated_url"])
        url = reverse("reconciliation:salary-generated")
        self.assertEqual(self.client.get(url, {"matrix": "yes"}).context["page"].paginator.count, 1)
        self.assertEqual(self.client.get(url, {"matrix": "no"}).context["page"].paginator.count, 0)


class MatrixHistoryTests(TestCase):
    setUp = history_fixtures.IntercampaignTests.setUp
    bundle = history_fixtures.IntercampaignTests.bundle
    load = history_fixtures.IntercampaignTests.load
    validated = history_fixtures.IntercampaignTests.validated
    individual_request = history_fixtures.IntercampaignTests.individual_request
    next_campaign = history_fixtures.IntercampaignTests.next_campaign

    def test_priority_replaced_while_correction_and_validation_are_carried(self):
        from decimal import Decimal

        from .review import is_current, signature

        line = self.validated()
        source_signature = signature(line)
        n = self.next_campaign(
            lambda rows: rows[0].update(matrix_policy=POLICY, matrix_projects=["P"])
        )
        line.refresh_from_db()
        self.assertTrue(is_current(line))
        self.assertEqual(signature(line), source_signature)
        path = Path(self.folder.name) / "campaign.jsonl"
        original = [json.loads(row) for row in path.read_text(encoding="utf-8").splitlines()]

        def absent(rows):
            rows[:] = [rows[0], rows[-1]]
            rows[0].update(matrix_projects=["Q"])
            rows[-1].update(control_count=0)

        missing = self.next_campaign(absent)
        self.assertFalse(missing.inventory.filter(present=True).exists())
        self.assertFalse(missing.sage_inventory.exists())

        def returned(rows):
            rows[:] = original
            rows[0].update(name="Matrix return", matrix_projects=["Q"])

        current = self.next_campaign(returned)
        self.assertEqual(current.inventory.get().adjustment.amount, Decimal("2000"))
        self.assertEqual(
            set(
                apply_filter(Project.objects.all(), current, "no", "code").values_list(
                    "code", flat=True
                )
            ),
            {"P"},
        )
        self.assertEqual(
            set(
                apply_filter(Project.objects.all(), n, "yes", "code").values_list("code", flat=True)
            ),
            {"P"},
        )
        self.assertFalse(apply_filter(Project.objects.all(), current, "yes", "code").exists())
