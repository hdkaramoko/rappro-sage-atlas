"""Publication identities remain unique across batches, rollback and races."""

from django.core.exceptions import ValidationError
from django.db import IntegrityError, transaction
from django.test import TestCase

from .models import ImportIdentity, MatchingJob
from .resumable import PersistentSet, identity


class PersistentSetTests(TestCase):
    def setUp(self):
        self.job = MatchingJob.objects.create()

    def test_duplicates_are_visible_in_pending_and_previous_batches(self):
        seen = PersistentSet(self.job, "publish_lines")
        seen.prepare(["A", "B"])
        self.assertNotIn("A", seen)
        seen.add("A")
        self.assertIn("A", seen)
        with self.assertRaises(ValidationError):
            seen.add("A")
        seen.prepare(["A", "C"])
        self.assertIn("A", seen)
        self.assertNotIn("C", seen)
        seen.add("C")
        self.assertEqual(len(seen), 2)
        self.assertEqual(ImportIdentity.objects.filter(job=self.job).count(), 2)

    def test_database_unique_constraint_still_rejects_a_concurrent_insert(self):
        seen = PersistentSet(self.job, "publish_lines")
        seen.prepare(["A"])
        seen.add("A")
        ImportIdentity.objects.create(job=self.job, section="publish_lines", key=identity("A"))
        with self.assertRaises(IntegrityError), transaction.atomic():
            seen.flush()

    def test_flushed_identities_rollback_with_publication(self):
        with self.assertRaises(RuntimeError), transaction.atomic():
            seen = PersistentSet(self.job, "publish_groups")
            seen.prepare(["group"])
            seen.add("group")
            seen.flush()
            raise RuntimeError("Interrupted publication")
        resumed = PersistentSet(self.job, "publish_groups")
        resumed.prepare(["group"])
        self.assertNotIn("group", resumed)
        self.assertEqual(len(resumed), 0)
