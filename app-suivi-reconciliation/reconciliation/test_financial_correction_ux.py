"""Parcours P1 sur fixtures locales : navigation, retenus et retour visuel."""

import copy
import html
import os
from pathlib import Path
import re
from urllib.parse import parse_qs, urlencode, urlsplit
from uuid import uuid4

from django.db import connection
from django.test import TestCase
from django.test.utils import CaptureQueriesContext
from django.urls import reverse

from .business import retained_amount
from .models import CampaignAction, ManualAllocation, ManualReconciliation
from .test_sign_error import SignFixture
from .test_incomplete_accounting import IncompleteFixture


class FinancialCorrectionUXTests(SignFixture, TestCase):
    def setUp(self):
        super().setUp()
        self.client.force_login(self.user)

    def control_url(self):
        control = self.campaign.global_controls.get(key=self.inventory().control_key)
        return reverse("reconciliation:global-control-detail", args=[control.pk])

    def line_url(self, origin=None):
        base = reverse("reconciliation:inventory-detail", args=[self.inventory().pk])
        return base + "?" + urlencode({"return": origin or self.control_url(), "mode": "correct"})

    def post(self, url, *, reason="SIGN_ERROR", amount="-39,21", action="correct", comment="Preuve X3"):
        return self.client.post(url, {"action": action, "reason": reason, "amount": amount,
            "comment": comment, "version": self.inventory().business_version, "request_id": str(uuid4())}, follow=True)

    def capture(self, name, response):
        directory = os.environ.get("P1_UX_SNAPSHOTS")
        if directory:
            from django.conf import settings
            root = Path(directory)
            root.mkdir(parents=True, exist_ok=True)
            page = response.content.decode()
            static = (Path(__file__).resolve().parents[1] / "static").as_uri() + "/"
            page = page.replace(settings.STATIC_URL, static)
            (root / (name + ".html")).write_text(page, encoding="utf-8")

    def test_accounting_control_correction_roundtrip_keeps_context(self):
        summary = self.campaign.accounting_projects.get()
        accounting = reverse("reconciliation:accounting-detail", args=[summary.pk]) + "?" + urlencode({
            "type": "ETR", "type_state": "all", "group_state": "gap", "page": "1",
            "return": reverse("reconciliation:accounting-list") + "?project=21PSE0C325&year=2026&page=3"})
        response = self.client.get(accounting)
        control_link = html.unescape(re.search(r'href="([^"]+)">Voir le contrôle', response.content.decode()).group(1))
        control = self.client.get(control_link)
        line_link = html.unescape(re.search(r'<td><a href="([^"]+)">1914862</a>', control.content.decode()).group(1))
        line = self.client.get(line_link)
        expected = accounting + "#accounting-groups"
        self.assertEqual(line.context["accounting_return_url"], expected)
        self.assertEqual(line.context["control_return_url"], control_link)
        self.assertContains(line, "Retour au cadrage comptable")
        corrected = self.post(line_link)
        self.assertEqual(corrected.context["accounting_return_url"], expected)
        self.assertEqual(corrected.context["control_return_url"], control_link)
        self.assertEqual(self.client.get(expected).status_code, 200)
        self.assertFalse(ManualAllocation.objects.exists())
        self.assertFalse(ManualReconciliation.objects.exists())

    def test_two_paginations_and_column_filters_survive_nested_return(self):
        accounting = reverse("reconciliation:accounting-list") + "?" + urlencode([
            ("project", "21PSE0C325"), ("project", "P2"), ("year", "2026"), ("page", "4")])
        origin = self.control_url() + "?" + urlencode({"return": accounting, "page": "2",
            "sage_page": "3", "source_atlas_amount_op": "gte", "source_atlas_amount_value": "39,21",
            "source_sage_amount_op": "lte", "source_sage_amount_value": "-39,21"})
        response = self.post(self.line_url(origin))
        self.assertEqual(response.context["control_return_url"], origin)
        self.assertEqual(response.context["accounting_return_url"], accounting)
        self.assertEqual(parse_qs(urlsplit(response.redirect_chain[-1][0]).query)["return"], [origin])
        self.assertEqual(urlsplit(response.redirect_chain[-1][0]).fragment, "inventory-heading")

    def test_all_motifs_retained_column_cancellation_and_readonly_get(self):
        summary = self.campaign.accounting_projects.get()
        accounting = reverse("reconciliation:accounting-detail", args=[summary.pk]) + "?type=ETR&group_state=all&page=1"
        origin = self.control_url() + "?" + urlencode({"return": accounting})
        url = self.line_url(origin)
        self.capture("before", self.client.get(url))
        for reason, amount in [("AMOUNT", "38,00"), ("DUPLICATE", ""), ("SIGN_ERROR", "-39,21")]:
            with self.subTest(reason=reason):
                result = self.post(url + "#correct", reason=reason, amount=amount)
                self.assertContains(result, "data-financial-corrected")
                self.assertContains(result, "Corrigée")
                self.assertContains(result, "data-correction-complete")
                self.assertNotContains(result, "data-sent-validated")
                before_sources = copy.deepcopy(self.inventory().data)
                with CaptureQueriesContext(connection) as queries:
                    table = self.client.get(origin)
                self.assertContains(table, "Atlas retenu")
                row = list(table.context["page"])[0]
                self.assertEqual(row.retained, retained_amount(self.inventory()))
                self.assertContains(table, row.adjustment.get_reason_display())
                self.assertContains(table, "Écart résiduel")
                self.assertEqual(self.inventory().data, before_sources)
                mutations = [q["sql"] for q in queries if q["sql"].lstrip().upper().startswith(("UPDATE", "INSERT", "DELETE"))
                    and '"reconciliation_' in q["sql"]]
                self.assertEqual(mutations, [])
                if reason == "SIGN_ERROR":
                    self.capture("corrected", result)
                    self.capture("control", table)
                cancelled = self.post(url + "#correct", action="cancel_correction", reason="", amount="")
                self.assertContains(cancelled, "data-correction-complete")
                self.assertNotContains(cancelled, "data-financial-corrected")
                table = self.client.get(self.control_url())
                self.assertEqual(list(table.context["page"])[0].retained, retained_amount(self.inventory()))
                self.assertNotContains(table, 'class="cell-sub correction-reason"')
                self.capture("cancelled", cancelled)

    def test_failed_correction_preserves_fields_and_focus_target(self):
        for reason in ("SIGN_ERROR", "AMOUNT"):
            with self.subTest(reason=reason):
                response = self.post(self.line_url() + "#search", reason=reason,
                    amount="-38,00", comment="Saisie à conserver")
                self.assertContains(response, "data-correction-error")
                self.assertContains(response, 'role="alert"')
                self.assertNotContains(response, "data-correction-complete")
                self.assertEqual(response.context["correction"]["amount"].value(), "-38,00")
                self.assertEqual(response.context["correction"]["comment"].value(), "Saisie à conserver")
                self.assertEqual(response.context["business_mode"], "correct")
                self.assertFalse(CampaignAction.objects.exists())
                if reason == "AMOUNT":
                    self.capture("error", response)

    def test_external_return_and_nested_return_are_not_exposed(self):
        for origin in ["https://example.org/evil", "//example.org/evil", "/\\example.org/evil",
                self.control_url() + "?" + urlencode({"return": "https://example.org/evil"})]:
            with self.subTest(origin=origin):
                response = self.client.get(self.line_url(origin))
                self.assertNotIn("accounting_return_url", response.context)
                self.assertNotContains(response, 'href="https://example.org')
                self.assertNotContains(response, 'href="//example.org')

    def test_other_entry_points_keep_their_return(self):
        for origin in [reverse("reconciliation:reviews") + "?project=21PSE0C325&state=DRAFT&page=2",
                       reverse("reconciliation:accounting-list") + "?project=21PSE0C325"]:
            with self.subTest(origin=origin):
                response = self.post(self.line_url(origin))
                self.assertEqual(response.context["return_url"], origin)
                self.assertNotIn("control_return_url", response.context)
                self.post(self.line_url(origin), action="cancel_correction", reason="", amount="")


class IncompleteCorrectionUXTests(IncompleteFixture, TestCase):
    def test_partial_correction_returns_full_confirmation_without_validation(self):
        url = reverse("reconciliation:inventory-detail", args=[self.inventory().pk])
        response = self.client.post(url, {"action": "correct", "version": 0, "request_id": str(uuid4()),
            "reason": "AMOUNT", "amount": "4213,38", "comment": "Montant vérifié"},
            follow=True, HTTP_X_INCOMPLETE_WORKFLOW="1")
        payload = response.json()
        self.assertEqual(payload["target"], "detail")
        self.assertTrue(payload["correction_completed"])
        self.assertFalse(payload["confirmed"])
        self.assertIn("data-financial-corrected", payload["html"])
        self.assertIn("data-correction-complete", payload["html"])
