"""Diagnostic uniquement : copies A/B, bases jetables, aucun benchmark."""

import argparse
import hashlib
import io
import json
import shutil
import subprocess
import sys
import tempfile
import time
import zipfile
from pathlib import Path

from tools import lot1_import_runner as disposable

ROOT = Path(__file__).resolve().parents[1]
WORK = ROOT / '.work_app/lot1bis'
REFERENCE = '1339ddd41dc0ff51b4db3a946629c83b1f91a00d'
FILES = ['imports_app/metrics.py', 'reconciliation/campaigns.py', 'reconciliation/import_statistics.py']
ODG = ['reconciliation.test_odg.OdgTests.test_manual_replacement_is_explicit_and_no_double_assignment',
       'reconciliation.test_odg.OdgTests.test_real_import_then_manual_link_carried_before_next_odg_activation']
BROAD = ['reconciliation.test_import_lot1', 'imports_app.test_metrics',
         *['reconciliation.' + name for name in ('test_campaigns', 'test_intercampaign',
           'test_intercampaign_concurrency', 'test_auto_validation', 'test_odg', 'test_collective_validation',
           'test_partial_allocation', 'test_review_operation', 'test_salary_focus', 'test_salary_deletion',
           'test_zero_incomplete')], 'imports_app.test_resumable.ResumableImportTests']
TARGETS = ['reconciliation.test_collective_validation.CollectiveTests.test_stable_diagnoses_share_reads_and_do_not_leak_into_later_decisions',
           'reconciliation.test_collective_validation.CollectiveTests.test_unknown_control_invalidates_all_carried_auto',
           'reconciliation.test_partial_allocation.PartialAllocationTests.test_shared_parts_carry_to_unchanged_campaign']


def write(path, value):
    path.write_text(json.dumps(value, ensure_ascii=False, indent=2, default=str), encoding='utf-8')


def prepare():
    WORK.mkdir(parents=True, exist_ok=True)
    if (WORK / 'manifest.json').exists():
        raise RuntimeError('Copies existantes : ne pas écraser les preuves')
    archive = subprocess.check_output(['git', 'archive', '--format=zip', REFERENCE], cwd=ROOT)
    manifest = {'reference': REFERENCE, 'head': subprocess.check_output(['git', 'rev-parse', 'HEAD'], cwd=ROOT, text=True).strip(),
                'initial_status': subprocess.check_output(['git', 'status', '--short'], cwd=ROOT, text=True), 'files': {}}
    for version in ('A', 'B'):
        destination = WORK / version
        with zipfile.ZipFile(io.BytesIO(archive)) as source:
            source.extractall(destination)
        for path in ('reconciliation/test_import_lot1.py', 'imports_app/test_metrics_lot1.py'):
            shutil.copyfile(ROOT / 'app-suivi-reconciliation' / path, destination / 'app-suivi-reconciliation' / path)
        for name in ('lot1bis_runner.py', 'lot1bis_cases.py', 'lot1_import_report.py'):
            if (ROOT / 'tools' / name).exists():
                shutil.copyfile(ROOT / 'tools' / name, destination / 'tools' / name)
        for name in FILES:
            target = destination / 'app-suivi-reconciliation' / name
            if version == 'B':
                shutil.copyfile(ROOT / 'app-suivi-reconciliation' / name, target)
            manifest['files'][version + '/' + name] = hashlib.sha256(target.read_bytes()).hexdigest()
    write(WORK / 'manifest.json', manifest)
    print('Copies A/B créées ; B diffère seulement par les trois fichiers applicatifs du lot 1.')


def run(version, engine, name, labels, clock=True, seed='0', observe=True):
    if engine == 'postgresql':
        disposable.FOLDER = WORK / 'server'
        disposable.verify()
    copy = WORK / version
    output = WORK / name
    output.mkdir(exist_ok=False)
    with tempfile.TemporaryDirectory(prefix='files-', dir=output) as files:
        env = {**disposable.environment(engine), 'PYTHONPATH': str(copy), 'PYTHONHASHSEED': seed,
               'MATCHING_JOB_ROOT': files, 'LOT1BIS_ARTIFACTS': str(output), 'LOT1BIS_CLOCK': str(int(clock)),
               'LOT1BIS_OBSERVE': str(int(observe)),
               'PGOPTIONS': '-c statement_timeout=20000 -c lock_timeout=10000 -c idle_in_transaction_session_timeout=60000',
               'DJANGO_SECRET_KEY': 'synthetic-lot1bis-only', 'MATCHING_S3_BUCKET': '',
               'CELLAR_ADDON_HOST': '', 'CELLAR_ADDON_KEY_ID': '', 'CELLAR_ADDON_KEY_SECRET': ''}
        command = [sys.executable, str(copy / 'app-suivi-reconciliation/manage.py'), 'test', *labels,
                   '--settings=config.import_test_settings', '--noinput', '--verbosity=2',
                   '--testrunner=tools.lot1bis_runner.DiagnosticRunner']
        write(output / 'command.json', {'version': version, 'engine': engine, 'labels': labels,
                                        'clock': clock, 'seed': seed, 'observe': observe, 'timeout_seconds': 720})
        started = time.monotonic()
        with (output / 'run.log').open('w', encoding='utf-8') as log:
            process = subprocess.Popen(command, cwd=copy / 'app-suivi-reconciliation', env=env,
                                       stdout=log, stderr=subprocess.STDOUT)
            try:
                code = process.wait(timeout=720)
            except subprocess.TimeoutExpired:
                subprocess.run(['taskkill', '/PID', str(process.pid), '/T', '/F'], capture_output=True, check=False)
                code = 124
        write(output / 'result.json', {'exit_code': code, 'seconds': time.monotonic() - started})
    print(name, code, flush=True)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('action', choices=('prepare', 'start', 'stop', 'odg', 'worker', 'matrix', 'targets', 'finish', 'run'))
    parser.add_argument('--version', choices=('A', 'B'), default='B')
    parser.add_argument('--engine', choices=('postgresql', 'sqlite'), default='postgresql')
    parser.add_argument('--name')
    parser.add_argument('--real-clock', action='store_true')
    parser.add_argument('--no-observe', action='store_true')
    parser.add_argument('labels', nargs='*')
    args = parser.parse_args()
    disposable.FOLDER = WORK / 'server'
    if args.action == 'prepare':
        prepare()
    elif args.action == 'start':
        disposable.start()
    elif args.action == 'stop':
        state = disposable.verify()
        subprocess.run(['docker', 'rm', '--force', state['name']], check=True, capture_output=True, timeout=10)
        state['removed_epoch'] = time.time()
        write(disposable.FOLDER / 'container.json', state)
    elif args.action == 'run':
        run(args.version, args.engine, args.name, args.labels, not args.real_clock, observe=not args.no_observe)
    elif args.action == 'odg':
        for engine in ('sqlite', 'postgresql'):
            for version in ('A', 'B'):
                run(version, engine, f'odg-{engine}-{version}', ODG + ['tools.lot1bis_cases.CapacityWitnesses'])
    elif args.action == 'worker':
        for version in ('A', 'B'):
            run(version, 'postgresql', f'worker-{version}', ['imports_app.test_resumable.PostgreSQLRunnerTests',
                'reconciliation.test_intercampaign_concurrency', 'reconciliation.test_intercampaign'])
    elif args.action == 'matrix':
        for index, version in enumerate(('A', 'A', 'B', 'B', 'A')):
            run(version, 'postgresql', f'broad-{index}-{version}', BROAD)
    elif args.action == 'finish':
        # Attendre la fin de la matrice avant de réutiliser sa base jetable.
        deadline = time.monotonic() + 1200
        while not (WORK / 'broad-4-A/result.json').exists():
            if time.monotonic() > deadline:
                raise TimeoutError('Matrice inachevée : aucune suite concurrente lancée')
            time.sleep(1)
        for version in ('A', 'B'):
            for name in ('lot1bis_runner.py', 'lot1bis_cases.py'):
                shutil.copyfile(ROOT / 'tools' / name, WORK / version / 'tools' / name)
        for engine in ('sqlite', 'postgresql'):
            for version in ('A', 'B'):
                run(version, engine, f'final-witnesses-{engine}-{version}', ODG + [
                    'tools.lot1bis_cases.CapacityWitnesses', 'tools.lot1bis_cases.DraftWitnesses',
                    'tools.lot1bis_cases.NextCampaignWitnesses', 'tools.lot1bis_cases.CollectiveContinuationWitnesses'])
        for index, version in enumerate(('A', 'A', 'B', 'B', 'A')):
            run(version, 'postgresql', f'target-{index}-{version}', TARGETS)
        prefix = ['reconciliation.test_campaigns', 'reconciliation.test_collective_validation',
                  'reconciliation.test_partial_allocation']
        for version in ('A', 'B'):
            run(version, 'postgresql', f'prefix-{version}', prefix)
        for version in ('A', 'B'):
            run(version, 'postgresql', f'unobserved-real-clock-{version}', TARGETS, clock=False, observe=False)
    else:
        for index, version in enumerate(('A', 'A', 'B', 'B', 'A')):
            run(version, 'postgresql', f'target-{index}-{version}', TARGETS)


if __name__ == '__main__':
    main()
