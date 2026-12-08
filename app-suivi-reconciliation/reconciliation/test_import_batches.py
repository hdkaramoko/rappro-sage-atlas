"""Bounded publication SQL, duplicate rejection and legacy identity compatibility."""

from unittest.mock import patch

from django.core.exceptions import ValidationError
from django.db import connection
from django.test import TestCase
from django.test.utils import CaptureQueriesContext
from imports_app.services import build_business_key
from projects.models import Project

from . import test_campaigns as fixtures
from .models import Campaign, ReconciliationTransaction


class ImportBatchTests(TestCase):
    setUp = fixtures.CampaignTests.setUp
    bundle = fixtures.CampaignTests.bundle
    load = fixtures.CampaignTests.load
    validate = fixtures.CampaignTests.validate

    def test_renewal_reads_prior_decisions_by_batch_and_keeps_manual_priority(self):
        rows = [fixtures.atlas(str(i)) for i in range(7)]
        proposals = [fixtures.proposal([row], key=f"g{i}") for i, row in enumerate(rows)]
        self.load(inventory=rows, proposals=proposals)
        line = Campaign.objects.get(is_current=True).reviews.order_by("pk").first().line
        self.validate(line=line)
        with (
            patch("reconciliation.campaigns.BATCH_SIZE", 3),
            CaptureQueriesContext(connection) as queries,
        ):
            campaign = self.load(inventory=rows, proposals=proposals)
        prior_reads = [
            q
            for q in queries
            if 'FROM "reconciliation_campaignreview"' in q["sql"] and '"line_id" IN' in q["sql"]
        ]
        # Budget des lots de publication et du report métier v3, sans N+1.
        self.assertLessEqual(len(prior_reads), 7)
        carried = campaign.reviews.get(line=line)
        self.assertEqual(carried.comparison, "CARRIED")
        self.assertEqual(carried.decision["validation_source"], "MANUAL")

    def test_duplicates_between_publication_batches_rollback_bulk_source_rows(self):
        for duplicate in ("group", "line"):
            with self.subTest(duplicate=duplicate):
                rows = [fixtures.atlas(str(i)) for i in range(5)]
                proposals = [fixtures.proposal([row], key=f"g{i}") for i, row in enumerate(rows)]
                if duplicate == "group":
                    proposals[-1]["key"] = proposals[0]["key"]
                else:
                    proposals[-1]["atlas"] = proposals[0]["atlas"]
                with (
                    patch("reconciliation.campaigns.BATCH_SIZE", 2),
                    self.assertRaises(ValidationError),
                ):
                    self.load(inventory=rows, proposals=proposals)
                self.assertFalse(Campaign.objects.exists())
                self.assertFalse(ReconciliationTransaction.objects.exists())

    def test_legacy_business_key_fallback_preserves_corrections(self):
        project = Project.objects.get(code="P")
        item = ReconciliationTransaction.objects.create(
            project=project,
            business_key=build_business_key("P", "A", 2026),
            reference="legacy",
            correction_active=True,
            correction_bap_status="Comptabilisé",
        )
        self.load()
        item.refresh_from_db()
        self.assertEqual(ReconciliationTransaction.objects.count(), 1)
        self.assertEqual((item.source_id, item.fiscal_year), ("A", 2026))
        self.assertTrue(item.correction_active)
        self.assertEqual(item.correction_bap_status, "Comptabilisé")

    def test_canonical_identity_with_legacy_business_key_is_not_recreated(self):
        project = Project.objects.get(code="P")
        item = ReconciliationTransaction.objects.create(
            project=project,
            business_key="old-key",
            source_id="A",
            fiscal_year=2026,
            reference="legacy",
        )
        self.load()
        item.refresh_from_db()
        self.assertEqual(ReconciliationTransaction.objects.count(), 1)
        self.assertEqual(item.business_key, "old-key")

    def test_prior_manual_decision_survives_business_key_fallback(self):
        first = self.load()
        line = first.reviews.get().line
        self.validate(line=line)
        # A legacy row is found via business_key rather than the canonical tuple.
        ReconciliationTransaction.objects.filter(pk=line.transaction_id).update(
            source_id=None, fiscal_year=None
        )
        renewed = self.load()
        frozen = renewed.reviews.get()
        self.assertEqual(frozen.comparison, "CARRIED")
        self.assertEqual(frozen.decision["validation_source"], "MANUAL")

    def test_automatic_precheck_does_not_reload_campaign_metadata_for_each_line(self):
        from .auto_validation import automatic_blockers

        campaign = self.load()
        expected = automatic_blockers(campaign)
        campaign.metadata["padding"] = "x" * 270_000
        campaign.save(update_fields=["metadata"])
        with CaptureQueriesContext(connection) as queries:
            self.assertEqual(automatic_blockers(campaign), expected)
        joins = [q for q in queries if 'JOIN "reconciliation_campaign"' in q["sql"]]
        self.assertEqual(joins, [])

    def test_global_controls_reuse_immutable_project_quality_between_batches(self):
        from reconciliation_contract import entry_from_sage
        from reconciliation_contract.sage_inventory import (
            CAPABILITY,
            exclusion_policy,
            inventory_record,
        )

        from .global_control import campaign_controls
        from .sage_import import insert_sage_batch

        policy = exclusion_policy()
        campaign = Campaign.objects.create(
            name="Scopes",
            scope="test",
            fiscal_year=2026,
            metadata={
                "capabilities": [CAPABILITY],
                "schema_version": 3,
                "amount_field": "total_sage_charges",
                "tolerance": "0.01",
                "sage_exclusions": policy,
            },
        )
        records = []
        for number in range(201):
            raw = {
                "Projet": "P",
                "Numéro pièce": f"D{number}",
                "Date comptable": "2026-01-01",
                "Journal": "ACH",
                "N° de ligne comptable": "1",
                "N° de ligne Analytique": "1",
                "Charges (Dépenses)": "100",
                "Devise": "EUR",
            }
            records.append(inventory_record(entry_from_sage(raw), policy))
        insert_sage_batch(campaign, records)
        with CaptureQueriesContext(connection) as queries:
            controls = list(campaign_controls(campaign))
        self.assertEqual(len(controls), 201)
        quality_reads = [
            q for q in queries if '"fiscal_year" IS NULL' in q["sql"] and '"document"' in q["sql"]
        ]
        self.assertEqual(len(quality_reads), 1)
        self.assertTrue(
            all(
                "Identités Sage incomplètes dans le projet" not in item["reasons"]
                for item in controls
            )
        )
        incomplete = {**raw, "Numéro pièce": "", "N° de ligne comptable": "missing"}
        insert_sage_batch(campaign, [inventory_record(entry_from_sage(incomplete), policy)])
        # A new read scope must see the new source state; no cache survives it.
        updated = list(campaign_controls(campaign))
        self.assertEqual(len(updated), 202)
        self.assertTrue(
            all("Identités Sage incomplètes dans le projet" in item["reasons"] for item in updated)
        )

    def test_business_calculation_keeps_amounts_without_reloading_large_header(self):
        from collections import defaultdict
        from decimal import Decimal

        from .business_calculation import business_inputs
        from .models import AtlasAdjustment

        campaign = self.load()
        campaign.metadata.update(amount_field="total_sage_charges", padding="x" * 270_000)
        campaign.save(update_fields=["metadata"])
        inventory = campaign.inventory.get()
        AtlasAdjustment.objects.create(inventory=inventory, reason="AMOUNT", amount="70")
        sources = {inventory.control_key: [inventory.data]}
        with CaptureQueriesContext(connection) as queries:
            business_inputs(campaign, [inventory.control_key], sources, defaultdict(list), [], {})
        self.assertEqual(
            Decimal(sources[inventory.control_key][0]["total_sage_charges"]), Decimal("70")
        )
        self.assertFalse(any('"metadata"' in q["sql"] for q in queries))
        inventory.refresh_from_db()
        self.assertIsNone(inventory.data["total_sage_charges"])
