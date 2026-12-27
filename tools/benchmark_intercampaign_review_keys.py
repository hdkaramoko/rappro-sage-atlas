"""Sélection des décisions antérieures : plans et équivalence sur copie locale."""

import hashlib
import json
import time

import recipe_global_controls_import as recipe
from django.db import connection, transaction
from django.db.models import Q

from reconciliation.models import Campaign
from reconciliation.intercampaign import _prior_review_candidates


def main():
    source = json.loads((recipe.ROOT / "docs/global_controls_recipe.json").read_text(encoding="utf-8"))
    campaign = Campaign.all_objects.get(job_id=source["job_id"])
    current = campaign.inventory.filter(present=True).exclude(data__bap_status="Envoyé SAGE")
    previous = campaign.previous.reviews.filter(decision__state="VALIDATED")
    before = previous.filter(Q(decision__validation_source="MANUAL") | Q(
        line__transaction__business_key__in=current.values("business_key")))
    after = _prior_review_candidates(campaign)
    variants = {"before": before.values_list("line__transaction__business_key", flat=True),
                "after": after.values_list("line__transaction__business_key", flat=True)}
    report = {"campaign_id": campaign.pk, "previous_id": campaign.previous_id,
              "read_only": True, "measurements": []}
    for label, memory in (("before", 4), ("after", 4), ("before", 64), ("after", 64)):
        query = variants[label]
        row = {"variant": label, "work_mem_mib": memory}
        started = time.perf_counter()
        try:
            with transaction.atomic(), connection.cursor() as c:
                c.execute("SET TRANSACTION READ ONLY")
                c.execute(f"SET LOCAL work_mem='{memory}MB'")
                c.execute("SET LOCAL statement_timeout='5s'")
                sql, params = query.query.sql_with_params()
                row.update(sql=sql, params=params)
                c.execute("EXPLAIN (FORMAT JSON) " + sql, params)
                plan = c.fetchone()[0]
                row["estimated_plan"] = json.loads(plan) if isinstance(plan, str) else plan
                query_started = time.perf_counter()
                keys = sorted(query.iterator(chunk_size=100))
                row.update(seconds=time.perf_counter() - query_started, keys=len(keys),
                    signature=hashlib.sha256(json.dumps(keys).encode()).hexdigest())
                c.execute("EXPLAIN (ANALYZE, BUFFERS, FORMAT JSON) " + sql, params)
                plan = c.fetchone()[0]
                row["actual_plan"] = json.loads(plan) if isinstance(plan, str) else plan
        except Exception as exc:
            if getattr(exc.__cause__, "sqlstate", None) != "57014":
                raise
            row.update(error=type(exc).__name__, detail=str(exc)[:200])
        row["wall_seconds"] = time.perf_counter() - started
        report["measurements"].append(row)
        print(json.dumps({k:v for k,v in row.items() if k not in (
            "sql", "params", "estimated_plan", "actual_plan")}), flush=True)
    finished = [r for r in report["measurements"] if "signature" in r]
    assert len({r["signature"] for r in finished}) == 1
    assert {r["variant"] for r in finished} == {"before", "after"}
    report["equivalence_verified"] = True
    (recipe.ROOT / "docs/global_controls_intercampaign_keys_benchmark.json").write_text(
        json.dumps(report, indent=2, ensure_ascii=False, default=str), encoding="utf-8")


if __name__ == "__main__":
    main()
