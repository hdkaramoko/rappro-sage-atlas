"""Mesure correction + validation, exclusivement dans une base de test isolée."""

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
    from django.db import connection, transaction
    from django.test import Client
    from django.test.utils import setup_databases, teardown_databases

    from reconciliation import accounting, business
    from reconciliation.review_operation import confirm_group_corrections
    from reconciliation.test_review_operation import ReviewOperationTests

    db = setup_databases(verbosity=0, interactive=False)
    try:
        for size in tuple(map(int, sys.argv[1:])) or (1, 10, 30, 100, 300):
            case = ReviewOperationTests()
            case.client = Client()
            try:
                with transaction.atomic():
                    case.setUp()
                    line = case.load(
                        amounts=("50",) * size, proof_amounts=("49",) * size, lot2=True
                    )
                    request = case.request(line, ["49"] * size)
                    count = [0]

                    def query(execute, sql, params, many, context, count=count):
                        count[0] += 1
                        return execute(sql, params, many, context)

                    with (
                        connection.execute_wrapper(query),
                        patch.object(
                            business, "recalculate", wraps=business.recalculate
                        ) as recalculate,
                        patch.object(
                            accounting, "refresh_project", wraps=accounting.refresh_project
                        ) as refresh,
                    ):
                        start = perf_counter()
                        result = confirm_group_corrections(line.pk, case.user, **request)
                        elapsed = perf_counter() - start
                    print(
                        json.dumps(
                            dict(
                                engine=connection.vendor,
                                lines=size,
                                seconds=round(elapsed, 3),
                                queries=count[0],
                                recalculations=recalculate.call_count,
                                accounting_refreshes=refresh.call_count,
                                validated=result[0],
                            )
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
