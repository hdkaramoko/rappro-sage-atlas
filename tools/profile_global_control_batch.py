"""Plans des lectures réelles d'un lot de 100 clés sur la copie locale de recette.

À lancer après le staging des inventaires. Transaction explicitement en lecture
seule ; aucune décision, correction ou preuve ne peut être persistée ici.
"""

import json

import recipe_global_controls_import as recipe
from django.db import connection, transaction
from imports_app.metrics import import_metrics
from reconciliation.global_control import campaign_controls
from reconciliation.models import Campaign


def main():
    assert connection.settings_dict["NAME"] == "controls_recipe_2412"
    report = json.loads((recipe.ROOT / "docs/global_controls_recipe.json").read_text(encoding="utf-8"))
    campaign = Campaign.all_objects.get(job_id=report["job_id"])
    assert campaign.sage_inventory.count() == report["footer"]["sage_inventory_count"], "Attendre la fin du staging Sage"
    samples = []

    def capture(execute, sql, params, many, context):
        if sql.lstrip().upper().startswith("SELECT"):
            samples.append((sql, params))
        return execute(sql, params, many, context)

    with transaction.atomic():
        with connection.cursor() as c:
            c.execute("SET TRANSACTION READ ONLY")
            c.execute("SET LOCAL statement_timeout='10s'")
            c.execute("SET LOCAL lock_timeout='2s'")
        keys = list(campaign.sage_inventory.order_by("control_key").values_list(
            "control_key", flat=True).distinct()[:100])
        assert len(keys) == 100, "Attendre le staging Sage"
        with import_metrics("real-global-control-batch") as metrics:
            with connection.execute_wrapper(capture):
                results = list(campaign_controls(campaign, keys=keys))
        result = {"campaign_id": campaign.pk, "keys": len(keys), "results": len(results),
                  "read_only": True, "metrics": metrics.snapshot(), "queries": []}
        for sql, params in samples:
            with connection.cursor() as c:
                c.execute("EXPLAIN (ANALYZE, BUFFERS, SETTINGS, FORMAT JSON) " + sql, params)
                plan = c.fetchone()[0]
            result["queries"].append({"sql": sql, "params": params,
                "plan": json.loads(plan) if isinstance(plan, str) else plan})
    (recipe.ROOT / "docs/global_controls_real_batch_plans.json").write_text(
        json.dumps(result, indent=2, ensure_ascii=False, default=str), encoding="utf-8")
    print(json.dumps({"keys": len(keys), "queries": len(samples), "seconds": metrics.snapshot()["seconds"]}))


if __name__ == "__main__":
    main()
