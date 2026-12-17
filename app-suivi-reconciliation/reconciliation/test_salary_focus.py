"""Recette ciblée sur petites sources synthétiques ; aucune campagne réelle importée."""
from decimal import Decimal
from django.core.exceptions import PermissionDenied, ValidationError
from django.db import IntegrityError, transaction
from django.test import TestCase
from django.urls import reverse
from accounts.models import User
from projects.models import Project, ProjectPortfolio
from reconciliation_contract import control_identity, digest, entry_from_sage
from reconciliation_contract.ods_party import party_scope
from reconciliation_contract.sage_inventory import inventory_record, exclusion_policy, consolidate, ods_scope
from .models import (Campaign, CampaignInventory, CampaignSageEntry, CampaignGlobalControl,
    GeneratedSalaryLine, SalaryAssessment, SalaryContribution, SalaryEvent, SalaryPreview,
    ManualAllocation, ManualReconciliation)
from .accounting import refresh_project, prepare_campaign
from .salary_actions import preview, confirm, change_line, line_token


class SalaryFocusTests(TestCase):
    def setUp(self):
        self.user = User.objects.create_user(username='salary-user', password='local-test')
        self.project = Project.objects.create(code='P', label='Projet de recette')
        ProjectPortfolio.objects.create(user=self.user, project=self.project)
        self.campaign = self.new_campaign()
        self.client.force_login(self.user)

    def new_campaign(self):
        Campaign.objects.filter(is_current=True).update(is_current=False)
        return Campaign.objects.create(name='Recette ODS', scope='test', fiscal_year=2026, is_current=True,
            metadata={'capabilities': ['sage_inventory_v1'], 'amount_field': 'total_sage_charges',
                      'tolerance': '.01', 'ods_party_policy': 'missing-equivalent-v1'})

    def sage(self, document='ODS1', amount='-100', label='Réaffectation salaire', party='T', project='P'):
        e = entry_from_sage({'Projet': project, 'Numéro pièce': document, 'Date comptable': '2026-01-03',
            'Journal': 'ODS', 'N° de ligne comptable': '1', 'N° de ligne Analytique': '1',
            'Code Tiers - Tiers doc Orig': party, 'Libellé pièce': label, 'Charges (Dépenses)': amount, 'Devise': 'EUR'})
        with party_scope(True):
            data = inventory_record(e, exclusion_policy([]))
            row = CampaignSageEntry.objects.create(campaign=self.campaign, entry_ref=e['ref'],
                record_id=data['record_id'], project_code=project, fiscal_year=2026, document=document,
                control_key=data['control_key'], ods_scope=ods_scope(e, sage=True), amount=amount, data=data)
        self.controls(project)
        return row

    def atlas(self, document='ODS-ATLAS', amount='-100', label='Réaffectation salaire', party='T', status='Comptabilisé'):
        a = dict(project_code='P', fiscal_year=2026, source_id='A'+str(CampaignInventory.objects.count()),
            bap_status=status, total_sage_charges=amount, total_project_charges=amount,
            sage_document_number=document, accounting_date='2026-01-03', sage_label=label,
            atlas_label=label, sage_third_party_code=party, currency='EUR')
        with party_scope(True):
            row = CampaignInventory.objects.create(campaign=self.campaign, project_code='P', fiscal_year=2026,
                source_id=a['source_id'], business_key=a['source_id'], data=a,
                control_key=digest(control_identity(a)), ods_scope=ods_scope(a))
        self.controls('P')
        return row

    def controls(self, project):
        with party_scope(True):
            keys = set(self.campaign.sage_inventory.filter(project_code=project).values_list('control_key', flat=True))
            keys.update(self.campaign.inventory.filter(project_code=project).values_list('control_key', flat=True))
            for key in keys:
                aa = list(self.campaign.inventory.filter(control_key=key, data__bap_status='Comptabilisé').values_list('data', flat=True))
                ss = list(self.campaign.sage_inventory.filter(control_key=key).values_list('data', flat=True))
                if not aa and not ss:
                    continue
                identity = control_identity(aa[0]) if aa else control_identity(ss[0]['entry'], sage=True)
                data = consolidate(identity, aa, ss, [], tolerance='.01')
                CampaignGlobalControl.objects.update_or_create(campaign=self.campaign, key=key,
                    defaults={'project_code':project, 'state':data['state'], 'data':data, 'current_data':data})

    def assessment(self, entry):
        refresh_project(self.campaign, entry.project_code)
        return SalaryAssessment.objects.get(entry=entry)

    def generate(self, entry, individual=False):
        a = self.assessment(entry)
        operation = preview(self.user, self.campaign, SalaryAssessment.objects.filter(pk=a.pk), individual=individual)
        result = confirm(self.user, operation.pk)
        return GeneratedSalaryLine.objects.get(pk=result['created'][0]), operation

    def test_signed_cadrage_generation_retry_delete_and_regenerate(self):
        e = self.sage(amount='-100.123456789')
        before = self.assessment(e)
        self.assertEqual(before.state, 'READY')
        original = CampaignGlobalControl.objects.get(campaign=self.campaign, key=e.control_key).current_data
        line, operation = self.generate(e)
        summary = self.campaign.accounting_projects.get(project_code='P')
        self.assertEqual(summary.atlas, Decimal('-100.123456789'))
        self.assertEqual(summary.sage, Decimal('-100.123456789'))
        self.assertEqual(summary.gap, 0)
        self.assertEqual(Decimal(summary.data['totals']['initial']), 0)
        self.assertEqual(summary.data['counts']['unattached_sage'], 0)
        self.assertEqual(self.campaign.inventory.count(), 0)
        self.assertEqual(CampaignGlobalControl.objects.get(campaign=self.campaign, key=e.control_key).current_data, original)
        self.assertEqual(confirm(self.user, operation.pk)['created'], [line.pk])
        self.assertEqual(SalaryEvent.objects.count(), 1)
        c = SalaryContribution.objects.get(campaign=self.campaign, line=line)
        change_line(self.user, line.pk, line_token(line, self.campaign, c), 'DELETE')
        summary.refresh_from_db()
        self.assertEqual(summary.atlas, 0)
        self.assertEqual(summary.sage, Decimal('-100.123456789'))
        self.assertEqual(summary.data['counts']['unattached_sage'], 1)
        other, _ = self.generate(e)
        self.assertNotEqual(line.pk, other.pk)
        self.assertEqual(GeneratedSalaryLine.objects.filter(active=True).count(), 1)

    def test_collective_other_document_and_plausible_exact_document(self):
        e = self.sage()
        self.atlas(document='ODS-DIFFERENT')
        self.assertEqual(self.assessment(e).state, 'COVERED')
        second = self.sage(document='ODS2', label='Dégradé')
        self.atlas(document='ODS2', label='autre libellé', party='AUTRE', amount='-90')
        a = self.assessment(second)
        self.assertEqual(a.state, 'REVIEW')
        with self.assertRaises(ValidationError):
            preview(self.user, self.campaign, SalaryAssessment.objects.filter(pk=a.pk))
        line, _ = self.generate(second, individual=True)
        self.assertTrue(line.verified)
        response = self.client.get(reverse('reconciliation:salary-detail', args=[line.pk]))
        self.assertContains(response, 'Générée après vérification')

    def test_partial_reservation_legacy_and_prefix(self):
        e = self.sage()
        a = self.atlas(document='FAC1', label='Autre', status='Envoyé SAGE')
        link = ManualReconciliation.objects.create(inventory=a, amount='-30')
        ManualAllocation.objects.create(link=link, entry=e, amount='-30')
        self.assertEqual(self.assessment(e).state, 'BLOCKED')
        odg = self.sage(document='ODG1', label='ODG')
        no_prefix = self.sage(document='FAC2', label='ODS salaire')
        normalized = self.sage(document=' ods-lower ', label='Autre salaire')
        refresh_project(self.campaign, 'P')
        self.assertFalse(SalaryAssessment.objects.filter(entry__in=[odg,no_prefix]).exists())
        self.assertTrue(SalaryAssessment.objects.filter(entry=normalized).exists())
        self.campaign.inventory_complete = False
        self.campaign.save(update_fields=['inventory_complete'])
        self.assertEqual(self.assessment(e).state, 'BLOCKED')

    def test_filtered_two_page_snapshot_with_exclusion_and_no_implicit_new_row(self):
        for i in range(27):
            self.sage(document=f'ODS{i}', label=f'Salaire {i}')
        refresh_project(self.campaign, 'P')
        url = reverse('reconciliation:reviews') + '?view=controls&channel=salary&project=P'
        response = self.client.post(url, {'mode':'all'})
        self.assertEqual(response.status_code, 302)
        operation = SalaryPreview.objects.get()
        detail = reverse('reconciliation:salary-preview', args=[operation.pk]) + '?page=2'
        excluded = operation.selection[-1]['id']
        self.assertContains(self.client.get(detail), operation.selection[-1]['document'])
        self.client.post(detail, {'exclude':[excluded]})
        self.sage(document='ODS-NEW', label='Nouvelle écriture')
        response = self.client.post(url, {'action':'confirm', 'confirmation':'yes', 'preview':operation.pk})
        self.assertEqual(response.status_code, 302)
        self.assertEqual(GeneratedSalaryLine.objects.filter(active=True).count(), 26)
        self.assertFalse(GeneratedSalaryLine.objects.filter(source__entry__document='ODS-NEW').exists())
        self.assertFalse(GeneratedSalaryLine.objects.filter(entry_ref=operation.selection[-1]['ref']).exists())
        self.assertEqual(sum(GeneratedSalaryLine.objects.values_list('amount', flat=True)), Decimal('-2600'))

    def test_changed_evidence_requires_new_preview_and_permissions_are_server_side(self):
        e = self.sage()
        a = self.assessment(e)
        operation = preview(self.user, self.campaign, SalaryAssessment.objects.filter(pk=a.pk))
        self.atlas(document=e.document, label='Autre', amount='-90')
        result = confirm(self.user, operation.pk)
        self.assertEqual(result['created'], [])
        self.assertIn('modifiée', result['rejected'][0]['reason'])
        Project.objects.create(code='Q', label='Hors portefeuille')
        q = self.sage(document='ODS-Q', project='Q')
        qa = self.assessment(q)
        with self.assertRaises(PermissionDenied):
            preview(self.user, self.campaign, SalaryAssessment.objects.filter(pk=qa.pk))
        line, _ = self.generate(e, individual=True)
        outsider = User.objects.create_user(username='outside')
        self.client.force_login(outsider)
        self.assertEqual(self.client.get(reverse('reconciliation:salary-detail', args=[line.pk])).status_code, 404)
        c = SalaryContribution.objects.get(campaign=self.campaign, line=line)
        with self.assertRaises(PermissionDenied):
            change_line(outsider, line.pk, line_token(line,self.campaign,c), 'DELETE')

    def test_new_campaign_amount_review_keep_update_source_takeover_and_absence(self):
        e = self.sage()
        line, _ = self.generate(e)
        previous = self.campaign
        self.campaign = self.new_campaign()
        e2 = self.sage(amount='-120')
        refresh_project(self.campaign, 'P')
        c = SalaryContribution.objects.get(campaign=self.campaign, line=line)
        self.assertEqual((c.included, c.state, c.amount), (True,'REVIEW',Decimal('-100')))
        self.assertEqual(self.campaign.accounting_projects.get().gap, Decimal('20'))
        change_line(self.user,line.pk,line_token(line,self.campaign,c),'KEEP')
        line.refresh_from_db()
        c.refresh_from_db()
        change_line(self.user,line.pk,line_token(line,self.campaign,c),'UPDATE')
        line.refresh_from_db()
        self.assertEqual(line.amount, Decimal('-120'))
        self.assertEqual(self.campaign.accounting_projects.get().gap, 0)
        self.assertEqual(SalaryContribution.objects.get(campaign=previous,line=line).amount,Decimal('-100'))
        self.atlas(amount='-120', document='ODS-OTHER')
        refresh_project(self.campaign,'P')
        c.refresh_from_db()
        self.assertEqual((c.included,c.state),(False,'REPLACED'))
        self.assertEqual(self.campaign.accounting_projects.get().atlas,Decimal('-120'))
        self.campaign = self.new_campaign()
        prepare_campaign(self.campaign)
        missing = SalaryContribution.objects.get(campaign=self.campaign,line=line)
        self.assertEqual((missing.included,missing.state),(False,'SUSPENDED'))
        # Une collision de référence ne doit jamais empêcher de retirer la
        # seule ligne interne générée ; elle interdit seulement sa contribution.
        self.sage(amount='-120')
        self.sage(amount='-121')
        refresh_project(self.campaign, 'P')
        missing.refresh_from_db()
        self.assertFalse(missing.included)
        change_line(self.user, line.pk, line_token(line,self.campaign,missing), 'DELETE')
        line.refresh_from_db()
        self.assertFalse(line.active)

    def test_database_uniqueness_and_old_campaign_preview(self):
        e = self.sage()
        line, operation = self.generate(e)
        with self.assertRaises(IntegrityError), transaction.atomic():
            GeneratedSalaryLine.objects.create(entry_ref=line.entry_ref, project_code='P', fiscal_year=2026,
                origin_campaign=self.campaign, source=line.source, amount=line.amount)
        self.new_campaign()
        with self.assertRaises(ValidationError):
            confirm(self.user, operation.pk)

    def test_exact_source_precision_survives_reload(self):
        amount = Decimal('-123456789012345.123456789')
        e = self.sage(amount=str(amount))
        line, _ = self.generate(e)
        line.refresh_from_db()
        self.assertEqual(line.amount, amount)
        self.assertEqual(SalaryContribution.objects.get(line=line).amount, amount)

    def test_navigation_and_cadrage_components(self):
        e = self.sage()
        line, _ = self.generate(e)
        url = reverse('reconciliation:reviews') + '?view=controls&channel=salary&salary_state=ALL'
        self.assertContains(self.client.get(url), 'Focus réaffectations de salaire')
        self.assertContains(self.client.get(reverse('reconciliation:salary-generated')), 'G'+str(line.pk))
        summary = self.campaign.accounting_projects.get()
        self.assertContains(self.client.get(reverse('reconciliation:accounting-detail',args=[summary.pk])), 'Réaffectations de salaire générées')
        self.assertContains(self.client.get(reverse('reconciliation:accounting-list')), 'Réaffectations de salaire générées')
        self.assertEqual(self.client.get(reverse('reconciliation:reviews')+'?view=controls').status_code,200)
        self.assertEqual(self.client.get(reverse('reconciliation:reviews')+'?view=controls&channel=incomplete').status_code,200)
