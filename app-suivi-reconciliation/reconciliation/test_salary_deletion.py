from decimal import Decimal
from unittest.mock import patch

from django.core.exceptions import PermissionDenied
from django.test import TestCase
from django.urls import reverse

from . import test_salary_focus as fixtures
from .models import GeneratedSalaryLine, SalaryAssessment, SalaryContribution, SalaryEvent
from .salary_actions import preview, confirm, change_line, line_token
from .salary_deletion import preview_deletion, confirm_deletion


class SalaryDeletionTests(TestCase):
    setUp = fixtures.SalaryFocusTests.setUp
    new_campaign = fixtures.SalaryFocusTests.new_campaign
    sage = fixtures.SalaryFocusTests.sage
    atlas = fixtures.SalaryFocusTests.atlas
    controls = fixtures.SalaryFocusTests.controls
    assessment = fixtures.SalaryFocusTests.assessment
    generate = fixtures.SalaryFocusTests.generate

    def url(self):
        return reverse('reconciliation:salary-generated') + '?project=P&q=ODS'

    def post(self, **data):
        return self.client.post(self.url(), {'campaign':self.campaign.pk, **data}, HTTP_X_REQUESTED_WITH='XMLHttpRequest')

    def test_two_pages_exclusion_current_contributions_and_single_project_recalculation(self):
        for i in range(27):
            self.sage(document=f'ODS-{i}', label=f'Salaire {i}')
        from .accounting import refresh_project
        refresh_project(self.campaign, 'P')
        operation = preview(self.user, self.campaign, SalaryAssessment.objects.filter(campaign=self.campaign))
        confirm(self.user, operation.pk)
        rows = list(GeneratedSalaryLine.objects.order_by('pk'))
        SalaryContribution.objects.filter(line=rows[0]).update(amount=Decimal('-80'))
        SalaryContribution.objects.filter(line=rows[1]).update(included=False)
        response = self.client.get(self.url())
        self.assertEqual(response.context['page'].paginator.num_pages, 2)
        self.assertContains(response, 'salary-page-select')
        selected = self.post(action='preview', mode='all', exclude=[rows[-1].pk])
        self.assertEqual(selected.json()['count'], 26)
        operation = self.user.salarypreview_set.order_by('-created_at').first()
        self.assertEqual(Decimal(operation.scope['total']), Decimal('-2480'))
        ids = {r['id'] for r in operation.selection}
        self.assertEqual(len(ids), 26)
        self.assertEqual(GeneratedSalaryLine.objects.filter(pk__in=ids, active=True).count(), 26)
        with patch('reconciliation.accounting.refresh_project', wraps=refresh_project) as refresh:
            operation, changed = confirm_deletion(self.user, operation.pk)
            self.assertFalse(changed)
            self.assertEqual(refresh.call_count, 1)
        self.assertEqual(set(operation.result['deleted']), ids)
        self.assertEqual(SalaryEvent.objects.filter(action='DELETE').count(), 26)
        self.assertEqual(GeneratedSalaryLine.objects.filter(active=True).count(), 1)
        self.assertEqual(self.campaign.accounting_projects.get(project_code='P').atlas, Decimal('-100'))
        self.assertEqual(SalaryAssessment.objects.filter(campaign=self.campaign, state='READY').count(), 27)
        confirm_deletion(self.user, operation.pk)
        self.assertEqual(SalaryEvent.objects.filter(action='DELETE').count(), 26)

    def test_changed_amount_requires_second_confirmation_and_new_line_is_not_added(self):
        line, _ = self.generate(self.sage())
        operation = preview_deletion(self.user, self.campaign, GeneratedSalaryLine.objects.filter(pk=line.pk))
        contribution = SalaryContribution.objects.get(line=line, campaign=self.campaign)
        change_line(self.user, line.pk, line_token(line, self.campaign, contribution), 'EDIT', '-80')
        newer, _ = self.generate(self.sage(document='ODS-NEW', label='Nouveau salaire'))
        response = self.post(action='confirm_delete', preview=operation.pk)
        self.assertIn('aperçu actualisé', response.json()['html'])
        line.refresh_from_db()
        self.assertTrue(line.active)
        operation.refresh_from_db()
        self.assertEqual(operation.scope['total'], '-80')
        self.assertEqual([r['id'] for r in operation.selection], [line.pk])
        response = self.post(action='confirm_delete', preview=operation.pk)
        self.assertIn('redirect', response.json())
        self.assertTrue(GeneratedSalaryLine.objects.get(pk=newer.pk).active)
        self.assertContains(self.client.get(response.json()['redirect']), '1 ligne(s) supprimée(s).')

    def test_portfolio_revoked_and_cancellation_have_no_effect(self):
        line, _ = self.generate(self.sage())
        operation = preview_deletion(self.user, self.campaign, GeneratedSalaryLine.objects.filter(pk=line.pk))
        self.assertTrue(GeneratedSalaryLine.objects.get(pk=line.pk).active)
        from projects.models import ProjectPortfolio
        ProjectPortfolio.objects.filter(user=self.user).delete()
        self.assertEqual(self.post(action='preview', mode='explicit', entries=[line.pk]).status_code, 422)
        with self.assertRaises(PermissionDenied):
            confirm_deletion(self.user, operation.pk)
        self.assertFalse(SalaryEvent.objects.filter(action='DELETE').exists())

    def test_line_deleted_individually_updates_preview_without_other_deletions(self):
        line, _ = self.generate(self.sage())
        operation = preview_deletion(self.user, self.campaign, GeneratedSalaryLine.objects.filter(pk=line.pk))
        contribution = SalaryContribution.objects.get(line=line, campaign=self.campaign)
        change_line(self.user, line.pk, line_token(line, self.campaign, contribution), 'DELETE')
        operation, changed = confirm_deletion(self.user, operation.pk)
        self.assertTrue(changed)
        self.assertEqual(operation.selection, [])
        self.assertEqual(operation.scope['total'], '0')

    def test_multiple_projects_and_generation_endpoint_cannot_use_deletion_preview(self):
        from projects.models import Project, ProjectPortfolio
        from .accounting import refresh_project
        project = Project.objects.create(code='Q', label='Second projet')
        ProjectPortfolio.objects.create(user=self.user, project=project)
        first, _ = self.generate(self.sage())
        second, _ = self.generate(self.sage(project='Q', document='ODS-Q', amount='50'))
        operation = preview_deletion(self.user, self.campaign, GeneratedSalaryLine.objects.filter(pk__in=[first.pk, second.pk]))
        self.assertEqual(operation.scope['projects'], [{'code':'P', 'amount':'-100'}, {'code':'Q','amount':'50'}])
        self.assertEqual(operation.scope['total'], '-50')
        self.assertEqual(self.client.get(reverse('reconciliation:salary-preview', args=[operation.pk])).status_code, 404)
        from django.core.exceptions import ValidationError
        with self.assertRaises(ValidationError):
            confirm(self.user, operation.pk)
        with patch('reconciliation.accounting.refresh_project', wraps=refresh_project) as refresh:
            operation, changed = confirm_deletion(self.user, operation.pk)
            self.assertFalse(changed)
            self.assertEqual(refresh.call_count, 2)
        self.assertEqual(self.campaign.accounting_projects.get(project_code='P').atlas, 0)
        self.assertEqual(self.campaign.accounting_projects.get(project_code='Q').atlas, 0)
