"""Recette du périmètre et de la confirmation UX sur deux pages synthétiques."""
import json
from decimal import Decimal
from urllib.parse import urlencode, parse_qs, urlsplit
from django.test import TestCase
from django.urls import reverse
from projects.models import Project, ProjectPortfolio
from . import test_salary_focus as fixtures
from .accounting import refresh_project
from .models import SalaryAssessment, SalaryPreview, GeneratedSalaryLine


class SalaryUxTests(TestCase):
    setUp = fixtures.SalaryFocusTests.setUp
    new_campaign = fixtures.SalaryFocusTests.new_campaign
    sage = fixtures.SalaryFocusTests.sage
    atlas = fixtures.SalaryFocusTests.atlas
    controls = fixtures.SalaryFocusTests.controls

    def url(self, **filters):
        return reverse('reconciliation:reviews')+'?'+urlencode({'view':'controls','channel':'salary', **filters}, doseq=True)

    def post_selection(self, url, *, mode='explicit', ids=(), excluded=(), action='preview'):
        return self.client.post(url, {'action':action, 'selection':json.dumps({'mode':mode,'ids':list(ids),'excluded':list(excluded)})}, HTTP_X_REQUESTED_WITH='XMLHttpRequest')

    def test_project_search_intersects_filters_and_uses_same_counts_and_global_selection(self):
        for code in ('P10','P20','Q'):
            p = Project.objects.create(code=code, label=code)
            if code != 'Q':
                ProjectPortfolio.objects.create(user=self.user, project=p)
            self.sage(document='ODS-'+code, project=code, party='FOURNISSEUR')
            refresh_project(self.campaign, code)
        for search in ('P1', 'P10', 'fournisseur', 'ODS-P10'):
            url = self.url(q=search, project='P10', period='2026-01')
            response = self.client.get(url)
            self.assertEqual(response.context['page'].paginator.count, 1)
            self.assertEqual(response.context['search'], search)
            self.assertEqual(response.context['counts']['READY'], 1)
            self.assertEqual(self.post_selection(url, mode='all', action='selection_count').json()['count'],1)
        response = self.client.get(self.url(q='P20', project='P10'))
        self.assertEqual(response.context['page'].paginator.count, 0)
        self.assertEqual(response.context['filter_menus'][2]['selected'],['P10'])
        self.assertEqual(response.context['search'],'P20')
        response = self.client.get(self.url(q='fournisseur', project=''))
        self.assertEqual(response.context['page'].paginator.count, 2)
        generated_link = next(n['url'] for n in response.context['salary_navigation'] if n['key']=='GENERATED')
        self.assertEqual(parse_qs(urlsplit(generated_link).query)['q'],['fournisseur'])

    def test_two_pages_global_exclusion_frozen_modal_and_generation_use_same_references(self):
        for i in range(27):
            self.sage(document=f'ODS-{i:02}',label=f'Salaire {i}')
        review = self.sage(document='ODS-REVIEW',label='Cas de revue')
        self.atlas(document=review.document, label='Preuve Atlas différente',party='AUTRE',amount='-90')
        refresh_project(self.campaign, 'P')
        url = self.url(project='P', q='ODS')
        first = self.client.get(url)
        second = self.client.get(url+'&page=2')
        self.assertEqual(first.context['selection_config']['scope'],second.context['selection_config']['scope'])
        self.assertNotEqual(first.context['selection_config']['scope'],self.client.get(self.url(project='P',q='absent')).context['selection_config']['scope'])
        self.assertEqual(first.context['selection_config']['eligible_count'],27)
        self.assertNotContains(first, 'Exclure du périmètre global')
        selected = SalaryAssessment.objects.filter(campaign=self.campaign,state='READY').order_by('pk')
        excluded = selected.last()
        response = self.post_selection(url, mode='all', excluded=[excluded.pk])
        self.assertEqual(response.status_code,200)
        self.assertEqual(response.json()['count'],26)
        self.assertIn('26 écritures',response.json()['html'])
        self.assertIn('-2600,00',''.join(response.json()['html'].split()))
        operation = SalaryPreview.objects.get()
        refs = {r['ref'] for r in operation.selection}
        self.assertNotIn(excluded.entry.entry_ref, refs)
        self.assertNotIn(review.entry_ref, refs)
        fragment = self.client.get(reverse('reconciliation:salary-preview',args=[operation.pk])+'?page=2',HTTP_X_REQUESTED_WITH='XMLHttpRequest')
        self.assertEqual(fragment.status_code,200)
        self.assertIn('26 écritures',fragment.json()['html'])
        self.sage(document='ODS-NEW',label='Nouvelle écriture')
        result = self.client.post(url,{'action':'confirm','confirmation':'yes','preview':operation.pk},HTTP_X_REQUESTED_WITH='XMLHttpRequest').json()
        self.assertEqual(result['created'],26)
        self.assertEqual(set(GeneratedSalaryLine.objects.values_list('entry_ref',flat=True)),refs)
        self.assertEqual(sum(GeneratedSalaryLine.objects.values_list('amount',flat=True)),Decimal('-2600'))
        self.assertEqual(parse_qs(urlsplit(result['redirect']).query)['q'],['ODS'])
        self.assertEqual(parse_qs(urlsplit(result['redirect']).query)['project'],['P'])
        self.assertIn('q=ODS',result['generated_url'])

    def test_individual_review_is_available_without_entering_bulk_and_access_is_scoped(self):
        entry = self.sage(document='ODS-REVIEW')
        atlas = self.atlas(document=entry.document, label='Autre preuve',party='AUTRE',amount='-90')
        refresh_project(self.campaign,'P')
        assessment = SalaryAssessment.objects.get(entry=entry)
        url = self.url(salary_state='REVIEW',project='P')
        self.assertContains(self.client.get(url),'Examiner')
        self.assertEqual(self.post_selection(url,mode='all',action='selection_count').json()['count'],0)
        self.assertEqual(self.post_selection(url,ids=[assessment.pk]).status_code,422)
        response = self.post_selection(url,mode='individual',ids=[assessment.pk])
        self.assertEqual(response.status_code,200)
        self.assertIn('Contreparties Atlas proposées',response.json()['html'])
        self.assertIn(atlas.source_id,response.json()['html'])
        operation = SalaryPreview.objects.get()
        result = self.client.post(url,{'action':'confirm','confirmation':'yes','preview':operation.pk},HTTP_X_REQUESTED_WITH='XMLHttpRequest').json()
        self.assertEqual(result['created'],1)
        self.assertTrue(GeneratedSalaryLine.objects.get().verified)
        Project.objects.create(code='Q',label='Interdit')
        other = self.sage(document='ODS-PRIVATE',project='Q')
        refresh_project(self.campaign,'Q')
        private_id = SalaryAssessment.objects.get(entry=other).pk
        response = self.post_selection(self.url(project=''),ids=[private_id])
        self.assertEqual(response.status_code,422)
        self.assertNotIn('PRIVATE',response.content.decode())
        self.assertEqual(GeneratedSalaryLine.objects.count(),1)

    def test_removed_selection_and_changed_confirmation_explain_rejections(self):
        one = self.sage(document='ODS-ONE', label='Premier salaire')
        two = self.sage(document='ODS-TWO', label='Second salaire')
        refresh_project(self.campaign,'P')
        ids = list(SalaryAssessment.objects.filter(campaign=self.campaign).values_list('pk',flat=True))
        self.atlas(document=two.document,label='Contrepartie à examiner',party='AUTRE',amount='-90')
        refresh_project(self.campaign,'P')
        url = self.url(project='P')
        stale = self.client.post(url, {'campaign':str(self.campaign.pk+1), 'action':'preview',
            'selection':json.dumps({'mode':'all'})}, HTTP_X_REQUESTED_WITH='XMLHttpRequest')
        self.assertEqual(stale.status_code,422)
        self.assertIn('campagne a changé',stale.json()['error'])
        response = self.post_selection(url,ids=ids)
        self.assertEqual(response.json()['count'],1)
        self.assertIn('Écritures écartées',response.json()['html'])
        operation = SalaryPreview.objects.get()
        self.atlas(document=one.document,label='Nouvelle preuve',party='AUTRE',amount='-90')
        result = self.client.post(url,{'action':'confirm','confirmation':'yes','preview':operation.pk},HTTP_X_REQUESTED_WITH='XMLHttpRequest').json()
        self.assertEqual(result['created'],0)
        self.assertEqual(len(result['rejected']),1)
        self.assertEqual(GeneratedSalaryLine.objects.count(),0)
