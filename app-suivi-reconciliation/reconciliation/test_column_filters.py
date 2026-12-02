"""Server filtering and read-only view regressions on disposable data."""

from decimal import Decimal
from urllib.parse import parse_qs, urlsplit

from django.test import RequestFactory, TestCase
from django.urls import reverse

from accounts.models import User
from projects.models import Project, ProjectPortfolio
from reconciliation_contract.sage_inventory import CAPABILITY

from .column_filters import Column, apply_columns
from .models import (
    Campaign, CampaignBapHistory, CampaignGlobalControl, CampaignInventory,
    CampaignSageEntry, LineReview, ReconciliationTransaction, ReviewGroup,
)


class ColumnFilterTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.user = User.objects.create_user("filter-reader")
        cls.project = Project.objects.create(code="PRJ-2026", label="Projet de recette")
        cls.outside = Project.objects.create(code="OTHER", label="Hors portefeuille")
        ProjectPortfolio.objects.create(user=cls.user, project=cls.project)
        cls.campaign = Campaign.objects.create(name="Filtres", scope="test", is_current=True,
            metadata={"bap_history_policy": "bap-history-v1", "capabilities": [CAPABILITY]})
        cls.group = ReviewGroup.objects.create(project=cls.project, key="filter-group", rule="UNMATCHED",
            match_status="UNMATCHED", sage_total=Decimal("500"))
        cls.amounts = ["-12.34", "0", "12.34", "100.01", None]
        for i, amount in enumerate(cls.amounts):
            transaction = ReconciliationTransaction.objects.create(project=cls.project,
                business_key=f"filter-{i}", source_id=f"LINE-{i}", reference=f"REF-{i}",
                label="Recette", atlas_label="Libellé conservé", bap_status="Envoyé SAGE",
                sage_bap_number=f"BAP-{i}", total_project_charges=amount, total_sage_charges=amount)
            LineReview.objects.create(transaction=transaction, group=cls.group, campaign=cls.campaign)
            if i < 4:
                CampaignBapHistory.objects.create(campaign=cls.campaign, project_code=cls.project.code,
                    bap_sage_number=f"BAP-{i}", bap_created_at=f"2026-01-0{i+1}T23:59:59+02:00")
            CampaignInventory.objects.create(campaign=cls.campaign, business_key=f"filter-{i}",
                project_code=cls.project.code, source_id=f"LINE-{i}", fiscal_year=2026,
                control_key="filter-control", data={"total_sage_charges": amount})
            CampaignSageEntry.objects.create(campaign=cls.campaign, project_code=cls.project.code,
                record_id=f"sage-{i}", entry_ref=f"sage-{i}", document="PIECE", control_key="filter-control",
                amount=amount, data={"entry": {"amount": amount}})
        cls.control = CampaignGlobalControl.objects.create(campaign=cls.campaign, key="filter-control",
            project_code=cls.project.code, state="ECART", data={"state": "ECART", "gap": "500"})
        other = ReconciliationTransaction.objects.create(project=cls.outside, business_key="outside",
            reference="OUT", label="Outside", bap_status="Envoyé SAGE", total_project_charges="12.34")
        LineReview.objects.create(transaction=other, group=cls.group, campaign=cls.campaign)

    def setUp(self):
        self.client.force_login(self.user)

    def review(self, **params):
        return self.client.get(reverse("reconciliation:reviews"), {"state": "", **params})

    def test_numeric_operators_and_missing_amounts(self):
        for op, value, end, expected in (
            ("gt", "0", "", 2), ("gte", "0", "", 3), ("lt", "0", "", 1),
            ("lte", "0", "", 2), ("eq", "12,34", "", 1),
            ("between", "-12.34", "12.34", 3), ("abs_gt", "12.33", "", 3),
            ("abs_gt", "12.34", "", 1), ("eq", "0", "", 1),
        ):
            with self.subTest(op=op, value=value):
                response = self.review(atlas_amount_op=op, atlas_amount_value=value, atlas_amount_end=end)
                self.assertEqual(response.status_code, 200)
                self.assertEqual(response.context["page"].paginator.count, expected)

    def test_date_operators_use_source_day_and_inclusive_range(self):
        for op, value, end, expected in (
            ("eq", "2026-01-02", "", 1), ("lt", "2026-01-02", "", 1),
            ("gt", "2026-01-02", "", 2), ("between", "2026-01-02", "2026-01-03", 2),
        ):
            with self.subTest(op=op):
                response = self.review(bap_created_op=op, bap_created_value=value, bap_created_end=end)
                self.assertEqual(response.context["page"].paginator.count, expected)
        # The same BAP in an older campaign must never supply a missing current date.
        old = Campaign.objects.create(name="Ancienne", scope="test")
        CampaignBapHistory.objects.create(campaign=old, project_code=self.project.code,
            bap_sage_number="BAP-4", bap_created_at="2026-01-02T00:00:00")
        self.assertEqual(self.review(bap_created_op="eq", bap_created_value="2026-01-02")
                         .context["page"].paginator.count, 1)

    def test_search_combination_and_portfolio(self):
        for query in ("PRJ-2026", "prj-20", "Libellé conservé"):
            self.assertEqual(self.review(q=query).context["page"].paginator.count, 5)
        self.assertEqual(self.review(q="OTHER").context["page"].paginator.count, 0)
        response = self.review(q="PRJ", atlas_amount_op="gt", atlas_amount_value="0",
            bap_created_op="between", bap_created_value="2026-01-01", bap_created_end="2026-01-03")
        self.assertEqual(response.context["page"].paginator.count, 1)
        self.assertContains(response, 'name="atlas_amount_op" value="gt"')

    def test_invalid_inputs_are_visible_and_do_not_return_unfiltered_data(self):
        for params in (
            {"atlas_amount_op": "hacked", "atlas_amount_value": "0"},
            {"atlas_amount_op": "gt", "atlas_amount_value": "NaN"},
            {"atlas_amount_op": "abs_gt", "atlas_amount_value": "-1"},
            {"atlas_amount_op": "between", "atlas_amount_value": "4", "atlas_amount_end": "2"},
            {"bap_created_op": "eq", "bap_created_value": "2026-02-30"},
            {"bap_created_op": "between", "bap_created_value": "2026-01-01"},
        ):
            response = self.review(**params)
            self.assertEqual(response.context["page"].paginator.count, 0)
            self.assertContains(response, 'role="alert"')
            self.assertContains(response, 'popovertarget="column-bap_created"')

    def test_pagination_reset_links_and_repeated_parameters(self):
        original = ReconciliationTransaction.objects.get(source_id="LINE-2")
        for i in range(30):
            transaction = ReconciliationTransaction.objects.get(pk=original.pk)
            transaction.pk = None
            transaction.business_key = f"copy-{i}"
            transaction.source_id = f"COPY-{i}"
            transaction.save(force_insert=True)
            LineReview.objects.create(transaction=transaction, group=self.group, campaign=self.campaign)
        response = self.review(atlas_amount_op="gt", atlas_amount_value="0", page_size="25", page="2",
                               rule=["UNMATCHED"], project=[self.project.code])
        self.assertEqual(response.context["page"].number, 2)
        self.assertEqual(response.context["page"].paginator.count, 32)
        self.assertContains(response, "atlas_amount_op=gt")
        state = response.context["column_filters"]["atlas_amount"]
        self.assertNotIn("page", dict(state["parameters"]))
        reset = parse_qs(urlsplit(state["reset_url"]).query)
        self.assertNotIn("atlas_amount_op", reset)
        self.assertEqual(reset["project"], [self.project.code])

    def test_source_filters_are_independent_and_do_not_change_control(self):
        response = self.client.get(reverse("reconciliation:global-control-detail", args=[self.control.pk]),
            {"source_atlas_amount_op": "eq", "source_atlas_amount_value": "0",
             "source_sage_amount_op": "abs_gt", "source_sage_amount_value": "12.34"})
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.context["page"].paginator.count, 1)
        self.assertEqual(response.context["sage_page"].paginator.count, 1)
        self.control.refresh_from_db()
        self.assertEqual(self.control.data["gap"], "500")
        self.assertEqual(CampaignInventory.objects.count(), 5)

    def test_source_json_null_is_not_zero(self):
        rows = CampaignInventory.objects.filter(campaign=self.campaign)
        for data in ({}, {"total_sage_charges": None}, {"total_sage_charges": ""}):
            CampaignInventory.objects.create(campaign=self.campaign, business_key=str(data),
                project_code=self.project.code, source_id=str(data), fiscal_year=2026, data=data)
        request = RequestFactory().get("/", {"amount_op": "eq", "amount_value": "0"})
        filtered, _ = apply_columns(rows, request, (Column("amount", "Montant", "data__total_sage_charges", json=True),))
        self.assertEqual(filtered.count(), 1)

    def test_incomplete_reference_filter_uses_current_reference(self):
        rows = CampaignInventory.objects.filter(campaign=self.campaign)
        rows.update(sage_missing_mask=1)
        first = rows.get(source_id="LINE-0")
        first.data = {"total_project_charges": "123.45", "total_sage_charges": None,
                      "bap_status": "Comptabilisé"}
        first.save()
        response = self.client.get(reverse("reconciliation:incomplete-project", args=[self.project.code]),
            {"reference_amount_op": "eq", "reference_amount_value": "123,45"})
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.context["page"].paginator.count, 1)
        self.assertContains(response, 'popovertarget="column-reference_amount"')

    def test_sage_filter_preserves_nine_decimal_places(self):
        entry = CampaignSageEntry.objects.get(record_id="sage-2")
        entry.amount = Decimal("0.123456789")
        entry.save()
        request = RequestFactory().get("/", {"amount_op": "eq", "amount_value": "0.123456789"})
        filtered, _ = apply_columns(CampaignSageEntry.objects.all(), request,
                                    (Column("amount", "Montant", "amount"),))
        self.assertEqual(list(filtered.values_list("pk", flat=True)), [entry.pk])

    def test_campaign_search_in_both_tabs(self):
        for tab in ("inventory", "reviews"):
            response = self.client.get(reverse("reconciliation:campaign", args=[self.campaign.pk]),
                                       {"tab": tab, "q": "PRJ-20"})
            self.assertEqual(response.status_code, 200)
            self.assertEqual(response.context["page"].paginator.count, 5 if tab == "inventory" else 0)
