"""Audit en lecture seule de la copie locale du dump du 28/12."""
import os, sys, json
from pathlib import Path
from collections import Counter, defaultdict
from decimal import Decimal
ROOT=Path(__file__).resolve().parents[1]
sys.path[:0]=[str(ROOT/'app-suivi-reconciliation'),str(ROOT)]
os.environ['DJANGO_SETTINGS_MODULE']='config.import_test_settings'
from django.conf import settings
settings.DATABASES={'default':{'ENGINE':'django.db.backends.postgresql','HOST':'127.0.0.1','PORT':'55458','NAME':'audit_export','USER':'audit_export','PASSWORD':'audit_export_local','OPTIONS':{'options':'-c default_transaction_read_only=on -c application_name=audit_confirmes_atlas'}}}
import django
django.setup()
from django.db import connection,transaction
from reconciliation.models import LineReview,Campaign,MultipleControl,CampaignSageEntry,CampaignReview,ControlContribution,ManualAllocation,CampaignInventory,ReviewEvent,CampaignAction
from reconciliation.validation_evidence import confirmed_manual_evidence
from reconciliation.multiple_review import candidates_for
from reconciliation.review import is_current
from reconciliation_contract import STANDARD,digest,money
from reconciliation_contract.piece_coherence import identifier
OUT=ROOT/'output/audit-confirmes-atlas'
OUT.mkdir(parents=True,exist_ok=True)
def write(name,obj):
    (OUT/(name+'.json')).write_text(json.dumps(obj,ensure_ascii=False,default=str),encoding='utf-8')
def query(sql,params=()):
    with connection.cursor() as c:
        c.execute(sql,params)
        def decode(value):
            if isinstance(value,str) and value[:1] in ('{','['):
                try:return json.loads(value)
                except ValueError:pass
            return value
        return [dict(zip([x[0] for x in c.description],map(decode,r))) for r in c.fetchall()]
with transaction.atomic():
    with connection.cursor() as c:c.execute('SET TRANSACTION ISOLATION LEVEL REPEATABLE READ, READ ONLY')
    campaign=Campaign.all_objects.get(is_current=True)
    write('environment',{'campaign':campaign.pk,'metadata':campaign.metadata,'server':query('SELECT current_database(),version(),current_setting(\'transaction_read_only\')')})
    controls={c.key:c for c in MultipleControl.objects.filter(campaign=campaign,strategy=STANDARD)}
    reservations=defaultdict(set)
    for r in ControlContribution.objects.filter(control__campaign=campaign).values('line_id','entries'):
        for ref in r['entries']:reservations[str(ref)].add(r['line_id'])
    for a in ManualAllocation.objects.filter(active=True,link__active=True,entry__campaign=campaign).values('entry__entry_ref','link_id'):
        reservations[a['entry__entry_ref']].add('manual:'+str(a['link_id']))
    rows=[];targets=[]
    for line in LineReview.objects.filter(campaign=campaign,group__rule='MATCH_CONFIRMED_ATLAS').select_related('transaction__project','group','campaign').iterator(chunk_size=500):
        t=line.transaction
        key=digest({'strategy':STANDARD,'parts':[t.project.code,t.fiscal_year,identifier(t.sage_document_number)]})
        control=controls.get(key)
        entries=control.data.get('entries',[]) if control else []
        matches=[e for e in entries if e['identity_complete'] and e['project_code']==t.project.code and e['fiscal_year']==t.fiscal_year and e['document']==identifier(t.sage_document_number) and e['date']==str(t.accounting_date)[:10] and e['third_party']==identifier(t.sage_third_party_code) and money(e['amount']) is not None and t.total_sage_charges is not None and abs(money(e['amount'])-t.total_sage_charges)<=Decimal('.01') and money(e['amount'])*t.total_sage_charges>=0]
        refs={e['ref'] for e in entries}
        category='unique' if len(matches)==1 else 'multiple' if matches else 'no_individual_match' if entries else 'no_sage_piece'
        conflicts=any(reservations[e['ref']]-{line.pk} for e in matches)
        r={'line':line.pk,'source_id':t.source_id,'project':t.project.code,'bap':t.sage_bap_number,'document':t.sage_document_number,'date':t.accounting_date,'third_party':t.sage_third_party_code,'atlas':t.total_project_charges,'sage_atlas':t.total_sage_charges,'state':line.state,'current':is_current(line),'validation_source':line.validation_source,'version':line.version,'category':category,'matches':[e['ref'] for e in matches],'piece_refs':list(refs),'sage_piece_total':sum((money(e['amount']) or Decimal(0) for e in entries),Decimal(0)),'candidates':len(candidates_for(line)),'conflict':conflicts,'control_status':control.status if control else None,'duplicate_refs':len(refs)!=len(entries)}
        rows.append(r)
        if t.source_id in ('1939341','1939339'):
            resolved={'status':'Comptabilisé','amount':t.total_sage_charges,'document':t.sage_document_number,'date':t.accounting_date}
            try:result=confirmed_manual_evidence(line,resolved)
            except Exception as exc:result={'exception':type(exc).__name__,'message':str(exc)}
            targets.append({'summary':r,'transaction':{f.name:getattr(t,f.attname) for f in t._meta.fields},'line':{f.name:getattr(line,f.attname) for f in line._meta.fields},'control':control.data if control else None,'resolver':result,'frozen':list(CampaignReview.objects.filter(line=line).values()),'events':list(ReviewEvent.objects.filter(line=line).values())})
    write('population',rows);write('targets',targets)
    pieces=Counter((r['project'],r['document']) for r in rows)
    groups={}
    predicates={**{k:lambda r,k=k:r['category']==k for k in ('unique','multiple','no_individual_match','no_sage_piece')},'all':lambda r:True,'shared_piece':lambda r:pieces[(r['project'],r['document'])]>1,'conflict':lambda r:r['conflict'],'no_candidates':lambda r:not r['candidates'],'suspected_resolver_block':lambda r:r['category']!='unique' or r['duplicate_refs'],'validated_similar':lambda r:r['state']=='VALIDATED' and r['current'] and r['category']!='unique'}
    for name,pred in predicates.items():
        subset=[r for r in rows if pred(r)];unique_entries={e['ref']:money(e['amount']) for r in subset for e in controls.get(digest({'strategy':STANDARD,'parts':[r['project'],2026,identifier(r['document'])]})).data.get('entries',[]) } if subset else {}
        groups[name]={'lines':len(subset),'baps':len({r['bap'] for r in subset}),'projects':len({r['project'] for r in subset}),'atlas':sum((r['atlas'] or Decimal(0) for r in subset),Decimal(0)),'sage_identifiable_deduplicated':sum((v or Decimal(0) for v in unique_entries.values()),Decimal(0)),'validated_current':sum(r['state']=='VALIDATED' and r['current'] for r in subset),'remaining':sum(not(r['state']=='VALIDATED' and r['current']) for r in subset),'examples':subset[:5]}
    write('summary',groups)
    write('sage_document_all_campaigns',list(CampaignSageEntry.objects.filter(document='FAF0126111155').values()))
    inventory=list(CampaignInventory.objects.filter(source_id__in=['1939341','1939339']).values())
    write('inventory_history',inventory)
    write('actions',list(CampaignAction.objects.filter(inventory_id__in=[i['id'] for i in inventory]).values()))
    print(json.dumps({k:{a:b for a,b in v.items() if a!='examples'} for k,v in groups.items()},default=str),flush=True)
