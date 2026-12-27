"""Compare les sélections métier sur les inventaires réels de la recette locale."""

import hashlib
import json
import time

import recipe_global_controls_import as recipe
from django.db import connection, transaction
from django.db.models import Q
from reconciliation.models import Campaign
from reconciliation.business_calculation import business_inventories


def queries(campaign, keys, business_keys):
    base = campaign.inventory.filter(present=True)
    linked = Q(inventory_match__allocations__active=True,
               inventory_match__allocations__entry__control_key__in=keys)
    before = base.filter(Q(control_key__in=keys) | Q(business_key__in=business_keys) | linked)
    after = business_inventories(campaign, keys, business_keys)
    return {name: query.distinct().select_related("adjustment", "inventory_match")
            for name, query in (("before", before), ("after", after))}


def main():
    assert connection.settings_dict["NAME"] == "controls_recipe_2412"
    source = json.loads((recipe.ROOT / "docs/global_controls_recipe.json").read_text(encoding="utf-8"))
    campaign = Campaign.all_objects.get(job_id=source["job_id"])
    keys = list(campaign.sage_inventory.order_by("control_key").values_list(
        "control_key", flat=True).distinct()[:100])
    assert len(keys) == 100
    business_keys = list(campaign.inventory.order_by("pk").values_list("business_key", flat=True)[:50])
    report = {"campaign_id": campaign.pk, "keys": len(keys), "read_only": True, "measurements": []}
    for business in ([], business_keys):
        for repetition in range(3):
            variants = list(queries(campaign, keys, business).items())
            if repetition % 2:
                variants.reverse()
            for label, query in variants:
                with transaction.atomic():
                    with connection.cursor() as c:
                        c.execute("SET TRANSACTION READ ONLY")
                        c.execute("SET LOCAL statement_timeout='10s'")
                        c.execute("SET LOCAL work_mem='4MB'")
                        sql, params = query.query.sql_with_params()
                        c.execute("EXPLAIN (ANALYZE, BUFFERS, FORMAT JSON) " + sql, params)
                        plan = c.fetchone()[0]
                    started = time.perf_counter()
                    rows = list(query)
                    seconds = time.perf_counter() - started
                    signature = hashlib.sha256(json.dumps(
                        [(r.pk, r.data, getattr(r, "adjustment", None).pk if getattr(r, "adjustment", None) else None,
                          getattr(r, "inventory_match", None).pk if getattr(r, "inventory_match", None) else None)
                         for r in rows], sort_keys=True, ensure_ascii=False).encode()).hexdigest()
                    record = {"variant": label, "business_keys": len(business), "repetition": repetition,
                              "rows": len(rows), "seconds": seconds, "signature": signature,
                              "sql": sql, "params": params,
                              "plan": json.loads(plan) if isinstance(plan, str) else plan}
                    report["measurements"].append(record)
                print(json.dumps({k:v for k,v in record.items() if k not in ("sql", "params", "plan")}), flush=True)
    for count in (0, len(business_keys)):
        assert len({r["signature"] for r in report["measurements"] if r["business_keys"] == count}) == 1
    report["equivalence_verified"] = True
    (recipe.ROOT / "docs/global_controls_business_selection_benchmark.json").write_text(
        json.dumps(report, indent=2, ensure_ascii=False, default=str), encoding="utf-8")


if __name__ == "__main__":
    main()
