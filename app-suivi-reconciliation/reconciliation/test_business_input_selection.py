"""Équivalence de la sélection par identifiants, y compris les liens indirects."""

from unittest.mock import patch

from django.db.models import Q
from django.test import TestCase
from reconciliation_contract import entry_from_sage
from reconciliation_contract.sage_inventory import CAPABILITY, exclusion_policy, inventory_record

from .business_calculation import business_inventories
from .campaigns import insert_inventory
from .global_control import campaign_controls
from .models import AtlasAdjustment, Campaign, CampaignInventory, CampaignSageEntry, ManualAllocation, ManualReconciliation
from .sage_import import insert_sage_batch
from .test_import_lot1 import source


def original_inventories(campaign, keys, business_keys):
    return CampaignInventory.objects.filter(campaign=campaign, present=True).filter(
        Q(control_key__in=keys) | Q(business_key__in=business_keys) |
        Q(inventory_match__allocations__active=True,
          inventory_match__allocations__entry__control_key__in=keys)
    ).distinct().select_related("adjustment", "inventory_match")


class BusinessInputSelectionTests(TestCase):
    def setUp(self):
        self.campaign = Campaign.objects.create(name="Sélection métier", scope="test", fiscal_year=2026,
            metadata={"schema_version": 3, "capabilities": [CAPABILITY], "amount_field": "total_sage_charges",
                      "tolerance": "0.01", "sage_exclusions": exclusion_policy()})

    def inventory(self, identifier, **changes):
        return CampaignInventory.objects.create(campaign=self.campaign, business_key=identifier,
            source_id=identifier, project_code="P", fiscal_year=2026, control_key="unselected", **changes)

    def entry(self, identifier, **changes):
        return CampaignSageEntry.objects.create(campaign=self.campaign, record_id=identifier,
            entry_ref=identifier, project_code="P", fiscal_year=2026, document="FAC", control_key="target",
            amount=100, data={}, **changes)

    def test_same_candidates_with_overlapping_branches_and_logical_cancellations(self):
        direct = self.inventory("direct")
        direct.control_key = "target"
        direct.save()
        by_business = self.inventory("business")
        indirect = self.inventory("indirect")
        inactive_allocation = self.inventory("inactive-allocation")
        inactive_link = self.inventory("inactive-link")
        absent = self.inventory("absent", present=False)
        other = Campaign.objects.create(name="Autre", scope="test")
        foreign_inventory = CampaignInventory.objects.create(campaign=other, business_key="other",
            project_code="P", fiscal_year=2026, source_id="other", control_key="target")
        entries = [self.entry(str(i)) for i in range(3)]
        for inventory in (direct, indirect, inactive_allocation, inactive_link, absent, foreign_inventory):
            link = ManualReconciliation.objects.create(inventory=inventory, amount=100,
                active=inventory != inactive_link)
            for entry in entries[:2]:
                ManualAllocation.objects.create(link=link, entry=entry, amount=50,
                    active=inventory != inactive_allocation)
        # La sélection historique ne filtre pas la campagne de l'écriture liée.
        cross = self.inventory("cross")
        entries[2].campaign = other
        entries[2].save()
        link = ManualReconciliation.objects.create(inventory=cross, amount=100)
        ManualAllocation.objects.create(link=link, entry=entries[2], amount=100)
        business = [by_business.business_key, direct.business_key, absent.business_key]
        expected = [direct.pk, by_business.pk, indirect.pk, inactive_link.pk, cross.pk]
        self.assertCountEqual(list(business_inventories(self.campaign, ["target"], business).values_list("pk", flat=True)), expected)
        self.assertEqual(
            sorted(business_inventories(self.campaign, ["target"], business).values_list("pk", flat=True)),
            sorted(original_inventories(self.campaign, ["target"], business).values_list("pk", flat=True)),
        )
        self.assertEqual(list(business_inventories(self.campaign, [], [by_business.business_key])), [by_business])
        self.assertEqual(list(business_inventories(self.campaign, [], [])), [])

    def test_corrections_duplicates_and_manual_links_keep_full_results_and_signatures(self):
        records = [inventory_record(entry_from_sage({
            "Projet": "P", "Numéro pièce": f"FAC{i}", "Date comptable": "2026-01-01",
            "Journal": "ACH", "N° de ligne comptable": "1", "N° de ligne Analytique": "1",
            "Charges (Dépenses)": "100", "Devise": "EUR",
        }), exclusion_policy()) for i in range(3)]
        insert_sage_batch(self.campaign, records)
        insert_inventory(self.campaign, [source(str(i), sage_document_number="FAC0") for i in range(4)])
        inventories = list(self.campaign.inventory.order_by("pk"))
        AtlasAdjustment.objects.create(inventory=inventories[0], reason="AMOUNT", amount=90)
        AtlasAdjustment.objects.create(inventory=inventories[1], reason="DUPLICATE")
        entry = self.campaign.sage_inventory.get(document="FAC1")
        link = ManualReconciliation.objects.create(inventory=inventories[2], amount=100)
        ManualAllocation.objects.create(link=link, entry=entry, amount=100)
        with patch("reconciliation.business_calculation.business_inventories", side_effect=original_inventories):
            before = list(campaign_controls(self.campaign))
        after = list(campaign_controls(self.campaign))
        self.assertEqual(after, before)
        self.assertTrue(any(row.get("business_provenance") for row in after))
