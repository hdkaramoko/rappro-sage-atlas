"""Fragments du contrôle financier : consultation différée et actions locales."""
from decimal import Decimal
from uuid import uuid4

from django.contrib.auth.decorators import login_required
from django.core.exceptions import ValidationError
from django.core.paginator import Paginator
from django.db import transaction
from django.db.models import Q
from django.http import JsonResponse
from django.shortcuts import get_object_or_404, render
from django.views.decorators.http import require_http_methods
from reconciliation_contract import money

from .financial_actions import (
    confirm_matching,
    matching_claim,
    posted_matching,
    prepare_matching,
    revise_matching,
    sent_rows,
)
from .global_views import financial_result, global_controls_for
from .models import GeneratedSalaryLine, SalaryAssessment, SalaryPreview
from .salary_actions import change_line, confirm, lock_current, preview, serialize_sqlite
from .salary_assessment import refresh_assessments


def generation_candidates(control):
    """Préfiltre SQL ; le diagnostic complet est chargé à l'ouverture seulement."""
    from .models import ControlContribution, ManualAllocation
    rows = control.campaign.sage_inventory.filter(control_key=control.key,
        project_code=control.project_code, eligible=True)
    data = control.current_data or control.data
    if data.get('state') == 'EQUILIBRE' and data.get('atlas_count', 0):
        return rows.none()
    refs = [ref for group in ControlContribution.objects.filter(control__campaign=control.campaign,
        control__key=control.key, line__state='VALIDATED').values_list('entries', flat=True) for ref in group]
    return rows.exclude(entry_ref__in=GeneratedSalaryLine.objects.filter(active=True).values('entry_ref')).exclude(
        pk__in=ManualAllocation.objects.filter(active=True, link__active=True,
            entry__campaign=control.campaign).values('entry_id')).exclude(entry_ref__in=refs)


def generation_rows(control):
    existing = set(GeneratedSalaryLine.objects.filter(active=True,
        project_code=control.project_code, fiscal_year=control.campaign.fiscal_year).values_list('entry_ref', flat=True))
    candidates = set(generation_candidates(control).values_list('pk', flat=True))
    rows = [a for a in refresh_assessments(control.campaign, control.project_code, persist=False, control_key=control.key)
            if a.entry_id in candidates and a.entry.entry_ref not in existing
            and a.state in ('READY', 'REVIEW')]
    for row in rows:
        row.nature = row.entry.data.get('attributes', {}).get('Nature de dépenses', '')
    return rows


def matching_context(control, user, claim, token, *, verified=False):
    """Les références de l'éditeur restent bornées à la sélection signée initiale."""
    from .partial_allocation import entry_balances
    entries = list(control.campaign.sage_inventory.filter(
        control_key=control.key, pk__in=claim['entries']).order_by('pk'))
    rows = {r.pk: r for r in sent_rows(control, user).filter(pk__in=[p['id'] for p in claim['plans']])}
    balances = entry_balances(rows[claim['plans'][0]['id']], entries)
    used = {str(e.pk): sum((money(p['allocations'].get(str(e.pk), '0'))
        for p in claim['plans']), Decimal(0)) for e in entries}
    for entry in entries:
        entry.nature = entry.data.get('attributes', {}).get('Nature de dépenses', '')
        entry.available = balances[entry.pk]
        entry.remaining = entry.available - used[str(entry.pk)] if entry.available is not None else None
    by_id = {str(e.pk): e for e in entries}
    for plan in claim['plans']:
        plan['source'] = rows[plan['id']]
        plan['parts'] = [(by_id[pk].data['entry'], amount) for pk, amount in plan['allocations'].items()]
        plan['editor_parts'] = list(plan['allocations'].items())
    total = sum((money(p['amount']) for p in claim['plans']), Decimal(0))
    return dict(control=control, plans=claim['plans'], token=token, total=total,
        matching_entries=entries, matching_editable=len(entries) > 1, matching_verified=verified,
        gap=money(control.result['gap']) + total if money(control.result.get('gap')) is not None else None)


@login_required
@require_http_methods(['GET', 'POST'])
def control_actions(request, pk):
    control = get_object_or_404(global_controls_for(request.user).select_related('accounting'), pk=pk)
    financial_result(control)
    if control.campaign.inventory_state != 'FULL':
        return JsonResponse({'error': 'Inventaire complet requis.'}, status=422)
    if request.method == 'POST':
        try:
            action = request.POST.get('action')
            if action == 'match_preview':
                claim, token = prepare_matching(control, request.user, request.POST.getlist('atlas'),
                    {key[7:]: value for key, value in request.POST.items() if key.startswith('amount_')},
                    request.POST.getlist('sage'), request.POST.get('comment', ''), request.POST.get('request_id'))
                return render(request, 'reconciliation/financial_confirmation.html',
                    matching_context(control, request.user, claim, token))
            if action == 'match_revise':
                claim, token = revise_matching(control, request.user, request.POST.get('token', ''), request.POST)
                return render(request, 'reconciliation/financial_confirmation.html',
                    matching_context(control, request.user, claim, token, verified=True))
            if action == 'match_confirm':
                if any(key.startswith('row_') for key in request.POST):
                    claim = matching_claim(control, request.user, request.POST.get('token', ''))
                    posted = posted_matching(claim, request.POST)
                    if any({k: money(v) for k,v in posted[str(p['id'])].items()} !=
                           {k: money(v) for k,v in p['allocations'].items()} for p in claim['plans']):
                        raise ValidationError('Les affectations ont changé. Vérifiez le plan avant de confirmer.')
                count = confirm_matching(control, request.user, request.POST.get('token', ''))
                return JsonResponse({'success': f'{count} dépense(s) rapprochée(s).'})
            if action == 'generate_preview':
                with transaction.atomic():
                    serialize_sqlite()
                    campaign = lock_current(control.campaign_id)
                    refresh_assessments(campaign, control.project_code, control_key=control.key)
                    ids = request.POST.getlist('sage')
                    rows = SalaryAssessment.objects.filter(campaign=campaign, entry__control_key=control.key,
                        project_code=control.project_code, entry_id__in=ids)
                    if not ids or rows.count() != len(set(ids)):
                        raise ValidationError('Sélectionnez des lignes SAGE de cette pièce.')
                    documents = list(rows.values_list('entry__document', flat=True).distinct())
                    if len(documents) != 1:
                        raise ValidationError('Une génération doit porter sur un seul numéro de pièce SAGE.')
                    review = rows.filter(state='REVIEW').exists()
                    if review and request.POST.get('review_checked') != 'yes':
                        raise ValidationError('Vérifiez les correspondances Atlas proposées avant de générer.')
                    operation = preview(request.user, campaign, rows, allow_review=review,
                        scope={'financial_control': control.pk, 'financial_document': documents[0]})
                return render(request, 'reconciliation/financial_confirmation.html',
                    dict(control=control, operation=operation, total=operation.scope['total'],
                         gap=money(control.result['gap']) + money(operation.scope['total']) if money(control.result.get('gap')) is not None else None))
            if action == 'generate_confirm':
                operation = get_object_or_404(SalaryPreview, pk=request.POST.get('preview'), actor=request.user,
                    campaign=control.campaign, scope__financial_control=control.pk)
                result = confirm(request.user, operation.pk)
                return JsonResponse({'success': f"{len(result['created'])} écriture(s) créée(s).",
                    'warnings': [r['reason'] for r in result['rejected']]})
            if action == 'delete_generated':
                line = get_object_or_404(GeneratedSalaryLine, pk=request.POST.get('line'),
                    project_code=control.project_code, contributions__campaign=control.campaign,
                    contributions__entry__control_key=control.key)
                change_line(request.user, line.pk, request.POST.get('token', ''), 'DELETE')
                return JsonResponse({'success': 'Génération annulée.'})
            raise ValidationError('Action inconnue.')
        except (ValidationError, ValueError, TypeError) as exc:
            return JsonResponse({'error': '; '.join(exc.messages) if isinstance(exc, ValidationError)
                                 else 'Sélection invalide.'}, status=422)
    mode = request.GET.get('mode', 'sent')
    context = dict(control=control, mode=mode, request_id=uuid4(),
        editable=control.campaign.is_current and control.campaign.published)
    if mode == 'generation':
        rows = generation_rows(control)
        documents = sorted({a.entry.document for a in rows})
        document = request.GET.get('document', documents[0] if documents else '')
        rows = [a for a in rows if a.entry.document == document]
        context.update(documents=documents, document=document)
        context['generation_rows'] = rows
        context['has_review'] = any(a.state == 'REVIEW' for a in rows)
    else:
        rows = sent_rows(control, request.user).select_related('campaign', 'adjustment', 'inventory_match')
        search = request.GET.get('q', '').strip()
        if search:
            rows = rows.filter(Q(source_id__icontains=search) | Q(data__display_bap__icontains=search)
                | Q(data__sage_bap_number__icontains=search) | Q(data__atlas_label__icontains=search)
                | Q(data__sage_label__icontains=search) | Q(data__sage_third_party_code__icontains=search))
        third_party = request.GET.get('third_party', '').strip()
        if third_party:
            rows = rows.filter(data__sage_third_party_code__icontains=third_party)
        page = Paginator(rows.order_by('source_id', 'pk'), 25).get_page(request.GET.get('sent_page'))
        from .business import retained_amount, source_amount
        from .presentation import inventory_baps
        baps = inventory_baps(list(page), control.campaign)
        for row in page:
            row.initial_amount, row.retained = source_amount(row), retained_amount(row)
            row.bap = baps[row.pk]
            row.linked = bool(getattr(row, 'inventory_match', None) and row.inventory_match.active)
        # Présentation seulement : même solde que l'aperçu métier, calculé
        # pour une dépense sans affectation à remplacer. Ne pas afficher le
        # montant source comme une capacité encore disponible.
        entries = list(control.campaign.sage_inventory.filter(control_key=control.key,
            project_code=control.project_code, eligible=True).order_by('pk'))
        anchor = sent_rows(control, request.user).filter(
            Q(inventory_match__isnull=True) | Q(inventory_match__active=False)).order_by('pk').first()
        from .partial_allocation import entry_balances
        balances = entry_balances(anchor, entries) if anchor else {}
        for entry in entries:
            entry.entry_available = balances.get(entry.pk)
        context.update(page=page, search=search, third_party=third_party,
            page_range=page.paginator.get_elided_page_range(page.number), sage_entries=entries)
    return render(request, 'reconciliation/financial_panel.html', context)
