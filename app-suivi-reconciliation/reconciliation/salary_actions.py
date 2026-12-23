"""Confirmations atomiques, sélections figées et historique du focus salarial."""
from collections import defaultdict
from datetime import timedelta
from decimal import Decimal
from django.core import signing
from django.core.exceptions import PermissionDenied, ValidationError
from django.db import IntegrityError, transaction, connection
from django.db.models import F
from django.utils import timezone
from reconciliation_contract import money
from .models import (Campaign, GeneratedSalaryLine, SalaryAssessment, ImportRevision,
                     SalaryEvent, SalaryPreview)
from .salary_assessment import refresh_assessments, supported


def serialize_sqlite():
    # SQLite n'implémente pas SELECT FOR UPDATE : obtenir le verrou d'écriture
    # avant toute lecture de la transaction, sans incrémenter la révision.
    if connection.vendor == 'sqlite':
        ImportRevision.objects.filter(pk=1).update(revision=F('revision'))


def authorize(user, codes):
    from .campaign_views import projects_for
    allowed = set(projects_for(user).filter(code__in=codes).values_list('code', flat=True))
    if not user.is_authenticated or not user.is_active or set(codes) - allowed:
        raise PermissionDenied


def lock_current(campaign_id, *, require_complete=True):
    # Même ordre de verrouillage que les actions existantes et la publication.
    campaign = Campaign.all_objects.select_for_update().get(pk=campaign_id)
    if not campaign.is_current or not campaign.published or require_complete and not supported(campaign):
        raise ValidationError('Campagne close ou inventaire incomplet. Actualisez la sélection.')
    return campaign


@transaction.atomic
def preview(user, campaign, rows, *, individual=False, scope=None, allow_review=False):
    serialize_sqlite()
    campaign = lock_current(campaign.pk)
    selected = list(rows.select_related('entry').order_by('pk'))
    if not selected:
        raise ValidationError('Sélectionnez au moins une écriture disponible.')
    authorize(user, {a.project_code for a in selected})
    if individual and len(selected) != 1:
        raise ValidationError('Un examen individuel porte sur une seule écriture.')
    for a in selected:
        if a.state != 'READY' and not ((individual or allow_review) and a.state == 'REVIEW'):
            raise ValidationError('La sélection contient des écritures non générables.')
    refs = {a.entry.entry_ref for a in selected}
    if GeneratedSalaryLine.objects.filter(entry_ref__in=refs, active=True).exists():
        raise ValidationError('Une ligne existe déjà. Actualisez la sélection.')
    selection = [dict(id=a.pk, fingerprint=a.fingerprint, ref=a.entry.entry_ref,
                      amount=a.entry.data['entry']['amount'], project=a.project_code,
                      document=a.entry.document, label=a.entry.data['entry'].get('label', '')) for a in selected]
    return SalaryPreview.objects.create(campaign=campaign, actor=user, selection=selection,
        scope={**(scope or {}), 'individual': individual, 'allow_review': allow_review,
               'total': str(sum((money(a['amount']) for a in selection), Decimal(0)))})


@transaction.atomic
def confirm(user, preview_id):
    serialize_sqlite()
    initial = SalaryPreview.objects.get(pk=preview_id)
    if initial.actor_id != user.pk:
        raise PermissionDenied
    campaign = lock_current(initial.campaign_id)
    operation = SalaryPreview.objects.select_for_update().get(pk=preview_id)
    if operation.scope.get('kind') == 'DELETE':
        raise ValidationError('Cet aperçu concerne une suppression.')
    authorize(user, {row['project'] for row in operation.selection})
    if operation.completed:
        return operation.result
    if operation.created_at < timezone.now() - timedelta(minutes=30):
        raise ValidationError('Cet aperçu a expiré. Actualisez la sélection.')
    by_project = defaultdict(list)
    for row in operation.selection:
        if row['id'] in operation.scope.get('excluded', []):
            continue
        by_project[row['project']].append(row)
    created, rejected = [], []
    from .accounting import refresh_project
    for project, selected in by_project.items():
        from .models import CampaignGlobalControl
        financial = operation.scope.get('financial_control')
        control = CampaignGlobalControl.objects.filter(pk=financial, campaign=campaign,
            project_code=project).first() if financial else None
        if financial and not control:
            raise ValidationError('Le contrôle financier a changé. Actualisez la sélection.')
        refresh_assessments(campaign, project, control_key=control.key if control else None)
        assessments = {a.pk: a for a in SalaryAssessment.objects.filter(pk__in=[r['id'] for r in selected], campaign=campaign).select_related('entry')}
        existing = set(GeneratedSalaryLine.objects.filter(active=True, entry_ref__in=[r['ref'] for r in selected]).values_list('entry_ref', flat=True))
        additions = []
        evidence_by_ref = {a.entry.entry_ref: a.evidence for a in assessments.values()}
        for row in selected:
            a = assessments.get(row['id'])
            if row['ref'] in existing:
                rejected.append({'ref': row['ref'], 'reason': 'Une génération active existe déjà.'})
            elif (not a or a.fingerprint != row['fingerprint'] or a.entry.entry_ref != row['ref']
                  or a.state not in (('READY', 'REVIEW') if operation.scope.get('individual') or operation.scope.get('allow_review') else ('READY',))):
                rejected.append({'ref': row['ref'], 'reason': 'Situation modifiée : actualisez et examinez les nouvelles preuves avant confirmation.'})
            else:
                additions.append(GeneratedSalaryLine(entry_ref=row['ref'], project_code=project,
                    fiscal_year=a.entry.fiscal_year, origin_campaign=campaign, source=a.entry.data,
                    amount=money(row['amount']), actor=user, verified=a.state == 'REVIEW', review_fingerprint=a.fingerprint))
        try:
            with transaction.atomic():
                GeneratedSalaryLine.objects.bulk_create(additions, batch_size=500)
        except IntegrityError as exc:
            raise ValidationError('Une génération concurrente existe. Actualisez la sélection.') from exc
        SalaryEvent.objects.bulk_create([SalaryEvent(line=line, campaign=campaign, actor=user, action='GENERATE',
            data={'preview': str(operation.pk), 'amount': str(line.amount), 'verified': line.verified,
                  'evidence': evidence_by_ref[line.entry_ref]}) for line in additions], batch_size=500)
        created += [line.pk for line in additions]
        if additions:
            refresh_project(campaign, project)
    operation.completed = True
    operation.result = {'created': created, 'rejected': rejected}
    operation.save(update_fields=['completed', 'result'])
    return operation.result


def line_token(line, campaign, contribution):
    return signing.dumps([line.pk, line.version, campaign.pk, contribution.fingerprint if contribution else None], salt='salary-line')


@transaction.atomic
def change_line(user, line_id, token, action, amount=None):
    serialize_sqlite()
    if action not in ('DELETE', 'KEEP', 'UPDATE', 'EDIT'):
        raise ValidationError('Action inconnue.')
    try:
        payload = signing.loads(token, salt='salary-line', max_age=1800)
    except signing.BadSignature as exc:
        raise ValidationError('Confirmation périmée. Actualisez la page.') from exc
    campaign = lock_current(payload[2], require_complete=action != 'DELETE')
    line = GeneratedSalaryLine.objects.select_for_update().get(pk=line_id)
    authorize(user, {line.project_code})
    if payload[:2] != [line.pk, line.version] or not line.active:
        raise ValidationError('Cette ligne a changé. Actualisez la page.')
    refresh_assessments(campaign, line.project_code)
    options = list(SalaryAssessment.objects.filter(campaign=campaign, entry__entry_ref=line.entry_ref).select_related('entry')[:2])
    a = options[0] if len(options) == 1 else None
    from reconciliation_contract import digest
    fingerprint = digest([a.fingerprint if a else None, line.version])
    if fingerprint != payload[3] and not (action == 'DELETE' and payload[3] is None and a is None):
        raise ValidationError('De nouveaux éléments sont disponibles. Examinez-les avant une nouvelle confirmation.')
    before = str(line.amount)
    if action == 'DELETE':
        delete_line_record(user, campaign, line, a.evidence if a else None)
        from .accounting import refresh_project
        refresh_project(campaign, line.project_code)
        return
    else:
        if not a or a.state not in ('READY', 'REVIEW'):
            raise ValidationError('La source est indisponible, réservée ou déjà couverte par Atlas.')
        if action == 'UPDATE':
            line.amount = money(a.entry.data['entry']['amount'])
        elif action == 'EDIT':
            from .salary_fields import ExactEuroField
            line.amount = ExactEuroField().to_python(str(amount).strip().replace(',', '.'))
        line.review_fingerprint = a.fingerprint
        line.verified = True
    line.version += 1
    line.save(update_fields=['active', 'amount', 'version', 'review_fingerprint', 'verified'])
    SalaryEvent.objects.create(line=line, campaign=campaign, actor=user, action=action,
        data={'before': before, 'after': str(line.amount), 'evidence': a.evidence if a else None})
    from .accounting import refresh_project
    refresh_project(campaign, line.project_code)


def delete_line_record(user, campaign, line, evidence):
    """Suppression logique et audit communs aux parcours individuel et collectif."""
    line.active = False
    line.version += 1
    line.save(update_fields=['active', 'version'])
    SalaryEvent.objects.create(line=line, campaign=campaign, actor=user, action='DELETE',
        data={'before':str(line.amount), 'after':str(line.amount), 'evidence':evidence})


@transaction.atomic
def reconcile(user, preview_id, candidate_id):
    """Même verrou campagne que la génération ; validation et audit métier partagés."""
    serialize_sqlite()
    operation = SalaryPreview.objects.get(pk=preview_id)
    if operation.actor_id != user.pk:
        raise PermissionDenied
    campaign = lock_current(operation.campaign_id)
    operation = SalaryPreview.objects.select_for_update().get(pk=preview_id)
    if operation.completed or not operation.scope.get('individual') or operation.created_at < timezone.now() - timedelta(minutes=30):
        raise ValidationError('Examen terminé ou périmé. Actualisez la page.')
    row = operation.selection[0]
    authorize(user, {row['project']})
    refresh_assessments(campaign, row['project'])
    a = SalaryAssessment.objects.select_related('entry').get(pk=row['id'], campaign=campaign)
    if a.state != 'REVIEW' or a.fingerprint != row['fingerprint'] or GeneratedSalaryLine.objects.filter(entry_ref=row['ref'], active=True).exists():
        raise ValidationError('Cette écriture a changé ou est déjà utilisée. Actualisez la page.')
    candidates = {str(c['id']): c for c in a.evidence.get('candidates', [])}
    if str(candidate_id) not in candidates:
        raise ValidationError('Choisissez une contrepartie Atlas proposée.')
    from .models import CampaignInventory
    from .business import confirm_inventory_link
    inventory = CampaignInventory.objects.get(pk=candidate_id, campaign=campaign, project_code=a.project_code, present=True)
    confirm_inventory_link(inventory.pk, user, entry_ids=[a.entry_id],
        comment='Correspondance confirmée après comparaison dans le focus réaffectations de salaire.',
        expected_version=candidates[str(candidate_id)]['version'])
    operation.completed = True
    operation.result = {'created': [], 'rejected': [], 'matched': inventory.pk}
    operation.save(update_fields=['completed', 'result'])
    from .accounting import refresh_project
    refresh_project(campaign, a.project_code)

