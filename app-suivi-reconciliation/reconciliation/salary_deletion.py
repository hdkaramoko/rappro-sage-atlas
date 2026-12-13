"""Aperçus figés et suppression atomique des seules lignes Équinoxe."""
from datetime import timedelta
from decimal import Decimal

from django.core.exceptions import PermissionDenied, ValidationError
from django.db import transaction
from django.utils import timezone

from .models import GeneratedSalaryLine, SalaryAssessment, SalaryContribution, SalaryPreview
from .salary_actions import authorize, delete_line_record, lock_current, serialize_sqlite
from .salary_assessment import refresh_assessments


def snapshot(campaign, ids):
    lines = list(GeneratedSalaryLine.objects.filter(pk__in=ids, active=True).order_by('pk'))
    contributions = {c.line_id:c for c in SalaryContribution.objects.filter(campaign=campaign, line_id__in=ids)}
    assessments = {a.entry.entry_ref:a for a in SalaryAssessment.objects.filter(
        campaign=campaign, entry__entry_ref__in=[line.entry_ref for line in lines]).select_related('entry')}
    return [dict(id=line.pk, project=line.project_code, version=line.version,
        amount=str(line.amount), document=line.source['entry'].get('document', ''),
        contribution=str(contributions[line.pk].amount if line.pk in contributions and contributions[line.pk].included else Decimal(0)),
        assessment=assessments[line.entry_ref].fingerprint if line.entry_ref in assessments else None,
        projection=contributions[line.pk].fingerprint if line.pk in contributions else None,
        projection_state=contributions[line.pk].state if line.pk in contributions else None)
        for line in lines]


def totals(selection):
    projects = {}
    for row in selection:
        projects[row['project']] = projects.get(row['project'], Decimal(0)) + Decimal(row['contribution'])
    return {'total':str(sum(projects.values(), Decimal(0))),
            'projects':[{'code':code, 'amount':str(amount)} for code, amount in sorted(projects.items())]}


@transaction.atomic
def preview_deletion(user, campaign, rows):
    serialize_sqlite()
    campaign = lock_current(campaign.pk, require_complete=False)
    ids = list(rows.values_list('pk', flat=True))
    selection = snapshot(campaign, ids)
    if not selection:
        raise ValidationError('Sélectionnez au moins une ligne supprimable.')
    authorize(user, {row['project'] for row in selection})
    return SalaryPreview.objects.create(actor=user, campaign=campaign, selection=selection,
        scope={'kind':'DELETE', 'ids':ids, **totals(selection)})


@transaction.atomic
def confirm_deletion(user, operation_id):
    serialize_sqlite()
    operation = SalaryPreview.objects.get(pk=operation_id)
    if operation.actor_id != user.pk:
        raise PermissionDenied
    campaign = lock_current(operation.campaign_id, require_complete=False)
    operation = SalaryPreview.objects.select_for_update().get(pk=operation.pk)
    if operation.scope.get('kind') != 'DELETE':
        raise ValidationError('Aperçu de suppression invalide.')
    authorize(user, {row['project'] for row in operation.selection})
    if operation.completed:
        return operation, False
    if operation.created_at < timezone.now() - timedelta(minutes=30):
        raise ValidationError('Cet aperçu a expiré. Relancez la sélection.')
    projects = {row['project'] for row in operation.selection}
    for code in sorted(projects):
        refresh_assessments(campaign, code)
    fingerprints = {a.entry.entry_ref:a.fingerprint for a in SalaryAssessment.objects.filter(
        campaign=campaign, project_code__in=projects).select_related('entry')}
    refs = dict(GeneratedSalaryLine.objects.filter(pk__in=operation.scope['ids']).values_list('pk','entry_ref'))
    changed_projects = {row['project'] for row in operation.selection
        if fingerprints.get(refs.get(row['id'])) != row['assessment']}
    from .accounting import refresh_project
    for code in sorted(changed_projects):
        refresh_project(campaign, code)
    current = snapshot(campaign, operation.scope['ids'])
    authorize(user, {row['project'] for row in current})
    if current != operation.selection:
        # Le périmètre initial reste figé, même si d'autres lignes sont apparues.
        operation.selection = current
        operation.scope.update(totals(current))
        operation.save(update_fields=['selection', 'scope'])
        return operation, True
    lines = GeneratedSalaryLine.objects.select_for_update().filter(pk__in=[r['id'] for r in current], active=True)
    evidence = {a.entry.entry_ref:a.evidence for a in SalaryAssessment.objects.filter(
        campaign=campaign, project_code__in=projects).select_related('entry')}
    deleted = []
    for line in lines:
        delete_line_record(user, campaign, line, evidence.get(line.entry_ref))
        deleted.append(line.pk)
    from .accounting import refresh_project
    for code in sorted(projects):
        refresh_project(campaign, code)
    operation.completed = True
    operation.result = {'deleted':deleted}
    operation.save(update_fields=['completed', 'result'])
    return operation, False
