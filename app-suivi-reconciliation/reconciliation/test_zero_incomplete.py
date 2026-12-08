"""Explicit zero treatment, accounting cache and intercampaign regressions."""

import copy
from decimal import Decimal
from uuid import uuid4

from django.db import connection
from django.test import TestCase
from django.test.utils import CaptureQueriesContext
from django.urls import reverse

from projects.models import ProjectPortfolio

from .accounting import prepare_campaign, refresh_project
from .accounting_models import AccountingProject
from .business import correct_inventory, retained_amount
from .business_carry import carry_business_actions
from .campaigns import insert_inventory
from .global_control import initialize_controls
from .models import (
    AtlasAdjustment,
    Campaign,
    CampaignAction,
    ManualAllocation,
    ManualReconciliation,
)
from .reexamination import pending_event
from .test_incomplete_accounting import IncompleteFixture
from .zero_incomplete import SAGE_APPEARED, treated_zero_ids


class ZeroIncompleteTests(IncompleteFixture, TestCase):
    def setUp(self):
        super().setUp()
        self.entry.delete()
        inventory = self.inventory()
        inventory.data = {**inventory.data, "total_project_charges": "-4800.75"}
        inventory.save(update_fields=["data"])
        self.source = inventory.data
        refresh_project(self.campaign, inventory.project_code)

    def correct_zero(self, **changes):
        inventory = self.inventory()
        return correct_inventory(
            inventory.pk,
            self.user,
            reason="AMOUNT",
            amount="0.00",
            comment="Avoir abandonné : aucune écriture Sage",
            expected_version=inventory.business_version,
            **changes,
        )

    def result(self):
        return AccountingProject.objects.get(
            campaign=self.campaign, project_code=self.source["project_code"]
        )

    def detail(self, **kwargs):
        return self.client.get(
            reverse("reconciliation:inventory-detail", args=[self.inventory().pk]), **kwargs
        )

    def next_campaign(self, *, change=None, entry=False):
        old = self.campaign
        old.is_current = False
        old.save(update_fields=["is_current"])
        self.campaign = Campaign.objects.create(
            name="Campagne suivante",
            previous=old,
            is_current=True,
            fiscal_year=2026,
            scope=old.scope,
            metadata=copy.deepcopy(old.metadata),
        )
        source = {**self.source, **(change or {})}
        insert_inventory(self.campaign, [source])
        if entry:
            self.add_entry("SAGE-APPARUE", "-4800.75")
            # Use an actual frozen engine proposal, rather than a new matching
            # heuristic. The source remains incomplete and unchanged.
            from .models import CampaignGroup, CampaignReview
            from .test_ui import ReviewUITests

            fixture = ReviewUITests()
            fixture.project = ProjectPortfolio.objects.get(user=self.user).project
            from .models import ReviewGroup

            fixture.group = ReviewGroup.objects.create(
                project=fixture.project,
                key="new-sage",
                rule="MATCH_EXACT",
                match_status="MATCHED",
                evidence=[],
            )
            line = fixture.make_line(source["source_id"])
            line.campaign = self.campaign
            line.transaction.business_key = self.inventory().business_key
            line.transaction.save(update_fields=["business_key"])
            line.save(update_fields=["campaign"])
            raw = {
                "Projet": source["project_code"],
                "Numéro pièce": "SAGE-APPARUE",
                "Date comptable": "2026-04-07",
                "Journal": "ACHGN",
                "N° de ligne comptable": "2",
                "N° de ligne Analytique": "1",
                "Code Tiers - Tiers doc Orig": "CABINET_KPC",
                "Devise": "GNF",
                "Libellé pièce": source["atlas_label"],
                "Charges (Dépenses)": "-4800.75",
            }
            from reconciliation_contract import entry_from_sage

            raw["entry_ref"] = entry_from_sage(raw)["ref"]
            group = CampaignGroup.objects.create(
                campaign=self.campaign, key="new-sage", data={"evidence": [{"rows": [raw]}]}
            )
            CampaignReview.objects.create(
                campaign=self.campaign,
                line=line,
                group=group,
                project=fixture.project,
                source={},
                decision={},
                fingerprint="test",
            )
        initialize_controls(self.campaign)
        if entry:
            from .zero_incomplete import sage_correspondence_ids

            self.assertEqual(
                sage_correspondence_ids([self.inventory()], self.campaign), {self.inventory().pk}
            )
        carry_business_actions(self.campaign)
        prepare_campaign(self.campaign)
        return old

    def test_default_or_source_zero_is_not_a_treatment(self):
        self.assertNotContains(self.detail(), "✓ Traité")
        self.assertEqual(self.result().state, "INSUFFISANT")
        inventory = self.inventory()
        inventory.data["total_sage_charges"] = "0"
        inventory.save(update_fields=["data"])
        self.assertNotContains(self.detail(), "✓ Traité")

    def test_explicit_correction_updates_badge_and_prepared_accounting(self):
        original = copy.deepcopy(self.inventory().data)
        self.correct_zero()
        response = self.detail()
        self.assertContains(
            response, '<span class="badge success" data-zero-treated>✓ Traité</span>', html=True
        )
        self.assertContains(response, "Informations Sage manquantes")
        self.assertEqual(self.inventory().data, original)
        self.assertEqual(retained_amount(self.inventory()), Decimal(0))
        self.assertEqual(
            (self.result().state, self.result().atlas, self.result().gap),
            ("CADRE", Decimal(0), Decimal(0)),
        )
        self.assertEqual(self.result().data["totals"]["atlas"], "0.00")
        self.assertFalse(ManualAllocation.objects.exists())
        self.assertFalse(ManualReconciliation.objects.exists())
        self.assertEqual(CampaignAction.objects.filter(kind="CORRECTION").count(), 1)

    def test_old_correction_is_recognized_without_resubmission_in_both_accounting_views(self):
        inventory = self.inventory()
        AtlasAdjustment.objects.create(
            inventory=inventory,
            actor=self.user,
            reason="AMOUNT",
            amount=0,
            comment="Correction déjà enregistrée",
        )
        self.assertContains(self.detail(), "✓ Traité")
        summary = self.result()
        summary.data.pop("zero_incomplete_version", None)
        summary.save(update_fields=["data"])
        self.assertEqual(summary.state, "INSUFFISANT")
        response = self.client.get(reverse("reconciliation:accounting-detail", args=[summary.pk]))
        self.assertEqual(response.status_code, 200)
        self.assertEqual(self.result().state, "CADRE")
        # Simulate the old precomputed summary for the list entry point too.
        summary.data.pop("zero_incomplete_version", None)
        AccountingProject.objects.filter(pk=summary.pk).update(
            data=summary.data, state="INSUFFISANT"
        )
        self.client.get(reverse("reconciliation:accounting-list"))
        self.assertEqual(self.result().state, "CADRE")

    def test_revision_and_cancellation_remove_treatment(self):
        self.correct_zero()
        inventory = self.inventory()
        correct_inventory(
            inventory.pk,
            self.user,
            reason="AMOUNT",
            amount="-10.00",
            comment="Révision",
            expected_version=inventory.business_version,
        )
        self.assertNotContains(self.detail(), "✓ Traité")
        self.assertEqual(self.result().state, "INSUFFISANT")

        self.correct_zero()
        inventory = self.inventory()
        correct_inventory(
            inventory.pk, self.user, cancel=True, expected_version=inventory.business_version
        )
        self.assertNotContains(self.detail(), "✓ Traité")
        self.assertEqual(self.result().state, "INSUFFISANT")

    def test_existing_form_updates_the_full_detail_without_confirmation(self):
        response = self.client.post(
            reverse("reconciliation:inventory-detail", args=[self.inventory().pk]),
            {
                "action": "correct",
                "version": 0,
                "request_id": str(uuid4()),
                "reason": "AMOUNT",
                "amount": "0.00",
                "comment": "Avoir abandonné",
            },
            HTTP_X_INCOMPLETE_WORKFLOW="1",
            follow=True,
        )
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json()["target"], "detail")
        self.assertIn("✓ Traité", response.json()["html"])
        self.assertFalse(response.json()["confirmed"])
        self.assertEqual(self.result().state, "CADRE")

    def test_other_incomplete_source_in_same_control_remains_insufficient(self):
        insert_inventory(self.campaign, [{**self.source, "source_id": "OTHER-INCOMPLETE"}])
        self.correct_zero()
        self.assertContains(self.detail(), "✓ Traité")
        self.assertEqual(self.result().state, "INSUFFISANT")

    def test_existing_sage_control_prevents_treatment(self):
        inventory = self.inventory()
        inventory.data["sage_document_number"] = "SAGE-EXISTANTE"
        from reconciliation_contract import control_identity, digest

        inventory.control_key = digest(control_identity(inventory.data))
        inventory.save(update_fields=["data", "control_key"])
        self.add_entry("SAGE-EXISTANTE", "-4800.75")
        self.correct_zero()
        self.assertNotContains(self.detail(), "✓ Traité")

    def test_other_project_gap_remains_blocking(self):
        self.add_entry("AUTRE-PIECE", "100")
        self.correct_zero()
        self.assertContains(self.detail(), "✓ Traité")
        self.assertEqual(self.result().state, "NON_CADRE")
        self.assertEqual(self.result().gap, Decimal("-100"))

    def test_observed_1754921_case_is_reproduced(self):
        from projects.models import Project

        project = Project.objects.create(code="22SSE0C103", label="Cas observé")
        ProjectPortfolio.objects.create(user=self.user, project=project)
        source = {
            **self.source,
            "project_code": project.code,
            "source_id": "1754921",
            "sage_third_party_code": "LE_MONDE_BE",
            "atlas_label": "OPENWORK VANCOLLIE AVOIR 2026",
            "display_bap": "AVOPJT260603106",
            "currency": "EUR - Euro",
        }
        insert_inventory(self.campaign, [source])
        initialize_controls(self.campaign)
        inventory = self.campaign.inventory.get(source_id="1754921")
        correct_inventory(
            inventory.pk,
            self.user,
            reason="AMOUNT",
            amount="0.00",
            comment="Correction de l'avoir vérifiée",
            expected_version=0,
        )
        result = refresh_project(self.campaign, project.code)
        response = self.client.get(reverse("reconciliation:inventory-detail", args=[inventory.pk]))
        self.assertContains(response, "✓ Traité")
        self.assertEqual(result.state, "CADRE")
        inventory.refresh_from_db()
        self.assertEqual(inventory.data["total_project_charges"], "-4800.75")

    def test_unchanged_sources_carry_zero_without_a_validation(self):
        self.correct_zero()
        old = self.next_campaign()
        self.assertEqual(self.inventory().adjustment.amount, 0)
        self.assertContains(self.detail(), "✓ Traité")
        self.assertEqual(self.result().state, "CADRE")
        self.assertIsNone(pending_event(self.inventory()))
        self.assertEqual(old.inventory.get().adjustment.amount, 0)
        before = CampaignAction.objects.count()
        carry_business_actions(self.campaign)
        self.assertEqual(CampaignAction.objects.count(), before)

    def test_appeared_engine_candidate_prevents_zero_carry(self):
        self.correct_zero()
        old = self.next_campaign(entry=True)
        self.assertFalse(
            AtlasAdjustment.objects.filter(inventory=self.inventory(), active=True).exists()
        )
        self.assertNotContains(self.detail(), "✓ Traité")
        self.assertIsNone(retained_amount(self.inventory()))
        self.assertIn(SAGE_APPEARED, pending_event(self.inventory()).after["reasons"])
        self.assertEqual(old.inventory.get().adjustment.amount, 0)
        self.assertFalse(self.campaign.reviews.filter(decision__state="VALIDATED").exists())

    def test_source_reference_change_prevents_zero_carry(self):
        self.correct_zero()
        self.next_campaign(change={"total_project_charges": "-4801.75"})
        self.assertFalse(
            AtlasAdjustment.objects.filter(inventory=self.inventory(), active=True).exists()
        )
        self.assertIsNotNone(pending_event(self.inventory()))

    def test_batch_reads_and_portfolio(self):
        self.correct_zero()
        rows = [self.inventory()]
        with CaptureQueriesContext(connection) as single:
            treated_zero_ids(rows, self.campaign)
        with CaptureQueriesContext(connection) as batch:
            treated_zero_ids(rows * 20, self.campaign)
        self.assertEqual(len(single), len(batch))
        ProjectPortfolio.objects.filter(user=self.user).delete()
        self.assertEqual(self.detail().status_code, 404)
