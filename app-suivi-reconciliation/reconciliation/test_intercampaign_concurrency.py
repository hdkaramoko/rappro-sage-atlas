"""Résolution et publication : exclusion réelle et rejeu sous PostgreSQL."""

import json
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from threading import Barrier, Event
from unittest import skipUnless

from django.core.exceptions import ValidationError
from django.db import connection, connections, transaction
from django.test import TransactionTestCase

from accounts.models import User
from imports_app.resumable import publication_lock

from . import test_intercampaign as fixtures
from .models import Campaign, CampaignAction
from .reexamination_resolution import resolve_reexamination
from .review_import import import_bundle
from .test_sage_inventory import sign_records


@skipUnless(connection.vendor == "postgresql", "Verrous de publication PostgreSQL requis")
class ConcurrentIntercampaignTests(TransactionTestCase):
    setUp = fixtures.IntercampaignTests.setUp
    bundle = fixtures.IntercampaignTests.bundle
    load = fixtures.IntercampaignTests.load
    individual_request = fixtures.IntercampaignTests.individual_request
    validated = fixtures.IntercampaignTests.validated
    next_campaign = fixtures.IntercampaignTests.next_campaign
    changed_atlas = fixtures.IntercampaignTests.changed_atlas
    resolution = fixtures.IntercampaignTests.resolution

    def test_double_resolution_is_idempotent(self):
        inventory = self.changed_atlas()
        request = self.resolution(inventory)
        barrier = Barrier(2)

        def resolve():
            connections.close_all()
            try:
                actor = User.objects.get(pk=self.user.pk)
                barrier.wait(timeout=10)
                return resolve_reexamination(inventory.pk, actor, **request).pk
            finally:
                connections.close_all()

        with ThreadPoolExecutor(max_workers=2) as pool:
            results = [pool.submit(resolve) for _ in range(2)]
            self.assertEqual([f.result(timeout=30) for f in results], [inventory.pk, inventory.pk])
        self.assertEqual(
            CampaignAction.objects.filter(inventory=inventory, kind="CARRY_RESOLVED").count(), 1
        )

    def test_publication_prevents_obsolete_resolution(self):
        inventory = self.changed_atlas()
        request = self.resolution(inventory)
        path = Path(self.folder.name) / "campaign.jsonl"
        records = [json.loads(row) for row in path.read_text(encoding="utf-8").splitlines()]
        records[0]["name"] += " publication concurrente"
        sign_records(records)
        path.write_text("\n".join(json.dumps(row) for row in records), encoding="utf-8")
        publishing, resolving = Event(), Event()

        def publish():
            connections.close_all()
            try:
                with transaction.atomic(), publication_lock():
                    publishing.set()
                    if not resolving.wait(timeout=10):
                        raise RuntimeError("Résolution non démarrée")
                    import_bundle(path)
            finally:
                connections.close_all()

        def resolve():
            connections.close_all()
            try:
                actor = User.objects.get(pk=self.user.pk)
                if not publishing.wait(timeout=10):
                    raise RuntimeError("Publication non démarrée")
                resolving.set()
                with self.assertRaises(ValidationError):
                    resolve_reexamination(inventory.pk, actor, **request)
            finally:
                connections.close_all()

        with ThreadPoolExecutor(max_workers=2) as pool:
            futures = [pool.submit(publish), pool.submit(resolve)]
            for future in futures:
                future.result(timeout=30)
        self.assertFalse(
            CampaignAction.objects.filter(inventory=inventory, kind="CARRY_RESOLVED").exists()
        )
        self.assertFalse(Campaign.objects.get(pk=inventory.campaign_id).is_current)
