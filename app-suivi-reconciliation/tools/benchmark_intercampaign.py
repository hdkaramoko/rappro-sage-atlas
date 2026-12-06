"""Compare l'import historique et le lot 2, uniquement sur une base de test isolée.

Usage : python tools/benchmark_intercampaign.py [10 30]. Les chiffres couvrent
des imports synthétiques comparables, pas une extraction métier de production.
"""

import json
import os
import sys
from pathlib import Path
from time import perf_counter
from unittest.mock import patch


def main():
    root = Path(__file__).resolve().parents[2]
    sys.path[:0] = [str(root / "app-suivi-reconciliation"), str(root)]
    os.environ["DJANGO_SETTINGS_MODULE"] = "config.import_test_settings"
    import django

    django.setup()
    from django.db import transaction
    from django.test import Client
    from django.test.utils import setup_databases, teardown_databases

    from imports_app.metrics import import_metrics, peak_rss_bytes
    from reconciliation import business, business_carry, intercampaign
    from reconciliation.models import AtlasAdjustment
    from reconciliation.review_import import import_bundle
    from reconciliation.review_operation import confirm_group_corrections
    from reconciliation.test_intercampaign import IntercampaignTests
    from reconciliation.test_review_operation import ReviewOperationTests
    from reconciliation.test_sage_inventory import sign_records

    db = setup_databases(verbosity=0, interactive=False)
    try:
        for size in tuple(map(int, sys.argv[1:])) or (10, 30):
            for mode in ("historical", "lot2"):
                case = IntercampaignTests()
                case.client = Client()
                try:
                    with transaction.atomic():
                        case.setUp()
                        line = case.load(
                            amounts=("50",) * size, proof_amounts=("49",) * size, lot2=True
                        )
                        request = ReviewOperationTests.request(case, line, ["49"] * size)
                        confirm_group_corrections(line.pk, case.user, **request)
                        path = Path(case.folder.name) / "campaign.jsonl"
                        records = [
                            json.loads(row) for row in path.read_text(encoding="utf-8").splitlines()
                        ]
                        records[0]["name"] += " import mesuré"
                        sign_records(records)
                        path.write_text(
                            "\n".join(json.dumps(row) for row in records), encoding="utf-8"
                        )
                        carry = (
                            business_carry._carry_legacy_actions
                            if mode == "historical"
                            else business_carry.carry_business_actions
                        )
                        with (
                            patch.object(
                                business_carry, "carry_business_actions", side_effect=carry
                            ),
                            patch.object(
                                business, "recalculate", wraps=business.recalculate
                            ) as legacy_financial,
                            patch.object(
                                intercampaign, "recalculate", wraps=intercampaign.recalculate
                            ) as new_financial,
                            import_metrics(f"lot2-{mode}-{size}") as metrics,
                        ):
                            started = perf_counter()
                            import_bundle(path)
                            elapsed = perf_counter() - started
                        from reconciliation.models import Campaign

                        current = Campaign.objects.get(is_current=True)
                        print(
                            json.dumps(
                                dict(
                                    mode=mode,
                                    lines=size,
                                    import_seconds=round(elapsed, 3),
                                    queries=metrics.queries,
                                    sql_seconds=round(metrics.sql_seconds, 3),
                                    financial_recalculations=legacy_financial.call_count
                                    + new_financial.call_count,
                                    confirmed=current.reviews.filter(
                                        decision__state="VALIDATED", decision__current=True
                                    ).count(),
                                    corrections=AtlasAdjustment.objects.filter(
                                        inventory__campaign=current, active=True
                                    ).count(),
                                    peak_rss_bytes=peak_rss_bytes(),
                                    phases={
                                        key: value
                                        for key, value in metrics.phases.items()
                                        if key.startswith("carry_")
                                        or key in ("business_carry", "accounting")
                                    },
                                ),
                                ensure_ascii=False,
                            ),
                            flush=True,
                        )
                        transaction.set_rollback(True)
                finally:
                    case.doCleanups()
    finally:
        teardown_databases(db, verbosity=0)


if __name__ == "__main__":
    main()
