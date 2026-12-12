from decimal import Decimal

from django.core.exceptions import ValidationError
from django.urls import reverse
from django.test import TestCase

from .test_salary_focus import SalaryFocusTests
from .models import SalaryAssessment, SalaryContribution, ManualAllocation, GeneratedSalaryLine
from .salary_actions import preview, confirm, reconcile, change_line, line_token


class SalaryEvolutionTests(TestCase):
    setUp = SalaryFocusTests.setUp
    new_campaign = SalaryFocusTests.new_campaign
    sage = SalaryFocusTests.sage
    atlas = SalaryFocusTests.atlas
    controls = SalaryFocusTests.controls
    assessment = SalaryFocusTests.assessment
    generate = SalaryFocusTests.generate

    def test_legacy_candidate_project_is_loaded_from_atlas_source(self):
        entry = self.sage(label='Source salaire')
        self.atlas(document=entry.document, label='Autre libellé')
        assessment = self.assessment(entry)
        for candidate in assessment.evidence['candidates']:
            candidate.pop('project', None)
        assessment.save(update_fields=['evidence'])
        operation = preview(self.user, self.campaign, SalaryAssessment.objects.filter(pk=assessment.pk), individual=True)
        from .salary_views import confirmation_context
        context = confirmation_context(operation)
        self.assertEqual(context['review_assessment'].evidence['candidates'][0]['project'], 'P')
        assessment.refresh_from_db()
        self.assertNotIn('project', assessment.evidence['candidates'][0])

    def test_manual_amount_updates_signed_cadrage_and_audit(self):
        entry = self.sage()
        line, _ = self.generate(entry)
        source = line.source.copy()
        contribution = SalaryContribution.objects.get(line=line, campaign=self.campaign)
        change_line(self.user, line.pk, line_token(line, self.campaign, contribution), 'EDIT', '-42,25')
        line.refresh_from_db()
        self.assertEqual(line.amount, Decimal('-42.25'))
        self.assertEqual(line.source, source)
        self.assertEqual(self.campaign.accounting_projects.get(project_code='P').atlas, Decimal('-42.25'))
        self.assertEqual(line.events.get(action='EDIT').data['before'], '-100')
        detail = self.client.get(reverse('reconciliation:salary-detail', args=[line.pk]))
        self.assertContains(detail, 'Montant modifié manuellement')
        self.assertNotContains(detail, 'Décision et preuves enregistrées')
        contribution.refresh_from_db()
        for invalid in ('NaN', 'Infinity', '0.0000000001', 'invalide'):
            with self.assertRaises(ValidationError):
                change_line(self.user, line.pk, line_token(line, self.campaign, contribution), 'EDIT', invalid)

    def test_real_match_prevents_generation_from_previous_preview(self):
        entry = self.sage(label='Source salaire')
        atlas = self.atlas(document=entry.document, label='Autre libellé')
        assessment = self.assessment(entry)
        self.assertEqual(assessment.state, 'REVIEW')
        rows = SalaryAssessment.objects.filter(pk=assessment.pk)
        operation = preview(self.user, self.campaign, rows, individual=True)
        generation = preview(self.user, self.campaign, rows, individual=True)
        reconcile(self.user, operation.pk, atlas.pk)
        self.assertTrue(ManualAllocation.objects.filter(entry=entry, link__inventory=atlas, active=True).exists())
        self.assertFalse(confirm(self.user, generation.pk)['created'])
        self.assertFalse(GeneratedSalaryLine.objects.exists())

    def test_generated_line_prevents_match_from_previous_preview(self):
        entry = self.sage(label='Source salaire')
        atlas = self.atlas(document=entry.document, label='Autre libellé')
        assessment = self.assessment(entry)
        rows = SalaryAssessment.objects.filter(pk=assessment.pk)
        operation = preview(self.user, self.campaign, rows, individual=True)
        generation = preview(self.user, self.campaign, rows, individual=True)
        confirm(self.user, generation.pk)
        with self.assertRaises(ValidationError):
            reconcile(self.user, operation.pk, atlas.pk)

    def test_column_filters_apply_before_global_selection(self):
        ready = self.sage(document='ODS-READY', label='Sans candidate')
        review = self.sage(document='ODS-REVIEW', label='Autre salaire')
        self.atlas(document=review.document, amount='-90', label='Candidat')
        self.assessment(ready)
        url = reverse('reconciliation:reviews') + '?view=controls&channel=salary&salary_state=ALL&counterpart=with&entry_availability=full'
        response = self.client.get(url)
        self.assertEqual([a.entry_id for a in response.context['page']], [review.pk])
        self.assertContains(response, 'Contrepartie Atlas')
        self.assertContains(response, 'Disponible en totalité')

    def test_multiple_candidates_require_explicit_choice_and_stale_review_is_refused(self):
        entry = self.sage(label='Source salaire')
        first = self.atlas(document=entry.document, label='Première candidate')
        second = self.atlas(document=entry.document, label='Seconde candidate')
        assessment = self.assessment(entry)
        operation = preview(self.user, self.campaign, SalaryAssessment.objects.filter(pk=assessment.pk), individual=True)
        response = self.client.get(reverse('reconciliation:salary-preview', args=[operation.pk]), HTTP_X_REQUESTED_WITH='XMLHttpRequest')
        html = response.json()['html']
        self.assertIn(first.source_id, html)
        self.assertIn(second.source_id, html)
        self.assertNotIn('checked', html)
        with self.assertRaises(ValidationError):
            reconcile(self.user, operation.pk, '')
        second.business_version += 1
        second.save(update_fields=['business_version'])
        with self.assertRaises(ValidationError):
            reconcile(self.user, operation.pk, second.pk)
        self.assertFalse(ManualAllocation.objects.exists())

    def test_review_refresh_after_match_generation_and_refusal(self):
        entry = self.sage(document='ODS-REVIEW', label='Source salaire')
        atlas = self.atlas(document=entry.document, label='Autre libellé')
        assessment = self.assessment(entry)
        url = reverse('reconciliation:reviews') + '?view=controls&channel=salary&salary_state=REVIEW&q=ODS-REVIEW&project=P&counterpart=without&entry_availability=used'
        response = self.client.get(url)
        self.assertEqual(len(response.context['page']), 1)
        self.assertNotContains(response, 'salary-counterpart')
        self.assertNotContains(response, 'Disponibilité de la pièce')
        self.assertNotContains(response, 'salary-page-select')
        self.assertContains(response, '1 candidat')
        rows = SalaryAssessment.objects.filter(pk=assessment.pk)
        operation = preview(self.user, self.campaign, rows, individual=True)
        refused = self.client.post(url, {'action':'reconcile', 'preview':operation.pk, 'candidate':''}, HTTP_X_REQUESTED_WITH='XMLHttpRequest')
        self.assertEqual(refused.status_code, 422)
        self.assertEqual(len(self.client.get(url).context['page']), 1)
        matched = self.client.post(url, {'action':'reconcile', 'preview':operation.pk, 'candidate':atlas.pk}, HTTP_X_REQUESTED_WITH='XMLHttpRequest')
        self.assertEqual(matched.status_code, 200)
        refreshed = self.client.get(matched.json()['redirect'])
        self.assertEqual(len(refreshed.context['page']), 0)
        self.assertEqual(refreshed.context['counts'].get('REVIEW', 0), 0)
        self.assertEqual(refreshed.context['search'], 'ODS-REVIEW')
        self.assertFalse(GeneratedSalaryLine.objects.exists())
        entry = self.sage(document='ODS-REVIEW-2', label='Source deux')
        self.atlas(document=entry.document, amount='-90', label='Autre candidate')
        assessment = self.assessment(entry)
        operation = preview(self.user, self.campaign, SalaryAssessment.objects.filter(pk=assessment.pk), individual=True)
        generated = self.client.post(url, {'action':'confirm', 'confirmation':'yes', 'preview':operation.pk}, HTTP_X_REQUESTED_WITH='XMLHttpRequest')
        self.assertEqual(generated.json()['created'], 1)
        refreshed = self.client.get(generated.json()['redirect'])
        self.assertEqual(len(refreshed.context['page']), 0)
        self.assertEqual(refreshed.context['counts'].get('REVIEW', 0), 0)
        self.assertContains(self.client.get(generated.json()['generated_url']), 'ODS-REVIEW-2')

    def test_review_no_candidates_and_per_candidate_comment(self):
        from .models import ManualReconciliation
        entry = self.sage(label='Source salaire')
        first = self.atlas(document=entry.document, label='Candidate libre')
        second = self.atlas(document=entry.document, label='Candidate affectée')
        ManualReconciliation.objects.create(inventory=second, amount='-100')
        assessment = self.assessment(entry)
        operation = preview(self.user, self.campaign, SalaryAssessment.objects.filter(pk=assessment.pk), individual=True)
        response = self.client.get(reverse('reconciliation:salary-preview', args=[operation.pk]), HTTP_X_REQUESTED_WITH='XMLHttpRequest')
        html = response.json()['html']
        self.assertIn('<th>Commentaire</th>', html)
        self.assertIn('Écriture déjà affectée.', html)
        self.assertIn('Date comptable', html)
        self.assertNotIn('La génération ajoute', html)
        from .salary_views import confirmation_context
        candidates = confirmation_context(operation)['review_assessment'].evidence['candidates']
        self.assertTrue(next(c for c in candidates if c['id'] == first.pk)['match_allowed'])
        self.assertFalse(next(c for c in candidates if c['id'] == second.pk)['match_allowed'])
        assessment.evidence['candidates'] = []
        assessment.evidence['candidate_count'] = 0
        assessment.save(update_fields=['evidence'])
        url = reverse('reconciliation:reviews') + '?view=controls&channel=salary&salary_state=REVIEW'
        self.assertContains(self.client.get(url), 'Aucun candidat identifié')
        fragment = self.client.get(reverse('reconciliation:salary-preview', args=[operation.pk]), HTTP_X_REQUESTED_WITH='XMLHttpRequest').json()['html']
        self.assertIn('Aucune candidate disponible', fragment)
