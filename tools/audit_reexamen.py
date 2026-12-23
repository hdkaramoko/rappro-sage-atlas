"""Audit des réexamens : lectures locales exclusivement, aucune migration/réparation."""
import argparse
import json
from pathlib import Path

from simulation_preprod import setup
from simulation_preprod_analysis import connect, rows

ROOT=Path(__file__).resolve().parents[1]
OUT=ROOT/".work_app/audit-reexamen-23122026"
KEY="20GDH0C171::2026::1892991"


def save(name,value):
    OUT.mkdir(parents=True,exist_ok=True)
    (OUT/name).write_text(json.dumps(value,ensure_ascii=False,indent=2,default=str),encoding="utf-8")


def inspect():
    reports={}
    for db in ("simulation_before","simulation_work","comparaison_preprod"):
        with connect(db) as conn:
            conn.execute("SET TRANSACTION ISOLATION LEVEL REPEATABLE READ, READ ONLY")
            campaign=rows(conn,"SELECT id,name,is_current,published,previous_id,file_hash FROM reconciliation_campaign WHERE is_current AND published")[0]
            snapshots=rows(conn,"""SELECT r.*,c.name campaign_name,c.is_current,c.published,t.business_key
                FROM reconciliation_campaignreview r JOIN reconciliation_campaign c ON c.id=r.campaign_id
                JOIN reconciliation_linereview l ON l.id=r.line_id
                JOIN reconciliation_reconciliationtransaction t ON t.id=l.transaction_id
                WHERE t.business_key=%s ORDER BY r.campaign_id""",(KEY,))
            line=rows(conn,"""SELECT l.*,t.business_key FROM reconciliation_linereview l
                JOIN reconciliation_reconciliationtransaction t ON t.id=l.transaction_id WHERE t.business_key=%s""",(KEY,))
            inventories=rows(conn,"SELECT * FROM reconciliation_campaigninventory WHERE business_key=%s ORDER BY campaign_id",(KEY,))
            groups=rows(conn,"SELECT * FROM reconciliation_campaigngroup WHERE id=ANY(%s)",([r["group_id"] for r in snapshots],))
            events=rows(conn,"SELECT * FROM reconciliation_reviewevent WHERE line_id=ANY(%s) ORDER BY id",([r["id"] for r in line],))
            actions=rows(conn,"SELECT * FROM reconciliation_campaignaction WHERE inventory_id=ANY(%s) ORDER BY id",([r["id"] for r in inventories],))
            contribs=rows(conn,"""SELECT x.*,mc.campaign_id,mc.key control_key FROM reconciliation_controlcontribution x
                JOIN reconciliation_multiplecontrol mc ON mc.id=x.control_id WHERE x.line_id=ANY(%s) ORDER BY x.id""",([r["id"] for r in line],))
            sage=rows(conn,"""SELECT * FROM reconciliation_campaignsageentry WHERE project_code='20GDH0C171'
                AND (document='CIF0126102885' OR amount=13652.8 OR data->'attributes'->>'Référence'='BAPPJT261002372')
                ORDER BY campaign_id,id""")
            peers=rows(conn,"""SELECT id,campaign_id,business_key,present,control_key,data FROM reconciliation_campaigninventory
                WHERE project_code='20GDH0C171' AND (data->>'total_project_charges' IN ('13652.80','13652.8')
                OR data->>'total_sage_charges' IN ('13652.80','13652.8')
                OR data->>'display_bap'='BAPPJT261002372' OR data->>'sage_document_number'='CIF0126102885')
                ORDER BY campaign_id,business_key""")
            counts=rows(conn,"""SELECT l.validation_source,l.state,r.decision->>'current' frozen_current,
                (l.source_signature='') signature_empty,count(*) n
                FROM reconciliation_linereview l JOIN reconciliation_campaign c ON c.id=l.campaign_id AND c.is_current AND c.published
                LEFT JOIN reconciliation_campaignreview r ON r.line_id=l.id AND r.campaign_id=c.id
                GROUP BY 1,2,3,4 ORDER BY 1,2,3,4""")
            stale_allocs=rows(conn,"""SELECT l.validation_source,l.state,r.decision->>'current' frozen_current,count(*) n
                FROM reconciliation_controlcontribution x JOIN reconciliation_multiplecontrol mc ON mc.id=x.control_id
                JOIN reconciliation_campaign c ON c.id=mc.campaign_id AND c.is_current AND c.published
                JOIN reconciliation_linereview l ON l.id=x.line_id
                LEFT JOIN reconciliation_campaignreview r ON r.line_id=l.id AND r.campaign_id=c.id
                WHERE l.state<>'VALIDATED' OR r.decision->>'current' IS DISTINCT FROM 'true'
                GROUP BY 1,2,3 ORDER BY 1,2,3""")
            reasons=rows(conn,"""SELECT l.validation_source,reason,count(*) n FROM reconciliation_campaignreview r
                JOIN reconciliation_campaign c ON c.id=r.campaign_id AND c.is_current AND c.published
                JOIN reconciliation_linereview l ON l.id=r.line_id
                CROSS JOIN LATERAL jsonb_array_elements_text(r.reasons) reason
                WHERE r.decision->>'state'='VALIDATED' AND r.decision->>'current'='false'
                GROUP BY 1,2 ORDER BY count(*) DESC LIMIT 25""")
            mixed=rows(conn,"""WITH states AS (SELECT l.group_id,count(*) n,
                count(*) FILTER(WHERE l.state='VALIDATED' AND r.decision->>'current'='true') active,
                count(*) FILTER(WHERE l.state='VALIDATED' AND r.decision->>'current'='false') stale
                FROM reconciliation_linereview l JOIN reconciliation_campaign c ON c.id=l.campaign_id AND c.is_current AND c.published
                JOIN reconciliation_campaignreview r ON r.line_id=l.id AND r.campaign_id=c.id GROUP BY l.group_id)
                SELECT count(*) FILTER(WHERE stale>0) stale_groups,count(*) FILTER(WHERE active>0 AND stale>0) partially_stale_groups,
                count(*) FILTER(WHERE stale>0 AND n=1) stale_single_groups FROM states""")
            report={"database":db,"campaign":campaign,"counts":counts,"stale_allocations":stale_allocs,
                "reasons":reasons,"group_counts":mixed,"case":{"snapshots":snapshots,"line":line,
                "inventories":inventories,"groups":groups,"events":events,"actions":actions,
                "contributions":contribs,"sage":sage,"atlas_peers":peers}}
            reports[db]=report
            print(json.dumps({"db":db,"campaign":campaign,"counts":counts,"stale_allocations":stale_allocs,
                "case_line":[{k:l[k] for k in ("id","campaign_id","state","validation_source","version","source_signature","updated_by_id","validated_at")} for l in line],
                "group_counts":mixed},ensure_ascii=True,default=str),flush=True)
    save("database-observations.json",reports)


def diffs(a,b,prefix=""):
    result=[]
    if isinstance(a,dict) and isinstance(b,dict):
        for key in sorted(a.keys()|b.keys()):
            result+=diffs(a.get(key),b.get(key),prefix+"."+key if prefix else key)
    elif a!=b:
        result.append({"field":prefix,"before":a,"after":b})
    return result


def details():
    report=json.loads((OUT/"database-observations.json").read_text(encoding="utf-8"))
    for db,item in report.items():
        case=item["case"]
        print(json.dumps({"db":db,"reasons":item["reasons"],
            "snapshots":[{k:r[k] for k in ("campaign_id","comparison","reasons","source","decision")} for r in case["snapshots"]],
            "peers":[{"campaign_id":r["campaign_id"],"key":r["business_key"],"data":r["data"]} for r in case["atlas_peers"]],
            "sage":[{"campaign_id":r["campaign_id"],"ref":r["entry_ref"],"data":r["data"]} for r in case["sage"]],
            "contributions":case["contributions"]},ensure_ascii=True,default=str))


def diagnostics(only=None):
    import re
    sql=(ROOT/"docs/audit-reexamen-diagnostic.sql").read_text(encoding="utf-8")
    blocks=re.split(r"-- diagnostic: ([a-z_]+)\n",sql)
    result={}
    for db in ("simulation_before","simulation_work","comparaison_preprod"):
        with connect(db) as conn:
            conn.execute("SET TRANSACTION ISOLATION LEVEL REPEATABLE READ, READ ONLY")
            result[db]={}
            for name,query in zip(blocks[1::2],blocks[2::2]):
                if only and name!=only:
                    continue
                query=query.replace("ROLLBACK;","")
                result[db][name]=rows(conn,query)
        print(json.dumps({"db":db,**{k:v for k,v in result[db].items() if k!="competitor"}},ensure_ascii=True,default=str),flush=True)
    save("diagnostics"+("-"+only if only else "")+".json",result)


def native():
    setup()
    from django.db import connection,connections,transaction
    from django.test import RequestFactory
    from django.contrib.auth import get_user_model
    from django.urls import resolve,reverse
    from reconciliation.models import CampaignInventory,LineReview
    from reconciliation.review import is_current,source_snapshot,signature
    from reconciliation.journey import line_actions
    from reconciliation.review_views import review_detail
    report={}
    native_sources={}
    for alias,dbname in (("prod_original","simulation_before"),("default","simulation_work")):
        if alias!="default":
            connections.databases[alias]={**connection.settings_dict,"NAME":dbname,
                "OPTIONS":{**connection.settings_dict.get("OPTIONS",{}),"options":"-c default_transaction_read_only=on"}}
        with transaction.atomic(using=alias):
            with connections[alias].cursor() as cursor:
                cursor.execute("SET TRANSACTION ISOLATION LEVEL REPEATABLE READ, READ ONLY")
            line=LineReview.objects.using(alias).select_related("transaction__project","group","campaign","inventory_link").get(transaction__business_key=KEY)
            inventory=CampaignInventory.objects.using(alias).select_related("adjustment").get(campaign_id=line.campaign_id,business_key=KEY)
            source=source_snapshot(line)
            native_sources[alias]=source
            item={"state":line.state,"source":line.validation_source,"stored_signature":line.source_signature,
                "calculated_signature":signature(line),"current":is_current(line),"actions":line_actions(line,inventory),
                "group":{"id":line.group_id,"key":line.group.key,"rule":line.group.rule,"status":line.group.match_status,
                    "evidence":line.group.evidence,"context_signature":line.group.context_signature}}
            from reconciliation_contract.fuzzy_safety import FuzzySafety
            from reconciliation_contract import entry_from_sage
            from reconciliation.models import CampaignReview,CampaignSageEntry
            from decimal import Decimal
            sources=list(CampaignInventory.objects.using(alias).filter(campaign=line.campaign_id,
                present=True,project_code="20GDH0C171",data__bap_status="Comptabilisé").values_list("data",flat=True))
            sources+=list(CampaignReview.objects.using(alias).filter(campaign=line.campaign_id,
                line__transaction__project__code="20GDH0C171").values_list("source",flat=True))
            entries=[{**r["entry"],"matching_reference":r.get("attributes",{}).get("Référence")}
                for r in CampaignSageEntry.objects.using(alias).filter(campaign=line.campaign_id,
                    project_code="20GDH0C171").values_list("data",flat=True)]
            safety=FuzzySafety(sources,entries)
            frozen=CampaignReview.objects.using(alias).get(campaign=line.campaign_id,line=line)
            raw=line.group.evidence[0]["rows"][0]
            entry={**entry_from_sage(raw),"matching_reference":raw.get("Référence")}
            key=("20GDH0C171","ONEPOINT",2026,"BAPPJT261002372")
            item["uniqueness"]={"atlas_candidates":safety._near(safety.atlas,key,Decimal("13652.8"))+
                safety._near(safety.atlas,(*key[:3],""),Decimal("13652.8")),
                "sage_candidates":safety._near(safety.sage,key,Decimal("13652.8"))+
                safety._near(safety.sage,(*key[:3],""),Decimal("13652.8"))}
            try:
                safety.verify(frozen.source,entry)
                item["uniqueness"]["result"]="OK"
            except ValueError as exc:
                item["uniqueness"]["result"]=str(exc)
            if alias=="default":
                admin=get_user_model().objects.filter(is_superuser=True,is_active=True).first()
                request=RequestFactory().get(reverse("reconciliation:review-detail",args=[line.pk]))
                request.user=admin
                from django.contrib.sessions.backends.db import SessionStore
                request.session=SessionStore()
                request.resolver_match=resolve(request.path)
                response=review_detail(request,line.pk)
                html=response.content.decode("utf-8") if response.status_code==200 else ""
                (OUT/"case-review.html").write_text(html,encoding="utf-8")
                item["http"]={"status":response.status_code,"revision_form_rendered":'value="REVISE"' in html,
                    "individual_form_rendered":'id="individual-review-form"' in html,
                    "none_author_rendered":"par None" in html,"stale_warning":"Les sources ont changé" in html}
                stale_checks=[]
                for other in LineReview.objects.filter(campaign=line.campaign,state="VALIDATED",source_signature="").select_related("group","transaction__project","campaign"):
                    other_inventory=CampaignInventory.objects.get(campaign=other.campaign,business_key=other.transaction.business_key)
                    other_request=RequestFactory().get(reverse("reconciliation:review-detail",args=[other.pk]))
                    other_request.user=admin
                    other_request.session=SessionStore()
                    other_request.resolver_match=resolve(other_request.path)
                    other_response=review_detail(other_request,other.pk)
                    other_html=other_response.content.decode("utf-8") if other_response.status_code==200 else ""
                    stale_checks.append({"key":other.transaction.business_key,"actions":line_actions(other,other_inventory),
                        "http_status":other_response.status_code,"revision_form_rendered":'value="REVISE"' in other_html,
                        "individual_form_rendered":'id="individual-review-form"' in other_html})
                item["all_stale_http_checks"]=stale_checks
            report[alias]=item
    report["source_differences"]=diffs(native_sources["prod_original"],native_sources["default"])
    save("native-observations.json",report)
    print(json.dumps(report,ensure_ascii=True,default=str),flush=True)


if __name__=="__main__":
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("action",choices=["inspect","native","details","diagnostics"])
    parser.add_argument("--only")
    args=parser.parse_args()
    if args.action=="diagnostics":
        diagnostics(args.only)
    else:
        globals()[args.action]()
