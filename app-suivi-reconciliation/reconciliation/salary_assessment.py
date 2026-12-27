"""Projection ODS par projet ; aucune comparaison exhaustive entre inventaires."""
from collections import Counter, defaultdict
from decimal import Decimal
from django.db.models.functions import Trim, Upper
from django.db.models import Max, Q
from reconciliation_contract import digest, label, money, text
from reconciliation_contract.sage_inventory import CAPABILITY
from rapidfuzz import process, fuzz
from .models import (CampaignInventory, CampaignSageEntry, ControlContribution,
                     ManualAllocation, SalaryAssessment, SalaryContribution, GeneratedSalaryLine, SalaryEvent)

POLICY = 'salary-focus-v1'


def supported(campaign):
    return bool(campaign and campaign.inventory_complete and CAPABILITY in campaign.metadata.get('capabilities', [])
                and campaign.metadata.get('amount_field') in ('total_sage_charges', 'total_project_charges'))


def salary_entries(campaign, project=None):
    rows = CampaignSageEntry.objects.filter(campaign=campaign).annotate(salary_document=Upper(Trim('document'))).filter(salary_document__startswith='ODS')
    return rows.filter(project_code=project) if project is not None else rows


def refresh_assessments(campaign, project, *, persist=True, control_key=None):
    """L'appelant détient le verrou campagne. Lots SQL et index projet/période/tiers."""
    # ODS garde son périmètre. Une pièce financière n'est évaluée qu'à la
    # demande ou lorsqu'une génération active nécessite sa reprise.
    scope = Q(pk__in=salary_entries(campaign, project).values('pk')) | Q(
        entry_ref__in=GeneratedSalaryLine.objects.filter(project_code=project,
            fiscal_year=campaign.fiscal_year, active=True).values('entry_ref'))
    if control_key is not None:
        scope |= Q(control_key=control_key)
    entries = list(CampaignSageEntry.objects.filter(campaign=campaign, project_code=project).filter(scope))
    if not entries:
        return []
    controls, covered, linked = {}, set(), set()
    for row in campaign.global_controls.filter(project_code=project):
        data = row.current_data or row.data
        if data.get('odg_retired'):
            continue
        controls[row.key] = data
        refs = set(data.get('sage_refs', []))
        if data.get('state') == 'EQUILIBRE' and data.get('atlas_count', 0) > 0:
            covered.update(refs)
        for allocation in data.get('confirmed_allocations', []):
            linked.update(allocation.get('refs', []))
    reserved = set(ManualAllocation.objects.filter(entry__campaign=campaign, entry__project_code=project,
        active=True, link__active=True).values_list('entry__entry_ref', flat=True))
    used = defaultdict(Decimal)
    for ref, amount in ManualAllocation.objects.filter(entry__campaign=campaign, entry__project_code=project,
            active=True, link__active=True).values_list('entry__entry_ref', 'amount'):
        used[ref] += amount
    for refs in ControlContribution.objects.filter(control__campaign=campaign,
            control__project_code=project, line__state='VALIDATED').values_list('entries', flat=True):
        reserved.update(refs)
    pending = set(campaign.review_control_contexts.filter(project_code=project, pending=True).values_list('key', flat=True))
    by_document, by_key, by_bap, by_label = defaultdict(list), defaultdict(list), defaultdict(list), defaultdict(lambda: defaultdict(list))
    sources = CampaignInventory.objects.filter(campaign=campaign, project_code=project, present=True).select_related('adjustment')
    for row in sources:
        correction = getattr(row, 'adjustment', None)
        if correction and correction.active and correction.reason == 'DUPLICATE':
            continue
        a = row.data
        witness = dict(id=row.pk, source_id=row.source_id, project=row.project_code, version=row.business_version, status=a.get('bap_status'), document=a.get('sage_document_number'),
                       label=a.get('sage_label'), party=a.get('sage_third_party_code'),
                       amount=a.get(campaign.metadata.get('amount_field', 'total_sage_charges')), date=a.get('accounting_date'))
        if correction and correction.active and correction.reason in ('AMOUNT', 'SIGN_ERROR'):
            witness['source_amount'] = witness['amount']
            witness['amount'] = str(correction.amount)
        bap = text(a.get('display_bap') or a.get('sage_bap_number')).upper()
        if bap.startswith('BAP'):
            by_bap[(row.fiscal_year, bap)].append(witness)
        by_document[(row.fiscal_year, text(a.get('sage_document_number')).upper())].append(witness)
        by_key[row.control_key].append(witness)
        if row.ods_scope:
            normalized = label(a.get('sage_label') if 'sage_label' in a else a.get('atlas_label'))
            if normalized:
                by_label[row.ods_scope][normalized].append(witness)
    collisions = Counter(campaign.sage_inventory.filter(project_code=project).values_list('entry_ref', flat=True))
    assessments = []
    for entry in entries:
        e, ref = entry.data.get('entry', {}), entry.entry_ref
        data = controls.get(entry.control_key)
        evidence = {'source': entry.data, 'control': digest(data) if data else None, 'policy': POLICY}
        candidates = list(by_document.get((entry.fiscal_year, text(entry.document).upper()), []))
        candidates += by_key.get(entry.control_key, [])
        bap = text(entry.data.get('attributes', {}).get('Référence')).upper()
        if bap.startswith('BAP'):
            candidates += by_bap.get((entry.fiscal_year, bap), [])
        if not candidates and entry.ods_scope and label(e.get('label')):
            # Libellé proche ET même tiers/périmètre ET montant ou date : jamais
            # un tiers absent, un montant ou une similarité pris isolément.
            choices = by_label.get(entry.ods_scope, {})
            for matched, score, index in process.extract(label(e.get('label')), sorted(choices), scorer=fuzz.ratio, score_cutoff=90, limit=None):
                for a in choices[matched]:
                    av, sv = money(a['amount']), money(e.get('amount'))
                    if (av is not None and sv is not None and abs(av-sv) <= Decimal(campaign.metadata.get('tolerance', '.01'))
                            or a['date'] and a['date'] == e.get('date')):
                        candidates.append(dict(a, similarity=score))
        candidates = sorted({a['id']: a for a in candidates}.values(), key=lambda a: a['id'])
        evidence['candidates'] = candidates[:25]
        evidence['candidate_count'] = len(candidates)
        if not supported(campaign) or not data:
            state, reason = 'BLOCKED', 'Inventaire complet ou contrôle courant indisponible.'
        elif (not entry.eligible or not e.get('identity_complete') or collisions[ref] != 1
              or money(e.get('amount')) is None or entry.fiscal_year != campaign.fiscal_year
              or e.get('ref') != ref or e.get('project_code') != entry.project_code
              or campaign.metadata.get('load_quality', {}).get('atlas', {}).get('conflicting_ids')
              or campaign.metadata.get('load_quality', {}).get('sage', {}).get('invalid_accounting_dates')):
            state, reason = 'BLOCKED', 'Source exclue, identité ambiguë ou données indispensables manquantes.'
        elif ref in covered:
            state, reason = 'COVERED', 'Contrepartie Atlas établie par le contrôle collectif courant.'
        elif ref in reserved or ref in linked:
            state, reason = 'BLOCKED', 'Écriture affectée ou réservée, intégralement ou partiellement.'
        elif candidates or entry.control_key in pending or data.get('atlas_count', 0):
            state, reason = 'REVIEW', 'Contrepartie Atlas plausible ou groupe bilatéral en écart : examen individuel nécessaire.'
        else:
            state, reason = 'READY', 'Aucune contrepartie Atlas identifiée ; écriture intégralement disponible.'
        evidence['candidate_fingerprint'] = digest(candidates)
        amount = money(e.get('amount'))
        if ref in covered or ref in reserved and used[ref] == amount:
            evidence['availability'] = 'used'
        elif ref in reserved and amount is not None and 0 < abs(used[ref]) < abs(amount) and used[ref] * amount > 0:
            evidence['availability'] = 'partial'
        elif ref in reserved or ref in linked or state == 'BLOCKED':
            evidence['availability'] = 'unknown'
        else:
            evidence['availability'] = 'full'
        if state == 'REVIEW':
            evidence['candidates'] = candidates
        fingerprint = digest([state, reason, evidence])
        assessments.append(SalaryAssessment(entry=entry, campaign=campaign, project_code=project,
            state=state, reason=reason, evidence=evidence, fingerprint=fingerprint))
    if persist:
        SalaryAssessment.objects.bulk_create(assessments, update_conflicts=True, unique_fields=['entry'],
            update_fields=['state', 'reason', 'evidence', 'fingerprint'], batch_size=200)
    return assessments


def sync_contributions(campaign, project):
    """Photographie par campagne ; les campagnes historiques ne sont jamais réinterprétées."""
    if campaign.published and not campaign.is_current:
        return list(SalaryContribution.objects.filter(campaign=campaign, project_code=project, included=True).select_related('entry', 'line'))
    assessments = refresh_assessments(campaign, project)
    by_ref = defaultdict(list)
    for a in assessments:
        by_ref[a.entry.entry_ref].append(a)
    rows = []
    lines = list(GeneratedSalaryLine.objects.filter(project_code=project, fiscal_year=campaign.fiscal_year, active=True))
    financial_ids = [line.pk for line in lines if not text(line.source.get('entry', {}).get('document')).upper().startswith('ODS')]
    latest = SalaryEvent.objects.filter(line_id__in=financial_ids,
        action__in=['GENERATE', 'KEEP', 'UPDATE', 'EDIT']).values('line_id').annotate(last=Max('pk')).values('last')
    confirmed = {event.line_id: event.data.get('evidence', {})
                 for event in SalaryEvent.objects.filter(pk__in=latest)}
    def candidate_identities(evidence):
        return {digest([candidate.get(key) for key in ('source_id', 'status', 'document', 'amount')])
                for candidate in evidence.get('candidates', [])}
    for line in lines:
        options = by_ref.get(line.entry_ref, [])
        a = options[0] if len(options) == 1 else None
        included, state = bool(a and a.state in ('READY', 'REVIEW')), 'ACTIVE'
        reason = a.reason if a else 'Source SAGE absente ou non identifiable dans cette campagne.'
        if not included:
            state = 'REPLACED' if a and a.state == 'COVERED' else 'SUSPENDED'
        elif a.fingerprint != line.review_fingerprint and (a.state == 'REVIEW' or money(a.entry.data['entry'].get('amount')) != line.amount):
            state = 'REVIEW'
            reason = 'À vérifier : indices Atlas ou montant SAGE modifié ; dernière contribution confirmée conservée.'
            if line.pk in financial_ids and candidate_identities(a.evidence) - candidate_identities(confirmed.get(line.pk, {})):
                included, state = False, 'SUSPENDED'
                reason = 'Nouvelle correspondance Atlas : génération suspendue pour éviter une double comptabilisation. Réexaminez la dépense.'
        rows.append(SalaryContribution(campaign=campaign, line=line, entry=a.entry if a else None,
            project_code=project, amount=line.amount, included=included, state=state, reason=reason,
            fingerprint=digest([a.fingerprint if a else None, line.version])))
    SalaryContribution.objects.filter(campaign=campaign, project_code=project).exclude(line__active=True).update(included=False, state='DELETED', reason='Ligne générée supprimée.')
    SalaryContribution.objects.bulk_create(rows, update_conflicts=True, unique_fields=['campaign', 'line'],
        update_fields=['entry', 'amount', 'included', 'state', 'reason', 'fingerprint'], batch_size=200)
    return [r for r in rows if r.included]
