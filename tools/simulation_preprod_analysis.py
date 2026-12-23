"""Lectures et comparaison des deux bases locales de simulation, sans écriture métier."""
import argparse
import hashlib
import json
from collections import Counter, defaultdict
from decimal import Decimal
from pathlib import Path

import psycopg
from psycopg.rows import dict_row

ROOT = Path(__file__).resolve().parents[1]
OUT = ROOT / ".work_app/simulation-preprod-23122026"


def connect(database):
    assert database in {"simulation_before", "simulation_work", "comparaison_preprod"}
    direct=database=="comparaison_preprod"
    return psycopg.connect(host="127.0.0.1", port=55454 if direct else 55453, dbname=database,
                           user="comparaison" if direct else "simulation",
                           password="comparaison_local_only" if direct else "simulation_local_only", row_factory=dict_row,
                           options="-c default_transaction_read_only=on -c statement_timeout=120000")


def rows(conn, sql, args=()):
    return conn.execute(sql, args).fetchall()


def save(name, value):
    (OUT / name).write_text(json.dumps(value, ensure_ascii=False, indent=2, default=str), encoding="utf-8")


def probe():
    with connect("simulation_before") as conn:
        current = rows(conn, "SELECT id, name, fiscal_year, scope FROM reconciliation_campaign WHERE is_current")[0]
        cid = current["id"]
        result = {"current": current}
        result["reviews"] = rows(conn, """SELECT decision->>'validation_source' source,
          decision->>'state' state, decision->>'current' current,
          decision->>'version' version, count(*) n
          FROM reconciliation_campaignreview WHERE campaign_id=%s GROUP BY 1,2,3,4 ORDER BY 1,2,3,4""", (cid,))
        result["corrections"] = rows(conn, """SELECT active,reason,count(*) n FROM reconciliation_atlasadjustment GROUP BY 1,2""")
        result["links"] = rows(conn, "SELECT active,count(*) n FROM reconciliation_manualreconciliation GROUP BY 1")
        result["controls"] = rows(conn, """SELECT strategy,state,actor_id IS NOT NULL human,count(*) n
          FROM reconciliation_multiplecontrol WHERE campaign_id=%s GROUP BY 1,2,3 ORDER BY 1,2,3""", (cid,))
        result["actions"] = rows(conn, """SELECT kind,actor_id IS NOT NULL human,count(*) n FROM reconciliation_campaignaction GROUP BY 1,2 ORDER BY 1,2""")
        result["samples"] = rows(conn, """SELECT r.*, t.business_key FROM reconciliation_campaignreview r
          JOIN reconciliation_linereview l ON r.line_id=l.id
          JOIN reconciliation_reconciliationtransaction t ON l.transaction_id=t.id
          WHERE r.campaign_id=%s AND r.decision->>'validation_source'='MANUAL'
          AND (r.decision->>'version')::int>0 ORDER BY r.id LIMIT 3""", (cid,))
        result["adjustment_samples"] = rows(conn, """SELECT a.*, i.business_key,i.data FROM reconciliation_atlasadjustment a
          JOIN reconciliation_campaigninventory i ON a.inventory_id=i.id ORDER BY a.id LIMIT 3""")
        result["link_samples"] = rows(conn, """SELECT a.*, i.business_key FROM reconciliation_manualreconciliation a
          JOIN reconciliation_campaigninventory i ON a.inventory_id=i.id ORDER BY a.id LIMIT 3""")
    save("population-probe.json", result)
    print(json.dumps({k:v for k,v in result.items() if not k.endswith("samples")}, ensure_ascii=False, default=str))


def snapshot(database, name):
    with connect(database) as conn:
        conn.execute("SET TRANSACTION ISOLATION LEVEL REPEATABLE READ, READ ONLY")
        campaign = rows(conn, "SELECT * FROM reconciliation_campaign WHERE is_current AND published")[0]
        cid = campaign["id"]
        if name == "before":
            key_rows = rows(conn, """SELECT t.business_key FROM reconciliation_campaignreview r
              JOIN reconciliation_linereview l ON r.line_id=l.id
              JOIN reconciliation_reconciliationtransaction t ON l.transaction_id=t.id
              WHERE r.campaign_id=%s AND r.decision->>'validation_source'='MANUAL'
                AND ((r.decision->>'version')::int>0 OR r.decision->>'actor_id' IS NOT NULL)
              UNION SELECT i.business_key FROM reconciliation_campaigninventory i
                JOIN reconciliation_atlasadjustment a ON a.inventory_id=i.id WHERE i.campaign_id=%s
              UNION SELECT i.business_key FROM reconciliation_campaigninventory i
                JOIN reconciliation_manualreconciliation a ON a.inventory_id=i.id WHERE i.campaign_id=%s
              UNION SELECT i.business_key FROM reconciliation_campaigninventory i
                JOIN reconciliation_campaignaction a ON a.inventory_id=i.id
                WHERE i.campaign_id=%s AND a.actor_id IS NOT NULL""", (cid,cid,cid,cid))
            keys = sorted(r["business_key"] for r in key_rows)
        else:
            before = json.loads((OUT / "before.json").read_text(encoding="utf-8"))
            keys = before["keys"]
            if name=="after":
                assert cid != before["campaign"]["id"], "L'import n'est pas publié."
        inventories = rows(conn, """SELECT * FROM reconciliation_campaigninventory
            WHERE campaign_id=%s AND (business_key=ANY(%s) OR source_id=ANY(%s)) ORDER BY business_key""",
            (cid,keys,[k.rsplit("::",1)[-1] for k in keys]))
        result = {"campaign": campaign, "keys": keys, "inventory": inventories}
        result["users"] = rows(conn, "SELECT id,username,first_name,last_name,is_active,is_staff,is_superuser FROM accounts_user ORDER BY id")
        result["departments"] = rows(conn, "SELECT * FROM reconciliation_campaigndepartment WHERE campaign_id=%s", (cid,))
        result["reviews"] = rows(conn, """SELECT r.*, t.business_key FROM reconciliation_campaignreview r
            JOIN reconciliation_linereview l ON r.line_id=l.id
            JOIN reconciliation_reconciliationtransaction t ON l.transaction_id=t.id
            WHERE r.campaign_id=%s AND t.business_key=ANY(%s) ORDER BY t.business_key""", (cid,keys))
        result["lines"] = rows(conn, """SELECT l.*, t.business_key FROM reconciliation_linereview l
            JOIN reconciliation_reconciliationtransaction t ON l.transaction_id=t.id
            WHERE t.business_key=ANY(%s) ORDER BY t.business_key""", (keys,))
        result["adjustments"] = rows(conn, """SELECT a.*, i.business_key FROM reconciliation_atlasadjustment a
            JOIN reconciliation_campaigninventory i ON a.inventory_id=i.id
            WHERE i.campaign_id=%s AND i.business_key=ANY(%s) ORDER BY a.id""", (cid,keys))
        result["links"] = rows(conn, """SELECT a.*, i.business_key FROM reconciliation_manualreconciliation a
            JOIN reconciliation_campaigninventory i ON a.inventory_id=i.id
            WHERE i.campaign_id=%s AND i.business_key=ANY(%s) ORDER BY a.id""", (cid,keys))
        result["allocations"] = rows(conn, """SELECT a.*, s.entry_ref,s.document,s.record_id,i.business_key
            FROM reconciliation_manualallocation a
            JOIN reconciliation_campaignsageentry s ON a.entry_id=s.id
            JOIN reconciliation_manualreconciliation l ON a.link_id=l.id
            JOIN reconciliation_campaigninventory i ON l.inventory_id=i.id
            WHERE i.campaign_id=%s AND i.business_key=ANY(%s) ORDER BY a.id""", (cid,keys))
        result["contributions"] = rows(conn, """SELECT c.*, mc.key control_key,mc.strategy,t.business_key
            FROM reconciliation_controlcontribution c JOIN reconciliation_multiplecontrol mc ON c.control_id=mc.id
            JOIN reconciliation_linereview l ON c.line_id=l.id
            JOIN reconciliation_reconciliationtransaction t ON l.transaction_id=t.id
            WHERE mc.campaign_id=%s AND t.business_key=ANY(%s) ORDER BY c.id""", (cid,keys))
        result["actions"] = rows(conn, """SELECT a.*,i.business_key FROM reconciliation_campaignaction a
            JOIN reconciliation_campaigninventory i ON a.inventory_id=i.id
            WHERE i.campaign_id=%s AND i.business_key=ANY(%s) ORDER BY a.id""", (cid,keys))
        result["human_controls"] = rows(conn, """SELECT * FROM reconciliation_multiplecontrol
            WHERE campaign_id=%s AND (actor_id IS NOT NULL OR reviewed_at IS NOT NULL OR state<>'TO_REVIEW')""", (cid,))
        result["salary_lines"] = rows(conn, "SELECT * FROM reconciliation_generatedsalaryline ORDER BY id")
        result["salary_contributions"] = rows(conn, "SELECT * FROM reconciliation_salarycontribution WHERE campaign_id=%s ORDER BY id", (cid,))
        control_keys = sorted({i["control_key"] for i in inventories} |
            {c["control_key"] for c in result["contributions"]} |
            {k for r in result["reviews"] for k in r["decision"].get("multiple_context",{}).get("controls",{})})
        refs = {ref for c in result["contributions"] for ref in c["entries"]} | {a["entry_ref"] for a in result["allocations"]}
        for r in result["reviews"]:
            refs.update(e.get("ref") for e in r["decision"].get("manual_assignment",[]) if e.get("ref"))
        if name != "before":
            docs = sorted({s["document"] for s in before["sage"]})
            projects = sorted({s["project_code"] for s in before["sage"]})
            result["sage"] = rows(conn, """SELECT * FROM reconciliation_campaignsageentry
                WHERE campaign_id=%s AND (entry_ref=ANY(%s) OR (document=ANY(%s) AND project_code=ANY(%s))) ORDER BY id""",
                (cid,sorted(refs),docs,projects))
        else:
            result["sage"] = rows(conn, "SELECT * FROM reconciliation_campaignsageentry WHERE campaign_id=%s AND entry_ref=ANY(%s) ORDER BY id", (cid,sorted(refs)))
        historical_sage = result["sage"] if name=="before" else before["sage"]
        identities={canonical(sage_content(s)) for s in historical_sage}
        selected_sage=[s for s in result["sage"] if canonical(sage_content(s)) in identities or s["entry_ref"] in refs]
        selected_refs=sorted({s["entry_ref"] for s in selected_sage})
        control_keys=sorted(set(control_keys)|{s["control_key"] for s in selected_sage})
        result["global_controls"] = rows(conn, """SELECT * FROM reconciliation_campaignglobalcontrol
            WHERE campaign_id=%s AND key=ANY(%s)""", (cid,control_keys))
        result["multiple_controls"] = rows(conn, """SELECT * FROM reconciliation_multiplecontrol
            WHERE campaign_id=%s AND key=ANY(%s)""", (cid,control_keys))
        result["all_selected_reservations"] = rows(conn,"""SELECT c.id,c.amount,c.entries,mc.key control_key,
            t.business_key,l.validation_source,l.state FROM reconciliation_controlcontribution c
            JOIN reconciliation_multiplecontrol mc ON c.control_id=mc.id
            JOIN reconciliation_linereview l ON c.line_id=l.id
            JOIN reconciliation_reconciliationtransaction t ON l.transaction_id=t.id
            WHERE mc.campaign_id=%s AND c.entries ?| %s""", (cid,selected_refs))
        result["all_selected_manual_allocations"] = rows(conn,"""SELECT a.id,a.amount,s.entry_ref,i.business_key,l.actor_id
            FROM reconciliation_manualallocation a
            JOIN reconciliation_campaignsageentry s ON a.entry_id=s.id
            JOIN reconciliation_manualreconciliation l ON a.link_id=l.id
            JOIN reconciliation_campaigninventory i ON l.inventory_id=i.id
            WHERE a.active AND l.active AND i.campaign_id=%s AND s.entry_ref=ANY(%s)""",(cid,selected_refs))
        result["totals"] = {
            "inventory_present": rows(conn,"SELECT count(*) n FROM reconciliation_campaigninventory WHERE campaign_id=%s AND present",(cid,))[0]["n"],
            "sage": rows(conn,"SELECT count(*) n FROM reconciliation_campaignsageentry WHERE campaign_id=%s",(cid,))[0]["n"],
            "reviews": rows(conn,"""SELECT decision->>'validation_source' source,decision->>'state' state,
                decision->>'current' current,count(*) n FROM reconciliation_campaignreview
                WHERE campaign_id=%s GROUP BY 1,2,3 ORDER BY 1,2,3""",(cid,)),
        }
        # Empreintes exhaustives des archives antérieures, avec borne d'identifiant.
        # Les nouveaux événements ne sont pas assimilés à une mutation d'historique.
        protected = ["reviewevent", "campaignaction", "multipleevent", "salaryevent",
                     "validationmigrationrecord", "historyevidence", "historysource", "campaignreview",
                     "atlasadjustment", "manualreconciliation", "manualallocation", "generatedsalaryline"]
        result["history"] = {}
        for short in ([] if name=="expected-target" else protected):
            table = "reconciliation_" + short
            if short == "historyevidence":
                proof_keys = (sorted(r["key"] for r in rows(conn, f"SELECT key FROM {table}"))
                              if name == "before" else before["history"][short]["keys"])
                hasher = hashlib.sha256()
                count = 0
                with conn.cursor(name="history_proofs") as cursor:
                    cursor.execute(f"SELECT row_to_json(t)::text payload FROM {table} t WHERE key=ANY(%s) ORDER BY key",(proof_keys,))
                    for record in cursor:
                        hasher.update(record["payload"].encode("utf-8"))
                        hasher.update(b"\n")
                        count += 1
                result["history"][short] = {"keys":proof_keys,"count":count,"sha256":hasher.hexdigest()}
                continue
            limit = (rows(conn, f"SELECT coalesce(max(id),0) n FROM {table}")[0]["n"]
                     if name == "before" else before["history"][short]["max_id"])
            hasher, count = hashlib.sha256(), 0
            with conn.cursor(name="history_" + short) as cursor:
                cursor.execute(f"SELECT row_to_json(t)::text payload FROM {table} t WHERE id<=%s ORDER BY id",(limit,))
                for record in cursor:
                    hasher.update(record["payload"].encode("utf-8"))
                    hasher.update(b"\n")
                    count += 1
            result["history"][short] = {"max_id":limit,"count":count,"sha256":hasher.hexdigest()}
    save(name + ".json", result)
    print(json.dumps({"snapshot":name,"campaign":cid,"keys":len(keys),
                      "counts":{k:len(v) for k,v in result.items() if isinstance(v,list)},
                      "history":{k:{f:v for f,v in h.items() if f!="keys"} for k,h in result["history"].items()}},ensure_ascii=False),flush=True)


def staging():
    before = json.loads((OUT / "before.json").read_text(encoding="utf-8"))
    with connect("simulation_work") as conn:
        job = rows(conn,"SELECT state,phase,checkpoint,error FROM imports_app_matchingjob WHERE id=%s",
                   (json.loads((OUT / "job.json").read_text(encoding="utf-8"))["id"],))[0]
        campaigns = rows(conn,"SELECT id,is_current,published,name FROM reconciliation_campaign ORDER BY id")
        print(json.dumps({"job":job,"campaigns":campaigns},ensure_ascii=False,default=str),flush=True)
        target = next((c for c in reversed(campaigns) if not c["published"] and c["id"]>before["campaign"]["id"]),None)
        if not target:
            return
        current = rows(conn,"SELECT business_key,data,present FROM reconciliation_campaigninventory WHERE campaign_id=%s AND business_key=ANY(%s)",
                       (target["id"],before["keys"]))
        current = {r["business_key"]:r for r in current}
        differences = []
        for old in before["inventory"]:
            new = current.get(old["business_key"])
            diff = {k:{"before":v,"after":new["data"].get(k)} for k,v in old["data"].items()
                    if new and v!=new["data"].get(k)}
            differences.append({"key":old["business_key"],"found":bool(new),"differences":diff})
        save("staging-differences.json", differences)
        missing_ids=[r["key"].rsplit("::",1)[-1] for r in differences if not r["found"]]
        alternatives=rows(conn,"SELECT business_key,source_id,project_code,fiscal_year,present FROM reconciliation_campaigninventory WHERE campaign_id=%s AND source_id=ANY(%s)",
                          (target["id"],missing_ids))
        save("staging-missing-alternatives.json",alternatives)
        print(json.dumps({"found":len(current),"changed":sum(bool(r["differences"]) for r in differences),
                          "fields":Counter(k for r in differences for k in r["differences"]),
                          "missing_alternatives":alternatives},ensure_ascii=False),flush=True)
        if job["checkpoint"].get("section") in {"control","proposal","odg_plan","publication"}:
            sage = rows(conn,"SELECT * FROM reconciliation_campaignsageentry WHERE campaign_id=%s AND document=ANY(%s) AND project_code=ANY(%s)",
                        (target["id"],sorted({s["document"] for s in before["sage"]}),sorted({s["project_code"] for s in before["sage"]})))
            identities = Counter(canonical(sage_content(s)) for s in sage)
            missing = [s for s in before["sage"] if identities[canonical(sage_content(s))]!=1]
            save("staging-sage-nonidentical.json",missing)
            print(json.dumps({"sage_historical":len(before["sage"]),"sage_not_identical":len(missing),
                              "documents":Counter(s["document"] for s in missing)},ensure_ascii=False),flush=True)


def runtime():
    with connect("simulation_work") as conn:
        job=rows(conn,"""SELECT state,phase,error,heartbeat_at,extract(epoch from now()-heartbeat_at) heartbeat_age
          FROM imports_app_matchingjob WHERE id=%s""",(json.loads((OUT/"job.json").read_text(encoding="utf-8"))["id"],))[0]
        queries=rows(conn,"""SELECT pid,state,wait_event_type,wait_event,
          extract(epoch from now()-query_start) seconds,left(query,180) query
          FROM pg_stat_activity WHERE datname=current_database() AND pid<>pg_backend_pid() AND state='active'""")
        print(json.dumps({"job":job,"queries":queries},default=str,ensure_ascii=False),flush=True)


def index(items, field="business_key"):
    return {r[field]:r for r in items}


def grouped(items, field="business_key"):
    result = defaultdict(list)
    for r in items:
        result[r[field]].append(r)
    return result


def amount(value):
    return None if value is None or value == "" else Decimal(str(value))


def same_amount(a,b):
    return amount(a) == amount(b)


def sage_content(entry):
    return {"entry":{k:v for k,v in entry["data"]["entry"].items() if k!="ref"},
            "attributes":entry["data"].get("attributes",{}),"eligible":entry["eligible"]}


def canonical(value):
    return json.dumps(value,ensure_ascii=False,sort_keys=True,default=str)


def diagnose():
    before = json.loads((OUT / "before.json").read_text(encoding="utf-8"))
    after = json.loads((OUT / "after.json").read_text(encoding="utf-8"))
    bi, ai = index(before["inventory"]),index(after["inventory"])
    br, ar = index(before["reviews"]),index(after["reviews"])
    aa, al = index(after["adjustments"]),index(after["links"])
    actions = grouped(after["actions"])
    result = []
    for key in before["keys"]:
        old,new = bi[key],ai.get(key)
        prior = br.get(key,{}).get("decision",{})
        current = ar.get(key,{}).get("decision",{})
        fields = {k:{"before":old["data"].get(k),"after":new["data"].get(k)}
                  for k in old["data"].keys()|(new["data"].keys() if new else set())
                  if new and old["data"].get(k)!=new["data"].get(k)}
        old_jdd=old.get("jdd_source",{}).get("values",{})
        new_jdd=new.get("jdd_source",{}).get("values",{}) if new else {}
        jdd_fields={k:{"before":old_jdd.get(k),"after":new_jdd.get(k)} for k in old_jdd.keys()|new_jdd.keys()
                    if new and old_jdd.get(k)!=new_jdd.get(k)}
        result.append({"key":key,"present":bool(new and new["present"]),"fields":fields,"jdd_fields":jdd_fields,
            "before_state":prior.get("state"),"after_state":current.get("state"),
            "after_current":current.get("current"),"after_source":current.get("validation_source"),
            "comparison":ar.get(key,{}).get("comparison"),"review_reasons":ar.get(key,{}).get("reasons",[]),
            "actions":[{"id":a["id"],"kind":a["kind"],"reasons":a["after"].get("reasons",[]),
                        "validation_carried":a["after"].get("validation_carried"),
                        "correction_absorbed":a["after"].get("correction_absorbed")} for a in actions[key]],
            "adjustment":key in aa,"link":key in al,
            "before_amount":prior.get("effective",{}).get("amount"),
            "after_amount":current.get("effective",{}).get("amount"),
            "author_same":prior.get("actor_id")==current.get("actor_id"),
            "date_same":prior.get("validated_at")==current.get("validated_at")})
    save("diagnosis.json",result)
    old_sage = index(before["sage"],"entry_ref")
    by_piece = grouped(after["sage"],"document")
    sage_diff = []
    for ref, old in old_sage.items():
        candidates = [s for s in by_piece[old["document"]] if s["project_code"]==old["project_code"]]
        exact = [s for s in candidates if sage_content(s)==sage_content(old)]
        if len(exact)==1:
            continue
        nearby = [s for s in candidates if all(s["data"]["entry"].get(k)==old["data"]["entry"].get(k)
                   for k in ("amount","date","third_party","line_number"))]
        sage_diff.append({"ref":ref,"document":old["document"],"project":old["project_code"],
                          "exact":len(exact),"candidates":len(candidates),"nearby":len(nearby),
                          "old":old,"new":nearby or candidates[:4]})
    save("sage-differences.json",sage_diff)
    summary = {"inventory_present":sum(r["present"] for r in result),
               "fields":Counter(k for r in result for k in r["fields"]),
               "jdd_fields":Counter(k for r in result for k in r["jdd_fields"]),
               "comparisons":Counter(r["comparison"] for r in result),
               "manual_validated_current":sum(r["after_state"]=="VALIDATED" and r["after_current"] and r["after_source"]=="MANUAL" for r in result),
               "reasons":Counter(s for r in result for s in dict.fromkeys(r["review_reasons"]+[s for a in r["actions"] for s in a["reasons"]])),
               "sage_differences":len(sage_diff),"history_unchanged":before["history"]==after["history"]}
    save("diagnosis-summary.json",summary)
    print(json.dumps(summary,ensure_ascii=True,default=str),flush=True)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("action", choices=["probe", "before", "after", "staging", "diagnose", "runtime", "target"])
    args = parser.parse_args()
    if args.action in {"before", "after"}:
        snapshot("simulation_before" if args.action == "before" else "simulation_work", args.action)
    elif args.action=="target":
        snapshot("comparaison_preprod","expected-target")
    else:
        globals()[args.action]()


if __name__ == "__main__":
    main()
