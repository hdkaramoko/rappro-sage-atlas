"""Comparaisons secondaires explicites ; ne réécrit jamais les captures brutes."""

import json
import re
from pathlib import Path

from tools.lot1_import_report import canonical_snapshot, difference_paths

ROOT = Path(__file__).resolve().parents[1]
WORK = ROOT / '.work_app/lot1bis'
UUID = re.compile(r'\b[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}\b', re.IGNORECASE)
TARGET_NAMES = {'test_stable_diagnoses_share_reads_and_do_not_leak_into_later_decisions',
                'test_unknown_control_invalidates_all_carried_auto', 'test_shared_parts_carry_to_unchanged_campaign'}


def load(path):
    return json.loads(path.read_text(encoding='utf-8'))


def secondary(objects):
    ids = {}

    def stable(value, key=''):
        if key in ('file_hash', 'generated_at', 'last_validation_seconds', 'publication_seconds'):
            return '<technical-nondeterministic>'
        if isinstance(value, dict):
            return {stable(str(k)): stable(v, str(k)) for k, v in sorted(value.items(), key=lambda p: str(p[0]))}
        if isinstance(value, list):
            return [stable(v) for v in value]
        if isinstance(value, str) and UUID.fullmatch(value):
            ids.setdefault(value, f'<technical-uuid-{len(ids) + 1}>')
            return ids[value]
        return value

    return canonical_snapshot(stable({k: v for k, v in objects.items()
        if k != 'imports_app.ImportRevision' and not k.startswith('projects.')}))


def natural_profile(data):
    transactions = {r['id']: r['business_key'] for r in data.get('reconciliation.ReconciliationTransaction', [])}
    lines = {r['id']: transactions[r['transaction_id']] for r in data.get('reconciliation.LineReview', [])}
    inventories = {r['id']: (r['campaign_id'], r['business_key']) for r in data.get('reconciliation.CampaignInventory', [])}
    links = {r['id']: inventories[r['inventory_id']] for r in data.get('reconciliation.ManualReconciliation', [])}
    entries = {r['id']: r['entry_ref'] for r in data.get('reconciliation.CampaignSageEntry', [])}
    return {
        'decisions': sorted((lines[r['id']], r['state'], r['validation_source'], r['values'], r['automatic_assignment'])
                            for r in data.get('reconciliation.LineReview', [])),
        'manual_parts': sorted((links[r['link_id']], entries[r['entry_id']], r['amount'], r['active'])
                               for r in data.get('reconciliation.ManualAllocation', [])),
        'contributions': sorted((r['control_id'], lines[r['line_id']], r['amount'], r['entries'])
                                for r in data.get('reconciliation.ControlContribution', [])),
        'totals': [(r['campaign_id'], r['key'], {key: (r['current_data'] or r['data']).get(key)
                    for key in ('accounted_total', 'confirmed_sent_total', 'sage_total', 'state', 'gap')})
                   for r in data.get('reconciliation.CampaignGlobalControl', [])],
        'source_signatures': sorted((lines[r['id']], r['source_signature']) for r in data.get('reconciliation.LineReview', [])),
        'frozen_freshness': sorted((r['campaign_id'], r['source']['source_id'], r['decision'].get('state'),
                                   r['decision'].get('current')) for r in data.get('reconciliation.CampaignReview', [])),
        # Intentionally keep event order and dates; never sort or normalize them.
        'event_order_dates': [(lines[r['line_id']], r['created_at'], r['snapshot'].get('state'))
                              for r in data.get('reconciliation.ReviewEvent', [])],
    }


def comparisons(left, right):
    a = load(WORK / left / 'raw-snapshots.json')
    b = load(WORK / right / 'raw-snapshots.json')
    result = []
    for test in sorted(a.keys() & b.keys()):
        raw = difference_paths(a[test], b[test])
        normalized = difference_paths(secondary(a[test]), secondary(b[test]))
        if raw or normalized:
            item = {'test': test, 'raw_count': len(raw), 'raw_first': raw[:1],
                    'secondary_count': len(normalized), 'secondary_fields': normalized[:25]}
            if test.rsplit('.', 1)[-1] in TARGET_NAMES:
                x, y = natural_profile(a[test]), natural_profile(b[test])
                item['natural_comparison_equal'] = {key: x[key] == y[key] for key in x}
            result.append(item)
    return {'left': left, 'right': right, 'common': len(a.keys() & b.keys()), 'differences': result}


def main():
    report = {'runs': {}, 'comparisons': []}
    for folder in sorted(WORK.iterdir()):
        if not (folder / 'result.json').exists():
            continue
        log = (folder / 'run.log').read_text(encoding='utf-8')
        report['runs'][folder.name] = {**load(folder / 'result.json'),
            'summary': re.findall(r'^(?:Ran \d+ tests? in .+|FAILED \(.+|OK(?: \(.+)?|ERROR: .+|FAIL: .+)$', log, re.MULTILINE),
            'command': load(folder / 'command.json')}
        if folder.name.startswith('plan-probe'):
            plans = [e['plan'] for events in load(folder / 'observations.json').values()
                     for e in events if e['kind'] == 'estimated_plan']

            def hashed_with_password(value):
                if isinstance(value, dict):
                    return (value.get('Strategy') == 'Hashed' and any('password' in key for key in value.get('Group Key', []))
                            or any(hashed_with_password(v) for v in value.values()))
                return isinstance(value, list) and any(hashed_with_password(v) for v in value)

            report['runs'][folder.name]['estimated_distinct_hash_includes_password'] = any(hashed_with_password(p) for p in plans)
    for prefix in ('broad', 'target'):
        for left, right in ((f'{prefix}-0-A', f'{prefix}-1-A'), (f'{prefix}-2-B', f'{prefix}-3-B'),
                            (f'{prefix}-1-A', f'{prefix}-2-B'), (f'{prefix}-3-B', f'{prefix}-4-A')):
            if all((WORK / name / 'raw-snapshots.json').exists() for name in (left, right)):
                report['comparisons'].append(comparisons(left, right))
    for left, right in (('prefix-A', 'prefix-B'), ('unobserved-real-clock-A', 'unobserved-real-clock-B')):
        if all((WORK / name / 'raw-snapshots.json').exists() for name in (left, right)):
            report['comparisons'].append(comparisons(left, right))
    historical = ROOT / '.work_app/lot1-imports/reference-postgresql/business-snapshots.json'
    if historical.exists() and (WORK / 'broad-0-A/raw-snapshots.json').exists():
        old, fresh = load(historical), load(WORK / 'broad-0-A/raw-snapshots.json')
        report['historical_A_vs_fresh_A'] = []
        for test in sorted(old.keys() & fresh.keys()):
            if test.rsplit('.', 1)[-1] in TARGET_NAMES:
                fields = difference_paths(canonical_snapshot(old[test]), secondary(fresh[test]))
                report['historical_A_vs_fresh_A'].append({'test': test, 'fields': fields[:30], 'count': len(fields)})
    target = ROOT / 'docs/lot_1_bis_diagnostic_mesures.json'
    target.write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding='utf-8')
    for pair in report['comparisons']:
        changed = [item for item in pair['differences'] if item['secondary_count']]
        print(pair['left'], pair['right'], pair['common'], 'secondary differences:', len(changed))
        for item in changed:
            print(item['test'], item['secondary_count'], item['secondary_fields'][:2])


if __name__ == '__main__':
    main()
