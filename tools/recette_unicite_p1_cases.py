"""Inspection des neuf deltas et décisions AUTO natives, toutes annulées."""
import json
import time
from decimal import Decimal
from pathlib import Path
from simulation_preprod import setup

setup()
from django.db import connection, transaction
from django.core.exceptions import ValidationError
from reconciliation.models import Campaign, CampaignInventory, CampaignReview, LineReview, ControlContribution, ManualAllocation
from reconciliation.review import decide, signature, is_current, FIELDS
from reconciliation_contract import entry_from_sage
from reconciliation_contract.fuzzy_safety import FuzzySafety

OUT=Path(__file__).resolve().parents[1]/".work_app/recette-unicite-p1"
impact=json.loads((OUT/"impact.json").read_text(encoding="utf-8"))
ids=[r["line_id"] for r in impact["changes"]]
start=time.monotonic()
case_reports=[]
with transaction.atomic():
    with connection.cursor() as cursor:
        cursor.execute("SET TRANSACTION ISOLATION LEVEL REPEATABLE READ, READ ONLY")
    campaign=Campaign.objects.get(is_current=True)
    frozen=list(CampaignReview.objects.filter(campaign=campaign,line_id__in=ids).select_related("group","line__transaction__project","line__group"))
    projects={r.source["project_code"] for r in frozen}
    sources=list(campaign.inventory.filter(present=True,project_code__in=projects,data__bap_status="Comptabilisé").values_list("data",flat=True))
    sources+=list(campaign.reviews.filter(project__code__in=projects).values_list("source",flat=True))
    sage=[{**r["entry"],"matching_reference":r.get("attributes",{}).get("Référence")}
        for r in campaign.sage_inventory.filter(project_code__in=projects).values_list("data",flat=True)]
    safety=FuzzySafety(sources,sage)
    for r in frozen:
        raw=r.group.data["evidence"][0]["rows"][0]
        entry={**entry_from_sage(raw),"matching_reference":raw.get("Référence")}
        excluded=[]
        original=safety._distinct_accounted
        def capture(row,candidate,tolerance):
            answer=original(row,candidate,tolerance)
            if answer:
                proofs=[p for p in safety._documents.get((row["project_code"],row["fiscal_year"],row["sage_document_number"]),())
                    if abs(Decimal(p["amount"])-Decimal(row["total_sage_charges"]))<=tolerance
                    and Decimal(p["amount"])*Decimal(row["total_sage_charges"])>=0]
                excluded.append({"atlas":row["source_id"],"document":row["sage_document_number"],"date":row["accounting_date"],
                    "bap":row.get("sage_bap_number") or row.get("display_bap"),"proofs":proofs})
            return answer
        safety._distinct_accounted=capture
        safety.verify(r.source,entry,distinct_accounted=True)
        safety._distinct_accounted=original
        competing=ControlContribution.objects.filter(control__campaign=campaign,entries__contains=[entry["ref"]]).exclude(line_id=r.line_id).count()
        owners=ManualAllocation.objects.filter(active=True,entry__campaign=campaign,entry__entry_ref=entry["ref"]).count()
        case_reports.append({"key":r.source["business_key"],"line_id":r.line_id,"entry":entry,
            "excluded":excluded,"other_contributions":competing,"manual_owners":owners})

baseline=list(LineReview.objects.filter(pk__in=ids).order_by("pk").values("id","state","version","source_signature","validation_source"))
with transaction.atomic():
    human_before=list(LineReview.objects.filter(campaign=campaign,validation_source="MANUAL",version__gt=0).order_by("pk").values("id","state","version","source_signature","updated_by_id"))
    for result in case_reports:
        line=LineReview.objects.select_related("group","transaction__project").get(pk=result["line_id"])
        assert line.validation_source=="AUTO" or not line.version
        entry=result["entry"]
        values={name:{"mode":"KEEP"} for name in FIELDS}
        values.update(document={"mode":"SET","value":entry["document"]},date={"mode":"SET","value":entry["date"]},
            amount={"mode":"SET","value":str(line.group.sage_total)})
        try:
            with transaction.atomic():
                decided=decide(line.pk,None,state="VALIDATED",values=values,comment="Recette P1 annulée",
                    expected_version=line.version,expected_group_version=line.group.version,expected_source=signature(line),_automatic=True)
                assert is_current(decided)
                assert CampaignReview.objects.get(campaign=campaign,line=decided).decision["current"]
                result["native_auto_decision"]="VALIDATED"
        except ValidationError as exc:
            result["native_auto_decision"]=str(exc)
    assert list(LineReview.objects.filter(campaign=campaign,validation_source="MANUAL",version__gt=0).order_by("pk").values("id","state","version","source_signature","updated_by_id"))==human_before
    transaction.set_rollback(True)
assert list(LineReview.objects.filter(pk__in=ids).order_by("pk").values("id","state","version","source_signature","validation_source"))==baseline
result={"seconds":round(time.monotonic()-start,2),"cases":case_reports,"rollback_verified":True,"human_decisions_preserved":True}
(OUT/"cases.json").write_text(json.dumps(result,ensure_ascii=False,indent=2,default=str),encoding="utf-8")
print(json.dumps({"seconds":result["seconds"],"cases":[{k:r[k] for k in ("key","other_contributions","manual_owners","native_auto_decision")} for r in case_reports]},ensure_ascii=True),flush=True)
