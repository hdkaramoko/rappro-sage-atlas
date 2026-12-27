"""Empreintes des corrections, affectations et audits historiques de la copie locale."""

import argparse
import json

import recipe_global_controls_import as recipe
from django.db import connection, transaction


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("stage", choices=("before", "after"))
    args = parser.parse_args()
    source = json.loads((recipe.ROOT / "docs/global_controls_recipe.json").read_text(encoding="utf-8"))
    path = recipe.ROOT / "docs/global_controls_business_history.json"
    report = json.loads(path.read_text(encoding="utf-8")) if path.exists() else {}
    if args.stage == "before":
        assert "before" not in report, "Ne pas remplacer l'empreinte initiale"
    result = {}
    tables = {
        "adjustments": "reconciliation_atlasadjustment a JOIN reconciliation_campaigninventory i ON i.id=a.inventory_id",
        "manual_links": "reconciliation_manualreconciliation a JOIN reconciliation_campaigninventory i ON i.id=a.inventory_id",
        "manual_allocations": "reconciliation_manualallocation a JOIN reconciliation_manualreconciliation l ON l.id=a.link_id JOIN reconciliation_campaigninventory i ON i.id=l.inventory_id",
        "business_audit": "reconciliation_campaignaction a JOIN reconciliation_campaigninventory i ON i.id=a.inventory_id",
        "contributions": "reconciliation_controlcontribution a JOIN reconciliation_multiplecontrol i ON i.id=a.control_id",
        "multiple_audit": "reconciliation_multipleevent a JOIN reconciliation_multiplecontrol i ON i.id=a.control_id",
    }
    with transaction.atomic(), connection.cursor() as c:
        c.execute("SET TRANSACTION ISOLATION LEVEL REPEATABLE READ, READ ONLY")
        if args.stage == "before":
            c.execute("SELECT published FROM reconciliation_campaign WHERE job_id=%s", [source["job_id"]])
            assert c.fetchone() == (False,), "Capture initiale requise avant publication"
        for label, relation in tables.items():
            c.execute(f"""SELECT count(*),coalesce(sum(('x'||substr(md5(to_jsonb(a)::text),1,15))::bit(60)::bigint),0)::text
                FROM {relation} WHERE i.campaign_id=ANY(%s)""", [source["previous_campaign_ids"]])
            result[label] = list(c.fetchone())
    report[args.stage] = result
    if args.stage == "after":
        report["unchanged"] = report["before"] == report["after"]
    path.write_text(json.dumps(report, indent=2, ensure_ascii=False), encoding="utf-8")
    print(json.dumps({args.stage: result, "unchanged": report.get("unchanged")}))
    if args.stage == "after":
        assert report["unchanged"], "Historique métier modifié"


if __name__ == "__main__":
    main()
