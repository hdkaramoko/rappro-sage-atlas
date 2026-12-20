"""Draft, atomic confirmation and partial-response regressions on synthetic data."""

import copy
import re
from decimal import Decimal
from uuid import uuid4
from unittest.mock import patch

from django.core.exceptions import ValidationError
from django.db import connection, transaction
from django.test import TestCase
from django.test.utils import CaptureQueriesContext
from django.urls import reverse

from accounts.models import User
from .business import correct_inventory
from .campaigns import insert_inventory
from .incomplete_workflow import confirm_workflow, workflow_summary
from .models import AtlasAdjustment, CampaignAction, ManualAllocation, ManualReconciliation
from .test_incomplete_accounting import IncompleteFixture


class IncompleteWorkflowTests(IncompleteFixture, TestCase):
    def values(self, **changes):
        return {"version": 0, "request_id": uuid4(), "comment": "Facture vérifiée",
                "replace_existing": False, "apply_correction": True,
                "corrected_amount": Decimal("4213.38"),
                "correction_comment": "Conversion vérifiée sur justificatif", **changes}

    def post(self, action="workflow_preview", **changes):
        data = {"action": action, "entries": [self.entry.pk], **self.values(), **changes}
        if not data["apply_correction"]:
            data.pop("apply_correction")
        return self.client.post(reverse("reconciliation:inventory-detail", args=[self.inventory().pk]), data,
            HTTP_X_INCOMPLETE_WORKFLOW="1")

    def test_initial_workspace_is_closed_and_entry_links_do_not_target_search(self):
        response = self.client.get(reverse("reconciliation:inventory-detail", args=[self.inventory().pk]))
        tag = re.search(r'<details id="incomplete-workspace"[^>]*>', response.content.decode()).group()
        self.assertNotIn(" open", tag)
        self.assertContains(response, "Recherche de correspondance | Correction")
        self.assertNotContains(response, 'id="search"')
        self.assertNotContains(response, 'autofocus')
        response = self.client.get(reverse("reconciliation:incomplete-project", args=[self.source["project_code"]]))
        self.assertNotContains(response, '}}#search')
        self.assertNotContains(response, 'urlencode }}')
        links = re.findall(r'href="([^"]*campagnes/inventaire/[^"]*)"', response.content.decode())
        self.assertTrue(links)
        self.assertTrue(all("#search" not in link for link in links))

    def test_warning_uses_this_campaign_tolerance(self):
        self.campaign.metadata["tolerance"] = "0.05"
        self.campaign.save(update_fields=["metadata"])
        response = self.client.get(reverse("reconciliation:inventory-detail", args=[self.inventory().pk]))
        self.assertEqual(response.context["review_tolerance"], Decimal("0.05"))
        self.assertContains(response, "± 0,05")
        self.assertContains(response, "Référence de revue")

    def test_preview_has_no_business_writes_and_does_not_mutate_source_or_existing_adjustment(self):
        inventory = self.inventory()
        before = copy.deepcopy(inventory.data)
        with CaptureQueriesContext(connection) as queries:
            summary = workflow_summary(inventory, self.user, [self.entry.pk], self.values())
        self.assertEqual(summary["original_reference"], Decimal("4213.50"))
        self.assertEqual(summary["reference"], Decimal("4213.38"))
        self.assertEqual(summary["gap"], 0)
        self.assertTrue(summary["within_tolerance"])
        self.assertTrue(all(not query["sql"].lstrip().upper().startswith(("UPDATE", "INSERT", "DELETE")) for query in queries))
        self.assertFalse(AtlasAdjustment.objects.exists())
        self.assertEqual(self.inventory().data, before)
        self.assertEqual(self.inventory().business_version, 0)
        self.assertEqual(self.inventory().data["total_sage_charges"], None)
        self.assertEqual(inventory.data, before)
        self.correction()
        inventory = self.inventory()
        workflow_summary(inventory, self.user, [self.entry.pk], self.values(corrected_amount=Decimal("4213.39")))
        self.assertEqual(inventory.adjustment.amount, Decimal("4213.38"))

    def test_partial_preview_keeps_values_selection_and_versions(self):
        response = self.post()
        self.assertEqual(response.status_code, 200)
        payload = response.json()
        self.assertEqual(payload["target"], "summary")
        self.assertIn(f'name="entries" value="{self.entry.pk}"', payload["html"])
        self.assertIn("Conversion vérifiée sur justificatif", payload["html"])
        self.assertIn("Facture vérifiée", payload["html"])
        self.assertFalse(CampaignAction.objects.exists())
        self.assertFalse(ManualAllocation.objects.exists())

    def test_outside_tolerance_and_cancelled_draft_cannot_confirm_without_correction(self):
        values = self.values(apply_correction=False)
        preview = workflow_summary(self.inventory(), self.user, [self.entry.pk], values)
        self.assertFalse(preview["within_tolerance"])
        with self.assertRaises(ValidationError):
            confirm_workflow(self.inventory().pk, self.user, entry_ids=[self.entry.pk], values=values)
        self.assertFalse(AtlasAdjustment.objects.exists())
        self.assertFalse(CampaignAction.objects.exists())

    def test_atomic_confirmation_and_identical_retry_preserve_source_and_audit(self):
        values = self.values()
        original = copy.deepcopy(self.inventory().data)
        result = confirm_workflow(self.inventory().pk, self.user, entry_ids=[self.entry.pk], values=values)
        self.assertEqual(result.business_version, 2)
        self.assertEqual(self.inventory().adjustment.amount, Decimal("4213.38"))
        self.assertEqual(self.inventory().inventory_match.amount, Decimal("4213.38"))
        self.assertEqual(self.inventory().data, original)
        self.assertEqual(list(CampaignAction.objects.order_by("pk").values_list("kind", flat=True)), ["CORRECTION", "LINK"])
        confirm_workflow(self.inventory().pk, self.user, entry_ids=[self.entry.pk], values=values)
        self.assertEqual(CampaignAction.objects.count(), 2)
        self.assertEqual(ManualAllocation.objects.filter(active=True).count(), 1)
        with self.assertRaises(ValidationError):
            confirm_workflow(self.inventory().pk, self.user, entry_ids=[self.entry.pk],
                             values={**values, "correction_comment": "Autre motif"})
        response = self.client.get(reverse("reconciliation:inventory-detail", args=[self.inventory().pk]))
        self.assertContains(response, "data-workflow-validated")
        self.assertContains(response, "Informations Sage manquantes dans Atlas")
        self.assertNotIn(" open", re.search(r'<details id="incomplete-workspace"[^>]*>', response.content.decode()).group())

    def test_direct_confirmation_inside_tolerance_needs_no_correction(self):
        self.campaign.metadata["tolerance"] = "0.05"
        self.campaign.save(update_fields=["metadata"])
        self.campaign.sage_inventory.filter(pk=self.entry.pk).update(amount="4213.45",
            data={**self.entry.data, "entry": {**self.entry.data["entry"], "amount": "4213.45"}})
        values = self.values(apply_correction=False)
        confirm_workflow(self.inventory().pk, self.user, entry_ids=[self.entry.pk], values=values)
        self.assertFalse(AtlasAdjustment.objects.exists())
        self.assertTrue(self.inventory().inventory_match.active)

    def test_new_confirmation_preserves_sealed_history_and_rejects_rewrite(self):
        from .history import valid_context

        values = self.values()
        confirm_workflow(self.inventory().pk, self.user, entry_ids=[self.entry.pk], values=values)
        first = CampaignAction.objects.get(request_id=values["request_id"])
        original_after = copy.deepcopy(first.after)
        original_context = copy.deepcopy(first.historical_context)
        self.assertIn("workflow_request_hash", first.after)
        self.assertTrue(valid_context(first))
        next_values = self.values(version=2, apply_correction=False, replace_existing=True)
        confirm_workflow(self.inventory().pk, self.user, entry_ids=[self.entry.pk], values=next_values)
        first.refresh_from_db()
        self.assertEqual(first.after, original_after)
        self.assertEqual(first.historical_context, original_context)
        self.assertTrue(valid_context(first))
        second = CampaignAction.objects.get(request_id=next_values["request_id"])
        self.assertTrue(valid_context(second))
        with self.assertRaisesMessage(ValidationError, "première preuve historique"):
            with transaction.atomic():
                first.after["comment"] = "Réécriture interdite"
                first.save(update_fields=["after"])

    def test_exact_10720_confirmation_without_previous_event(self):
        from .history import valid_context

        inventory = self.inventory()
        inventory.data = {**inventory.data, "total_project_charges": "10720.00"}
        inventory.save(update_fields=["data"])
        entry = self.add_entry("CIF0126061512", "10720.00")
        values = self.values(apply_correction=False)
        confirm_workflow(inventory.pk, self.user, entry_ids=[entry.pk], values=values)
        self.assertEqual(self.inventory().inventory_match.amount, Decimal("10720.00"))
        self.assertFalse(AtlasAdjustment.objects.exists())
        self.assertTrue(valid_context(CampaignAction.objects.get(request_id=values["request_id"])))

    def test_failure_after_link_audit_rolls_back_all_business_writes(self):
        from .business import _finish

        def fail_after_audit(*args, **kwargs):
            result = _finish(*args, **kwargs)
            if args[4] == "LINK":
                raise ValidationError("Échec après scellement")
            return result

        controls = list(self.campaign.global_controls.values_list("pk", "current_data", "current_version"))
        with patch("reconciliation.business._finish", side_effect=fail_after_audit):
            with self.assertRaisesMessage(ValidationError, "Échec après scellement"):
                confirm_workflow(self.inventory().pk, self.user, entry_ids=[self.entry.pk], values=self.values())
        self.assertEqual(self.inventory().business_version, 0)
        self.assertFalse(AtlasAdjustment.objects.exists())
        self.assertFalse(ManualReconciliation.objects.exists())
        self.assertFalse(ManualAllocation.objects.exists())
        self.assertFalse(CampaignAction.objects.exists())
        self.assertEqual(list(self.campaign.global_controls.values_list("pk", "current_data", "current_version")), controls)

    def test_failure_after_correction_rolls_back_amount_version_controls_and_audit(self):
        controls = list(self.campaign.global_controls.values_list("pk", "current_data", "current_version"))
        with patch("reconciliation.incomplete_workflow.confirm_inventory_link", side_effect=ValidationError("Capacité modifiée")):
            response = self.post(action="workflow_confirm")
        self.assertIn("Capacité modifiée", response.json()["html"])
        self.assertIn("Conversion vérifiée sur justificatif", response.json()["html"])
        self.assertEqual(self.inventory().business_version, 0)
        self.assertFalse(AtlasAdjustment.objects.exists())
        self.assertFalse(CampaignAction.objects.exists())
        self.assertEqual(list(self.campaign.global_controls.values_list("pk", "current_data", "current_version")), controls)

    def test_already_allocated_entry_rolls_back_the_draft(self):
        insert_inventory(self.campaign, [{**self.source, "source_id": "SECOND"}])
        other = self.campaign.inventory.get(source_id="SECOND")
        link = ManualReconciliation.objects.create(inventory=other, amount="4213.38", actor=self.user)
        ManualAllocation.objects.create(link=link, entry=self.entry, amount="4213.38")
        with self.assertRaisesMessage(ValidationError, "déjà affectée"):
            confirm_workflow(self.inventory().pk, self.user, entry_ids=[self.entry.pk], values=self.values())
        self.assertFalse(AtlasAdjustment.objects.filter(inventory=self.inventory()).exists())
        self.assertFalse(CampaignAction.objects.filter(inventory=self.inventory()).exists())
        self.assertEqual(ManualAllocation.objects.filter(active=True).count(), 1)

    def test_stale_version_invalid_draft_and_scope_are_rejected_without_writes(self):
        for changes in ({"correction_comment": ""}, {"corrected_amount": "-4213.38"}, {"corrected_amount": "NaN"}):
            response = self.post(**changes)
            self.assertEqual(response.json()["target"], "summary")
            self.assertFalse(AtlasAdjustment.objects.exists())
        self.correction()
        response = self.post()
        self.assertIn("a changé", response.json()["html"])
        self.assertEqual(self.inventory().business_version, 1)
        outsider = User.objects.create_user("workflow-outsider")
        self.client.force_login(outsider)
        self.assertEqual(self.post().status_code, 404)

    def test_search_partial_preserves_repeated_selected_ids_and_criteria(self):
        for number in range(26):
            self.add_entry(f"SEARCH-{number}", "1")
        response = self.client.get(reverse("reconciliation:inventory-detail", args=[self.inventory().pk]),
            {"workspace": "1", "label": "Mapping", "page": "2", "entries": [self.entry.pk]},
            HTTP_X_INCOMPLETE_WORKFLOW="1", HTTP_X_WORKFLOW_PART="results")
        self.assertEqual(response.json()["target"], "results")
        self.assertIn(str(self.entry.pk), response.json()["html"])
        self.assertIn("2", response.json()["html"])

    def test_independent_correction_error_replaces_only_its_own_panel(self):
        response = self.client.post(reverse("reconciliation:inventory-detail", args=[self.inventory().pk]),
            {"action": "correct", "version": 0, "request_id": str(uuid4()), "reason": "AMOUNT",
             "amount": "invalid", "comment": "Justification conservée"}, HTTP_X_INCOMPLETE_WORKFLOW="1")
        self.assertEqual(response.json()["target"], "correction")
        self.assertIn("Justification conservée", response.json()["html"])
        self.assertNotIn("data-workflow-search-form", response.json()["html"])
        self.assertFalse(CampaignAction.objects.exists())
