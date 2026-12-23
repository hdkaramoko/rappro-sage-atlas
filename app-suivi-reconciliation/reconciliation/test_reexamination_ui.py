"""Recette ciblée du parcours unifié, avec les services et imports réels."""

from pathlib import Path
from unittest.mock import patch
from uuid import uuid4

from django.core.exceptions import ValidationError
from django.test import TestCase
from django.urls import reverse

from .models import AtlasAdjustment, CampaignAction, ControlContribution, ManualReconciliation
from .reexamination import pending_event
from .test_intercampaign import IntercampaignTests


class ReexaminationUXTests(TestCase):
    setUp = IntercampaignTests.setUp
    bundle = IntercampaignTests.bundle
    load = IntercampaignTests.load
    individual_request = IntercampaignTests.individual_request
    validated = IntercampaignTests.validated
    next_campaign = IntercampaignTests.next_campaign
    changed_atlas = IntercampaignTests.changed_atlas

    def page(self, inventory):
        return self.client.get(reverse("reconciliation:inventory-detail", args=[inventory.pk]))

    def post(self, inventory, **changes):
        payload = dict(
            action="resolve_reexamination",
            treatment="MODIFY",
            version=inventory.business_version,
            pending_id=pending_event(inventory).pk,
            request_id=str(uuid4()),
            comment="Réexamen métier vérifié",
            correction_action="KEEP",
            review_action="NONE",
        )
        return self.client.post(
            reverse("reconciliation:inventory-detail", args=[inventory.pk]), {**payload, **changes}
        )

    def test_comparison_and_unique_journey(self):
        inventory = self.changed_atlas()
        before = CampaignAction.objects.count()
        response = self.page(inventory)
        self.assertContains(response, "Réexamen du rapprochement")
        self.assertNotContains(response, 'class="card revision-panel"')
        self.assertNotContains(response, "contrôle courant ambigu")
        self.assertTrue(response.context["reex_ui"]["rows"][1]["changed"])
        self.assertIsNone(response.context["reex_ui"]["correction"]["after"])
        self.assertTrue(response.context["reex_ui"]["previous"]["available"])
        self.assertEqual(CampaignAction.objects.count(), before)
        out = Path(__file__).resolve().parents[2] / ".work_app/recette-ux-reexamen"
        out.mkdir(parents=True, exist_ok=True)
        (out / "available.html").write_bytes(response.content)

    def test_unchanged_sources_and_fallback(self):
        self.validated()
        self.user.is_active = False
        self.user.save(update_fields=["is_active"])
        campaign = self.next_campaign()
        self.user.is_active = True
        self.user.save(update_fields=["is_active"])
        response = self.page(campaign.inventory.get())
        self.assertContains(response, "Données Atlas inchangées")
        self.assertFalse(any(row["changed"] for row in response.context["reex_ui"]["rows"]))
        from .reexamination_ui import FALLBACK, presentation

        pending = pending_event(campaign.inventory.get())
        pending.after = {**pending.after, "reasons": ["MOTIF_INCONNU"]}
        form = response.context["reexamination"]
        self.assertEqual(
            presentation(campaign.inventory.get(), pending, self.user, form, True, False, None)[
                "message"
            ],
            FALLBACK,
        )

    def test_previous_card_confirms_and_preserves_history(self):
        inventory = self.changed_atlas()
        origin = pending_event(inventory).after.copy()
        response = self.post(inventory, treatment="PREVIOUS", amount="saisie masquée invalide")
        self.assertEqual(response.status_code, 302, getattr(response, "context", None))
        self.assertIsNone(pending_event(inventory))
        self.assertTrue(
            ControlContribution.objects.filter(control__campaign=inventory.campaign).exists()
        )
        self.assertEqual(
            CampaignAction.objects.get(inventory=inventory, kind="CARRY_PENDING").after, origin
        )

    def test_previous_unavailable_is_disabled_and_forgery_refused(self):
        inventory = self.changed_atlas()
        with patch(
            "reconciliation.reexamination_resolution._previous_plan",
            side_effect=ValidationError("Preuve indisponible"),
        ):
            response = self.page(inventory)
            self.assertFalse(response.context["reex_ui"]["previous"]["available"])
            rejected = self.post(inventory, treatment="PREVIOUS")
            self.assertContains(rejected, "La reprise est indisponible")
        self.assertIsNotNone(pending_event(inventory))

    def test_modify_new_selection_and_correction_only(self):
        inventory = self.changed_atlas()
        entry = inventory.campaign.sage_inventory.get()
        result = self.post(inventory, review_action="SELECT", entries=[entry.pk])
        self.assertEqual(result.status_code, 302)
        self.assertIsNone(pending_event(inventory))
        self.assertTrue(
            ManualReconciliation.objects.filter(inventory=inventory, active=True).exists()
        )

    def test_correction_without_matching(self):
        inventory = self.changed_atlas()
        response = self.post(inventory, correction_action="SET", amount="1900,00")
        self.assertEqual(response.status_code, 302)
        self.assertEqual(
            str(AtlasAdjustment.objects.get(inventory=inventory, active=True).amount), "1900.00"
        )
        self.assertFalse(
            ControlContribution.objects.filter(control__campaign=inventory.campaign).exists()
        )
        self.assertIsNone(pending_event(inventory))

    def test_partial_selection_and_correction(self):
        inventory = self.changed_atlas()
        entry = inventory.campaign.sage_inventory.get()
        response = self.post(
            inventory,
            review_action="SELECT",
            correction_action="SET",
            amount="1500,00",
            entries=[entry.pk],
            **{f"allocation_{entry.pk}": "1500,00"},
        )
        self.assertEqual(response.status_code, 302)
        self.assertEqual(
            str(inventory.inventory_match.allocations.get(active=True).amount), "1500.000000000"
        )

    def test_none_and_required_reason(self):
        inventory = self.changed_atlas()
        rejected = self.post(inventory, treatment="NONE", comment="")
        self.assertEqual(rejected.status_code, 200)
        self.assertIsNotNone(pending_event(inventory))
        accepted = self.post(inventory, treatment="NONE", amount="invalide")
        self.assertEqual(accepted.status_code, 302)
        self.assertIsNone(pending_event(inventory))
        self.assertFalse(
            ControlContribution.objects.filter(control__campaign=inventory.campaign).exists()
        )

    def test_non_pending_keeps_existing_workspace(self):
        self.validated()
        inventory = self.next_campaign().inventory.get()
        response = self.page(inventory)
        self.assertNotContains(response, "data-reex-form")
        self.assertContains(response, 'class="card revision-panel"')

    def test_search_filters_and_failed_post_preserves_offpage_selection(self):
        inventory = self.changed_atlas()
        entry = inventory.campaign.sage_inventory.get()
        url = reverse("reconciliation:inventory-detail", args=[inventory.pk]) + "?document=ABSENT"
        self.assertEqual(self.client.get(url).context["page"].paginator.count, 0)
        response = self.client.post(
            url,
            dict(
                action="resolve_reexamination",
                treatment="MODIFY",
                version=inventory.business_version,
                pending_id=pending_event(inventory).pk,
                request_id=str(uuid4()),
                comment="",
                correction_action="SET",
                amount="1500,00",
                review_action="SELECT",
                entries=[entry.pk],
                **{f"allocation_{entry.pk}": "1500,00"},
            ),
        )
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.context["reexamination"]["amount"].value(), "1500,00")
        self.assertEqual(len(response.context["reex_offpage"]), 1)
        self.assertEqual(response.context["reex_offpage"][0].reex_amount, "1500,00")

    def test_validation_date_uses_local_timezone(self):
        from .reexamination_ui import presentation

        inventory = self.changed_atlas()
        pending = pending_event(inventory)
        pending.after["decision"]["validated_at"] = "2026-12-23T12:30:00Z"
        form = self.page(inventory).context["reexamination"]
        with self.settings(TIME_ZONE="Europe/Paris"):
            ui = presentation(inventory, pending, self.user, form, True, False, None)
        self.assertEqual(ui["validated_at"].hour, 13)
