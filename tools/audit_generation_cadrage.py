"""Audit exclusivement SELECT sur la copie locale du dump du 28 décembre.

Aucun service de mutation, recalcul ou génération n'est exécuté.
"""
import csv
import hashlib
import json
import os
import subprocess
import sys
import time
from collections import Counter, defaultdict
from decimal import Decimal
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT / 'app-suivi-reconciliation'), str(ROOT)]
os.environ['DJANGO_SETTINGS_MODULE'] = 'config.import_test_settings'
from django.conf import settings
settings.DATABASES = {'default': {
    'ENGINE': 'django.db.backends.postgresql', 'HOST': '127.0.0.1',
    'PORT': '55458', 'NAME': 'audit_export', 'USER': 'audit_export',
    'PASSWORD': os.environ.get('AUDIT_EXPORT_PASSWORD', 'audit_export_local'),
    'OPTIONS': {'options': '-c default_transaction_read_only=on -c application_name=audit_generation_cadrage'},
}}
settings.DEBUG = False
import django
django.setup()
from django.db import connection, transaction
from django.db.models import Count, Q
from reconciliation.models import (Campaign, CampaignSageEntry, CampaignInventory,
    CampaignGlobalControl, ManualAllocation, ControlContribution, GeneratedSalaryLine,
    SalaryContribution)
from reconciliation.accounting_models import AccountingProject, AccountingGroup
from reconciliation.salary_assessment import refresh_assessments
from reconciliation_contract import money, label

OUT = ROOT / 'output/audit-generation-cadrage'
OUT.mkdir(parents=True, exist_ok=True)


def write(name, data):
    (OUT / name).write_text(json.dumps(data, ensure_ascii=False, indent=2, default=str), encoding='utf-8')


def main():
    started = time.monotonic()
    dump = ROOT / 'data/temp/rappro_sage_atlas_prod_28122026_investigation.dump'
    with dump.open('rb') as stream:
        dump_hash = hashlib.file_digest(stream, 'sha256').hexdigest()
    assert dump_hash == '1a6274173d9b2b1fe2b97110d01e64e4fa304bf3ed1ba49addaf05335b6a5fa9'
    with transaction.atomic():
        with connection.cursor() as cursor:
            cursor.execute('SET TRANSACTION ISOLATION LEVEL REPEATABLE READ, READ ONLY')
            cursor.execute("SELECT current_database(), current_setting('transaction_read_only'), version()")
            server = cursor.fetchone()
            assert server[1] == 'on'
            cursor.execute("SELECT tablename,indexname,indexdef FROM pg_indexes WHERE schemaname='public' AND (tablename LIKE '%salary%' OR tablename LIKE '%sageentry%' OR tablename LIKE '%manualallocation%')")
            indexes = cursor.fetchall()
        c = Campaign.all_objects.get(is_current=True, published=True)
        info = {'server': server, 'campaign': c.pk, 'name': c.name, 'metadata': c.metadata,
                'source_dump': str(dump.relative_to(ROOT)), 'source_sha256': dump_hash,
                'git_head': subprocess.check_output(['git', 'rev-parse', 'HEAD'], cwd=ROOT, text=True).strip(),
                'indexes': indexes, 'campaigns': list(Campaign.all_objects.values('id', 'name', 'is_current', 'published'))}
        write('provenance.json', info)
        main_project = '23DDU0C023'
        # Cas complémentaires déterministes : autre CDF, autres types, négatif, allocation partielle.
        samples = []
        for prefix in ['CDF', 'ODS', 'ODG', 'ODA', 'FCT']:
            row = AccountingGroup.objects.filter(campaign=c, piece_type=prefix).exclude(project_code=main_project).exclude(gap=0).exclude(gap=None).order_by('project_code', 'pk').first()
            if row:
                samples.append((row.project_code, row.piece_type, 'autre type/projet'))
        neg = CampaignSageEntry.objects.filter(campaign=c, eligible=True, amount__lt=0).exclude(project_code=main_project).order_by('project_code', 'pk').first()
        if neg:
            samples.append((neg.project_code, neg.document[:3], 'écriture négative'))
        target_keys = defaultdict(set)
        if neg:
            target_keys[(neg.project_code, neg.document[:3])].add(neg.control_key)
        partial = ManualAllocation.objects.filter(entry__campaign=c, active=True, link__active=True).select_related('entry').order_by('pk')
        for a in partial:
            if a.entry.amount is not None and abs(a.amount) < abs(a.entry.amount):
                samples.append((a.entry.project_code, a.entry.document[:3], 'allocation partielle'))
                target_keys[(a.entry.project_code, a.entry.document[:3])].add(a.entry.control_key)
                break
        generated_example = SalaryContribution.objects.filter(campaign=c, included=True, entry__isnull=False).select_related('entry').order_by('pk').first()
        if generated_example:
            e = generated_example.entry
            samples.append((e.project_code,e.document[:3],'génération existante'))
            target_keys[(e.project_code,e.document[:3])].add(e.control_key)
        scopes = [(main_project, 'CDF', 'cas principal')]
        for s in samples:
            if s[:2] not in [x[:2] for x in scopes]:
                scopes.append(s)
        result = []
        for project, kind, why in scopes:
            print(json.dumps({'project': project, 'type': kind, 'reason': why}), flush=True)
            groups = list(AccountingGroup.objects.filter(campaign=c, project_code=project, piece_type=kind).exclude(gap=0).exclude(gap=None).select_related('control').order_by('pk'))
            if project == main_project:
                documents = ['CDF0126010054','CDF0126121931','CDF0126010038','CDF0126010067','CDF0126010039','CDF0126071252','CDF0126010066','CDF0126061050']
                keys = set(CampaignSageEntry.objects.filter(campaign=c, project_code=project, document__in=documents).values_list('control_key', flat=True))
                known = {g.control.key for g in groups}
                groups += list(AccountingGroup.objects.filter(campaign=c, project_code=project, control__key__in=keys-known).select_related('control'))
            # Limiter uniquement les cas complémentaires à trois groupes par périmètre.
            if project != main_project:
                groups = groups[:3]
                known = {g.control.key for g in groups}
                groups += list(AccountingGroup.objects.filter(campaign=c,project_code=project,control__key__in=target_keys[(project,kind)]-known).select_related('control'))
            inventory = list(CampaignInventory.objects.filter(campaign=c, project_code=project, present=True).select_related('adjustment'))
            all_entries = list(CampaignSageEntry.objects.filter(campaign=c, project_code=project))
            generated = {x.entry_ref: x for x in GeneratedSalaryLine.objects.filter(project_code=project, fiscal_year=c.fiscal_year, active=True)}
            contributions = {x.line_id: {'included': x.included, 'state': x.state, 'amount': x.amount, 'reason': x.reason} for x in SalaryContribution.objects.filter(campaign=c, project_code=project)}
            allocations = defaultdict(list)
            for a in ManualAllocation.objects.filter(entry__campaign=c, entry__project_code=project, active=True, link__active=True).select_related('link'):
                allocations[a.entry_id].append({'id': a.pk, 'link': a.link_id, 'inventory': a.link.inventory_id, 'amount': a.amount})
            reserved = defaultdict(list)
            from reconciliation.business import contribution_is_current
            for cc in ControlContribution.objects.filter(control__campaign=c, control__project_code=project, line__state='VALIDATED').select_related('line__transaction__project','line__group','line__campaign','control'):
                current = contribution_is_current(cc)
                for ref in cc.entries:
                    reserved[ref].append({'contribution': cc.pk, 'line': cc.line_id,'current':current})
            rows, group_data, durations = [], [], []
            for g in groups:
                start = time.monotonic()
                assessments = refresh_assessments(c, project, persist=False, control_key=g.control.key)
                durations.append(time.monotonic()-start)
                state_data = g.control.current_data or g.control.data
                group_data.append({'id':g.pk,'control':g.control_id,'key':g.control.key,'atlas':g.atlas,'sage':g.sage,'gap':g.gap,'state':g.state,'accounting':g.data,'control_data':state_data})
                for a in assessments:
                    e = a.entry
                    if e.control_key != g.control.key:
                        continue
                    raw = e.data.get('entry', {})
                    source = generated.get(e.entry_ref)
                    # Indices additionnels hors clé/pièce : même tiers et (montant ou date),
                    # ou libellé identique et montant. Indices de revue, jamais preuve de lien.
                    extra = []
                    native_ids = {v['id'] for v in a.evidence.get('candidates', [])}
                    for atlas in inventory:
                        if atlas.pk in native_ids:
                            continue
                        adj = getattr(atlas, 'adjustment', None)
                        if adj and adj.active and adj.reason == 'DUPLICATE':
                            continue
                        d = atlas.data
                        av = adj.amount if adj and adj.active and adj.reason in ('AMOUNT','SIGN_ERROR') else money(d.get(c.metadata.get('amount_field')))
                        same_amount = av is not None and e.amount is not None and abs(av-e.amount) <= Decimal('.01')
                        same_party = bool(raw.get('third_party') and raw.get('third_party') == d.get('sage_third_party_code'))
                        same_date = bool(raw.get('date') and raw.get('date') == d.get('accounting_date'))
                        same_label = bool(label(raw.get('label')) and label(raw.get('label')) == label(d.get('sage_label') or d.get('atlas_label')))
                        if (same_party and (same_amount or same_date)) or (same_label and same_amount):
                            extra.append({'id':atlas.pk,'source_id':atlas.source_id,'document':d.get('sage_document_number'),'amount':av,'status':d.get('bap_status'),'same_amount':same_amount,'same_party':same_party,'same_date':same_date,'same_label':same_label})
                    state, reason = a.state, a.reason
                    if source:
                        classification, reason = 'GENERATED', 'Génération active existante ; contribution examinée séparément.'
                    elif state == 'READY' and extra:
                        classification, reason = 'REVIEW', 'Indices Atlas hors candidats natifs : vérification nécessaire.'
                    elif state == 'READY' and (e.amount is None or e.amount == 0):
                        classification, reason = 'BLOCKED', 'Montant nul ou absent : aucune dépense à générer automatiquement.'
                    else:
                        classification = state
                    used = sum((x['amount'] for x in allocations[e.pk]), Decimal(0))
                    rows.append({'project':project,'type':kind,'group':g.pk,'document':e.document,'entry_id':e.pk,'entry_ref':e.entry_ref,'line':raw.get('line'),'analytic_line':raw.get('analytic_line'),'amount':e.amount,'eligible':e.eligible,'native_state':state,'classification':classification,'reason':reason,'availability':a.evidence.get('availability'),'allocated':used,'arithmetic_remainder':e.amount-used if e.amount is not None else None,'allocations':allocations[e.pk],'engine_reservations':reserved[e.entry_ref],'candidates':a.evidence.get('candidates', []),'candidate_count':a.evidence.get('candidate_count',0),'extra_candidates':extra,'generated': {'id':source.pk,'amount':source.amount,'contribution':contributions.get(source.pk)} if source else None,'source':e.data})
            stats = {}
            for state in ['READY','REVIEW','BLOCKED','COVERED','GENERATED']:
                selected = [r for r in rows if r['classification']==state]
                stats[state] = {'count':len(selected),'signed':sum((r['amount'] for r in selected if r['amount'] is not None),Decimal(0)),'absolute':sum((abs(r['amount']) for r in selected if r['amount'] is not None),Decimal(0))}
            ap = AccountingProject.objects.filter(campaign=c,project_code=project).values('atlas','sage','gap','state','data').first()
            all_kind = list(AccountingGroup.objects.filter(campaign=c,project_code=project,piece_type=kind).values('atlas','sage','gap'))
            total_gap = sum((g['gap'] for g in all_kind if g['gap'] is not None),Decimal(0))
            ready = stats['READY']['signed']
            summary = {'project':project,'type':kind,'why':why,'group_count':len(groups),'nonzero_gap_groups':sum(g.gap not in (0,None) for g in groups),'entries':len(rows),'all_project_entries':len(all_entries),'stats':stats,'native_states':dict(Counter(r['native_state'] for r in rows)),'project_accounting':ap,'type_gap_before':total_gap,'type_gap_after':total_gap+ready,'project_gap_after':ap['gap']+ready if ap and ap['gap'] is not None else None,'would_create':stats['READY']['count'],'assessment_seconds':durations,'groups':group_data,'rows':rows}
            result.append(summary)
            write(f'{project}-{kind}.json',summary)
            print(json.dumps({k:v for k,v in summary.items() if k in ['project','type','group_count','entries','stats','type_gap_before','type_gap_after','project_gap_after']}, default=str),flush=True)
        info['elapsed_seconds']=time.monotonic()-started
        info['scopes']=[{k:v for k,v in s.items() if k not in ['rows','groups','project_accounting']} for s in result]
        info['global_identity_collisions']=list(CampaignSageEntry.objects.filter(campaign=c).values('entry_ref').annotate(n=Count('pk')).filter(n__gt=1).order_by('-n')[:25])
        info['active_generated']=GeneratedSalaryLine.objects.filter(active=True).count()
        info['current_contributions']=dict(Counter(SalaryContribution.objects.filter(campaign=c).values_list('state',flat=True)))
        info['generated_document_types'] = dict(Counter(
            str(v.get('entry',{}).get('document',''))[:3]
            for v in GeneratedSalaryLine.objects.filter(active=True).values_list('source',flat=True)))
        info['main_project_cdf_entries'] = CampaignSageEntry.objects.filter(campaign=c,project_code=main_project,document__startswith='CDF').count()
        from reconciliation.business import retained_amount
        from reconciliation.incomplete_accounting import current_manual_link
        missing_atlas = []
        for atlas in CampaignInventory.objects.filter(campaign=c,project_code=main_project,present=True).select_related('adjustment','inventory_match'):
            atlas.campaign = c
            if retained_amount(atlas) is None:
                missing_atlas.append({'id':atlas.pk,'source_id':atlas.source_id,'status':atlas.data.get('bap_status'),
                    'document':atlas.data.get('sage_document_number'),'control_key':atlas.control_key,
                    'source_amount':atlas.data.get(c.metadata['amount_field']),
                    'project_amount':atlas.data.get('total_project_charges')})
        info['main_project_missing_atlas'] = missing_atlas
        main_review_ids = {a['id'] for scope in result if scope['project']==main_project for row in scope['rows'] if row['classification']=='REVIEW' for a in row['candidates']}
        candidate_details = []
        for atlas in CampaignInventory.objects.filter(pk__in=main_review_ids).select_related('adjustment','inventory_match'):
            atlas.campaign = c
            candidate_details.append({'id':atlas.pk,'source_id':atlas.source_id,'document':atlas.data.get('sage_document_number'),
                'source_amount':atlas.data.get(c.metadata['amount_field']),'project_amount':atlas.data.get('total_project_charges'),
                'retained_amount':retained_amount(atlas),'current_manual_link':getattr(current_manual_link(atlas),'pk',None),
                'status':atlas.data.get('bap_status')})
        info['main_review_candidate_details'] = candidate_details
        # Contrôle des sorties existantes en mémoire uniquement : aucun fichier JDD,
        # job d'export ou projection de contribution nouvelle n'est créé.
        from reconciliation.corrected_jdd import Reconstruction, ReconstructionBlocked
        generated_reader = Reconstruction(c,[main_project])
        generated_checks = Counter()
        for contribution in SalaryContribution.objects.filter(campaign=c,included=True,line__active=True).select_related('line','entry'):
            try:
                generated_reader._generated_row(contribution)
                generated_checks['valid'] += 1
            except ReconstructionBlocked as exc:
                generated_checks[exc.code] += 1
        info['existing_generated_export_checks'] = dict(generated_checks)
        reader = Reconstruction(c,[main_project])
        try:
            count = sum(1 for _ in reader)
            info['main_project_export'] = {'rows':count,'summary':vars(reader.summary)}
        except ReconstructionBlocked as exc:
            info['main_project_export'] = {'blocked':True,'code':exc.code,'message':str(exc)}
        info['elapsed_seconds']=time.monotonic()-started
        write('summary.json',info)
        fields=['project','type','group','document','entry_id','entry_ref','line','analytic_line','amount','eligible','native_state','classification','reason','availability','allocated','arithmetic_remainder','allocations','engine_reservations','candidate_count','candidates','extra_candidates','generated']
        with (OUT/'ecritures.csv').open('w',encoding='utf-8-sig',newline='') as f:
            writer=csv.DictWriter(f,fields,delimiter=';')
            writer.writeheader()
            for scope in result:
                for row in scope['rows']:
                    writer.writerow({k:json.dumps(row[k],ensure_ascii=False,default=str) if isinstance(row[k],(dict,list)) else row[k] for k in fields})
        print(json.dumps({'completed':True,'elapsed_seconds':info['elapsed_seconds']},default=str),flush=True)


if __name__ == '__main__':
    main()
