"""Organization options, exact consolidated gaps and business BAP dates."""

from urllib.parse import parse_qs, urlsplit

from django.test import TestCase
from django.urls import reverse

from projects.models import Project, ProjectPortfolio
from .accounting_models import AccountingProject
from .models import (CampaignBapHistory, CampaignDepartment, CampaignGlobalControl,
                     CampaignInventory, LineReview, ReconciliationTransaction, ReviewGroup)
from .test_column_filters import ColumnFilterTests


class CascadeFilterTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        ColumnFilterTests.setUpTestData.__func__(cls)
        cls.campaign.metadata.update(department_policy="v1", pole_policy="v1")
        cls.campaign.save(update_fields=["metadata"])
        cls.campaign.inventory.update(sage_missing_mask=1)
        CampaignDepartment.objects.create(campaign=cls.campaign, project_code=cls.project.code,
                                         consolidated="D1", pole="Shared")
        CampaignDepartment.objects.create(campaign=cls.campaign, project_code=cls.outside.code,
                                         consolidated="SECRET", pole="PRIVATE")
        for code, department, pole in (("B", "D2", "Shared"), ("C", "D2", "Other"), ("MISSING", None, None)):
            project = Project.objects.create(code=code, label="Projet " + code)
            ProjectPortfolio.objects.create(user=cls.user, project=project)
            if department:
                CampaignDepartment.objects.create(campaign=cls.campaign, project_code=code, consolidated=department, pole=pole)
            group = ReviewGroup.objects.create(project=project, key=code, rule="UNMATCHED", match_status="UNMATCHED")
            transaction = ReconciliationTransaction.objects.create(project=project, business_key=code,
                source_id=code, reference=code, label=code, bap_status="Envoyé SAGE")
            LineReview.objects.create(transaction=transaction, group=group, campaign=cls.campaign)
            CampaignInventory.objects.create(campaign=cls.campaign, project_code=code, business_key=code,
                source_id=code, fiscal_year=2026, sage_missing_mask=1, data={})
            CampaignGlobalControl.objects.create(campaign=cls.campaign, project_code=code, key=code,
                state="ECART", data={"state": "ECART", "gap": "1", "atlas_count": 1, "sage_count": 1,
                                     "identity": {"parts": [code, 2026, code]}})
        for code in (cls.project.code, "B", "C", "MISSING"):
            AccountingProject.objects.create(campaign=cls.campaign, project_code=code, data={"prepared": True})
        for i, value in enumerate(("12.340000001", "-12.34", "0", None, "", "NaN", "-")):
            CampaignGlobalControl.objects.create(campaign=cls.campaign, project_code=cls.project.code, key=f"gap-{i}",
                state="ECART", data={"state": "ECART", "gap": "999"},
                current_data={"state": "ECART", "gap": value, "atlas_count": 1, "sage_count": 1,
                              "identity": {"parts": [cls.project.code, 2026, f"GAP-{i}"]}})
        for i, counts in enumerate(((1, 0), (0, 1), (1, 1))):
            CampaignGlobalControl.objects.create(campaign=cls.campaign, project_code=cls.project.code, key=f"origin-{i}",
                state="ECART", data={"state": "ECART", "gap": "1", "atlas_count": counts[0], "sage_count": counts[1],
                                     "identity": {"parts": [cls.project.code, 2026, f"ORIGIN-{i}"]}})
        CampaignBapHistory.objects.filter(campaign=cls.campaign, bap_sage_number="BAP-0").update(bap_modified_at="2026-03-02T00:00:00.001")
        CampaignBapHistory.objects.filter(campaign=cls.campaign, bap_sage_number="BAP-1").update(bap_modified_at="2026-03-02T23:59:59.999999")
        CampaignBapHistory.objects.filter(campaign=cls.campaign, bap_sage_number="BAP-2").update(bap_modified_at="2026-02-31T12:00:00")
        CampaignBapHistory.objects.filter(campaign=cls.campaign, bap_sage_number="BAP-3").update(bap_modified_at="invalid")

    def setUp(self):
        self.client.force_login(self.user)

    def response(self, view="financial", **params):
        base = {"state": ""}
        if view in ("financial", "incomplete"):
            base = {"view": "controls", "control_state": ""}
            if view == "incomplete":
                base["channel"] = "incomplete"
        return self.client.get(reverse("reconciliation:accounting-list" if view == "accounting" else "reconciliation:reviews"), {**base, **params})

    def test_calendar_day_time_fractions_and_cumulative_creation(self):
        response = self.response("reviews", bap_modified_op="eq", bap_modified_value="2026-03-02")
        self.assertEqual(response.context["page"].paginator.count, 2)
        response = self.response("reviews", bap_modified_op="between", bap_modified_value="2026-01-01", bap_modified_end="2026-12-31")
        self.assertEqual(response.context["page"].paginator.count, 2)
        response = self.response("reviews", bap_created_op="eq", bap_created_value="2026-01-01",
                                 bap_modified_op="eq", bap_modified_value="2026-03-02")
        self.assertEqual(response.context["page"].paginator.count, 1)
        self.assertContains(response, 'popovertarget="column-bap_modified"')

    def test_gap_operators_exclude_missing_and_use_current_data(self):
        before = list(CampaignGlobalControl.objects.values_list("pk", "data", "current_data"))
        for op, value, end, count in (("gt", "0", "", 1), ("gte", "0", "", 2),
            ("lt", "0", "", 1), ("lte", "0", "", 2), ("eq", "0", "", 1),
            ("between", "-12.34", "12.340000001", 3), ("abs_gt", "12.34", "", 1),
            ("eq", "12.340000001", "", 1)):
            with self.subTest(op=op, value=value):
                response = self.response(q="GAP-", consolidated_gap_op=op, consolidated_gap_value=value, consolidated_gap_end=end)
                self.assertEqual(response.context["page"].paginator.count, count)
                self.assertContains(response, 'name="consolidated_gap_op"')
        self.assertEqual(list(CampaignGlobalControl.objects.values_list("pk", "data", "current_data")), before)

    def test_gap_comparison_does_not_round_through_float(self):
        control = CampaignGlobalControl.objects.get(key="gap-0")
        control.current_data["gap"] = "9007199254740991.01"
        control.save()
        response = self.response(q="GAP-", consolidated_gap_op="gt", consolidated_gap_value="9007199254740991")
        self.assertEqual(response.context["page"].paginator.count, 1)
        response = self.response(q="GAP-", consolidated_gap_op="eq", consolidated_gap_value="9007199254740991.01")
        self.assertEqual(response.context["page"].paginator.count, 1)

    def test_origin_shortcuts_share_the_existing_filter_and_keep_parameters(self):
        for origin, count in (("", 3), ("atlas", 1), ("sage", 1), ("both", 1), (["atlas", "both"], 2)):
            response = self.response(q="ORIGIN-", origin=origin, department="D1", consolidated_gap_op="gte", consolidated_gap_value="0", page=2)
            self.assertEqual(response.context["page"].paginator.count, count)
            active = [shortcut for shortcut in response.context["origin_shortcuts"] if shortcut["active"]]
            self.assertEqual(len(active), 0 if isinstance(origin, list) else 1)
            for shortcut in response.context["origin_shortcuts"]:
                query = parse_qs(urlsplit(shortcut["url"]).query, keep_blank_values=True)
                self.assertNotIn("page", query)
                self.assertEqual(query["department"], ["D1"])
                self.assertEqual(query["consolidated_gap_op"], ["gte"])

    def test_cascade_across_all_views_and_shared_pole_not_a_fixed_hierarchy(self):
        for view in ("reviews", "financial", "incomplete", "accounting"):
            with self.subTest(view=view):
                response = self.response(view, department="D2", pole="Shared", project=["B", self.project.code])
                self.assertEqual(response.status_code, 200)
                menus = {menu["name"]: menu for menu in response.context["filter_menus"]}
                self.assertEqual([menu["name"] for menu in response.context["filter_menus"][:3]], ["department", "pole", "project"])
                self.assertEqual([choice["value"] for choice in menus["project"]["choices"]], ["B"])
                self.assertEqual(menus["project"]["selected"], ["B"])
                self.assertNotContains(response, "PRIVATE")
                self.assertNotContains(response, '"SECRET"')
                response = self.response(view, department=["D1", "D2"], pole="Shared")
                project_menu = next(menu for menu in response.context["filter_menus"] if menu["name"] == "project")
                self.assertEqual({choice["value"] for choice in project_menu["choices"]}, {self.project.code, "B"})
                response = self.response(view, department="__NO_DEPARTMENT__")
                self.assertEqual(next(menu for menu in response.context["filter_menus"] if menu["name"] == "project")["choices"][0]["value"], "MISSING")
