"""Assertions supplémentaires limitées aux risques introduits par le lot 1 ter."""

import ast
import copy
import json
import os
import subprocess
from decimal import Decimal
from pathlib import Path
from unittest.mock import patch
from uuid import uuid4

from accounts.models import User
from django.apps import apps
from django.core.exceptions import ValidationError
from django.test import TestCase
from django.urls import reverse
from reconciliation.models import (
    Campaign,
    CampaignAction,
    CampaignGlobalControl,
    CampaignReview,
    CampaignSageEntry,
    LineReview,
    ManualAllocation,
    ManualReconciliation,
    ReviewEvent,
)
from reconciliation.partial_allocation import entry_balances
from reconciliation.review import is_current
from reconciliation.test_partial_allocation import (
    PartialAllocationTests,
    PartialFixture,
)

from reconciliation import business, intercampaign
from tools import lot1bis_cases as witnesses


def snapshot():
    return {m._meta.label: list(getattr(m, 'all_objects', m._default_manager).order_by('pk').values())
            for m in apps.get_models() if m._meta.app_label == 'reconciliation'}


class OdgSafety(TestCase):
    setUp = witnesses.CapacityWitnesses.setUp
    source = witnesses.CapacityWitnesses.source
    entry = witnesses.CapacityWitnesses.entry
    activate = witnesses.CapacityWitnesses.activate

    def test_explicit_http_replacement_100_and_multiline_group(self):
        row = self.source()
        entries = [self.entry('1', '60'), self.entry('2', '40')]
        self.assertEqual(self.activate()['matched'], 1)
        self.client.force_login(self.user)
        response = self.client.post(reverse('reconciliation:inventory-detail', args=[row.pk]), {
            'action': 'confirm', 'version': 0, 'entries': [e.pk for e in entries],
            'replace_existing': 'on', 'comment': 'Remplacement explicite témoin', 'request_id': str(uuid4()),
        })
        self.assertEqual(response.status_code, 302)
        parts = list(ManualAllocation.objects.filter(active=True).order_by('amount').values_list('amount', flat=True))
        self.assertEqual(parts, [Decimal(40), Decimal(60)])
        entry = CampaignSageEntry.objects.get(pk=entries[0].pk)
        control = self.campaign.global_controls.get(key=entry.control_key)
        data = control.current_data or control.data
        self.assertEqual((Decimal(data['sage_total']), Decimal(data['accounted_total']),
                          Decimal(data['confirmed_sent_total'])), (Decimal(100), Decimal(100), Decimal(0)))
        self.assertEqual(data['state'], 'EQUILIBRE')

    def test_60_40_then_1_refusal_preserves_all_objects(self):
        original = witnesses.confirm_inventory_link
        other = User.objects.create_user('capacity-other', is_staff=True)

        def checked(*args, **kwargs):
            if list((kwargs.get('amounts') or {}).values()) == ['40']:
                # La seconde part appartient à un autre utilisateur ; elle ne
                # doit pas disparaître du contrôle de capacité du premier.
                return original(args[0], other, **kwargs)
            if list((kwargs.get('amounts') or {}).values()) != ['1']:
                return original(*args, **kwargs)
            before = snapshot()
            try:
                return original(*args, **kwargs)
            except ValidationError:
                self.assertEqual(snapshot(), before)
                # Le témoin historique vérifie aussi le refus et son message.
                raise

        with patch.object(witnesses, 'confirm_inventory_link', side_effect=checked):
            witnesses.CapacityWitnesses.test_exact_60_40_then_real_excess_1(self)
        self.assertEqual(set(ManualAllocation.objects.filter(active=True)
                             .values_list('link__actor_id', flat=True)), {self.user.pk, other.pk})

    def test_required_targets_missing_or_ambiguous_roll_back(self):
        row, entry = self.source(), self.entry()
        self.activate()
        other = Campaign.objects.create(name='Autre campagne témoin', scope='test', is_current=False)
        finish = business._finish
        for fault in ('scope', 'missing', 'ambiguous'):
            with self.subTest(fault=fault):
                before = snapshot()

                def corrupt(*args, fault=fault, **kwargs):
                    result = finish(*args, **kwargs)
                    target = CampaignSageEntry.objects.get(pk=entry.pk)
                    if fault == 'scope':
                        CampaignSageEntry.objects.filter(pk=target.pk).update(campaign=other)
                    elif fault == 'missing':
                        self.campaign.global_controls.filter(key=target.control_key).update(key='missing-required')
                    else:
                        control = self.campaign.global_controls.get(key=target.control_key)
                        control.current_data = {**(control.current_data or control.data), 'state': 'INDETERMINE'}
                        control.save(update_fields=['current_data'])
                    return result

                with patch.object(business, '_finish', side_effect=corrupt), self.assertRaises(ValidationError):
                    business.confirm_inventory_link(row.pk, self.user, entry_ids=[entry.pk],
                        comment='Remplacement à annuler', expected_version=0, replace_existing=True)
                self.assertEqual(snapshot(), before)


class CarryOrder(PartialFixture, TestCase):
    def test_old_order_then_two_equivalent_orders_and_real_change(self):
        # Le fichier intercampaign était inchangé entre cette référence figée et
        # l'entrée du lot 1 ter. Rejouer son service réel permet une vraie origine
        # historique, sans fabriquer ni normaliser ses signatures.
        root = Path(__file__).resolve().parents[1]
        source = subprocess.check_output(['git', 'show',
            '1339ddd41dc0ff51b4db3a946629c83b1f91a00d:app-suivi-reconciliation/reconciliation/intercampaign.py'],
            cwd=root, text=True, encoding='utf-8')
        node = next(n for n in ast.parse(source).body if isinstance(n, ast.FunctionDef) and n.name == 'carry_decisions')
        namespace = dict(intercampaign.__dict__)
        exec(compile(ast.Module(body=[node], type_ignores=[]), 'lot1ter-historical-carry', 'exec'), namespace)  # noqa: S102 -- référence Git immuable et locale, scénario jetable
        old_carry = namespace['carry_decisions']
        identify = intercampaign._sources

        def historical(campaign, *, progress=None, sources=None):
            sources = identify(campaign) if sources is None else sources
            return old_carry(campaign, progress=progress, sources=dict(sorted(sources.items(), reverse=True)))

        # Les assertions d'origine sont réutilisées intégralement pour N -> N+1
        # sous l'ancien service et l'ancien ordre (1762615 puis 1762614).
        with patch.object(intercampaign, 'carry_decisions', side_effect=historical):
            PartialAllocationTests.test_shared_parts_carry_to_unchanged_campaign(self)
        historical_campaigns = list(Campaign.objects.values_list('pk', flat=True))

        def immutable(campaigns):
            return {
                'reviews': list(CampaignReview.objects.filter(campaign_id__in=campaigns).order_by('pk').values()),
                'actions': list(CampaignAction.objects.filter(inventory__campaign_id__in=campaigns).order_by('pk').values()),
                'events': list(ReviewEvent.objects.filter(campaign_id__in=campaigns).order_by('pk').values()),
                'links': list(ManualReconciliation.objects.filter(inventory__campaign_id__in=campaigns).order_by('pk').values()),
                'parts': list(ManualAllocation.objects.filter(entry__campaign_id__in=campaigns).order_by('pk').values()),
                'controls': list(CampaignGlobalControl.objects.filter(campaign_id__in=campaigns).order_by('pk').values()),
            }

        previous = immutable(historical_campaigns)
        reverse = os.environ.get('LOT1TER_ORDER') == 'reverse'

        def ordered(campaign):
            return dict(sorted(identify(campaign).items(), reverse=reverse))

        with patch.object(intercampaign, '_sources', side_effect=ordered):
            self.campaign = self.load()
        self.assertEqual(immutable(historical_campaigns), previous)
        self.assertEqual(self.campaign.reviews.filter(comparison='CARRIED').count(), 2)
        rows = list(LineReview.objects.filter(campaign=self.campaign).select_related(
            'transaction__project', 'group', 'campaign', 'inventory_link'))
        self.assertTrue(all(is_current(row) for row in rows))
        self.assertTrue(all(r.decision['current'] for r in self.campaign.reviews.all()))
        parts = {a.link.inventory.source_id: a.amount for a in ManualAllocation.objects.filter(
            active=True, entry__campaign=self.campaign).select_related('link__inventory')}
        self.assertEqual(parts, {'1762615': Decimal(630), '1762614': Decimal(945)})
        entry = self.entry()
        for identifier, own_part in parts.items():
            self.assertEqual(entry_balances(self.inventory(identifier), [entry])[entry.pk], own_part)
        control = self.campaign.global_controls.get(key=entry.control_key)
        data = control.current_data or control.data
        self.assertEqual(Decimal(data['sage_total']) - Decimal(data['accounted_total'])
                         - Decimal(data['confirmed_sent_total']), Decimal(0))
        events = ReviewEvent.objects.filter(campaign=self.campaign).order_by('pk')
        self.assertEqual(list(events.values_list('line__transaction__source_id', flat=True)), ['1762614', '1762615'])

        # Comparaison entre deux bases fraîches : conserver les vrais PK, dates,
        # listes et signatures, sans rapprochement ni normalisation.
        stage = immutable([self.campaign.pk])
        proof = Path(os.environ['LOT1BIS_ARTIFACTS']) / 'carry-proof.json'
        proof.write_text(json.dumps(stage, ensure_ascii=False, default=str, sort_keys=True, indent=2), encoding='utf-8')
        preserved = immutable([self.campaign.pk])
        preserved_id = self.campaign.pk

        # Variante de source réellement changée déjà utilisée par la fixture
        # d'origine : +1575 -> +1576, sans modifier les signatures à la main.
        records = copy.deepcopy(self.records)
        for record in records:
            if record.get('type') == 'sage_inventory':
                from reconciliation_contract.sage_inventory import inventory_record
                original = record['data']
                record['data'] = inventory_record({**original['entry'], 'amount': '1576'},
                    records[0]['sage_exclusions'], source_fingerprint=original['source_fingerprint'],
                    attributes=original['attributes'])
            if record.get('type') == 'control':
                for entry in record['data']['entries']:
                    entry['amount'] = '1576'
        self.campaign = self.load(records)
        self.assertFalse(ManualAllocation.objects.filter(active=True, entry__campaign=self.campaign).exists())
        self.assertEqual(self.campaign.reviews.filter(comparison='CHANGED').count(), 2)
        self.assertTrue(all(not r.decision['current'] for r in self.campaign.reviews.all()))
        self.assertEqual(immutable([preserved_id]), preserved)
