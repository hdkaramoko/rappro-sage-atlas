"""Compléments ciblés, uniquement SELECT sur la copie locale."""
exec((__import__('pathlib').Path(__file__).with_name('audit_confirmes_atlas.py')).read_text(encoding='utf-8').split('with transaction.atomic():')[0])
import hashlib
from reconciliation.review import effective
from reconciliation.collective_validation import prepare_piece
with transaction.atomic():
    with connection.cursor() as c:c.execute('SET TRANSACTION ISOLATION LEVEL REPEATABLE READ, READ ONLY')
    campaign=Campaign.all_objects.get(is_current=True)
    pop=json.loads((OUT/'population.json').read_text(encoding='utf-8'))
    tested=[]
    ids=[r['line'] for r in pop if not(r['state']=='VALIDATED' and r['current']) or r['category']!='unique']
    for line in LineReview.objects.filter(pk__in=ids).select_related('transaction__project','group','campaign'):
        t=line.transaction
        resolved={'status':'Comptabilisé','amount':t.total_sage_charges,'document':t.sage_document_number,'date':t.accounting_date}
        try:entry,audit=confirmed_manual_evidence(line,resolved);result={'entry':entry,'audit':audit}
        except Exception as exc:result={'exception':type(exc).__name__,'message':str(exc)}
        tested.append({'line':line.pk,'source_id':t.source_id,'state':line.state,'current':is_current(line),'result':result})
    write('resolver_probes',tested)
    frozen=list(CampaignReview.objects.filter(campaign=campaign,project__code='24DDU0C314',source__sage_document_number='FAF0126111155').select_related('group','line__transaction__project','line__group','line__campaign'))
    owners={r.line_id for r in frozen}
    try:collective=prepare_piece(campaign,frozen,owners)
    except Exception as exc:collective={'exception':type(exc).__name__,'message':str(exc)}
    write('piece_detail',{'collective_probe':collective,'members':[{'line':r.line_id,'source':r.source,'decision':r.decision,'reasons':r.reasons,'diagnostic':r.group.data.get('piece_coherence')} for r in frozen]})
    sqls={
     'sage_project_bap':("SELECT id,project_code,document,amount,eligible,entry_ref,data FROM reconciliation_campaignsageentry WHERE campaign_id=%s AND project_code=%s AND (document=%s OR data->'attributes'->>'Référence'=ANY(%s))",[4,'24DDU0C314','FAF0126111155',['BAPPJT261102309','BAPPJT261102659']]),
     'atlas_baps':("SELECT id,source_id,project_code,data FROM reconciliation_campaigninventory WHERE campaign_id=%s AND project_code=%s AND (data->>'sage_document_number'=%s OR data->>'sage_bap_number'=ANY(%s) OR data->>'display_bap'=ANY(%s))",[4,'24DDU0C314','FAF0126111155',['BAPPJT261102309','BAPPJT261102659'],['BAPPJT261102309','BAPPJT261102659']]),
     'reservations':("SELECT c.line_id,c.amount,c.entries,l.state,l.validation_source FROM reconciliation_controlcontribution c JOIN reconciliation_multiplecontrol m ON m.id=c.control_id JOIN reconciliation_linereview l ON l.id=c.line_id WHERE m.campaign_id=%s AND m.project_code=%s AND m.data::text LIKE %s",[4,'24DDU0C314','%FAF0126111155%']),
     'allocations':("SELECT a.id,a.amount,a.active,l.active AS link_active,l.inventory_id,s.entry_ref FROM reconciliation_manualallocation a JOIN reconciliation_manualreconciliation l ON l.id=a.link_id JOIN reconciliation_campaignsageentry s ON s.id=a.entry_id WHERE s.campaign_id=%s AND s.document=%s",[4,'FAF0126111155']),
     'migrations':('SELECT app,name FROM django_migrations ORDER BY app,name',[]),
    }
    write('sql_queries',{k:{'sql':v[0],'parameters':v[1]} for k,v in sqls.items()})
    for name,(sql,params) in sqls.items():write(name,query(sql,params))
    print('resolver probes',len(tested),Counter(x['result'].get('message','OK') for x in tested))
    print('collective',collective)
path=ROOT/'data/outputs/campagne_25122026.jsonl'
h=hashlib.sha256();records=[];meta=None
with path.open('rb') as f:
    for number,raw in enumerate(f,1):
        h.update(raw)
        if number==1:meta=json.loads(raw)
        if (b'1939341' in raw or b'1939339' in raw) and b'"type": "proposal"' in raw:
            records.append({'line_number':number,'record':json.loads(raw)})
write('jsonl_provenance',{'file':str(path.relative_to(ROOT)),'sha256':h.hexdigest(),'metadata':meta,'target_proposals':records})
print('jsonl',h.hexdigest(),'target proposals',len(records))
