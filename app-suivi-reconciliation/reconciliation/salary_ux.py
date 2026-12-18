"""Périmètre partagé des compteurs, de la recherche et de la sélection du focus."""
import json
from datetime import date
from django.core.exceptions import ValidationError
from django.db.models import Q
from django.http import QueryDict
from django.urls import reverse

FILTER_KEYS = ('department', 'pole', 'project', 'matrix', 'period', 'q', 'counterpart', 'entry_availability')


def assessment_filters(rows, request):
    counterpart = request.GET.get('counterpart', '')
    if counterpart == 'with':
        rows = rows.filter(evidence__candidate_count__gt=0)
    elif counterpart == 'without':
        rows = rows.filter(evidence__candidate_count=0).exclude(state='BLOCKED')
    availability = request.GET.get('entry_availability', '')
    if availability:
        rows = rows.filter(evidence__availability=availability)
    return rows


def search_rows(rows, search, period, *, generated=False):
    prefix = 'source' if generated else 'entry__data'
    document = 'source__entry__document' if generated else 'entry__document'
    if search:
        rows = rows.filter(Q(project_code__icontains=search) | Q(**{document+'__icontains':search})
                           | Q(**{prefix+'__entry__third_party__icontains':search}))
    if period:
        try:
            date.fromisoformat(period+'-01')
        except ValueError:
            return rows.none()
        rows = rows.filter(**{prefix+'__entry__date__startswith':period+'-'})
    return rows


def filter_query(request):
    query = QueryDict(mutable=True)
    for key in FILTER_KEYS:
        if key in request.GET:
            query.setlist(key, request.GET.getlist(key))
        elif key in ('department','pole','project'):
            # Un lien de navigation décrit aussi les filtres vides ; sinon la
            # vue de destination pourrait réintroduire un ancien choix mémorisé.
            query.setlist(key, [''])
    return query


def navigation(request, counts, active):
    query = filter_query(request)
    generated_url = reverse('reconciliation:salary-generated')
    if query:
        generated_url += '?' + query.urlencode()
    query.update({'view':'controls', 'channel':'salary'})
    items = []
    for state, title, count in [('READY','À générer',counts.get('READY',0)),
                                ('REVIEW','À vérifier',counts.get('REVIEW',0)),
                                ('GENERATED','Lignes générées',None), ('ALL','Toutes',None)]:
        target_query = query.copy()
        target_query['salary_state'] = state
        if state in ('READY', 'REVIEW'):
            for key in ('counterpart', 'entry_availability'):
                target_query.pop(key, None)
        items.append({'key':state, 'label':title, 'count':count, 'active':state == active,
                      'url':generated_url if state == 'GENERATED' else reverse('reconciliation:reviews')+'?'+target_query.urlencode()})
    return items, generated_url


def posted_selection(request):
    if request.POST.get('selection'):
        try:
            data = json.loads(request.POST['selection'])
            mode, ids, excluded = data['mode'], data.get('ids', []), data.get('excluded', [])
        except (ValueError, KeyError, TypeError) as exc:
            raise ValidationError('Sélection invalide. Actualisez la page.') from exc
    else:
        mode = request.POST.get('mode', 'explicit')
        ids, excluded = request.POST.getlist('entries'), request.POST.getlist('exclude')
    if mode not in ('explicit', 'all', 'individual'):
        raise ValidationError('Mode de sélection invalide.')
    def identifiers(values):
        if not isinstance(values, list) or len(values) > 100000 or any(not str(v).isdecimal() or not 1 <= int(v) <= 9223372036854775807 for v in values):
            raise ValidationError('Références de sélection invalides.')
        return sorted({int(v) for v in values})
    return mode, identifiers(ids), identifiers(excluded)


def resolve_selection(rows, mode, ids, excluded, *, details=None):
    """Les références transmises sont toujours intersectées avec le périmètre autorisé."""
    pool = rows.filter(generated=False)
    ready = pool.filter(state='READY')
    if mode == 'all':
        valid_excluded = list(ready.filter(pk__in=excluded).values_list('pk',flat=True))
        return ready.exclude(pk__in=valid_excluded), [], valid_excluded
    if mode == 'individual' and len(ids) != 1:
        raise ValidationError('Un examen individuel porte sur une seule écriture.')
    selected = pool.filter(pk__in=ids, state__in=['READY','REVIEW'] if mode == 'individual' else ['READY'])
    valid = set(selected.values_list('pk', flat=True))
    removed = [pk for pk in ids if pk not in valid]
    labels = {}
    if removed and details is not None:
        labels = {row['pk']:f"{row['project_code']} · {row['entry__document']}" for row in
                  details.filter(pk__in=removed).values('pk','project_code','entry__document')}
    discarded = [{'id':pk, 'label':labels.get(pk, f'Écriture {pk}'),
                  'reason':'Écriture sortie du périmètre ou non générable ; sélection actualisée.'} for pk in removed]
    return selected, discarded, []
