"""Recette P0 locale : cas synthétiques ou cas réels, toutes écritures annulées."""
import argparse
import copy
import json
import sys
import time
import unittest
from pathlib import Path

from simulation_preprod import setup

setup()
from django.db import connection

parser = argparse.ArgumentParser(description=__doc__)
parser.add_argument("--real", action="store_true", help="Deux parcours réels sur simulation_work, en rollback")
args = parser.parse_args()
connection.close()
connection.settings_dict["NAME"] = "simulation_work" if args.real else "audit_reexamen_tests"
assert connection.settings_dict["HOST"] in ("127.0.0.1", "localhost")
assert str(connection.settings_dict["PORT"]) == "55453"
assert connection.settings_dict["NAME"] in ("audit_reexamen_tests", "simulation_work")

from django.core.exceptions import ValidationError
from django.test import TestCase
from django.test.utils import setup_test_environment
from django.urls import reverse
from reconciliation import test_campaigns as campaigns
from reconciliation.test_autovalidation_correctif import CorrectifAutomaticTests
from reconciliation.test_review_operation import ReviewOperationTests
from reconciliation.test_group_review import GroupReviewTests
from reconciliation.models import (Campaign, CampaignReview, ControlContribution,
    LineReview, ManualAllocation, ManualReconciliation, ReviewEvent)
from reconciliation.review import decide, is_current, signature
from reconciliation.review_operation import confirm_individual
from reconciliation.revision import reopen_review
from reconciliation.campaigns import decision_record


class ReexamenTests(TestCase):
    setUp = campaigns.CampaignTests.setUp
    bundle = campaigns.CampaignTests.bundle
    load = GroupReviewTests.load
    exact_records = CorrectifAutomaticTests.exact_records
    load_records = CorrectifAutomaticTests.load_records
    export_rows = campaigns.CampaignTests.export_rows

    def individual_request(self, line, target):
        request = ReviewOperationTests.individual_request(self, line, target)
        request["comment"] = "Preuve Sage contrôlée individuellement"
        return request

    def reopen(self, line):
        return reopen_review(line.pk, self.user, version=line.version,
            group_version=line.group.version, source=signature(line), comment="Réexamen explicite")

    def test_auto_stale_import_ui_guard_revision_history_export(self):
        records = self.exact_records(("100",))
        first = self.load_records(records)
        old = copy.deepcopy(first.reviews.get().decision)
        for record in records:
            if record.get("type") == "proposal":
                record.pop("auto_validation", None)
        current = self.load_records(records)
        line = LineReview.objects.select_related("group", "transaction__project", "campaign").get()
        self.assertEqual(line.state, "VALIDATED")
        self.assertFalse(is_current(line))
        self.assertEqual(current.reviews.get().decision["current"], False)
        self.assertFalse(ControlContribution.objects.filter(control__campaign=current).exists())
        response = self.client.get(reverse("reconciliation:review-detail", args=[line.pk]))
        self.assertEqual(response.status_code, 200)
        self.assertIn('value="REVISE"', response.content.decode())
        self.assertIn("Réviser la décision précédente", response.content.decode())
        self.assertNotIn('id="individual-review-form"', response.content.decode())
        self.assertNotIn("par None", response.content.decode())
        self.assertEqual(len(self.export_rows(current)), 1)
        request = self.individual_request(line, "100")
        before = ReviewEvent.objects.count()
        # L'ancien chemin HTTP sans request_id doit aussi exiger la révision.
        payload = {key: value for key, value in response.context["form"].initial.items() if value is not None}
        payload.pop("request_id", None)
        for action in ("DRAFT", "REJECTED", "VALIDATED"):
            rejected = self.client.post(reverse("reconciliation:review-detail", args=[line.pk]),
                {**payload, "action": action})
            self.assertContains(rejected, "Utilisez Réviser le rapprochement")
            line.refresh_from_db()
            self.assertEqual(line.state, "VALIDATED")
        self.assertEqual(ReviewEvent.objects.count(), before)
        with self.assertRaisesMessage(ValidationError, "Révisez le rapprochement"):
            confirm_individual(line.pk, self.user, **request)
        self.assertEqual(ReviewEvent.objects.count(), before)
        reopened = self.reopen(line)
        self.assertEqual(reopened.state, "DRAFT")
        self.assertEqual(ReviewEvent.objects.count(), before + 1)
        self.assertEqual(first.reviews.get().decision, old)
        self.assertFalse(ControlContribution.objects.filter(control__campaign=current).exists())
        request = self.individual_request(reopened, "100")
        request["values"] = reopened.values
        confirmed = confirm_individual(reopened.pk, self.user, **request)
        self.assertTrue(is_current(confirmed))
        self.assertEqual(confirmed.validation_source, "MANUAL")
        self.assertEqual(ControlContribution.objects.filter(control__campaign=current).count(), 1)
        self.assertEqual(len(self.export_rows(current)), 2)
        self.assertEqual(first.reviews.get().decision, old)

    def test_manual_stale_import_preserves_history_and_excludes_export(self):
        fixture = campaigns.CampaignTests(methodName="test_amount_change_invalidates_and_history_is_not_overwritten")
        fixture.client = self.client
        fixture.user, fixture.project, fixture.folder = self.user, self.project, self.folder
        fixture.test_amount_change_invalidates_and_history_is_not_overwritten()
        line = LineReview.objects.select_related("group", "campaign", "transaction__project").get()
        response = self.client.get(reverse("reconciliation:review-detail", args=[line.pk]))
        # Cet import crée un CARRY_PENDING : le parcours inventaire garde la priorité.
        self.assertEqual(response.status_code, 302)
        self.assertIn("#reexamination", response.url)

    def test_manual_stale_without_pending_preserves_author_and_revision(self):
        line = self.load(amounts=("100",), lot2=True)
        line = confirm_individual(line.pk, self.user, **self.individual_request(line, "100"))
        # Variation de source isolée, sans événement de reprise d'inventaire.
        line.transaction.total_project_charges = "120"
        line.transaction.save(update_fields=["total_project_charges"])
        CampaignReview.objects.filter(campaign=line.campaign, line=line).update(
            comparison="CHANGED", decision=decision_record(line), reasons=["Montant Atlas modifié"])
        response = self.client.get(reverse("reconciliation:review-detail", args=[line.pk]))
        self.assertContains(response, "Réviser la décision précédente")
        self.assertContains(response, "par reviewer")
        self.assertContains(response, "Les données sources ou les preuves")
        self.assertNotContains(response, 'id="individual-review-form"')
        revision = response.context["revision"].initial
        revised = self.client.post(reverse("reconciliation:review-detail", args=[line.pk]),
            {**revision, "action": "REVISE", "comment": "Réexaminer le montant source modifié"})
        self.assertEqual(revised.status_code, 302)
        line.refresh_from_db()
        self.assertEqual(line.state, "DRAFT")

    def test_material_sage_proof_change_is_not_carried_active(self):
        first = self.load_records(self.exact_records(("100",)))
        saved = copy.deepcopy(first.reviews.get().decision)
        current = self.load_records(self.exact_records(("100",), sage_amounts=("120",)))
        line = LineReview.objects.select_related("group", "transaction__project").get()
        self.assertFalse(is_current(line))
        self.assertEqual(len(self.export_rows(current)), 1)
        self.assertFalse(ControlContribution.objects.filter(control__campaign=current).exists())
        self.assertEqual(first.reviews.get().decision, saved)

    def test_active_validation_remains_protected(self):
        line = self.load(amounts=("100",), lot2=True)
        line = confirm_individual(line.pk, self.user, **self.individual_request(line, "100"))
        self.assertTrue(is_current(line))
        self.assertEqual(len(self.export_rows(line.campaign)), 2)
        before = ReviewEvent.objects.count(), ControlContribution.objects.count()
        with self.assertRaisesMessage(ValidationError, "Révisez le rapprochement"):
            confirm_individual(line.pk, self.user, **self.individual_request(line, "100"))
        self.assertEqual(before, (ReviewEvent.objects.count(), ControlContribution.objects.count()))

    def test_sage_owned_elsewhere_cannot_be_reused(self):
        line = self.load(amounts=("100", "100"), lot2=True)
        rows = list(line.campaign.inventory.order_by("pk"))
        entry = line.campaign.sage_inventory.order_by("pk").first()
        link = ManualReconciliation.objects.create(inventory=rows[1], amount="100", actor=self.user)
        ManualAllocation.objects.create(link=link, entry=entry, amount="100")
        request = self.individual_request(line, "100")
        request["manual_refs"] = [entry.entry_ref]
        with self.assertRaisesMessage(ValidationError, "déjà affectée"):
            confirm_individual(line.pk, self.user, **request)
        self.assertFalse(ControlContribution.objects.exists())
        self.assertEqual(ManualAllocation.objects.filter(active=True).count(), 1)
        self.assertFalse(ReviewEvent.objects.exists())

    def test_partly_stale_group_revision_keeps_valid_sibling(self):
        line = self.load(amounts=("50", "60"), lot2=True)
        lines = list(LineReview.objects.select_related("group", "campaign", "transaction__project").order_by("pk"))
        from reconciliation.multiple_review import candidates_for
        refs = list(candidates_for(line))
        for index, item in enumerate(lines):
            item = LineReview.objects.select_related("group", "campaign", "transaction__project").get(pk=item.pk)
            request = self.individual_request(item, ("50", "60")[index])
            request["manual_refs"] = [refs[index]]
            confirm_individual(item.pk, self.user, **request)
        stale, valid = [LineReview.objects.select_related("group", "campaign", "transaction__project").get(pk=i.pk) for i in lines]
        # État d'invalidation AUTO : la décision historique subsiste sans signature courante.
        LineReview.objects.filter(pk=stale.pk).update(source_signature="")
        stale.refresh_from_db()
        CampaignReview.objects.filter(campaign=stale.campaign, line=stale).update(decision=decision_record(stale))
        self.assertFalse(is_current(stale))
        self.assertTrue(is_current(valid))
        valid_history = list(ReviewEvent.objects.filter(line=valid).values())
        valid_contrib = list(ControlContribution.objects.filter(line=valid).values())
        self.assertEqual(len(self.export_rows(line.campaign)), 2)
        self.reopen(stale)
        valid.refresh_from_db()
        self.assertTrue(is_current(valid))
        self.assertEqual(list(ReviewEvent.objects.filter(line=valid).values()), valid_history)
        self.assertEqual(list(ControlContribution.objects.filter(line=valid).values()), valid_contrib)
        self.assertFalse(ControlContribution.objects.filter(line=stale).exists())


class RealCaseTests(TestCase):
    """Parcours HTTP natifs dans la copie locale, jamais de commit."""

    def setUp(self):
        from django.contrib.auth import get_user_model
        self.user = get_user_model().objects.filter(is_superuser=True, is_active=True).first()
        self.assertIsNotNone(self.user)
        self.client.force_login(self.user)

    def check_case(self, key):
        from reconciliation.models import CampaignAction, CampaignInventory
        from reconciliation.multiple_review import candidates_for
        line = LineReview.objects.select_related("group", "campaign", "transaction__project").get(transaction__business_key=key)
        self.assertEqual(line.state, "VALIDATED")
        self.assertFalse(is_current(line))
        history = list(line.campaign_reviews.filter(campaign__is_current=False).values())
        old_events = list(ReviewEvent.objects.filter(line=line).values())
        unrelated = {row["id"]: row for row in ControlContribution.objects.filter(control__campaign=line.campaign).exclude(line=line).values()}
        pending_before = list(CampaignAction.objects.filter(kind="CARRY_PENDING").order_by("pk").values_list("id", flat=True))
        url = reverse("reconciliation:review-detail", args=[line.pk])
        response = self.client.get(url)
        self.assertContains(response, "Réviser la décision précédente")
        self.assertContains(response, "Validation automatique par l'application")
        self.assertContains(response, "invalidée par les contrôles de la campagne courante")
        self.assertNotContains(response, "Les sources ont changé")
        self.assertNotContains(response, "par None")
        self.assertNotContains(response, 'id="individual-review-form"')
        snapshot = CampaignReview.objects.get(campaign=line.campaign, line=line)
        for reason in snapshot.reasons:
            self.assertIn(reason, response.content.decode())
        revision = response.context["revision"].initial
        self.assertEqual(self.client.post(url, {**revision, "action": "REVISE", "comment": ""}).status_code, 200)
        self.assertEqual(self.client.post(url, {**revision, "action": "REVISE",
            "comment": "Recette locale : réexaminer la preuve Sage"}).status_code, 302)
        line.refresh_from_db()
        self.assertEqual(line.state, "DRAFT")
        response = self.client.get(url)
        self.assertContains(response, 'id="individual-review-form"')
        self.assertNotContains(response, 'value="REVISE"')
        entry = next(iter(candidates_for(line).values()))
        payload = {k:v for k,v in response.context["form"].initial.items() if v is not None}
        payload.update(action="VALIDATED", manual_refs=[entry["ref"]],
            comment="Recette locale : pièce, projet, tiers, montant et affectation vérifiés",
            status_mode="SET", status="Comptabilisé", amount_mode="SET", amount=entry["amount"],
            document_mode="SET", document=entry["document"], date_mode="SET", date=entry["date"])
        confirmed = self.client.post(url, payload)
        self.assertEqual(confirmed.status_code, 302,
            confirmed.context["form"].errors.as_json() if confirmed.status_code==200 else "")
        line.refresh_from_db()
        self.assertEqual(line.state, "VALIDATED")
        self.assertEqual(line.validation_source, "MANUAL")
        self.assertTrue(is_current(line))
        self.assertTrue(CampaignReview.objects.get(campaign=line.campaign,line=line).decision["current"])
        self.assertTrue(ControlContribution.objects.filter(control__campaign=line.campaign,line=line).exists())
        from io import BytesIO
        from openpyxl import load_workbook
        exported = self.client.get(reverse("reconciliation:campaign-export", args=[line.campaign_id]),
            {"project": line.transaction.project.code})
        self.assertEqual(exported.status_code, 200)
        book = load_workbook(BytesIO(exported.content), read_only=True)
        self.assertTrue(any(str(line.transaction.source_id) in [str(cell) for cell in row] for row in book.active.values))
        book.close()
        self.assertEqual(list(line.campaign_reviews.filter(campaign__is_current=False).values()), history)
        self.assertEqual(list(ReviewEvent.objects.filter(id__in=[e["id"] for e in old_events]).values()), old_events)
        self.assertEqual({row["id"]: row for row in ControlContribution.objects.filter(control__campaign=line.campaign).exclude(line=line).values()}, unrelated)
        self.assertEqual(list(CampaignAction.objects.filter(kind="CARRY_PENDING").order_by("pk").values_list("id",flat=True)),pending_before)

    def test_atlas_1892991(self):
        self.check_case("20GDH0C171::2026::1892991")

    def test_atlas_1711341(self):
        self.check_case("22SAN0C209::2026::1711341")


if __name__ == "__main__":
    setup_test_environment()
    suite = unittest.defaultTestLoader.loadTestsFromTestCase(RealCaseTests if args.real else ReexamenTests)
    if not args.real:
        from reconciliation.test_intercampaign import IntercampaignTests
        suite.addTest(IntercampaignTests("test_explicit_resolution_and_http_visibility_and_replay"))
        suite.addTest(IntercampaignTests("test_pending_continues_and_cannot_be_bypassed_by_old_actions"))
        suite.addTest(ReviewOperationTests("test_individual_http_contract_persists_correction_and_replays"))
    start = time.monotonic()
    result = unittest.TextTestRunner(verbosity=2).run(suite)
    from django.db.migrations.executor import MigrationExecutor
    # La base synthétique est une copie de schéma sans django_migrations.
    # Vérifier le plan uniquement sur la copie réelle, dont l'historique est présent.
    pending = []
    if args.real:
        executor = MigrationExecutor(connection)
        pending = executor.migration_plan(executor.loader.graph.leaf_nodes())
    output = Path(__file__).resolve().parents[1] / ".work_app/recette-reexamen-p0" / ("real-tests.json" if args.real else "synthetic-tests.json")
    output.parent.mkdir(exist_ok=True)
    output.write_text(json.dumps({"database": connection.settings_dict["NAME"], "tests": result.testsRun,
        "seconds": round(time.monotonic()-start, 2), "failures": [(str(t), e) for t,e in result.failures],
        "errors": [(str(t), e) for t,e in result.errors], "migrations_applied": False,
        "migration_plan_checked": args.real,
        "pending_migrations": [str(m) for m,_ in pending]}, ensure_ascii=False, indent=2), encoding="utf-8")
    sys.exit(not result.wasSuccessful() or bool(pending))
