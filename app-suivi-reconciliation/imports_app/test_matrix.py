"""Priority snapshots survive real batch commits and failed publications."""

from unittest.mock import patch

from django.test import TransactionTestCase
from reconciliation_contract.matrix import POLICY

from reconciliation.models import Campaign

from . import test_resumable as fixtures


class MatrixResumableTests(TransactionTestCase):
    setUp = fixtures.ResumableImportTests.setUp
    job = fixtures.ResumableImportTests.job
    execute = fixtures.ResumableImportTests.execute

    def records(self, codes=("P",)):
        rows = fixtures.ResumableImportTests.records(self, 5)
        rows[0].update(matrix_policy=POLICY, matrix_projects=list(codes))
        return rows

    def test_interruption_publication_failure_resume_and_idempotent_list(self):
        first, source = self.job(self.records())
        self.execute(first, source)
        a = Campaign.objects.get(is_current=True)
        job, path = self.job(self.records(("Q",)))

        def verify_active_then_crash(*args, **kwargs):
            self.assertEqual(Campaign.objects.get(is_current=True).pk, a.pk)
            self.assertEqual(list(a.matrix_projects.values_list("project_code", flat=True)), ["P"])
            raise fixtures.KilledWorker()

        with self.assertRaises(fixtures.KilledWorker):
            self.execute(job, path, verify_active_then_crash)
        job.refresh_from_db()
        b = Campaign.all_objects.get(job=job)
        self.assertFalse(b.published)
        self.assertEqual(list(b.matrix_projects.values_list("project_code", flat=True)), ["Q"])
        with patch(
            "reconciliation.accounting.prepare_campaign", side_effect=RuntimeError("publication")
        ):
            with self.assertRaisesRegex(RuntimeError, "publication"):
                self.execute(job, path)
        self.assertEqual(Campaign.objects.get(is_current=True).pk, a.pk)
        self.assertEqual(list(a.matrix_projects.values_list("project_code", flat=True)), ["P"])
        job.refresh_from_db()
        self.execute(job, path)
        self.assertEqual(Campaign.objects.get(is_current=True).pk, b.pk)
        self.assertEqual(b.matrix_projects.count(), 1)

    def test_abandoned_candidate_never_replaces_active_list(self):
        from django.utils import timezone

        from .cancellation import ImportCancelled
        from .models import MatchingJob
        from .resumable import PUBLICATION_PHASE

        a_job, a_path = self.job(self.records())
        self.execute(a_job, a_path)
        a = Campaign.objects.get(is_current=True)
        job, path = self.job(self.records(("Q",)))

        def abandon(phase, *args, **kwargs):
            if phase == PUBLICATION_PHASE:
                MatchingJob.objects.filter(pk=job.pk).update(cancel_requested_at=timezone.now())

        with self.assertRaises(ImportCancelled):
            self.execute(job, path, abandon)
        self.assertEqual(Campaign.objects.get(is_current=True).pk, a.pk)
        self.assertEqual(list(a.matrix_projects.values_list("project_code", flat=True)), ["P"])
