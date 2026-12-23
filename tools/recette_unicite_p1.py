"""Comparaison P1 native en lecture seule, sans import ni recalcul persistant."""
import csv
import json
import subprocess
import time
import types
from collections import Counter
from pathlib import Path
from unittest.mock import patch

from simulation_preprod import setup

ROOT = Path(__file__).resolve().parents[1]
BASELINE_REVISION = "9eac73d"
OUT = ROOT / ".work_app/recette-unicite-p1"
OUT.mkdir(exist_ok=True)
setup()

from django.db import connection, transaction
from reconciliation.models import Campaign, CampaignReview
from reconciliation import auto_validation

baseline = types.ModuleType("reconciliation_contract._baseline_fuzzy_safety")
baseline.__package__ = "reconciliation_contract"
exec(subprocess.check_output(["git", "show", BASELINE_REVISION+":reconciliation_contract/fuzzy_safety.py"], cwd=ROOT, text=True, encoding="utf-8"), baseline.__dict__)

with transaction.atomic():
    with connection.cursor() as cursor:
        cursor.execute("SET TRANSACTION ISOLATION LEVEL REPEATABLE READ, READ ONLY")
        cursor.execute("SET LOCAL statement_timeout = '120s'")
    campaign = Campaign.objects.get(is_current=True)
    with connection.cursor() as cursor:
        cursor.execute("""WITH sources AS (SELECT
          upper(trim(coalesce(data->>'display_bap',''))) display,
          upper(trim(coalesce(data->>'sage_bap_number',''))) canonical
          FROM reconciliation_campaigninventory WHERE campaign_id=%s AND present AND data->>'bap_status'='Comptabilisé')
          SELECT count(*) total,count(*) FILTER(WHERE display<>'' AND canonical='') display_only,
          count(*) FILTER(WHERE display='' AND canonical<>'') canonical_only,
          count(*) FILTER(WHERE display<>'' AND canonical<>'') both,
          count(*) FILTER(WHERE display<>'' AND canonical<>'' AND display<>canonical) contradictions,
          count(*) FILTER(WHERE display='' AND canonical='') missing FROM sources""", [campaign.pk])
        bap_stats = dict(zip([c.name for c in cursor.description], cursor.fetchone()))
    snapshots = list(CampaignReview.objects.filter(campaign=campaign).values(
        "line_id", "line__transaction__business_key", "group__data__rule", "group__data__auto_validation",
        "decision", "comparison"))
    metrics = {}
    blockers = {}
    for label, guard, rules in (("before", baseline.FuzzySafety, frozenset({"MATCH_FUZZY_HIGH"})),
                                ("after", auto_validation.FuzzySafety, auto_validation.DISTINCT_ACCOUNTED_RULES)):
        start = time.monotonic()
        with patch.object(auto_validation, "FuzzySafety", guard), patch.object(auto_validation, "DISTINCT_ACCOUNTED_RULES", rules):
            blockers[label] = auto_validation.automatic_blockers(campaign)
        metrics[label] = {"seconds": round(time.monotonic()-start, 2), "blockers": len(blockers[label])}
        print(json.dumps({label: metrics[label]}, ensure_ascii=True), flush=True)
    changes = []
    counts = {label: Counter() for label in metrics}
    for row in snapshots:
        line_id = row["line_id"]
        rule = row["group__data__rule"]
        metadata = row["group__data__auto_validation"]
        human = row["decision"].get("validation_source")=="MANUAL" and row["decision"].get("version",0)>0
        has_authorization = metadata == {"source":"AUTO", "rule":rule, "state":"VALIDATED"}
        if not has_authorization or human:
            continue
        for label in counts:
            reason = blockers[label].get(line_id, "")
            counts[label][(rule, reason or "AUTHORIZED")] += 1
        before, after = blockers["before"].get(line_id,""), blockers["after"].get(line_id,"")
        if bool(before)!=bool(after):
            changes.append({"key":row["line__transaction__business_key"], "line_id":line_id,
                "rule":rule, "before":before or "AUTHORIZED", "after":after or "AUTHORIZED",
                "state":row["decision"].get("state"), "current":row["decision"].get("current"),
                "validation_source":row["decision"].get("validation_source")})
    result = {"campaign":campaign.pk, "bap":bap_stats, "metrics":metrics,
        "counts":{k:[{"rule":r,"reason":reason,"n":n} for (r,reason),n in sorted(v.items())] for k,v in counts.items()},
        "changes":changes,
        "second_case":[{"key":r["line__transaction__business_key"],"metadata":r["group__data__auto_validation"],
                         "decision":r["decision"],"before":blockers["before"].get(r["line_id"]),
                         "after":blockers["after"].get(r["line_id"])} for r in snapshots
                        if r["line__transaction__business_key"]=="22SAN0C209::2026::1711341"]}
    (OUT/"impact.json").write_text(json.dumps(result,ensure_ascii=False,indent=2,default=str),encoding="utf-8")
    with (ROOT/"docs/recette-correctif-p1-unicite-changements.csv").open("w",encoding="utf-8-sig",newline="") as handle:
        writer=csv.DictWriter(handle,fieldnames=["key","line_id","rule","before","after","state","current","validation_source"])
        writer.writeheader()
        writer.writerows(changes)
    print(json.dumps({"bap":bap_stats,"changes":changes},ensure_ascii=True),flush=True)
