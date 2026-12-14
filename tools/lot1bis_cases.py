"""Témoins synthétiques additionnels ; aucun test existant modifié."""

from decimal import Decimal
from uuid import uuid4

from django.core.exceptions import ValidationError
from django.test import TestCase
from django.urls import reverse
from reconciliation.business import confirm_inventory_link
from reconciliation.global_control import initialize_controls
from reconciliation.models import ManualAllocation
from reconciliation.partial_allocation import entry_balances
from reconciliation.test_collective_validation import CollectiveTests
from reconciliation.test_odg import OdgTests
from reconciliation.test_partial_allocation import PartialFixture


class CapacityWitnesses(TestCase):
    setUp = OdgTests.setUp
    source = OdgTests.source
    entry = OdgTests.entry
    activate = OdgTests.activate

    def test_exact_60_40_then_real_excess_1(self):
        rows = [self.source(identifier, amount, document='ODS-' + identifier)
                for identifier, amount in [('W60', '60'), ('W40', '40'), ('W1', '1')]]
        for row in rows:
            row.data = {**row.data, 'bap_status': 'Envoyé SAGE'}
            row.save(update_fields=['data'])
        entry = self.entry(document='ODS-TARGET')
        initialize_controls(self.campaign)
        for row, amount in zip(rows[:2], ['60', '40'], strict=True):
            confirm_inventory_link(row.pk, self.user, entry_ids=[entry.pk], amounts={str(entry.pk): amount},
                                   comment='Témoin synthétique', expected_version=0)
        self.assertEqual(entry_balances(rows[2], [entry])[entry.pk], Decimal(0))
        with self.assertRaisesMessage(ValidationError, 'déjà affectée'):
            confirm_inventory_link(rows[2].pk, self.user, entry_ids=[entry.pk], amounts={str(entry.pk): '1'},
                                   comment='Dépassement réel', expected_version=0)
        self.assertEqual(sum(ManualAllocation.objects.filter(active=True).values_list('amount', flat=True)), Decimal(100))

    def test_odg_replacement_reachable_over_http(self):
        row, entry = self.source(), self.entry()
        self.activate()
        self.client.force_login(self.user)
        response = self.client.post(reverse('reconciliation:inventory-detail', args=[row.pk]), {
            'action': 'confirm', 'version': 0, 'entries': [entry.pk],
            'replace_existing': 'on', 'comment': 'Remplacement explicite témoin',
            'request_id': str(uuid4()),
        })
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, 'capacité de la pièce dépassée')
        self.assertFalse(ManualAllocation.objects.filter(active=True).exists())


class DraftWitnesses(PartialFixture, TestCase):
    def transitions(self):
        from reconciliation.models import LineReview
        from reconciliation.review import decide, signature
        for state in ('DRAFT', 'REJECTED'):
            line = LineReview.objects.select_related('transaction__project', 'group', 'campaign').get(
                transaction__source_id='1762615')
            decide(line.pk, self.user, state=state, values={name: {'mode': 'KEEP'}
                for name in ('amount', 'status', 'document', 'date')}, comment='Témoin ' + state,
                expected_version=line.version, expected_group_version=line.group.version,
                expected_source=signature(line), acknowledge=True)
        self.assertFalse(ManualAllocation.objects.filter(active=True).exists())

    def test_draft_refusal_then_validation_available(self):
        self.transitions()
        row, entry = self.inventory(), self.entry()
        self.assertEqual(entry_balances(row, [entry])[entry.pk], Decimal(1575))
        self.confirm(replace_existing=True)
        self.assertEqual(ManualAllocation.objects.get(active=True).amount, Decimal(630))

    def test_draft_refusal_then_validation_consumed_elsewhere(self):
        from reconciliation.models import CampaignInventory
        self.transitions()
        row, entry = self.inventory(), self.entry()
        other = CampaignInventory.objects.create(campaign=self.campaign, business_key='W-CONSUMER',
            project_code=row.project_code, source_id='W-CONSUMER', fiscal_year=row.fiscal_year,
            control_key=row.control_key, data={**row.data, 'source_id': 'W-CONSUMER',
                'total_sage_charges': '1575', 'total_project_charges': '1575'})
        confirm_inventory_link(other.pk, self.user, entry_ids=[entry.pk], comment='Consommation témoin', expected_version=0)
        self.assertEqual(entry_balances(row, [entry])[entry.pk], Decimal(0))
        with self.assertRaisesMessage(ValidationError, 'déjà affectée'):
            self.confirm(replace_existing=True)


class NextCampaignWitnesses(PartialFixture, TestCase):
    def test_partial_allocations_survive_third_campaign(self):
        self.confirm()
        self.confirm('1762614', '945')
        for _ in range(2):
            self.campaign = self.load()
            self.assertEqual(self.campaign.reviews.filter(comparison='CARRIED').count(), 2)
            self.assertEqual(sorted(ManualAllocation.objects.filter(active=True,
                entry__campaign=self.campaign).values_list('amount', flat=True)), [Decimal(630), Decimal(945)])
            self.assertTrue(all(row.decision['current'] for row in self.campaign.reviews.all()))


class CollectiveContinuationWitnesses(TestCase):
    setUp = CollectiveTests.setUp
    bundle = CollectiveTests.bundle
    records = CollectiveTests.records
    load_records = CollectiveTests.load_records
    assert_validated = CollectiveTests.assert_validated

    def test_collective_validations_survive_third_campaign(self):
        for _ in range(3):
            self.load_records(self.records())
            self.assert_validated()
