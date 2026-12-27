"""Inversions Comptabilisées : fixtures minimales, vraie projection et reprise historique."""

import copy
from concurrent.futures import ThreadPoolExecutor
from decimal import Decimal
from threading import Barrier
from unittest import skipUnless
from uuid import uuid4

from django.core.exceptions import PermissionDenied, ValidationError
from django.db import connection, connections
from django.test import TestCase, TransactionTestCase
from django.urls import reverse
from reconciliation_contract.sage_inventory import CAPABILITY, exclusion_policy

from accounts.models import User
from projects.models import Project, ProjectPortfolio
from .accounting import prepare_campaign
from .business import correct_inventory, retained_amount
from .business_carry import carry_business_actions
from .campaigns import insert_inventory
from .global_control import initialize_controls
from .models import AtlasAdjustment, Campaign, CampaignAction, ManualAllocation, ManualReconciliation
from .reexamination import pending_event
from .test_incomplete_accounting import IncompleteFixture


class SignFixture:
    add_entry = IncompleteFixture.add_entry

    def setUp(self):
        self.user = User.objects.create_user("sign-reviewer")
        self.project = Project.objects.create(code="21PSE0C325", label="Recette signe")
        ProjectPortfolio.objects.create(user=self.user, project=self.project)
        self.campaign = Campaign.objects.create(name="Signes 1", scope="sign-test", fiscal_year=2026,
            is_current=True, metadata={"schema_version": 3, "capabilities": [CAPABILITY],
                "sage_exclusions": exclusion_policy(), "amount_field": "total_sage_charges", "tolerance": "0.01"})
        self.source = {"project_code": self.project.code, "fiscal_year": 2026, "source_id": "1914862",
            "bap_status": "Comptabilisé", "total_project_charges": "39.21", "total_sage_charges": "39.21",
            "sage_document_number": "ETR0126101115", "accounting_date": "2026-10-15",
            "sage_third_party_code": "CABINET_KPC", "atlas_label": "Restitution", "sage_label": "",
            "currency": "USD", "display_bap": "BAP-SIGN"}
        insert_inventory(self.campaign, [self.source])
        self.entry = self.add_entry(self.source["sage_document_number"], "-39.21", **{"Date comptable": "2026-10-15"})
        initialize_controls(self.campaign)
        prepare_campaign(self.campaign)

    def inventory(self):
        return self.campaign.inventory.select_related("campaign", "adjustment", "inventory_match").get(source_id=self.source["source_id"])

    def correct(self, **overrides):
        row = self.inventory()
        options = dict(reason="SIGN_ERROR", amount=-Decimal(row.data["total_sage_charges"] or "0"),
            comment="Écart de signe vérifié X3", expected_version=row.business_version)
        options.update(overrides)
        return correct_inventory(row.pk, self.user, **options)

    def next_campaign(self, change=None, sage_change=None, before_carry=None):
        old = self.campaign
        old.is_current = False
        old.save(update_fields=["is_current"])
        self.campaign = Campaign.objects.create(name="Signes suivants", previous=old, scope=old.scope,
            fiscal_year=2026, is_current=True, metadata=copy.deepcopy(old.metadata))
        insert_inventory(self.campaign, [{**self.source, **(change or {})}])
        self.entry = self.add_entry(self.source["sage_document_number"], "-39.21",
            **{"Date comptable": "2026-10-15", **(sage_change or {})})
        initialize_controls(self.campaign)
        prepare_campaign(self.campaign)
        if before_carry:
            before_carry()
        carry_business_actions(self.campaign)


class SignErrorTests(SignFixture, TestCase):
    def test_exact_correction_idempotence_and_cancellation(self):
        row = self.inventory()
        source = copy.deepcopy(row.data)
        key = uuid4()
        self.correct(request_id=key, expected_version=0)
        self.correct(request_id=key, expected_version=0)
        self.correct()
        self.assertEqual(CampaignAction.objects.count(), 1)
        row = self.inventory()
        self.assertEqual(retained_amount(row), Decimal("-39.21"))
        self.assertEqual(row.data, source)
        self.assertFalse(ManualAllocation.objects.exists())
        self.assertFalse(ManualReconciliation.objects.exists())
        self.assertEqual(self.campaign.accounting_projects.get().gap, 0)
        event = CampaignAction.objects.get()
        self.assertTrue(event.after["sign_error_proof"])
        with self.assertRaises(ValidationError):
            self.correct(request_id=key, comment="Autre contenu", expected_version=0)
        self.correct(cancel=True)
        row = self.inventory()
        self.assertEqual(retained_amount(row), Decimal("39.21"))
        self.assertFalse(row.adjustment.active)
        self.assertEqual(self.campaign.accounting_projects.get().gap, Decimal("78.42"))

    def test_refused_inputs_leave_no_partial_audit(self):
        for values in ({"amount": "-39"}, {"amount": "39.21"}, {"amount": "-39.2101"},
                       {"amount": "NaN"}, {"comment": "  "}, {"expected_version": 8},
                       {"reason": "AMOUNT", "amount": "-39.21"}):
            with self.subTest(values=values), self.assertRaises(ValidationError):
                self.correct(**values)
        self.assertFalse(AtlasAdjustment.objects.exists())
        self.assertFalse(CampaignAction.objects.exists())

    def test_ineligible_source_fields(self):
        cases = [{"bap_status": "Envoyé SAGE"}, {"bap_status": "Généré"},
            {"total_sage_charges": None}, {"total_sage_charges": "0"},
            {"total_sage_charges": "39.211"}, {"sage_document_number": ""},
            {"accounting_date": None}]
        for changes in cases:
            row = self.inventory()
            row.data = {**self.source, **changes}
            row.save(update_fields=["data"])
            with self.subTest(changes=changes), self.assertRaises(ValidationError):
                self.correct()
        self.assertFalse(CampaignAction.objects.exists())

    def test_rights_and_closed_campaign(self):
        actor = self.user
        self.user = User.objects.create_user("outside")
        with self.assertRaises(PermissionDenied):
            self.correct()
        self.user = actor
        for current, published in [(False, True), (True, False)]:
            self.campaign.is_current, self.campaign.published = current, published
            self.campaign.save(update_fields=["is_current", "published"])
            with self.subTest(current=current, published=published), self.assertRaises(ValidationError):
                self.correct()

    def test_sage_missing_ambiguous_incompatible_or_reserved(self):
        self.entry.eligible = False
        self.entry.save(update_fields=["eligible"])
        with self.assertRaises(ValidationError):
            self.correct()
        self.entry.eligible = True
        self.entry.save(update_fields=["eligible"])
        second = self.add_entry(self.entry.document, "-39.21", **{"N° de ligne comptable": "3"})
        with self.assertRaises(ValidationError):
            self.correct()
        second.delete()
        link = ManualReconciliation.objects.create(inventory=self.inventory(), active=True, amount="39.21")
        ManualAllocation.objects.create(link=link, entry=self.entry, amount="-10")
        with self.assertRaises(ValidationError):
            self.correct()
        link.active = False
        link.save(update_fields=["active"])
        with self.assertRaises(ValidationError):
            self.correct()
        ManualAllocation.objects.all().delete()
        link.delete()
        self.entry.amount = Decimal("-39.20")
        self.entry.save(update_fields=["amount"])
        with self.assertRaises(ValidationError):
            self.correct()
        self.entry.delete()
        with self.assertRaises(ValidationError):
            self.correct()
        self.assertFalse(CampaignAction.objects.exists())

    def test_existing_other_correction_and_multiple_atlas_are_refused(self):
        self.correct(reason="AMOUNT", amount="39.20")
        with self.assertRaises(ValidationError):
            self.correct()
        self.correct(cancel=True)
        self.correct(reason="DUPLICATE", amount=None)
        self.assertEqual(retained_amount(self.inventory()), 0)
        self.assertEqual(self.inventory().data, self.source)
        with self.assertRaises(ValidationError):
            self.correct()
        self.correct(cancel=True)
        row = self.inventory()
        row.ods_scope = "group-scope"
        row.save(update_fields=["ods_scope"])
        with self.assertRaises(ValidationError):
            self.correct()
        row.ods_scope = ""
        row.save(update_fields=["ods_scope"])
        insert_inventory(self.campaign, [{**self.source, "source_id": "OTHER"}])
        with self.assertRaises(ValidationError):
            self.correct()

    def test_negative_source(self):
        row = self.inventory()
        row.data = {**self.source, "total_sage_charges": "-39.21"}
        row.save(update_fields=["data"])
        self.entry.amount = Decimal("39.21")
        self.entry.data["entry"]["amount"] = "39.21"
        self.entry.save(update_fields=["amount", "data"])
        self.correct()
        self.assertEqual(retained_amount(self.inventory()), Decimal("39.21"))

    def test_non_etr_and_other_group_unchanged(self):
        source = {**self.source, "source_id": "FAC", "sage_document_number": "FAC2026001"}
        insert_inventory(self.campaign, [source])
        self.add_entry("FAC2026001", "-39.21")
        initialize_controls(self.campaign)
        prepare_campaign(self.campaign)
        untouched = self.campaign.global_controls.get(key=self.inventory().control_key)
        before = copy.deepcopy(untouched.current_data or untouched.data)
        row = self.campaign.inventory.get(source_id="FAC")
        correct_inventory(row.pk, self.user, reason="SIGN_ERROR", amount="-39.21", comment="Preuve FAC", expected_version=0)
        untouched.refresh_from_db()
        self.assertEqual(untouched.current_data or untouched.data, before)
        self.assertEqual(retained_amount(self.campaign.inventory.get(pk=row.pk)), Decimal("-39.21"))

    def test_generated_salary_reservation_is_refused(self):
        from .models import GeneratedSalaryLine
        GeneratedSalaryLine.objects.create(entry_ref=self.entry.entry_ref, project_code=self.project.code,
            fiscal_year=2026, origin_campaign=self.campaign, source={}, amount="-39.21")
        with self.assertRaises(ValidationError):
            self.correct()
        self.assertFalse(CampaignAction.objects.exists())

    def test_jdd_signed_amount_comment_status_and_source(self):
        from .corrected_jdd import reconstruct_jdd
        from .corrected_jdd_excel import write_corrected_jdd
        from reconciliation_contract.corrected_jdd import HEADERS
        from openpyxl import load_workbook
        original = copy.deepcopy(self.inventory().data)
        self.correct()
        rows = list(reconstruct_jdd(self.campaign, [self.project.code]))
        values = rows[0].as_source()
        self.assertEqual(values[HEADERS[17]], Decimal("-39.21"))
        self.assertEqual(values[HEADERS[12]], "Comptabilisé")
        self.assertIn("Écart de signe", values[HEADERS[20]])
        with write_corrected_jdd((values,), row_count=1) as output:
            workbook = load_workbook(output, read_only=True, data_only=True)
            cells = next(workbook.active.iter_rows(min_row=2))
            self.assertEqual(cells[17].data_type, "n")
            self.assertEqual(cells[17].value, -39.21)
            workbook.close()
        self.assertEqual(self.inventory().data, original)

    def test_form_exposes_computed_preview_and_filters_sent(self):
        self.client.force_login(self.user)
        url = reverse("reconciliation:inventory-detail", args=[self.inventory().pk])
        response = self.client.get(url)
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, 'value="SIGN_ERROR"')
        self.assertContains(response, 'data-target="-39.21"')
        self.assertContains(response, self.entry.document)
        data = {"action": "correct", "version": 0, "request_id": str(uuid4()),
                "reason": "SIGN_ERROR", "amount": "-39,21", "comment": "Preuve X3"}
        self.assertEqual(self.client.post(url, data).status_code, 302)
        row = self.inventory()
        self.assertEqual(row.adjustment.reason, "SIGN_ERROR")
        self.correct(cancel=True)
        row = self.inventory()
        row.data = {**row.data, "bap_status": "Envoyé SAGE"}
        row.save(update_fields=["data"])
        self.assertNotContains(self.client.get(url), 'value="SIGN_ERROR"')

    def test_legacy_accounted_carry_preserves_date_actor_and_proof(self):
        self.correct()
        origin = self.inventory().adjustment
        self.next_campaign()
        row = self.inventory()
        self.assertIsNone(pending_event(row))
        self.assertEqual((row.adjustment.reason, row.adjustment.amount, row.adjustment.actor_id,
            row.adjustment.comment, row.adjustment.updated_at),
            (origin.reason, origin.amount, origin.actor_id, origin.comment, origin.updated_at))
        event = row.business_events.get(kind="CORRECTION")
        self.assertIsNone(event.actor_id)
        self.assertTrue(event.after["automatic"])
        self.assertEqual(event.after["correction_origin"]["actor_id"], self.user.pk)
        before = CampaignAction.objects.count()
        carry_business_actions(self.campaign)
        self.assertEqual(CampaignAction.objects.count(), before)
        self.assertEqual(retained_amount(self.inventory()), Decimal("-39.21"))
        self.next_campaign()
        self.assertEqual(self.inventory().adjustment.updated_at, origin.updated_at)

    def test_changed_source_equal_target_requires_reexamination(self):
        self.correct()
        self.next_campaign(change={"total_sage_charges": "-39.21"})
        self.assertIsNotNone(pending_event(self.inventory()))
        self.assertFalse(AtlasAdjustment.objects.filter(inventory=self.inventory(), active=True).exists())
        self.assertEqual(retained_amount(self.inventory()), Decimal("-39.21"))

    def test_changed_sage_requires_reexamination(self):
        self.correct()
        self.next_campaign(sage_change={"Libellé pièce": "Autre preuve"})
        self.assertIsNotNone(pending_event(self.inventory()))
        self.assertFalse(AtlasAdjustment.objects.filter(inventory=self.inventory(), active=True).exists())

    def test_identity_change_requires_reexamination(self):
        self.correct()
        self.next_campaign(change={"fiscal_year": 2025})
        self.assertIsNotNone(pending_event(self.inventory()))
        self.assertFalse(AtlasAdjustment.objects.filter(inventory=self.inventory(), active=True).exists())

    def test_missing_sage_requires_reexamination(self):
        self.correct()
        self.next_campaign(before_carry=lambda: self.entry.delete())
        self.assertIsNotNone(pending_event(self.inventory()))

    def test_reserved_sage_requires_reexamination(self):
        self.correct()

        def reserve():
            link = ManualReconciliation.objects.create(inventory=self.inventory(), active=True, amount="-10")
            ManualAllocation.objects.create(link=link, entry=self.entry, amount="-10")

        self.next_campaign(before_carry=reserve)
        self.assertIsNotNone(pending_event(self.inventory()))
        self.assertFalse(AtlasAdjustment.objects.filter(inventory=self.inventory(), active=True).exists())

    def test_explicit_reexamination_preserves_sign_motif(self):
        from .reexamination_resolution import resolve_reexamination
        self.correct()
        self.next_campaign(sage_change={"Libellé pièce": "Libellé modifié à confirmer"})
        row = self.inventory()
        pending = pending_event(row)
        resolve_reexamination(row.pk, self.user, version=row.business_version, pending_id=pending.pk,
            request_id=uuid4(), comment="Nouvelle preuve contrôlée explicitement", correction_action="KEEP",
            review_action="NONE")
        row = self.inventory()
        self.assertIsNone(pending_event(row))
        self.assertEqual(row.adjustment.reason, "SIGN_ERROR")
        self.assertTrue(row.business_events.get(kind="CORRECTION").after["sign_error_proof"])

    def test_exceptional_corrected_source_can_be_explicitly_retained(self):
        from .reexamination_resolution import resolve_reexamination
        self.correct()
        self.next_campaign(change={"total_sage_charges": "-39.21"})
        row = self.inventory()
        pending = pending_event(row)
        with self.assertRaises(ValidationError):
            resolve_reexamination(row.pk, self.user, version=0, pending_id=pending.pk, request_id=uuid4(),
                comment="Tentative interdite", correction_action="KEEP", review_action="NONE")
        resolve_reexamination(row.pk, self.user, version=0, pending_id=pending.pk, request_id=uuid4(),
            comment="Source désormais correcte : retenir la source", correction_action="SOURCE", review_action="NONE")
        self.assertIsNone(pending_event(self.inventory()))
        self.assertFalse(AtlasAdjustment.objects.filter(inventory=self.inventory(), active=True).exists())

    def test_cancelled_correction_not_carried(self):
        self.correct()
        self.correct(cancel=True)
        self.next_campaign()
        self.assertFalse(AtlasAdjustment.objects.filter(inventory=self.inventory(), active=True).exists())

    def test_seven_real_values_in_fixtures(self):
        pairs = [("ETR0126101200", "3670.25"), ("ETR0126101129", "281.02"),
            ("ETR0126101116", "40.95"), ("ETR0126101296", "1788.07"),
            ("ETR0126101142", "1963.65"), ("ETR0126101141", "1619.90")]
        for doc, amount in pairs:
            insert_inventory(self.campaign, [{**self.source, "source_id": doc, "sage_document_number": doc,
                "total_sage_charges": amount, "total_project_charges": amount}])
            self.add_entry(doc, str(-Decimal(amount)), **{"Date comptable": "2026-10-15"})
        initialize_controls(self.campaign)
        prepare_campaign(self.campaign)
        initial = self.campaign.accounting_projects.get().atlas
        untouched = list(self.campaign.inventory.order_by("pk").values_list("pk", "data"))
        for row in self.campaign.inventory.all():
            correct_inventory(row.pk, self.user, reason="SIGN_ERROR", amount=-Decimal(row.data["total_sage_charges"]),
                comment="Signe vérifié X3", expected_version=0)
        result = self.campaign.accounting_projects.get()
        self.assertEqual(initial - result.atlas, Decimal("18806.10"))
        self.assertEqual((result.atlas, result.sage, result.gap), (Decimal("-9403.05"), Decimal("-9403.05"), 0))
        self.assertEqual(list(self.campaign.inventory.order_by("pk").values_list("pk", "data")), untouched)
        self.assertTrue(all(Decimal((r.current_data or r.data)["gap"]) == 0 for r in self.campaign.global_controls.all()))
        self.assertFalse(ManualReconciliation.objects.exists())


@skipUnless(connection.vendor == "postgresql", "Verrous : PostgreSQL requis")
class SignConcurrencyTests(SignFixture, TransactionTestCase):
    def test_same_line_serializes_without_double_inversion(self):
        barrier = Barrier(2)
        pk, uid = self.inventory().pk, self.user.pk

        def attempt(_):
            try:
                actor = User.objects.get(pk=uid)
                barrier.wait(timeout=20)
                try:
                    correct_inventory(pk, actor, reason="SIGN_ERROR", amount="-39.21",
                        comment="Preuve X3", expected_version=0)
                    return "OK"
                except ValidationError:
                    return "CONFLICT"
            finally:
                connections.close_all()

        with ThreadPoolExecutor(max_workers=2) as pool:
            results = list(pool.map(attempt, range(2)))
        self.assertCountEqual(results, ["OK", "CONFLICT"])
        self.assertEqual(CampaignAction.objects.filter(kind="CORRECTION").count(), 1)
        self.assertEqual(retained_amount(self.inventory()), Decimal("-39.21"))
