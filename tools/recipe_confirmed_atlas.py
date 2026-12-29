"""Recette destructive uniquement dans recette_confirmes_29122026, copie jetable locale."""
import os,sys,json,hashlib
from pathlib import Path
from decimal import Decimal
from uuid import uuid4
ROOT=Path(__file__).resolve().parents[1]
sys.path[:0]=[str(ROOT/'app-suivi-reconciliation'),str(ROOT)]
os.environ['DJANGO_SETTINGS_MODULE']='config.import_test_settings'
from django.conf import settings
settings.DATABASES={'default':{'ENGINE':'django.db.backends.postgresql','HOST':'127.0.0.1','PORT':'55458',
    'NAME':'recette_confirmes_29122026','USER':'audit_export','PASSWORD':'audit_export_local'}}
settings.ALLOWED_HOSTS=['testserver','localhost','127.0.0.1']
import django
django.setup()
from django.test import Client
from accounts.models import User
from reconciliation.models import Campaign,LineReview,ControlContribution,ReviewEvent,CampaignReview
from reconciliation.review import signature,is_current
from reconciliation.validation_evidence import confirmed_inventory_options
from reconciliation.corrected_jdd import reconstruct_jdd
OUT=ROOT/'output/recette-confirmes-atlas';OUT.mkdir(parents=True,exist_ok=True)
def write(name,obj):(OUT/(name+'.json')).write_text(json.dumps(obj,ensure_ascii=False,default=str),encoding='utf-8')
def line(source):return LineReview.objects.select_related('transaction__project','group','campaign').get(transaction__source_id=source)
def baseline():
    rows=list(LineReview.objects.filter(campaign_id=4,group__rule='MATCH_CONFIRMED_ATLAS',state='VALIDATED')
        .select_related('transaction__project','group','inventory_link'))
    return {str(r.pk):{'state':r.state,'current':is_current(r),'source_signature':r.source_signature,
        'version':r.version,'assignment':r.automatic_assignment,'manual':r.manual_assignment,
        'updated':r.updated_at,'origin':r.validation_origin_id} for r in rows}
def accounting():
    c=Campaign.all_objects.get(pk=4)
    return list(c.accounting_projects.filter(project_code='24DDU0C314').values())
def export(name):
    engine=reconstruct_jdd(Campaign.all_objects.get(pk=4),['24DDU0C314'])
    rows=list(engine)
    write(name,{'row_count':len(rows),'summary':vars(engine.summary),
        'rows':[{k:getattr(r,k) for k in r.__dataclass_fields__} for r in rows]})
    return len(rows)
from django.db import connection
assert connection.settings_dict['NAME']=='recette_confirmes_29122026'
campaign=Campaign.all_objects.get(pk=4)
original=baseline()
assert len(original)==1917, 'Utiliser une copie fraîche du dump avant les validations de recette.'
write('baseline',original)
write('accounting_before',accounting());export('export_before')
user=next(u for u in User.objects.filter(is_active=True) if u.is_global_admin)
client=Client();client.force_login(user)
results=[]
for source in ['1939341','1939339']:
    r=line(source);url=f'/reconciliation/reviews/{r.pk}/'
    from django.urls import reverse
    url=reverse('reconciliation:review-detail',args=[r.pk])
    response=client.get(url)
    (OUT/(source+'-before.html')).write_bytes(response.content)
    assert response.status_code==200
    options=confirmed_inventory_options(r)['options'];available=[e for e in options if e['available']]
    assert len(available)==(2 if source=='1939341' else 1)
    chosen=available[0]
    inventory=campaign.inventory.get(business_key=r.transaction.business_key)
    payload={'action':'VALIDATED','request_id':str(uuid4()),'inventory_version':inventory.business_version,
        'version':r.version,'group_version':r.group.version,'source':signature(r),'manual_refs':[chosen['ref']],
        'comment':'','correction_justification':'','status_mode':'SET','status':'Comptabilisé',
        'amount_mode':'SET','amount':'6.99','document_mode':'KEEP','document':'',
        'date_mode':'KEEP','date':''}
    response=client.post(url,payload)
    if response.status_code!=302:
        (OUT/(source+'-error.html')).write_bytes(response.content)
        raise AssertionError('POST failed '+source+' '+str(response.status_code))
    r=line(source)
    assert r.state=='VALIDATED' and is_current(r)
    response=client.get(response.url)
    (OUT/(source+'-after.html')).write_bytes(response.content)
    results.append({'source':source,'line':r.pk,'chosen':chosen,'amount':r.manual_assignment[0]['amount'],
        'state':r.state,'current':is_current(r),'event':ReviewEvent.objects.filter(line=r).latest('pk').snapshot})
after=baseline()
assert all(after[k]==v for k,v in original.items())
contributions=list(ControlContribution.objects.filter(control__campaign_id=4,line_id__in=[9,11]).values())
assert sum(c['amount'] for c in contributions)==Decimal('13.98')
assert len({ref for c in contributions for ref in c['entries']})==2
assert LineReview.objects.filter(pk__in=list(range(1,13)),state='VALIDATED').count()==2
write('results',{'validations':results,'preserved_existing':len(original),'contributions':contributions})
write('accounting_after',accounting());export('export_after')
print('Recette réussie : deux POST usuels sans commentaire, 13,98 €, 1917 validations conservées, export avant/après généré.')
