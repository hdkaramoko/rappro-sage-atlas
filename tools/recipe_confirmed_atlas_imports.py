"""Simulations d'import dérivées du cas réel, annulées sur la copie jetable."""
import os,sys,json,copy,argparse
from pathlib import Path
from collections import Counter
ROOT=Path(__file__).resolve().parents[1]
sys.path[:0]=[str(ROOT/'app-suivi-reconciliation'),str(ROOT)]
os.environ['DJANGO_SETTINGS_MODULE']='config.import_test_settings'
from django.conf import settings
settings.DATABASES={'default':{'ENGINE':'django.db.backends.postgresql','HOST':'127.0.0.1','PORT':'55458',
    'NAME':'recette_confirmes_29122026','USER':'audit_export','PASSWORD':'audit_export_local'}}
import django
django.setup()
from django.db import transaction,connection
from reconciliation.models import Campaign,LineReview,ControlContribution
from reconciliation.review import is_current
from reconciliation.review_import import import_bundle
from reconciliation_contract import snapshot,digest
from reconciliation_contract.sage_inventory import inventory_record
from reconciliation.contract_fixtures import current_contract
assert connection.settings_dict['NAME']=='recette_confirmes_29122026'
OUT=ROOT/'output/recette-confirmes-atlas'
campaign=Campaign.all_objects.get(pk=4)
ids={str(n) for n in range(1939338,1939350)}
inventories=[];proposals=[]
with (ROOT/'data/outputs/campagne_25122026.jsonl').open(encoding='utf-8') as f:
    for raw in f:
        # Le fichier original est seulement lu ; aucun réimport intégral.
        if not any(('"'+i+'"') in raw for i in ids):continue
        r=json.loads(raw)
        if r.get('type')=='inventory' and str(r['atlas']['Id']) in ids:inventories.append(r)
        if r.get('type')=='proposal' and len(r.get('atlas',[]))==1 and str(r['atlas'][0]['Id']) in ids:
            proposals.append(r)
assert len(inventories)==len(proposals)==12
control=campaign.controls.get(project_code='24DDU0C314',key=next(iter(
    LineReview.objects.get(pk=9).multiple_context['controls'])))
sage=[{'type':'sage_inventory','data':r.data} for r in campaign.sage_inventory.filter(document='FAF0126111155')]
header={**campaign.metadata,'type':'campaign','name':'Recette import Confirmés','scope':campaign.scope,'year':2026}
header.pop('load_quality',None)
header['project_departments']={k:v for k,v in header.get('project_departments',{}).items() if k=='24DDU0C314'}
records=[header,*inventories,*sage,*proposals,{'complete':12,'inventory_count':12,'control_count':1,
    'control_statuses':{control.status:1},'bap_history_count':0}]
records.insert(-1,{'type':'control','data':control.data})
selected=LineReview.objects.get(pk=9).manual_assignment[0]['ref']
parser=argparse.ArgumentParser(description=__doc__)
parser.add_argument('--only',nargs='+')
args=parser.parse_args()
result_path=OUT/'intercampaign-real-case.json'
results=json.loads(result_path.read_text(encoding='utf-8')) if result_path.exists() else []
scenarios=args.only or ['unchanged','reordered','missing','amount','identity','bap_persistent','insufficient_capacity']
for scenario in scenarios:
    data=copy.deepcopy(records);data[0]['name']+=' '+scenario
    if scenario=='reordered':
        indexes=[i for i,r in enumerate(data) if r.get('type')=='sage_inventory']
        values=[data[i] for i in indexes][::-1]
        for i,r in zip(indexes,values):data[i]=r
    if scenario=='missing':data=[r for r in data if not(r.get('type')=='sage_inventory' and r['data']['entry']['ref']==selected)]
    for r in data:
        if r.get('type')=='sage_inventory' and r['data']['entry']['ref']==selected and scenario in ('amount','identity'):
            e=r['data']['entry']
            if scenario=='amount':e['amount']='7.00'
            else:
                e['analytic_line']='999'
                e['ref']=digest([e[k] for k in ('project_code','fiscal_year','document','journal','line','analytic_line')])
            r['data']=inventory_record(e,data[0]['sage_exclusions'],attributes=r['data']['attributes'])
    accounted=[]
    if scenario=='insufficient_capacity':
        from reconciliation.campaigns import normalize_inventory
        from reconciliation_contract.atlas_context import ATLAS_CONTEXT
        row={**inventories[0]['atlas'],'Id':'RECIPE-CAPACITY','Statut BAP':'Comptabilisé',
             'Total charges projet (€)':'1718.21','Total charges SAGE (€)':'1718.21'}
        complement=copy.deepcopy(inventories[0]['jdd_source'])
        complement['identity'][2]=row['Id']
        complement['values']['Id']={'type':'text','value':row['Id']}
        data.insert(1,{'type':'inventory','atlas':row,'jdd_source':complement})
        normalized=normalize_inventory(row,extended=True)
        accounted=[{k:v for k,v in normalized.items() if k not in (*ATLAS_CONTEXT.values(),'display_bap')}]
        data[-1]['inventory_count']+=1
    entries=[r['data']['entry'] for r in data if r.get('type')=='sage_inventory']
    for r in data:
        if r.get('type')=='control':r['data']=snapshot(control.data['identity'],accounted,entries,amount_field='total_sage_charges')
        if r.get('type')=='proposal' and scenario in ('missing','amount','identity','insufficient_capacity'):
            r.pop('piece_coherence',None);r.pop('auto_validation',None)
    data[-1]['control_statuses']=dict(Counter(r['data']['status'] for r in data if r.get('type')=='control'))
    current_contract(data)
    path=OUT/('import-'+scenario+'.jsonl')
    path.write_text(''.join(json.dumps(r,ensure_ascii=False)+'\n' for r in data),encoding='utf-8')
    with transaction.atomic():
        import_bundle(path)
        new=Campaign.all_objects.get(is_current=True)
        rows=list(new.reviews.filter(source__source_id__in=['1939341','1939339']).select_related(
            'line__transaction__project','line__group','line__inventory_link'))
        result={'scenario':scenario,'scope':'12 real Atlas rows / isolated project piece',
                'rows':[{'source':r.source['source_id'],'state':r.line.state,'current':is_current(r.line),
                         'comparison':r.comparison,'reasons':r.reasons,'assignment':r.line.manual_assignment} for r in rows]}
        expected='VALIDATED' if scenario in ('unchanged','reordered','bap_persistent') else 'DRAFT'
        target=next(r for r in rows if r.source['source_id']=='1939341')
        assert target.line.state==expected,result
        if expected=='VALIDATED':
            assert all(r.line.state=='VALIDATED' and is_current(r.line) for r in rows),result
            assert target.line.manual_assignment[0]['ref']==selected
            assert len({r.line.manual_assignment[0]['ref'] for r in rows})==2
        if scenario=='insufficient_capacity':assert all(r.line.state=='DRAFT' for r in rows),result
        results=[r for r in results if r['scenario']!=scenario]+[result]
        result_path.write_text(json.dumps(results,ensure_ascii=False,default=str),encoding='utf-8')
        print(scenario,expected,flush=True)
        transaction.set_rollback(True)
assert Campaign.all_objects.get(is_current=True).pk==4
(OUT/'intercampaign-real-case.json').write_text(json.dumps(results,ensure_ascii=False,default=str),encoding='utf-8')
