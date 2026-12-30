"""Petites pièces synthétiques : parcours HTTP, montants, reprises et périmètre."""
from decimal import Decimal
from uuid import uuid4

from django.test import TestCase
from django.urls import reverse
from reconciliation_contract import entry_from_sage
from reconciliation_contract.sage_inventory import inventory_record, exclusion_policy

from . import test_salary_focus as fixtures
from .accounting import refresh_project
from .models import (CampaignSageEntry, CampaignGlobalControl, GeneratedSalaryLine,
                     SalaryAssessment, SalaryContribution, ManualAllocation)


class FinancialActionsTests(TestCase):
    setUp = fixtures.SalaryFocusTests.setUp
    new_campaign = fixtures.SalaryFocusTests.new_campaign
    atlas = fixtures.SalaryFocusTests.atlas
    controls = fixtures.SalaryFocusTests.controls

    def sage(self, line='1', amount='100', document='FAC1'):
        entry = entry_from_sage({'Projet': 'P', 'Numéro pièce': document,
            'Date comptable': '2026-01-03', 'Journal': 'ACH',
            'N° de ligne comptable': line, 'N° de ligne Analytique': '1',
            'Code Tiers - Tiers doc Orig': 'T', 'Libellé pièce': 'Fourniture',
            'Charges (Dépenses)': amount, 'Devise': 'EUR'})
        data = inventory_record(entry, exclusion_policy([]))
        row = CampaignSageEntry.objects.create(campaign=self.campaign,
            entry_ref=entry['ref'], record_id=data['record_id'], project_code='P',
            fiscal_year=2026, document=document, control_key=data['control_key'], amount=amount, data=data)
        self.controls('P')
        return row

    def url(self, entry):
        self.control = CampaignGlobalControl.objects.get(campaign=self.campaign, key=entry.control_key)
        return reverse('reconciliation:financial-actions', args=[self.control.pk])

    def generate(self, entry, entries=None, review=False):
        url = self.url(entry)
        response = self.client.post(url, {'action': 'generate_preview',
            'sage': [r.pk for r in (entries or [entry])], 'review_checked': 'yes' if review else ''})
        self.assertEqual(response.status_code, 200, response.content)
        operation = response.context['operation']
        response = self.client.post(url, {'action': 'generate_confirm', 'preview': operation.pk})
        self.assertEqual(response.status_code, 200, response.content)
        return operation, response

    def test_multi_line_generation_retry_financial_totals_and_ods_unchanged(self):
        first, second = self.sage(), self.sage('2', '50')
        url = self.url(first)
        panel = self.client.get(url, {'mode': 'generation'})
        self.assertEqual(panel.status_code, 200)
        self.assertEqual(len(panel.context['generation_rows']), 2)
        self.assertFalse(SalaryAssessment.objects.exists(), 'GET doit rester sans écriture')
        operation, response = self.generate(first, [first, second])
        self.assertEqual(GeneratedSalaryLine.objects.filter(active=True).count(), 2)
        self.assertEqual(self.campaign.accounting_projects.get(project_code='P').gap, 0)
        from .corrected_jdd import reconstruct_jdd
        export = reconstruct_jdd(self.campaign, ['P'])
        exported = list(export)
        self.assertEqual(export.summary.generated_rows, 2)
        self.assertEqual(len(exported), 2)
        from reconciliation_contract.corrected_jdd import HEADERS

        values = [row.as_source() for row in exported]
        self.assertEqual([row[HEADERS[16]] for row in values], [Decimal(100), Decimal(50)])
        self.assertEqual([row[HEADERS[17]] for row in values], [Decimal(100), Decimal(50)])
        self.assertTrue(all(row[HEADERS[12]] == "Comptabilisé" for row in values))
        self.assertTrue(all(row[HEADERS[14]] == "FAC1" for row in values))
        self.client.post(url, {'action': 'generate_confirm', 'preview': operation.pk})
        self.assertEqual(GeneratedSalaryLine.objects.count(), 2)
        detail = self.client.get(reverse('reconciliation:global-control-detail', args=[self.control.pk]))
        self.assertEqual(detail.status_code, 200)
        self.assertEqual(Decimal(detail.context['control'].result['gap']), 0)
        anomalies = self.client.get(reverse('reconciliation:reviews'))
        self.assertNotIn(self.control.pk, [row.pk for row in anomalies.context['page']])
        from .salary_views import visible_assessments
        self.assertFalse(visible_assessments(self.user, self.campaign).exists())
        self.assertEqual(self.client.post(url, {'action': 'generate_preview', 'sage': [first.pk]}).status_code, 422)
        generated = SalaryContribution.objects.get(entry=first)
        from .salary_actions import line_token
        deleted = self.client.post(url, {'action': 'delete_generated', 'line': generated.line_id,
            'token': line_token(generated.line, self.campaign, generated)})
        self.assertEqual(deleted.status_code, 200, deleted.content)
        self.assertEqual(GeneratedSalaryLine.objects.filter(active=True).count(), 1)

    def test_partial_piece_excludes_reserved_line_and_reviews_candidates(self):
        first, second = self.sage(), self.sage('2', '50')
        source = self.atlas(document='OTHER', amount='100', label='Fourniture', status='Envoyé SAGE')
        refresh_project(self.campaign, 'P')
        from .business import confirm_inventory_link
        confirm_inventory_link(source.pk, self.user, entry_ids=[first.pk], comment='Correspondance vérifiée',
            expected_version=source.business_version)
        panel = self.client.get(self.url(first), {'mode': 'generation'})
        self.assertEqual([a.entry_id for a in panel.context['generation_rows']], [second.pk])
        operation, _ = self.generate(first, [second], review=True)
        self.assertEqual(GeneratedSalaryLine.objects.get().entry_ref, second.entry_ref)
        self.assertEqual(self.campaign.accounting_projects.get(project_code='P').gap, 0)

    def test_multiple_amount_corrections_atomic_retry_and_source_preserved(self):
        entry = self.sage(amount='150')
        one = self.atlas(document='OTHER1', amount='90', status='Envoyé SAGE')
        two = self.atlas(document='OTHER2', amount='80', status='Envoyé SAGE')
        refresh_project(self.campaign, 'P')
        url = self.url(entry)
        response = self.client.post(url, {'action': 'match_preview', 'atlas': [one.pk, two.pk],
            f'amount_{one.pk}': '100,00', f'amount_{two.pk}': '50,00', 'sage': [entry.pk],
            'comment': 'Montants retenus vérifiés', 'request_id': uuid4()})
        self.assertEqual(response.status_code, 200, response.content)
        token = response.context['token']
        response = self.client.post(url, {'action': 'match_confirm', 'token': token})
        self.assertEqual(response.status_code, 200, response.content)
        self.assertEqual(list(ManualAllocation.objects.order_by('link__inventory_id').values_list('amount', flat=True)),
                         [Decimal('100'), Decimal('50')])
        one.refresh_from_db()
        self.assertEqual(one.data['total_sage_charges'], '90')
        self.assertEqual(self.client.post(url, {'action': 'match_confirm', 'token': token}).status_code, 200)
        self.assertEqual(ManualAllocation.objects.filter(active=True).count(), 2)

    def test_batch_conflict_rolls_back_first_correction_and_link(self):
        entry = self.sage(amount='150')
        one = self.atlas(document='OTHER1', amount='90', status='Envoyé SAGE')
        two = self.atlas(document='OTHER2', amount='80', status='Envoyé SAGE')
        refresh_project(self.campaign, 'P')
        url = self.url(entry)
        response = self.client.post(url, {'action': 'match_preview', 'atlas': [one.pk, two.pk],
            f'amount_{one.pk}': '100', f'amount_{two.pk}': '50', 'sage': [entry.pk],
            'comment': 'Montants vérifiés', 'request_id': uuid4()})
        self.assertEqual(response.status_code, 200, response.content)
        two.business_version += 1
        two.save(update_fields=['business_version'])
        failed = self.client.post(url, {'action': 'match_confirm', 'token': response.context['token']})
        self.assertEqual(failed.status_code, 422)
        self.assertFalse(ManualAllocation.objects.exists())
        one.refresh_from_db()
        self.assertIsNone(getattr(one, 'adjustment', None))

    def test_separate_previews_cannot_generate_or_reconcile_same_line_twice(self):
        entry = self.sage()
        source = self.atlas(document='OTHER', amount='100', status='Envoyé SAGE')
        url = self.url(entry)
        data = {'action': 'generate_preview', 'sage': [entry.pk], 'review_checked': 'yes'}
        first = self.client.post(url, data).context['operation']
        second = self.client.post(url, data).context['operation']
        for operation in (first, second):
            self.assertEqual(self.client.post(url, {'action': 'generate_confirm', 'preview': operation.pk}).status_code, 200)
        self.assertEqual(GeneratedSalaryLine.objects.filter(active=True).count(), 1)
        from .business import confirm_inventory_link
        from django.core.exceptions import ValidationError
        with self.assertRaises(ValidationError):
            confirm_inventory_link(source.pk, self.user, entry_ids=[entry.pk], comment='Correspondance',
                expected_version=source.business_version)

    def test_source_takeover_and_disappearance_never_add_twice(self):
        entry = self.sage()
        self.generate(entry)
        line = GeneratedSalaryLine.objects.get()
        self.campaign = self.new_campaign()
        self.sage()
        self.atlas(document='FAC1', amount='100', label='Fourniture')
        refresh_project(self.campaign, 'P')
        contribution = SalaryContribution.objects.get(campaign=self.campaign, line=line)
        self.assertFalse(contribution.included)
        self.assertEqual(contribution.state, 'REPLACED')
        self.assertEqual(self.campaign.accounting_projects.get(project_code='P').atlas, 100)
        self.campaign = self.new_campaign()
        self.sage()
        self.atlas(document='FAC1', amount='40', label='Fourniture')
        refresh_project(self.campaign, 'P')
        contribution = SalaryContribution.objects.get(campaign=self.campaign, line=line)
        self.assertFalse(contribution.included)
        self.assertEqual(contribution.state, 'SUSPENDED')
        self.assertEqual(self.campaign.accounting_projects.get(project_code='P').atlas, 40)
        self.campaign = self.new_campaign()
        self.sage(document='FAC2')
        refresh_project(self.campaign, 'P')
        self.assertFalse(SalaryContribution.objects.get(campaign=self.campaign, line=line).included)

    def test_permissions_closed_campaign_and_other_piece(self):
        first, other = self.sage(), self.sage(document='FAC2')
        url = self.url(first)
        self.assertEqual(self.client.post(url, {'action': 'generate_preview', 'sage': [other.pk]}).status_code, 422)
        ods_one, ods_two = self.sage(document='ODS1'), self.sage('2', document='ODS2')
        ods_url = self.url(ods_one)
        self.assertEqual(ods_one.control_key, ods_two.control_key)
        self.assertEqual(self.client.post(ods_url, {'action': 'generate_preview',
            'sage': [ods_one.pk, ods_two.pk]}).status_code, 422)
        panel = self.client.get(ods_url, {'mode': 'generation', 'document': 'ODS2'})
        self.assertEqual([a.entry.document for a in panel.context['generation_rows']], ['ODS2'])
        self.campaign.is_current = False
        self.campaign.save(update_fields=['is_current'])
        self.assertEqual(self.client.post(url, {'action': 'generate_preview', 'sage': [first.pk]}).status_code, 422)
        from projects.models import ProjectPortfolio
        ProjectPortfolio.objects.filter(user=self.user).delete()
        self.assertEqual(self.client.get(url).status_code, 404)
