"""Choix humain Confirmé depuis l'inventaire, sans réécriture du moteur."""
import copy
from decimal import Decimal
from django.test import TestCase, TransactionTestCase
from django.core.exceptions import ValidationError
from django.urls import reverse
from reconciliation_contract.piece_coherence import check_piece
from reconciliation_contract.sage_inventory import inventory_record
from . import test_collective_validation as collective_fixtures
from .models import LineReview, ControlContribution, ReviewEvent
from .review import decide, signature, is_current
from .validation_evidence import confirmed_inventory_options


class ConfirmedInventoryTests(TestCase):
    setUp = collective_fixtures.CollectiveTests.setUp
    bundle = collective_fixtures.CollectiveTests.bundle
    load_records = collective_fixtures.CollectiveTests.load_records

    def records(self, amounts=("6.99", "6.99"), *, different_bap=True):
        from .contract_fixtures import complete_sage_from_controls
        records = collective_fixtures.CollectiveTests.records(self, amounts=amounts)
        records[0]['validation_policy'] = 'confirmed-exact-v2'
        complete_sage_from_controls(records)
        for r in records:
            if r.get('type') == 'proposal':
                r.pop('auto_validation', None)
                d = r['piece_coherence']
                r['piece_coherence'] = check_piece('P', 'D', d['atlas'],
                    [{**e, 'bap': 'OTHER' if different_bap else 'B'} for e in d['sage']])
            if r.get('type') == 'sage_inventory':
                r['data'] = inventory_record(r['data']['entry'], records[0]['sage_exclusions'],
                    attributes={'Référence': 'OTHER' if different_bap else 'B'})
        return records

    def line(self, source='1'):
        return LineReview.objects.select_related('transaction__project', 'group', 'campaign').get(transaction__source_id=source)

    def validate(self, line, refs=(), **changes):
        return decide(line.pk, self.user, state='VALIDATED',
            values={k:{'mode':'SET','value':v} for k,v in dict(status='Comptabilisé',
                amount=str(line.transaction.total_sage_charges), document='D', date='2026-01-01').items()},
            expected_version=line.version, expected_group_version=line.group.version,
            expected_source=signature(line), manual_refs=list(refs), comment='', **changes)

    def test_equal_amounts_two_distinct_choices_without_comment_and_no_engine_mutation(self):
        campaign = self.load_records(self.records())
        line = self.line(); original = copy.deepcopy(campaign.reviews.get(line=line).group.data)
        options = confirmed_inventory_options(line)['options']
        self.assertEqual(len(options), 2)
        response = self.client.get(reverse('reconciliation:review-detail', args=[line.pk]))
        self.assertContains(response, 'Sélectionnez celle à retenir.')
        self.assertContains(response, 'BAP Atlas : B')
        self.assertNotContains(response, 'Correspondance trouvée')
        first = self.validate(line, [options[0]['ref']])
        self.assertTrue(is_current(first))
        self.assertEqual(first.manual_assignment[0]['ref'], options[0]['ref'])
        self.assertTrue(ReviewEvent.objects.get(line=first).snapshot['confirmed_evidence']['bap_difference'])
        other = self.line('2')
        choices = confirmed_inventory_options(other)['options']
        self.assertEqual(sum(e['available'] for e in choices), 1)
        with self.assertRaises(ValidationError): self.validate(other, [options[0]['ref']], manual_confirm=True, multiple_confirm=True)
        self.assertEqual(ControlContribution.objects.count(), 1)
        second = self.validate(other, [options[1]['ref']])
        self.assertEqual(sum(ControlContribution.objects.values_list('amount', flat=True)), Decimal('13.98'))
        self.assertEqual(campaign.reviews.get(line=first).group.data, original)
        self.assertEqual(first.group.evidence, [])
        self.assertEqual(second.state, 'VALIDATED')
        self.assertFalse(second.multiple_diagnostic['derogation'])

    def test_unique_keeps_existing_resolution_without_selection(self):
        self.load_records(self.records(amounts=('6.99',)))
        result = self.validate(self.line())
        self.assertEqual(result.state, 'VALIDATED')
        self.assertEqual(result.manual_assignment, [])
        self.assertEqual(len(ControlContribution.objects.get().entries), 1)

    def test_ambiguity_requires_explicit_choice_and_rolls_back(self):
        self.load_records(self.records())
        with self.assertRaisesMessage(ValidationError, 'Plusieurs écritures SAGE'):
            self.validate(self.line())
        self.assertFalse(ControlContribution.objects.exists())
        self.assertFalse(ReviewEvent.objects.exists())

    def test_tier_absent_ineligible_amount_sign_and_unknown_ref_are_rejected(self):
        from .models import CampaignSageEntry
        self.load_records(self.records())
        line=self.line(); records=list(CampaignSageEntry.objects.all())
        for field,value in [('sage_third_party_code','OTHER'),('total_sage_charges',Decimal('-6.99')),
                            ('total_sage_charges',Decimal('8')),('sage_document_number','MISSING')]:
            with self.subTest(field=field,value=value):
                original=getattr(line.transaction,field);setattr(line.transaction,field,value)
                self.assertFalse(confirmed_inventory_options(line)['options'])
                setattr(line.transaction,field,original)
        line.transaction.sage_third_party_code='OTHER'
        self.assertIn('tiers est différent',confirmed_inventory_options(line)['message'])
        line.transaction.sage_third_party_code='T'
        CampaignSageEntry.objects.update(eligible=False)
        with self.assertRaises(ValidationError):self.validate(line,[records[0].entry_ref])
        self.assertFalse(ControlContribution.objects.exists())

    def test_revision_releases_reference(self):
        from .revision import reopen_review
        self.load_records(self.records());line=self.line()
        ref=confirmed_inventory_options(line)['options'][0]['ref']
        result=self.validate(line,[ref])
        reopen_review(result.pk,self.user,version=result.version,group_version=result.group.version,
            source=signature(result),comment='Nouvelle affectation',correction_action='KEEP')
        self.assertFalse(ControlContribution.objects.filter(line=result).exists())
        self.assertTrue(all(e['available'] for e in confirmed_inventory_options(self.line('2'))['options']))

    def test_unchanged_bap_difference_carries_and_reordered_sage_keeps_choice(self):
        records=self.records();self.load_records(records)
        ref=confirmed_inventory_options(self.line())['options'][0]['ref']
        self.validate(self.line(),[ref])
        records[0]['name']='Nouvelle campagne'
        indexes=[i for i,r in enumerate(records) if r.get('type')=='sage_inventory']
        records[indexes[0]],records[indexes[1]]=records[indexes[1]],records[indexes[0]]
        campaign=self.load_records(records);line=self.line()
        self.assertEqual(line.state,'VALIDATED')
        self.assertTrue(is_current(line))
        self.assertEqual(line.manual_assignment[0]['ref'],ref)
        self.assertEqual(campaign.reviews.get(line=line).comparison,'CARRIED')

    def next_changed(self, change):
        from reconciliation_contract import snapshot
        from .test_sage_inventory import sign_records
        records=self.records();self.load_records(records)
        options=confirmed_inventory_options(self.line())['options'];ref=options[0]['ref']
        self.validate(self.line(),[ref]);records[0]['name']='Sources modifiées'
        change(records,ref)
        entries=[r['data']['entry'] for r in records if r.get('type')=='sage_inventory']
        for r in records:
            if r.get('type')=='control':
                d=r['data'];r['data']=snapshot(d['identity'],d['atlas'],entries,amount_field=d['amount_field'])
            if r.get('type')=='proposal':r.pop('piece_coherence',None)
        records[-1]['control_statuses']={r['data']['status']:1 for r in records if r.get('type')=='control'}
        sign_records(records);campaign=self.load_records(records);line=self.line()
        self.assertEqual(line.state,'DRAFT')
        self.assertNotEqual(campaign.reviews.get(line=line).comparison,'CARRIED')
        self.assertFalse(ControlContribution.objects.filter(control__campaign=campaign,line=line).exists())

    def test_disappeared_proof_requires_reexamination(self):
        self.next_changed(lambda records,ref:records.__setitem__(slice(None),
            [r for r in records if not(r.get('type')=='sage_inventory' and r['data']['entry']['ref']==ref)]))

    def test_changed_amount_requires_reexamination(self):
        def change(records,ref):
            for r in records:
                if r.get('type')=='sage_inventory' and r['data']['entry']['ref']==ref:
                    r['data']=inventory_record({**r['data']['entry'],'amount':'7.00'},records[0]['sage_exclusions'],
                        attributes=r['data']['attributes'])
        self.next_changed(change)

    def test_changed_identity_requires_reexamination(self):
        def change(records,ref):
            from reconciliation_contract import digest
            for r in records:
                if r.get('type')=='sage_inventory' and r['data']['entry']['ref']==ref:
                    e={**r['data']['entry'],'analytic_line':'99'}
                    e['ref']=digest([e[k] for k in ('project_code','fiscal_year','document','journal','line','analytic_line')])
                    r['data']=inventory_record(e,records[0]['sage_exclusions'],attributes=r['data']['attributes'])
        self.next_changed(change)

    def test_partial_capacity_and_tampered_selection_cannot_be_confirmed(self):
        from .models import CampaignSageEntry,ManualReconciliation,ManualAllocation
        campaign=self.load_records(self.records());line=self.line()
        ref=confirmed_inventory_options(line)['options'][0]['ref']
        entry=CampaignSageEntry.objects.get(entry_ref=ref)
        link=ManualReconciliation.objects.create(inventory=campaign.inventory.get(source_id='2'),
            amount=Decimal('3'),actor=self.user)
        ManualAllocation.objects.create(link=link,entry=entry,amount=Decimal('3'))
        options=confirmed_inventory_options(line)['options']
        self.assertIn('partiellement',next(e for e in options if e['ref']==ref)['unavailable_reason'])
        for refs in ([ref],['UNKNOWN'],[e['ref'] for e in options]):
            with self.assertRaises(ValidationError):self.validate(line,refs,manual_confirm=True,multiple_confirm=True)
        self.assertFalse(ControlContribution.objects.exists())
        self.assertFalse(ReviewEvent.objects.exists())

    def test_server_rejects_modified_source_identity_amount_or_sign(self):
        from django.db import transaction
        self.load_records(self.records());ref=confirmed_inventory_options(self.line())['options'][0]['ref']
        for field,value in [('sage_third_party_code','OTHER'),('total_sage_charges',Decimal('-6.99')),
                            ('total_sage_charges',Decimal('8')),('sage_document_number','MISSING')]:
            with self.subTest(field=field),transaction.atomic():
                t=self.line().transaction;setattr(t,field,value);t.save(update_fields=[field])
                with self.assertRaises(ValidationError):self.validate(self.line(),[ref])
                self.assertFalse(ControlContribution.objects.exists())
                self.assertFalse(ReviewEvent.objects.exists())
                transaction.set_rollback(True)

    def test_piece_capacity_disables_choices_before_submission(self):
        campaign=self.load_records(self.records());line=self.line()
        ControlContribution.objects.create(control=campaign.controls.get(),line=self.line('2'),
            amount=Decimal('13.98'),entries=[])
        options=confirmed_inventory_options(line)['options']
        self.assertTrue(all(not e['available'] for e in options))
        self.assertTrue(all('insuffisante' in e['unavailable_reason'] for e in options))
        with self.assertRaises(ValidationError):self.validate(line,[options[0]['ref']])
        self.assertEqual(ControlContribution.objects.count(),1)
        self.assertFalse(ReviewEvent.objects.exists())


class ConcurrentConfirmedInventoryTests(TransactionTestCase):
    setUp = ConfirmedInventoryTests.setUp
    bundle = ConfirmedInventoryTests.bundle
    load_records = ConfirmedInventoryTests.load_records
    records = ConfirmedInventoryTests.records
    line = ConfirmedInventoryTests.line
    validate = ConfirmedInventoryTests.validate

    def test_two_users_cannot_reserve_same_reference(self):
        from django.db import connection,connections
        if connection.vendor!='postgresql':self.skipTest('Verrous PostgreSQL requis')
        from concurrent.futures import ThreadPoolExecutor
        from threading import Barrier
        from accounts.models import User
        from projects.models import ProjectPortfolio
        other=User.objects.create_user('second-reviewer')
        ProjectPortfolio.objects.create(user=other,project=self.project)
        self.load_records(self.records());ref=confirmed_inventory_options(self.line())['options'][0]['ref']
        barrier=Barrier(2)
        def attempt(source):
            connections.close_all()
            try:
                line=self.line(source)
                actor=User.objects.get(pk=self.user.pk if source=='1' else other.pk)
                barrier.wait(timeout=10)
                try:
                    decide(line.pk,actor,state='VALIDATED',
                        values={k:{'mode':'SET','value':v} for k,v in dict(status='Comptabilisé',
                            amount='6.99',document='D',date='2026-01-01').items()},
                        expected_version=line.version,expected_group_version=line.group.version,
                        expected_source=signature(line),manual_refs=[ref],comment='')
                    return 'OK'
                except ValidationError:return 'CONFLICT'
            finally:connections.close_all()
        with ThreadPoolExecutor(max_workers=2) as executor:
            self.assertCountEqual(list(executor.map(attempt,['1','2'])),['OK','CONFLICT'])
        self.assertEqual(ControlContribution.objects.count(),1)
        self.assertEqual(ReviewEvent.objects.count(),1)
        self.assertEqual(LineReview.objects.filter(state='VALIDATED').count(),1)
