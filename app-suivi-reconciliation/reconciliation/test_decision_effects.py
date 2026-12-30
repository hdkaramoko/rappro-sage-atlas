"""Lecture prouvée des confirmations historiques, sans arbitrage ni réécriture."""
from decimal import Decimal

from django.core.exceptions import ValidationError
from django.db import connection, transaction
from django.test import TestCase
from django.test.utils import CaptureQueriesContext

from reconciliation_contract.corrected_jdd import HEADERS
from . import test_campaigns as fixtures
from . import test_group_review as group_fixtures
from .business import confirm_inventory_link, correct_inventory
from .corrected_jdd import DecisionBatch, ReconstructionBlocked
from .models import CampaignGlobalControl, ManualAllocation, LineReview
from .reexamination import with_pending_flag
from . import test_corrected_jdd as export_fixtures
from . import test_incomplete_accounting as incomplete_fixtures


class DecisionEffectsTests(TestCase):
    setUp = fixtures.CampaignTests.setUp
    bundle = fixtures.CampaignTests.bundle
    load = group_fixtures.GroupReviewTests.load
    run_export = export_fixtures.ReconstitutionTests.run_export

    def confirmed(self, reference="100", amount="99.99"):
        line = self.load(amounts=(reference,), proof_amounts=("-200" if Decimal(reference) < 0 else "200",), lot2=True)
        inventory, entry = line.campaign.inventory.get(), line.campaign.sage_inventory.get()
        confirm_inventory_link(inventory.pk, self.user, entry_ids=[entry.pk],
            amounts={str(entry.pk):amount}, comment="Part confirmée", expected_version=inventory.business_version)
        return line.campaign, inventory, entry

    def test_exact_tolerated_fractional_and_negative_effects_keep_reference_and_history(self):
        for reference, amount in (("100","100"),("100","99.99"),("100","100.01"),
                                  ("100","99.999"),("-100","-99.99")):
            with self.subTest(reference=reference, amount=amount), transaction.atomic():
                campaign, inventory, _ = self.confirmed(reference,amount)
                before = list(campaign.reviews.values("decision"))
                with CaptureQueriesContext(connection) as queries:
                    _, rows = self.run_export(campaign)
                self.assertEqual(rows[0][HEADERS[17]],Decimal(amount))
                self.assertEqual(rows[0][HEADERS[16]],Decimal(reference))
                self.assertEqual(inventory.inventory_match.amount,Decimal(reference))
                self.assertEqual(list(campaign.reviews.values("decision")),before)
                self.assertFalse(any(q["sql"].lstrip().upper().startswith(("UPDATE","INSERT","DELETE")) for q in queries))
                transaction.set_rollback(True)

    def test_outside_tolerance_confirmation_is_still_refused(self):
        with self.assertRaises(ValidationError):
            self.confirmed(amount="99.98")

    def test_missing_parts_stale_version_scope_sign_and_capacity_are_blocked(self):
        for corruption in ("no_parts","version","scope","sign","capacity","mirror","cache","pending"):
            with self.subTest(corruption=corruption), transaction.atomic():
                campaign, inventory, entry = self.confirmed()
                if corruption == "no_parts":
                    ManualAllocation.objects.update(active=False)
                elif corruption == "version":
                    inventory.inventory_match.adjustment_version = 999
                    inventory.inventory_match.save(update_fields=["adjustment_version"])
                elif corruption == "scope":
                    entry.fiscal_year = 2025
                    entry.save(update_fields=["fiscal_year"])
                elif corruption == "sign":
                    ManualAllocation.objects.update(amount="-99.99")
                elif corruption == "capacity":
                    from .models import GeneratedSalaryLine
                    GeneratedSalaryLine.objects.create(entry_ref=entry.entry_ref, project_code="P",
                        fiscal_year=2026,origin_campaign=campaign,source=entry.data,amount=entry.amount)
                elif corruption == "mirror":
                    line = LineReview.objects.get()
                    line.values = {**line.values,"amount":{"mode":"SET","value":"42"}}
                    line.save(update_fields=["values"])
                elif corruption == "cache":
                    control = CampaignGlobalControl.objects.get(key=entry.control_key)
                    data = control.current_data or control.data
                    data["confirmed_sent_total"] = "42"
                    control.current_data = data
                    control.save(update_fields=["current_data"])
                if corruption == "pending":
                    observations = list(with_pending_flag(campaign.inventory.all()).select_related("adjustment","inventory_match"))
                    observations[0].campaign = campaign
                    observations[0].has_unresolved_carry = True
                    context = DecisionBatch(campaign,observations)
                    with self.assertRaises(ReconstructionBlocked):
                        context.effects(observations[0], context.reviews[observations[0].business_key])
                else:
                    with self.assertRaises(ReconstructionBlocked):
                        self.run_export(campaign)
                transaction.set_rollback(True)

    def test_correction_invalidates_old_confirmation_without_overwriting_it(self):
        campaign, inventory, _ = self.confirmed()
        inventory.refresh_from_db()
        correct_inventory(inventory.pk,self.user,reason="AMOUNT",amount="90",
            comment="Correction explicite",expected_version=inventory.business_version)
        self.assertEqual(campaign.inventory.get().adjustment.amount,Decimal(90))
        # Le service normal peut désactiver le lien : il ne doit jamais conserver
        # la part ancienne comme montant SAGE effectif de la nouvelle correction.
        try:
            _, rows = self.run_export(campaign)
        except ReconstructionBlocked:
            return
        self.assertNotEqual(rows[0][HEADERS[17]],Decimal("99.99"))

    def test_confirmed_detail_uses_the_same_effect_without_rewriting_mirror(self):
        from django.urls import reverse

        campaign, inventory, _ = self.confirmed()
        line = LineReview.objects.get()
        before = line.values
        self.client.force_login(self.user)
        response = self.client.get(reverse("reconciliation:review-detail",args=[line.pk]))
        self.assertEqual(response.status_code,200)
        self.assertEqual(response.context["resolved"]["amount"],Decimal("99.99"))
        self.assertIsNone(response.context["decision_read_error"])
        line.refresh_from_db()
        self.assertEqual(line.values,before)
        response = self.client.get(reverse("reconciliation:inventory-detail",args=[inventory.pk]))
        self.assertEqual(response.status_code,200)
        self.assertEqual(response.context["previous_values"]["amount"],Decimal("99.99"))


class AccountedEffectsTests(incomplete_fixtures.IncompleteFixture,TestCase):
    def test_accounted_expected_uses_parts_without_false_centime_residual(self):
        inventory=self.campaign.inventory.get()
        inventory.data={**inventory.data,"total_project_charges":"4213.39"}
        inventory.save(update_fields=["data"])
        original=inventory.data
        confirm_inventory_link(inventory.pk,self.user,entry_ids=[self.entry.pk],
            comment="Part dans la tolérance",expected_version=inventory.business_version)
        summary=self.campaign.accounting_projects.get(project_code=inventory.project_code)
        self.assertEqual(Decimal(summary.data["totals"]["accounted_expected"]),Decimal("4213.38"))
        self.assertEqual(Decimal(summary.data["totals"]["accounted_projected"]),Decimal("4213.38"))
        self.assertNotIn("Projection Atlas contradictoire : total retenu non attribuable aux sources",summary.data["issues"])
        _,rows=export_fixtures.ReconstitutionTests.run_export(self,self.campaign,projects=(inventory.project_code,))
        self.assertEqual(rows[0][HEADERS[16]],Decimal("4213.39"))
        self.assertEqual(rows[0][HEADERS[17]],Decimal("4213.38"))
        self.assertEqual(self.campaign.inventory.get().data,original)
