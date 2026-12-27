"""Complétion des clés résiduelles et préservation des preuves déjà publiées."""

from unittest.mock import patch

from django.db import transaction
from django.test import TestCase
from reconciliation_contract import entry_from_sage
from reconciliation_contract.sage_inventory import CAPABILITY, exclusion_policy, inventory_record

from imports_app.metrics import import_metrics
from .global_control import campaign_controls, initialize_controls, residual_control_keys
from .models import Campaign, CampaignInventory
from .sage_import import insert_sage_batch


class GlobalControlInitializationTests(TestCase):
    def setUp(self):
        self.campaign = Campaign.objects.create(
            name="Résiduels", scope="test", fiscal_year=2026,
            metadata={"capabilities": [CAPABILITY], "amount_field": "total_sage_charges",
                      "tolerance": "0.01", "sage_exclusions": exclusion_policy()},
        )

    def seed(self, size, start=0):
        records = [inventory_record(entry_from_sage({
            "Projet": "P", "Numéro pièce": f"FAC{number}", "Date comptable": "2026-01-01",
            "Journal": "ACH", "N° de ligne comptable": "1", "N° de ligne Analytique": "1",
            "Charges (Dépenses)": "100", "Devise": "EUR",
        }), exclusion_policy()) for number in range(start, start + size)]
        insert_sage_batch(self.campaign, records)

    def snapshot(self):
        return list(self.campaign.global_controls.order_by("key").values())

    def test_second_pass_completes_batches_without_overwriting_existing_proofs(self):
        self.seed(1)
        initialize_controls(self.campaign)
        self.campaign.global_controls.update(current_data={"audit": "préservé"}, current_version=7)
        original = self.snapshot()[0]
        # More than one read batch and one write batch, plus a partial last batch.
        self.seed(503, start=1)
        expected = {data["key"]: data for data in campaign_controls(self.campaign)}
        with import_metrics("residual-test") as metrics:
            initialize_controls(self.campaign)
        actual = {row["key"]: row for row in self.snapshot()}
        self.assertEqual(len(actual), 504)
        self.assertEqual(actual[original["key"]], original)
        for key in actual.keys() - {original["key"]}:
            self.assertEqual(actual[key]["data"], expected[key])
        self.assertEqual(metrics.counters["global_control_written"], 503)
        self.assertEqual(metrics.counters["global_control_batches"], 6)
        for name in ("key_selection", "source_reads", "ods_aggregations", "contribution_reads",
                     "business_inputs", "calculation", "writes", "incomplete_counts"):
            self.assertIn("global_control_" + name, metrics.phases)
        before = self.snapshot()
        initialize_controls(self.campaign)
        self.assertEqual(self.snapshot(), before)

    def test_other_campaign_control_does_not_exclude_same_source_key(self):
        self.seed(2)
        initialize_controls(self.campaign)
        other = Campaign.objects.create(name="Autre", scope="test", metadata=self.campaign.metadata)
        row = self.campaign.sage_inventory.first()
        row.pk = None
        row.campaign = other
        row.save()
        initialize_controls(other)
        self.assertEqual(other.global_controls.get().key, row.control_key)

    def test_union_filters_absent_and_non_accounted_atlas_and_deduplicates(self):
        self.seed(2)
        sage_keys = list(self.campaign.sage_inventory.values_list("control_key", flat=True))
        for number, (key, present, status) in enumerate((
            (sage_keys[0], True, "Comptabilisé"),
            ("atlas-only", True, "Comptabilisé"),
            ("atlas-only", True, "Comptabilisé"),
            ("absent", False, "Comptabilisé"),
            ("sent", True, "Envoyé SAGE"),
            ("", True, "Comptabilisé"),
        )):
            CampaignInventory.objects.create(
                campaign=self.campaign, business_key=str(number), source_id=str(number),
                project_code="P", fiscal_year=2026, control_key=key, present=present,
                data={"bap_status": status},
            )
        self.assertEqual(list(residual_control_keys(self.campaign)), sorted([*sage_keys, "atlas-only", ""]))
        self.campaign.global_controls.create(key="", project_code="P", state="EXACT", data={})
        self.campaign.global_controls.create(key=sage_keys[0], project_code="P", state="EXACT", data={})
        self.assertEqual(list(residual_control_keys(self.campaign)), sorted([sage_keys[1], "atlas-only"]))

    def test_failure_after_writes_rolls_back_and_retry_keeps_signatures(self):
        self.seed(3)
        expected = {data["key"]: data for data in campaign_controls(self.campaign)}
        from .global_control import _write_controls

        def interrupted(*args):
            _write_controls(*args)
            raise RuntimeError("Interruption après écriture")

        with self.assertRaises(RuntimeError), transaction.atomic():
            with patch("reconciliation.global_control._write_controls", side_effect=interrupted):
                initialize_controls(self.campaign)
        self.assertFalse(self.campaign.global_controls.exists())
        initialize_controls(self.campaign)
        self.assertEqual({row.key: row.data for row in self.campaign.global_controls.all()}, expected)

    def test_generator_leaves_no_metrics_phase_open_during_consumer_work(self):
        self.seed(2)
        with import_metrics("generator-test") as metrics:
            for _ in campaign_controls(self.campaign):
                self.assertEqual(metrics.phase_stack, [])
