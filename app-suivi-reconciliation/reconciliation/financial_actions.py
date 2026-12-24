"""Actions bornées à un contrôle, déléguées aux services métier existants."""
from decimal import Decimal
from uuid import UUID, uuid5

from django.core import signing
from django.core.exceptions import ValidationError
from django.db import transaction
from django.utils import timezone
from reconciliation_contract import money

from .business import retained_amount
from .business_forms import AllocationAmountField
from .campaign_views import inventory_for
from .incomplete_workflow import confirm_workflow, workflow_summary
from .models import CampaignAction, CampaignGlobalControl
from .partial_allocation import entry_balances
from .salary_actions import authorize, lock_current, serialize_sqlite

SALT = 'financial-piece-matching'


def sent_rows(control, user):
    return inventory_for(user).filter(campaign=control.campaign,
        project_code=control.project_code, present=True, data__bap_status='Envoyé SAGE')


def prepare_matching(control, user, selected, amounts, entry_ids, comment, request_id):
    """Ventilation explicite proposée à l'utilisateur ; aucune mutation."""
    ids = [str(pk) for pk in selected]
    if not ids or len(ids) != len(set(ids)) or len(ids) > 100:
        raise ValidationError('Sélectionnez de une à cent dépenses distinctes.')
    rows = list(sent_rows(control, user).filter(pk__in=ids).select_related('campaign', 'adjustment').order_by('pk'))
    if len(rows) != len(ids):
        raise ValidationError('Une dépense est absente ou hors du projet.')
    wanted = [str(pk) for pk in entry_ids]
    entries = list(control.campaign.sage_inventory.filter(project_code=control.project_code,
        control_key=control.key, eligible=True, pk__in=wanted).order_by('pk'))
    if not wanted or len(wanted) != len(set(wanted)) or len(entries) != len(wanted) or len(entries) > 100:
        raise ValidationError('Sélectionnez les écritures SAGE de cette pièce (cent maximum).')
    available = entry_balances(rows[0], entries)
    remaining = dict(available)
    plans = []
    field = AllocationAmountField()
    for row in rows:
        amount = field.clean(amounts.get(str(row.pk)))
        if amount == 0:
            raise ValidationError('Un rapprochement doit porter sur un montant non nul.')
        rest, allocations = amount, {}
        for entry in entries:
            capacity = remaining[entry.pk]
            if capacity is None or capacity * rest <= 0:
                continue
            part = min(abs(rest), abs(capacity)) * (1 if rest > 0 else -1)
            allocations[str(entry.pk)] = str(part)
            remaining[entry.pk] -= part
            rest -= part
            if rest == 0:
                break
        if rest:
            raise ValidationError('Les écritures SAGE sélectionnées ne couvrent pas les montants retenus.')
        plans.append(dict(id=row.pk, version=row.business_version, amount=str(amount),
            initial=str(retained_amount(row)), allocations=allocations))
    if not comment.strip():
        raise ValidationError('Justifiez le rapprochement et les éventuelles corrections.')
    try:
        UUID(str(request_id))
    except (ValueError, TypeError) as exc:
        raise ValidationError('Demande invalide. Actualisez le formulaire.') from exc
    claim = dict(control=control.pk, user=user.pk, plans=plans,
        comment=comment.strip(), request_id=str(request_id), entries=wanted,
        entry_state={str(e.pk): dict(available=str(available[e.pk]), record=e.record_id) for e in entries},
        expires_at=timezone.now().timestamp() + 1800)
    return claim, signing.dumps(claim, salt=SALT)


def matching_claim(control, user, token):
    """Lit un aperçu signé sans prolonger sa durée lors des modifications."""
    try:
        claim = signing.loads(token, salt=SALT, max_age=1800)
    except signing.BadSignature as exc:
        raise ValidationError('Aperçu périmé. Préparez à nouveau le rapprochement.') from exc
    if claim['control'] != control.pk or claim['user'] != user.pk:
        raise ValidationError('Cet aperçu appartient à un autre contrôle ou utilisateur.')
    if claim.get('expires_at', float('inf')) < timezone.now().timestamp():
        raise ValidationError('Aperçu périmé. Préparez à nouveau le rapprochement.')
    return claim


def posted_matching(claim, data):
    """Une liste explicite par dépense ; aucune association déduite de l'ordre."""
    result = {}
    field = AllocationAmountField()
    for plan in claim['plans']:
        refs = data.getlist(f"row_{plan['id']}_sage")
        amounts = data.getlist(f"row_{plan['id']}_amount")
        if not refs or len(refs) != len(amounts) or len(refs) != len(set(refs)):
            raise ValidationError('Choisissez des écritures distinctes et un montant par affectation.')
        result[str(plan['id'])] = {ref: str(field.clean(amount))
            for ref, amount in zip(refs, amounts, strict=True)}
    return result


def validate_matching(control, user, claim):
    """Rejoue les aperçus individuels et contrôle le solde partagé du lot, sans écrire."""
    allowed_entries = set(claim.get('entries', [ref for p in claim['plans'] for ref in p['allocations']]))
    rows = {r.pk: r for r in sent_rows(control, user).filter(
        pk__in=[p['id'] for p in claim['plans']]).select_related('campaign', 'adjustment')}
    entries = list(control.campaign.sage_inventory.filter(control_key=control.key,
        project_code=control.project_code, eligible=True, pk__in=allowed_entries))
    if not rows or len(entries) != len(allowed_entries):
        raise ValidationError('La sélection a changé. Préparez à nouveau le rapprochement.')
    used = {e.pk: Decimal(0) for e in entries}
    for plan in claim['plans']:
        row = rows.get(plan['id'])
        if row is None or row.business_version != plan['version']:
            raise ValidationError('Une dépense a changé. Préparez à nouveau le rapprochement.')
        from .business import line_for
        from .reexamination import assert_resolved
        assert_resolved(row)
        link = getattr(row, 'inventory_match', None)
        line = line_for(row)
        if link and link.active or line and line.version and line.state in ('VALIDATED', 'REJECTED'):
            raise ValidationError('Cette dépense a déjà une décision. Révisez-la dans son parcours dédié.')
        allocations = plan['allocations']
        if not allocations or not set(allocations).issubset(allowed_entries):
            raise ValidationError('Choisissez uniquement les écritures SAGE sélectionnées dans cet aperçu.')
        if sum((money(v) for v in allocations.values()), Decimal(0)) != money(plan['amount']):
            raise ValidationError('La somme des affectations doit être égale au montant retenu de chaque dépense Atlas.')
        summary = workflow_summary(row, user, list(allocations), dict(
            apply_correction=money(plan['amount']) != money(plan['initial']),
            corrected_amount=money(plan['amount']), correction_comment=claim['comment']),
            amounts=allocations)
        if not summary['within_tolerance']:
            raise ValidationError('Les affectations ne correspondent pas au montant Atlas retenu.')
        balances = entry_balances(row, entries)
        if claim.get('entry_state') and any(claim['entry_state'].get(str(e.pk)) !=
                dict(available=str(balances[e.pk]), record=e.record_id) for e in entries):
            raise ValidationError('Le solde ou les données SAGE ont changé. Préparez un nouvel aperçu.')
        for ref, amount in allocations.items():
            pk, amount = int(ref), money(amount)
            used[pk] += amount
            capacity = balances[pk]
            if capacity is None or capacity * used[pk] <= 0 or abs(used[pk]) > abs(capacity):
                raise ValidationError('Le montant affecté dépasse le solde SAGE disponible. Actualisez les affectations.')


@transaction.atomic
def revise_matching(control, user, token, data):
    serialize_sqlite()
    lock_current(control.campaign_id)
    authorize(user, {control.project_code})
    claim = matching_claim(control, user, token)
    allocations = posted_matching(claim, data)
    for plan in claim['plans']:
        plan['allocations'] = allocations[str(plan['id'])]
    validate_matching(control, user, claim)
    return claim, signing.dumps(claim, salt=SALT)


@transaction.atomic
def confirm_matching(control, user, token):
    serialize_sqlite()
    campaign = lock_current(control.campaign_id)
    authorize(user, {control.project_code})
    claim = matching_claim(control, user, token)
    control = CampaignGlobalControl.objects.get(pk=control.pk, campaign=campaign)
    allowed = set(sent_rows(control, user).values_list('pk', flat=True))
    targets = set(campaign.sage_inventory.filter(control_key=control.key,
        project_code=control.project_code, eligible=True).values_list('pk', flat=True))
    # Le rejeu exact passe toujours par confirm_workflow et son empreinte existante.
    completed = all(CampaignAction.objects.filter(
        request_id=uuid5(UUID(claim['request_id']), str(p['id']))).exists() for p in claim['plans'])
    if not completed:
        validate_matching(control, user, claim)
    for plan in claim['plans']:
        if plan['id'] not in allowed or not {int(pk) for pk in plan['allocations']}.issubset(targets):
            raise ValidationError('La sélection a changé. Préparez à nouveau le rapprochement.')
        correction = money(plan['amount']) != money(plan['initial'])
        confirm_workflow(plan['id'], user, entry_ids=list(plan['allocations']), amounts=plan['allocations'],
            values=dict(version=plan['version'], request_id=uuid5(UUID(claim['request_id']), str(plan['id'])),
                comment=claim['comment'], replace_existing=False, apply_correction=correction,
                corrected_amount=money(plan['amount']), correction_comment=claim['comment']))
    from .accounting import refresh_project
    refresh_project(campaign, control.project_code)
    return len(claim['plans'])
