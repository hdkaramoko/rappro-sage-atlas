"""Captures brutes et observations passives des seuls scénarios synthétiques."""

import hashlib
import json
import os
import platform
import sqlite3
import sys
import traceback
from contextlib import ExitStack
from datetime import UTC, datetime, timedelta
from pathlib import Path
from unittest import TestCase as UnitTestCase
from unittest.mock import patch

import django
import psycopg
from django.apps import apps
from django.db import connection
from django.db.models.query import QuerySet
from django.test import TransactionTestCase
from django.test.runner import DiscoverRunner


class DiagnosticRunner(DiscoverRunner):
    def run_tests(self, test_labels, **kwargs):
        from imports_app import metrics

        from reconciliation import business, campaigns, import_statistics

        folder = Path(os.environ['LOT1BIS_ARTIFACTS'])
        app_root = Path(__file__).resolve().parents[1] / 'app-suivi-reconciliation'
        modules = {module.__name__: module.__file__ for module in (business, campaigns, import_statistics, metrics)}
        assert all(Path(path).resolve().is_relative_to(app_root.resolve()) for path in modules.values())
        (folder / 'source-hashes.json').write_text(json.dumps({
            name: hashlib.sha256((app_root / name).read_bytes()).hexdigest()
            for name in ('imports_app/metrics.py', 'reconciliation/campaigns.py', 'reconciliation/import_statistics.py')
        }, indent=2), encoding='utf-8')
        snapshots, observations, execution = {}, {}, []
        current, tick = ['setup'], [0]
        capturing = [False]
        teardown, run_test = TransactionTestCase._post_teardown, UnitTestCase.run
        check_capacity, selection = business._assert_capacity, business.selection_summary
        fetch_all = QuerySet._fetch_all
        traced_queries = set()

        def dump(name, data):
            (folder / name).write_text(json.dumps(data, ensure_ascii=False, indent=2, default=str), encoding='utf-8')

        def observe(kind, data):
            observations.setdefault(current[0], []).append({'kind': kind, **data})

        def now():
            tick[0] += 1
            return datetime(2026, 12, 13, 12, tzinfo=UTC) + timedelta(microseconds=tick[0])

        def run(test, result=None):
            current[0], tick[0] = test.id(), 0
            traced_queries.clear()
            execution.append(test.id())
            return run_test(test, result)

        def capture(test):
            capturing[0] = True
            objects = {}
            for model in apps.get_models():
                if model._meta.app_label in ('reconciliation', 'imports_app', 'projects'):
                    # all_objects includes unpublished staging campaigns.
                    manager = getattr(model, 'all_objects', model._default_manager)
                    rows = list(manager.order_by('pk').values())
                    if rows:
                        objects[model._meta.label] = rows
            snapshots[test.id()] = objects
            # Flush each capture so a later timeout cannot erase evidence.
            dump('raw-snapshots.json', snapshots)
            capturing[0] = False
            return teardown(test)

        def capacity(campaign, keys):
            controls = list(campaign.global_controls.filter(key__in=keys).order_by('key').values())
            from reconciliation.models import (
                ControlContribution,
                LineReview,
                ManualAllocation,
            )
            observe('capacity_before', {'keys': sorted(keys), 'controls': controls,
                'all_controls': list(campaign.global_controls.order_by('key').values()),
                'allocations': list(ManualAllocation.objects.filter(link__inventory__campaign=campaign).values()),
                'contributions': list(ControlContribution.objects.filter(control__campaign=campaign).values()),
                'lines': list(LineReview.objects.filter(campaign=campaign).values()),
                'inventory': list(campaign.inventory.order_by('pk').values()),
                'entries': list(campaign.sage_inventory.order_by('pk').values())})
            try:
                answer = check_capacity(campaign, keys)
            except Exception as exc:
                observe('capacity_result', {'error': str(exc)})
                raise
            observe('capacity_result', {'ok': True})
            return answer

        def summary(inventory, user, ids, **options):
            try:
                result = selection(inventory, user, ids, **options)
            except Exception as exc:
                observe('selection', {'inventory': inventory.pk, 'error': str(exc)})
                raise
            observe('selection', {'inventory': inventory.pk,
                'result': {k: v for k, v in result.items() if k != 'entries'}})
            return result

        def sql_trace(execute, sql, params, many, context):
            if (not capturing[0] and any(name in current[0] for name in ('stable_diagnoses', 'unknown_control', 'shared_parts_carry'))
                    and sql.lstrip().upper().startswith(('SELECT', 'DECLARE'))):
                observe('sql', {'sql': sql, 'params': params,
                    'caller': [f'{Path(f.filename).name}:{f.lineno}:{f.name}' for f in traceback.extract_stack(limit=14)
                               if 'reconciliation' in f.filename]})
            return execute(sql, params, many, context)

        def fetched(query):
            answer = fetch_all(query)
            if (not capturing[0] and query.model._meta.model_name in ('campaignreview', 'controlcontribution', 'campaigninventory')
                    and any(name in current[0] for name in ('stable_diagnoses', 'unknown_control', 'shared_parts_carry'))
                    and id(query) not in traced_queries):
                traced_queries.add(id(query))
                rows = []
                for row in query._result_cache or []:
                    values = row.__dict__ if hasattr(row, '_meta') else row if isinstance(row, dict) else {}
                    rows.append({key: values[key] for key in ('id', 'line_id', 'source_id', 'business_key', 'amount')
                                 if key in values})
                if rows:
                    observe('fetched_order', {'model': query.model._meta.label, 'sql': str(query.query), 'rows': rows})
                    if os.environ.get('LOT1BIS_EXPLAIN') == '1' and query.query.distinct:
                        sql, parameters = query.query.sql_with_params()
                        with connection.cursor() as cursor:
                            cursor.execute('EXPLAIN (FORMAT JSON) ' + sql, parameters)
                            plan = cursor.fetchone()[0]
                        observe('estimated_plan', {'model': query.model._meta.label, 'plan': plan})
            return answer

        try:
            with ExitStack() as stack:
                if os.environ.get('LOT1BIS_CLOCK') == '1':
                    stack.enter_context(patch('django.utils.timezone.now', side_effect=now))
                stack.enter_context(patch.object(UnitTestCase, 'run', run))
                stack.enter_context(patch.object(TransactionTestCase, '_post_teardown', capture))
                if os.environ.get('LOT1BIS_OBSERVE', '1') == '1':
                    stack.enter_context(patch.object(business, '_assert_capacity', capacity))
                    stack.enter_context(patch.object(business, 'selection_summary', summary))
                    stack.enter_context(connection.execute_wrapper(sql_trace))
                    stack.enter_context(patch.object(QuerySet, '_fetch_all', fetched))
                result = super().run_tests(test_labels, **kwargs)
        finally:
            dump('observations.json', observations)
            dump('order.json', execution)
            dump('versions.json', {'python': sys.version, 'platform': platform.platform(), 'django': django.get_version(),
                'psycopg': psycopg.__version__, 'sqlite': sqlite3.sqlite_version,
                'modules': modules,
                'vendor': connection.vendor, 'engine': connection.settings_dict['ENGINE'],
                'host': connection.settings_dict.get('HOST'), 'port': connection.settings_dict.get('PORT'),
                'configured_database': connection.settings_dict['NAME'], 'hashseed': os.environ.get('PYTHONHASHSEED')})
        return result

    def setup_databases(self, **kwargs):
        result = super().setup_databases(**kwargs)
        target = connection.settings_dict
        if connection.vendor == 'postgresql':
            assert target['NAME'] == 'test_lot1_import_test'
            assert target['HOST'] == '127.0.0.1' and str(target['PORT']) == '55441'
            with connection.cursor() as cursor:
                cursor.execute('SELECT current_database(), version()')
                database, version = cursor.fetchone()
            assert database == 'test_lot1_import_test'
            (Path(os.environ['LOT1BIS_ARTIFACTS']) / 'database.json').write_text(
                json.dumps({'database': database, 'version': version}), encoding='utf-8')
        else:
            assert connection.vendor == 'sqlite'
        return result
