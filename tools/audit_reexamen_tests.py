"""Recette ciblée PostgreSQL, schéma copié : aucune migration, rollback des cas."""
import copy
import json
import sys
import time
import unittest
from pathlib import Path

from simulation_preprod import setup

setup()
from django.db import connection

connection.close()
connection.settings_dict["NAME"] = "audit_reexamen_tests"
assert connection.settings_dict["HOST"] in ("127.0.0.1", "localhost")
assert str(connection.settings_dict["PORT"]) == "55453"
assert connection.settings_dict["NAME"] == "audit_reexamen_tests"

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
        self.assertNotIn('value="REVISE"', response.content.decode())
        self.assertIn('id="individual-review-form"', response.content.decode())
        self.assertEqual(len(self.export_rows(current)), 1)
        request = self.individual_request(line, "100")
        before = ReviewEvent.objects.count()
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


if __name__ == "__main__":
    setup_test_environment()
    suite = unittest.defaultTestLoader.loadTestsFromTestCase(ReexamenTests)
    suite.addTest(campaigns.CampaignTests("test_reordered_evidence_and_candidate_ids_do_not_invalidate"))
    suite.addTest(campaigns.CampaignTests("test_group_member_change_preserves_unchanged_individual_decision"))
    start = time.monotonic()
    result = unittest.TextTestRunner(verbosity=2).run(suite)
    output = Path(__file__).resolve().parents[1] / ".work_app/audit-reexamen-23122026/tests.json"
    output.write_text(json.dumps({"database": connection.settings_dict["NAME"], "tests": result.testsRun,
        "seconds": round(time.monotonic()-start, 2), "failures": [(str(t), e) for t,e in result.failures],
        "errors": [(str(t), e) for t,e in result.errors], "migrations": False}, ensure_ascii=False, indent=2), encoding="utf-8")
    sys.exit(not result.wasSuccessful())
