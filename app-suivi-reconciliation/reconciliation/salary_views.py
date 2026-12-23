"""Focus salarial : consultations paginées et confirmations serveur."""
from decimal import Decimal
from datetime import date
from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.core.exceptions import ValidationError
from django.core.paginator import Paginator
from django.db.models import Exists, OuterRef, Q, Count
from django.http import Http404, JsonResponse
from django.shortcuts import get_object_or_404, redirect, render
from django.template.loader import render_to_string
from django.urls import reverse
from django.views.decorators.http import require_http_methods
from .campaign_views import projects_for
from .models import Campaign, SalaryAssessment, GeneratedSalaryLine, SalaryContribution, SalaryPreview
from .salary_assessment import supported, salary_entries
from .salary_actions import preview, confirm, line_token, change_line, reconcile
from .salary_ux import search_rows, navigation, posted_selection, resolve_selection, assessment_filters

STATES = [('READY', 'À générer'), ('REVIEW', 'À vérifier'), ('ALL', 'Toutes')]
LABELS = {'READY': 'À générer', 'REVIEW': 'À vérifier', 'BLOCKED': 'Génération indisponible', 'COVERED': 'Couverte par Atlas'}


def visible_assessments(user, campaign):
    generated = GeneratedSalaryLine.objects.filter(active=True, entry_ref=OuterRef('entry__entry_ref'))
    return SalaryAssessment.objects.filter(campaign=campaign, entry__in=salary_entries(campaign), project_code__in=projects_for(user).values('code')).annotate(generated=Exists(generated))


def confirmation_context(operation, *, page_number=1):
    page = Paginator(operation.selection, 25).get_page(page_number)
    excluded = set(operation.scope.get('excluded', []))
    assessment = SalaryAssessment.objects.filter(pk=operation.selection[0]['id']).first() if operation.scope.get('individual') else None
    match_available = False
    if assessment:
        from .models import CampaignInventory
        from .business import selection_summary
        sources = {r.pk:r for r in CampaignInventory.objects.filter(
            campaign=operation.campaign, project_code=assessment.project_code, present=True,
            pk__in=[c['id'] for c in assessment.evidence.get('candidates', [])])}
        for candidate in assessment.evidence.get('candidates', []):
            source = sources.get(candidate['id'])
            # Les évaluations enregistrées avant l'ajout du projet peuvent
            # encore contenir des candidates sans ce champ d'affichage.
            candidate['project'] = source.project_code if source else None
            try:
                if not source:
                    raise ValidationError('Contrepartie indisponible.')
                link = getattr(source, 'inventory_match', None)
                if link and link.active:
                    raise ValidationError('Écriture déjà affectée.')
                summary = selection_summary(source, operation.actor, [assessment.entry_id])
                candidate['blocked_reason'] = ' '.join(summary['alerts'])
            except ValidationError as exc:
                candidate['blocked_reason'] = '; '.join(exc.messages)
            candidate['match_allowed'] = not candidate.get('blocked_reason')
            match_available |= candidate['match_allowed']
    return dict(operation=operation, page=page, selected_count=len(operation.selection)-len(excluded),
                match_available=match_available,
                review_assessment=assessment, discarded=operation.scope.get('discarded', []),
                page_range=page.paginator.get_elided_page_range(page.number),
                return_url=reverse('reconciliation:reviews')+'?'+operation.scope.get('filters', ''))


@login_required
@require_http_methods(['GET', 'POST'])
def workspace(request):
    state = request.GET.get('salary_state', 'READY')
    if state not in {k for k, v in STATES}:
        state = 'READY'
    if state in ('READY', 'REVIEW'):
        query = request.GET.copy()
        for key in ('counterpart', 'entry_availability'):
            query.pop(key, None)
        request.GET = query
    campaign = Campaign.objects.filter(is_current=True).first()
    rows = visible_assessments(request.user, campaign).filter(Q(generated=True) | ~Q(state='COVERED'))
    from .organization_cascade import cascade_filters
    codes = list(rows.order_by('project_code').values_list('project_code', flat=True).distinct())
    rows, menus, organization = cascade_filters(rows, campaign, request, codes, project_search=False)
    search, period = request.GET.get('q', '').strip(), request.GET.get('period', '').strip()
    rows = search_rows(rows, search, period)
    availability_labels = {'full':'Disponible en totalité', 'partial':'Partiellement disponible',
                           'used':'Entièrement utilisée', 'unknown':'Disponibilité indéterminée'}
    available_values = set(rows.values_list('evidence__availability', flat=True))
    counterpart = request.GET.get('counterpart', '')
    availability_filter = request.GET.get('entry_availability', '')
    rows = assessment_filters(rows, request)
    counts = dict(rows.filter(generated=False).values_list('state').annotate(n=Count('pk')))
    state = request.GET.get('salary_state', 'READY')
    if state not in {k for k, v in STATES}:
        state = 'READY'
    salary_navigation, generated_url = navigation(request, counts, state)
    if state != 'ALL':
        rows = rows.filter(state=state, generated=False)
    availability = ''
    if not supported(campaign):
        availability = 'Génération indisponible : inventaire SAGE complet ou preuves nécessaires absents.'
    elif salary_entries(campaign).filter(project_code__in=projects_for(request.user).values('code')).exclude(salary_assessment__isnull=False).exists():
        availability = 'Préparation du focus requise pour certains projets. Les autres volets restent disponibles.'
    if request.method == 'POST':
        ajax = request.headers.get('X-Requested-With') == 'XMLHttpRequest'
        try:
            expected_campaign = request.POST.get('campaign')
            if expected_campaign is not None and expected_campaign != str(campaign.pk if campaign else ''):
                raise ValidationError('La campagne a changé. Actualisez la page avant de sélectionner des écritures.')
            if request.POST.get('action') == 'reconcile':
                from .matrix import check_selection
                operation = get_object_or_404(SalaryPreview, pk=request.POST.get('preview'), actor=request.user)
                check_selection(rows, operation)
                reconcile(request.user, request.POST.get('preview'), request.POST.get('candidate'))
                messages.success(request, 'Rapprochement confirmé avec la ligne Atlas existante.')
                if ajax:
                    return JsonResponse({'redirect':request.get_full_path()})
                return redirect(request.get_full_path())
            if request.POST.get('action') == 'confirm':
                if request.POST.get('confirmation') != 'yes':
                    raise ValidationError('Confirmez votre sélection avant de générer.')
                operation = get_object_or_404(SalaryPreview, pk=request.POST.get('preview'), actor=request.user)
                from .matrix import check_selection
                check_selection(rows, operation)
                result = confirm(request.user, operation.pk)
                messages.success(request, f"{len(result['created'])} ligne(s) créée(s). {len(result['rejected'])} ligne(s) écartée(s).")
                documents = {r['ref']:r.get('document', r['ref']) for r in operation.selection}
                for rejected in result['rejected']:
                    messages.warning(request, documents.get(rejected['ref'], rejected['ref']) + ' : ' + rejected['reason'])
                if ajax:
                    return JsonResponse({'redirect':request.get_full_path(), 'created':len(result['created']),
                                         'rejected':result['rejected'], 'generated_url':generated_url})
                return redirect(request.get_full_path())
            mode, ids, excluded = posted_selection(request)
            selected, discarded, excluded = resolve_selection(rows, mode, ids, excluded,
                details=visible_assessments(request.user, campaign))
            if request.POST.get('action') == 'selection_count':
                return JsonResponse({'count':selected.count(), 'eligible_count':rows.filter(state='READY', generated=False).count(),
                    'ids':list(selected.values_list('pk',flat=True)) if mode != 'all' else [],
                    'excluded':excluded, 'discarded':discarded})
            individual = mode == 'individual'
            operation = preview(request.user, campaign, selected, individual=individual,
                scope={'filters':request.GET.urlencode(), 'mode':mode, 'discarded':discarded})
            if ajax:
                context = confirmation_context(operation)
                expected = request.POST.get('expected_count', '')
                context['selection_changed'] = expected.isdecimal() and int(expected) != len(operation.selection)
                return JsonResponse({'html':render_to_string('reconciliation/salary_confirmation.html', context, request=request),
                    'count':len(operation.selection), 'eligible_count':len(operation.selection)+len(excluded),
                    'ids':[r['id'] for r in operation.selection] if mode != 'all' else [], 'excluded':excluded})
            return redirect('reconciliation:salary-preview', pk=operation.pk)
        except (ValidationError, ValueError) as exc:
            error = '; '.join(exc.messages) if isinstance(exc, ValidationError) else 'Sélection invalide.'
            if ajax:
                return JsonResponse({'error':error}, status=422)
            messages.error(request, error)
    page = Paginator(rows.select_related('entry').order_by('project_code', 'pk'), 25).get_page(request.GET.get('page'))
    active = {r.entry_ref: r for r in GeneratedSalaryLine.objects.filter(active=True, entry_ref__in=[a.entry.entry_ref for a in page])}
    for a in page:
        a.label = LABELS[a.state]
        a.generated_line = active.get(a.entry.entry_ref)
        a.availability_label = availability_labels.get(a.evidence.get('availability'), 'Disponibilité indéterminée')
    from reconciliation_contract import digest
    scope = {item['name']:sorted(item['selected']) for item in menus}
    scope.update(q=search, period=period, salary_state=state, counterpart=counterpart, entry_availability=availability_filter)
    selection_config = {'scope':digest(scope), 'storage_key':f'salary-selection:{request.user.pk}:{campaign.pk if campaign else 0}',
        'campaign':campaign.pk if campaign else None,
        'multiple_pages':page.paginator.num_pages > 1,
        'eligible_count':counts.get('READY', 0) if state in ('READY','ALL') else 0,
        'url':request.get_full_path(), 'generated_url':generated_url}
    return render(request, 'reconciliation/salary_workspace.html', dict(campaign=campaign, page=page, counts=counts,
        states=STATES, salary_state=state, search=search, period=period, availability=availability,
        counterpart=counterpart, entry_availability=availability_filter,
        availability_choices=[(k,v) for k,v in availability_labels.items() if k in available_values],
        control_channel='salary', filter_menus=menus, **organization,
        salary_navigation=salary_navigation, selection_config=selection_config,
        page_range=page.paginator.get_elided_page_range(page.number)))


@login_required
@require_http_methods(['GET', 'POST'])
def preview_detail(request, pk):
    operation = get_object_or_404(SalaryPreview.objects.select_related('campaign'), pk=pk, actor=request.user)
    if operation.scope.get('kind') == 'DELETE':
        raise Http404
    from .salary_actions import authorize
    authorize(request.user, {r['project'] for r in operation.selection})
    if request.method == 'GET' and request.headers.get('X-Requested-With') == 'XMLHttpRequest':
        return JsonResponse({'html':render_to_string('reconciliation/salary_confirmation.html',
            confirmation_context(operation, page_number=request.GET.get('page')), request=request)})
    page = Paginator(operation.selection, 25).get_page(request.GET.get('page'))
    exclusions = set(operation.scope.get('excluded', []))
    if request.method == 'POST':
        from django.db import transaction
        with transaction.atomic():
            operation = SalaryPreview.objects.select_for_update().get(pk=operation.pk, actor=request.user)
            if operation.completed:
                messages.error(request, 'Cet aperçu a déjà été confirmé.')
            else:
                page_ids = {row['id'] for row in page}
                wanted = {int(v) for v in request.POST.getlist('exclude') if v.isdecimal()}
                if wanted - page_ids:
                    raise Http404
                exclusions = (set(operation.scope.get('excluded', [])) - page_ids) | wanted
                operation.scope['excluded'] = sorted(exclusions)
                operation.scope['total'] = str(sum((Decimal(r['amount']) for r in operation.selection if r['id'] not in exclusions), Decimal(0)))
                operation.save(update_fields=['scope'])
        return redirect(request.get_full_path())
    for row in page:
        row['excluded'] = row['id'] in exclusions
    assessment = SalaryAssessment.objects.filter(pk=operation.selection[0]['id']).first() if operation.scope.get('individual') else None
    return render(request, 'reconciliation/salary_preview.html', dict(operation=operation, page=page,
        selected_count=len(operation.selection)-len(exclusions), review_assessment=assessment,
        return_url=reverse('reconciliation:reviews') + '?' + operation.scope.get('filters', ''),
        control_channel='salary', page_range=page.paginator.get_elided_page_range(page.number)))


@login_required
@require_http_methods(['GET', 'POST'])
def generated_list(request):
    campaign = Campaign.objects.filter(is_current=True).first()
    rows = GeneratedSalaryLine.objects.filter(active=True, source__entry__document__istartswith='ODS', project_code__in=projects_for(request.user).values('code'))
    candidates = visible_assessments(request.user, campaign).filter(Q(generated=True) | ~Q(state='COVERED'))
    from .organization_cascade import cascade_filters
    codes = sorted(set(rows.values_list('project_code', flat=True)) | set(candidates.values_list('project_code',flat=True)))
    rows, menus, organization = cascade_filters(rows, campaign, request, codes, project_search=False)
    candidates, _, _ = cascade_filters(candidates, campaign, request, codes, project_search=False)
    search, period = request.GET.get('q', '').strip(), request.GET.get('period', '').strip()
    rows = search_rows(rows, search, period, generated=True)
    candidates = search_rows(candidates, search, period)
    candidates = assessment_filters(candidates, request)
    counts = dict(candidates.filter(generated=False).values_list('state').annotate(n=Count('pk')))
    salary_navigation, _ = navigation(request, counts, 'GENERATED')
    if request.method == 'POST':
        from .salary_deletion import preview_deletion, confirm_deletion
        try:
            if not campaign:
                raise ValidationError('Aucune campagne courante disponible.')
            if request.POST.get('campaign') != str(campaign.pk if campaign else ''):
                raise ValidationError('La campagne a changé. Actualisez la liste.')
            if request.POST.get('action') == 'confirm_delete':
                operation = get_object_or_404(SalaryPreview, pk=request.POST.get('preview'), actor=request.user)
                from .matrix import check_selection
                check_selection(rows, operation)
                operation, changed = confirm_deletion(request.user, operation.pk)
                if not changed:
                    messages.success(request, f"{len(operation.result['deleted'])} ligne(s) supprimée(s).")
                    return JsonResponse({'redirect':request.get_full_path()})
            else:
                mode, ids, excluded = posted_selection(request)
                if mode == 'individual':
                    raise ValidationError('Sélection de suppression invalide.')
                selected = rows.exclude(pk__in=excluded) if mode == 'all' else rows.filter(pk__in=ids)
                if request.POST.get('action') != 'selection_count' and mode != 'all' and selected.count() != len(ids):
                    raise ValidationError('Une ligne sélectionnée est indisponible ou hors portefeuille.')
                valid_excluded = list(rows.filter(pk__in=excluded).values_list('pk', flat=True))
                if request.POST.get('action') == 'selection_count':
                    selected_ids = list(selected.values_list('pk', flat=True)) if mode != 'all' else []
                    retained_ids = set(selected_ids)
                    return JsonResponse({'count':selected.count(), 'eligible_count':rows.count(),
                        'ids':selected_ids,
                        'excluded':valid_excluded,
                        'discarded':[{'id':pk} for pk in ids if pk not in retained_ids] if mode != 'all' else []})
                operation = preview_deletion(request.user, campaign, selected)
                changed = False
            return JsonResponse({'html':render_to_string('reconciliation/salary_delete_confirmation.html',
                {'operation':operation, 'changed':changed, 'return_url':request.get_full_path()}, request=request),
                'count':len(operation.selection), 'eligible_count':rows.count(),
                'ids':[r['id'] for r in operation.selection] if request.POST.get('action') != 'confirm_delete' and mode != 'all' else [],
                'excluded':valid_excluded if request.POST.get('action') != 'confirm_delete' else []})
        except ValidationError as exc:
            return JsonResponse({'error':'; '.join(exc.messages)}, status=422)
    page = Paginator(rows.select_related('actor', 'origin_campaign').order_by('-pk'), 25).get_page(request.GET.get('page'))
    projections = {c.line_id: c for c in SalaryContribution.objects.filter(campaign=campaign, line_id__in=[r.pk for r in page])}
    for r in page:
        r.contribution = projections.get(r.pk)
    from reconciliation_contract import digest
    scope = {item['name']:sorted(item['selected']) for item in menus}
    scope.update(q=search, period=period)
    selection_config = {'scope':digest(scope), 'storage_key':f'salary-deletion:{request.user.pk}:{campaign.pk if campaign else 0}',
        'campaign':campaign.pk if campaign else None, 'eligible_count':rows.count() if campaign else 0,
        'multiple_pages':page.paginator.num_pages > 1, 'url':request.get_full_path(), 'deletion':True}
    return render(request, 'reconciliation/salary_generated.html', dict(page=page, filter_menus=menus,
        salary_navigation=salary_navigation, generated_view=True, search=search, period=period,
        campaign=campaign, selection_config=selection_config,
        control_channel='salary', **organization, page_range=page.paginator.get_elided_page_range(page.number)))


@login_required
@require_http_methods(['GET', 'POST'])
def generated_detail(request, pk):
    from .journey import safe_return
    return_url = safe_return(request.GET.get('return', ''), reverse('reconciliation:salary-generated'))
    line = get_object_or_404(GeneratedSalaryLine.objects.select_related('actor', 'origin_campaign').filter(
        project_code__in=projects_for(request.user).values('code')), pk=pk)
    financial_generated = not str(line.source.get('entry', {}).get('document', '')).strip().upper().startswith('ODS')
    campaign = Campaign.objects.filter(is_current=True).first()
    contribution = SalaryContribution.objects.filter(campaign=campaign, line=line).select_related('entry').first()
    if request.method == 'POST':
        try:
            if request.POST.get('confirmation') != 'yes':
                raise ValidationError('Confirmez votre décision avant de poursuivre.')
            change_line(request.user, line.pk, request.POST.get('token', ''), request.POST.get('action', ''), request.POST.get('amount'))
        except ValidationError as exc:
            messages.error(request, '; '.join(exc.messages))
        else:
            messages.success(request, 'Décision enregistrée ; cadrage du projet actualisé.')
            if request.POST.get('action') == 'DELETE':
                return redirect(return_url)
        return redirect(request.get_full_path())
    events = line.events.filter(campaign__published=True, line__project_code__in=projects_for(request.user).values('code')).select_related('actor', 'campaign').order_by('-pk')
    page = Paginator(events, 20).get_page(request.GET.get('page'))
    from .history import decorate_events
    decorate_events(page)
    for event in page:
        event.readable_action = {'GENERATE':'Création de la ligne', 'DELETE':'Suppression de la ligne',
            'EDIT':'Modification du montant', 'KEEP':'Montant confirmé', 'UPDATE':'Actualisation au montant SAGE'}.get(event.action, 'Décision enregistrée')
    assessment = SalaryAssessment.objects.filter(campaign=campaign, entry__entry_ref=line.entry_ref).first()
    return render(request, 'reconciliation/salary_detail.html', dict(line=line, contribution=contribution, return_url=return_url,
        financial_generated=financial_generated,
        assessment=assessment, campaign=campaign, token=line_token(line, campaign, contribution) if campaign else '',
        source_amount_differs=line.amount != Decimal(str(line.source['entry']['amount'])),
        source_date=date.fromisoformat(line.source['entry']['date']) if line.source['entry'].get('date') else None,
        manual_amount=line.events.filter(action='EDIT').exists(),
        page=page, control_channel='financial' if financial_generated else 'salary', page_range=page.paginator.get_elided_page_range(page.number)))
