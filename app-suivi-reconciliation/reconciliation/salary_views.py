"""Focus salarial : consultations paginées et confirmations serveur."""
from decimal import Decimal
from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.core.exceptions import ValidationError
from django.core.paginator import Paginator
from django.db.models import Exists, OuterRef, Q, Count
from django.http import Http404
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse
from django.views.decorators.http import require_http_methods
from .campaign_views import projects_for
from .models import Campaign, SalaryAssessment, GeneratedSalaryLine, SalaryContribution, SalaryPreview
from .salary_assessment import supported, salary_entries
from .salary_actions import preview, confirm, line_token, change_line

STATES = [('READY', 'À générer'), ('REVIEW', 'À vérifier'), ('ALL', 'Toutes')]
LABELS = {'READY': 'À générer', 'REVIEW': 'À vérifier', 'BLOCKED': 'Génération indisponible', 'COVERED': 'Couverte par Atlas'}


def visible_assessments(user, campaign):
    generated = GeneratedSalaryLine.objects.filter(active=True, entry_ref=OuterRef('entry__entry_ref'))
    return SalaryAssessment.objects.filter(campaign=campaign, project_code__in=projects_for(user).values('code')).annotate(generated=Exists(generated))


@login_required
@require_http_methods(['GET', 'POST'])
def workspace(request):
    campaign = Campaign.objects.filter(is_current=True).first()
    rows = visible_assessments(request.user, campaign).filter(Q(generated=True) | ~Q(state='COVERED'))
    from .organization_cascade import cascade_filters
    codes = list(rows.order_by('project_code').values_list('project_code', flat=True).distinct())
    rows, menus, organization = cascade_filters(rows, campaign, request, codes)
    search, period = request.GET.get('q', '').strip(), request.GET.get('period', '').strip()
    if search:
        rows = rows.filter(Q(entry__document__icontains=search) | Q(entry__data__entry__third_party__icontains=search))
    if period:
        from datetime import date
        try:
            date.fromisoformat(period + '-01')
        except ValueError:
            rows = rows.none()
        else:
            rows = rows.filter(entry__data__entry__date__startswith=period + '-')
    counts = dict(rows.filter(generated=False).values_list('state').annotate(n=Count('pk')))
    state = request.GET.get('salary_state', 'READY')
    if state not in {k for k, v in STATES}:
        state = 'READY'
    if state != 'ALL':
        rows = rows.filter(state=state, generated=False)
    availability = ''
    if not supported(campaign):
        availability = 'Génération indisponible : inventaire SAGE complet ou preuves nécessaires absents.'
    elif salary_entries(campaign).filter(project_code__in=projects_for(request.user).values('code')).exclude(salary_assessment__isnull=False).exists():
        availability = 'Préparation du focus requise pour certains projets. Les autres volets restent disponibles.'
    if request.method == 'POST':
        try:
            if request.POST.get('action') == 'confirm':
                if request.POST.get('confirmation') != 'yes':
                    raise ValidationError('Confirmez votre sélection avant de générer.')
                operation = get_object_or_404(SalaryPreview, pk=request.POST.get('preview'), actor=request.user)
                result = confirm(request.user, operation.pk)
                messages.success(request, f"{len(result['created'])} ligne(s) créée(s). {len(result['rejected'])} ligne(s) écartée(s).")
                for rejected in result['rejected']:
                    messages.warning(request, rejected['ref'] + ' : ' + rejected['reason'])
                return redirect(request.get_full_path())
            mode = request.POST.get('mode', 'explicit')
            selected = rows.filter(generated=False)
            individual = mode == 'individual'
            if mode == 'all':
                selected = selected.filter(state='READY').exclude(pk__in=request.POST.getlist('exclude'))
            else:
                ids = request.POST.getlist('entries')
                if not ids or any(not v.isdecimal() for v in ids):
                    raise ValidationError('Sélectionnez des écritures valides.')
                selected = selected.filter(pk__in=ids)
                if selected.count() != len(set(ids)):
                    raise ValidationError('Sélection hors périmètre ou modifiée. Actualisez la page.')
            operation = preview(request.user, campaign, selected, individual=individual, scope={'filters': request.GET.urlencode(), 'mode': mode})
            return redirect('reconciliation:salary-preview', pk=operation.pk)
        except (ValidationError, ValueError) as exc:
            messages.error(request, '; '.join(exc.messages) if isinstance(exc, ValidationError) else 'Sélection invalide.')
    page = Paginator(rows.select_related('entry').order_by('project_code', 'pk'), 25).get_page(request.GET.get('page'))
    active = {r.entry_ref: r for r in GeneratedSalaryLine.objects.filter(active=True, entry_ref__in=[a.entry.entry_ref for a in page])}
    for a in page:
        a.label = LABELS[a.state]
        a.generated_line = active.get(a.entry.entry_ref)
    return render(request, 'reconciliation/salary_workspace.html', dict(campaign=campaign, page=page, counts=counts,
        states=STATES, salary_state=state, search=search, period=period, availability=availability,
        control_channel='salary', filter_menus=menus, **organization,
        page_range=page.paginator.get_elided_page_range(page.number)))


@login_required
@require_http_methods(['GET', 'POST'])
def preview_detail(request, pk):
    operation = get_object_or_404(SalaryPreview.objects.select_related('campaign'), pk=pk, actor=request.user)
    from .salary_actions import authorize
    authorize(request.user, {r['project'] for r in operation.selection})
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
@require_http_methods(['GET'])
def generated_list(request):
    campaign = Campaign.objects.filter(is_current=True).first()
    rows = GeneratedSalaryLine.objects.filter(active=True, project_code__in=projects_for(request.user).values('code'))
    from .organization_cascade import cascade_filters
    codes = list(rows.order_by('project_code').values_list('project_code', flat=True).distinct())
    rows, menus, organization = cascade_filters(rows, campaign, request, codes)
    page = Paginator(rows.select_related('actor', 'origin_campaign').order_by('-pk'), 25).get_page(request.GET.get('page'))
    projections = {c.line_id: c for c in SalaryContribution.objects.filter(campaign=campaign, line_id__in=[r.pk for r in page])}
    for r in page:
        r.contribution = projections.get(r.pk)
    return render(request, 'reconciliation/salary_generated.html', dict(page=page, filter_menus=menus,
        control_channel='salary', **organization, page_range=page.paginator.get_elided_page_range(page.number)))


@login_required
@require_http_methods(['GET', 'POST'])
def generated_detail(request, pk):
    line = get_object_or_404(GeneratedSalaryLine.objects.select_related('actor', 'origin_campaign').filter(
        project_code__in=projects_for(request.user).values('code')), pk=pk)
    campaign = Campaign.objects.filter(is_current=True).first()
    contribution = SalaryContribution.objects.filter(campaign=campaign, line=line).select_related('entry').first()
    if request.method == 'POST':
        try:
            if request.POST.get('confirmation') != 'yes':
                raise ValidationError('Confirmez votre décision avant de poursuivre.')
            change_line(request.user, line.pk, request.POST.get('token', ''), request.POST.get('action', ''))
        except ValidationError as exc:
            messages.error(request, '; '.join(exc.messages))
        else:
            messages.success(request, 'Décision enregistrée ; cadrage du projet actualisé.')
        return redirect(request.path)
    events = line.events.filter(campaign__published=True, line__project_code__in=projects_for(request.user).values('code')).select_related('actor', 'campaign').order_by('-pk')
    page = Paginator(events, 20).get_page(request.GET.get('page'))
    assessment = SalaryAssessment.objects.filter(campaign=campaign, entry__entry_ref=line.entry_ref).first()
    return render(request, 'reconciliation/salary_detail.html', dict(line=line, contribution=contribution,
        assessment=assessment, campaign=campaign, token=line_token(line, campaign, contribution) if campaign else '',
        page=page, control_channel='salary', page_range=page.paginator.get_elided_page_range(page.number)))
