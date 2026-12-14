"""Vérifie les artefacts déjà produits, sans relancer de test ni accéder à une base."""

import hashlib
import json
import subprocess
import sys
from collections import Counter
from decimal import Decimal
from pathlib import Path

from tools.lot1_import_report import difference_paths
from tools.lot1bis_diagnostic import ODG

ROOT = Path(__file__).resolve().parents[1]
WORK = ROOT / '.work_app/lot1ter'


def load(name):
    return json.loads((WORK / name).read_text(encoding='utf-8'))


def lint_comparison(name):
    results = []
    for path in (WORK / 'before/reconciliation' / name, ROOT / 'app-suivi-reconciliation/reconciliation' / name):
        source = path.read_bytes()
        result = subprocess.run([sys.executable, '-m', 'ruff', 'check', '--stdin-filename',
            str(ROOT / 'app-suivi-reconciliation/reconciliation' / name), '--output-format', 'json', '-'],
            input=source, cwd=ROOT, capture_output=True, check=False)
        lines = source.decode('utf-8').splitlines()
        results.append(Counter((d['code'], d['message'], lines[d['location']['row'] - 1].strip())
                               for d in json.loads(result.stdout)))
    return {'before': sum(results[0].values()), 'after': sum(results[1].values()),
            'new': sum((results[1] - results[0]).values())}


def main():
    names = ('final-main', 'odg-sqlite-import-fixed', 'carry-forward', 'carry-reverse')
    runs = {name: load(name + '/result.json') for name in names}
    assert all(r['exit_code'] == 0 for r in runs.values())
    left, right = load('carry-forward/carry-proof.json'), load('carry-reverse/carry-proof.json')
    differences = difference_paths(left, right)
    assert not differences, differences[:10]
    objects = load('final-main/raw-snapshots.json')[ODG[1]]
    campaigns = objects['reconciliation.Campaign']
    current = next(c for c in campaigns if c['is_current'])
    inventories = {i['id']: i['campaign_id'] for i in objects['reconciliation.CampaignInventory']}
    links = {i['id']: i for i in objects['reconciliation.ManualReconciliation']}
    parts = {}
    for campaign in campaigns:
        selected = [p for p in objects['reconciliation.ManualAllocation'] if p['active']
                    and links[p['link_id']]['active']
                    and inventories[links[p['link_id']]['inventory_id']] == campaign['id']]
        assert len(selected) == 1
        assert sum(Decimal(p['amount']) for p in selected) == Decimal(100)
        parts[str(campaign['id'])] = {'count': 1, 'amount': '100'}
    actions = objects['reconciliation.CampaignAction']
    assert any(a['kind'] == 'LINK' and inventories[a['inventory_id']] != current['id'] for a in actions)
    assert any(a['kind'] == 'CARRY' and inventories[a['inventory_id']] == current['id'] for a in actions)
    baseline = load('manifest.json')['before']
    for name in ('imports_app/metrics.py', 'reconciliation/campaigns.py', 'reconciliation/import_statistics.py'):
        assert hashlib.sha256((ROOT / 'app-suivi-reconciliation' / name).read_bytes()).hexdigest() == baseline[name]
    old_intercampaign = subprocess.check_output(['git', 'show',
        '1339ddd41dc0ff51b4db3a946629c83b1f91a00d:app-suivi-reconciliation/reconciliation/intercampaign.py'], cwd=ROOT)
    assert old_intercampaign.decode().replace('\r\n', '\n') == (
        WORK / 'before/reconciliation/intercampaign.py').read_text(encoding='utf-8')
    lint = {name: lint_comparison(name) for name in ('business.py', 'intercampaign.py')}
    assert all(value['new'] == 0 for value in lint.values()), lint
    server = load('server/container.json')
    assert server.get('removed_epoch')
    for name, file in (('A', 'business.py'), ('B', 'intercampaign.py')):
        patch = subprocess.check_output(['git', 'diff', '--', 'app-suivi-reconciliation/reconciliation/' + file], cwd=ROOT)
        (WORK / ('volet-' + name + '.patch')).write_bytes(patch)
    report = {'runs': runs, 'raw_carry_proof_differences': differences, 'odg_parts_by_campaign': parts,
              'old_LINK_and_new_CARRY_preserved': True, 'lot1_files_preserved': True,
              'historical_service_matches_starting_code': True, 'lint': lint, 'disposable_server_removed': True}
    (WORK / 'verdict.json').write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding='utf-8')
    print(json.dumps(report, ensure_ascii=True, indent=2))


if __name__ == '__main__':
    main()
