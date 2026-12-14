"""Recette strictement ciblée du lot 1 ter, sur bases et fichiers jetables."""

import argparse
import subprocess
import sys
import tempfile
import time
from pathlib import Path

from tools import lot1_import_runner as disposable
from tools.lot1bis_diagnostic import ODG, TARGETS

ROOT = Path(__file__).resolve().parents[1]
WORK = ROOT / '.work_app/lot1ter'


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('action', choices=('start', 'stop', 'test'))
    parser.add_argument('--suite', choices=('main', 'odg-sqlite', 'order'), default='main')
    parser.add_argument('--order', choices=('forward', 'reverse'), default='forward')
    parser.add_argument('--name')
    args = parser.parse_args()
    disposable.FOLDER = WORK / 'server'
    if args.action == 'start':
        disposable.start()
        return
    if args.action == 'stop':
        state = disposable.verify()
        subprocess.run(['docker', 'rm', '--force', state['name']], check=True, capture_output=True, timeout=10)
        state['removed_epoch'] = time.time()
        disposable.write(disposable.FOLDER / 'container.json', state)
        return
    engine = 'sqlite' if args.suite == 'odg-sqlite' else 'postgresql'
    if engine == 'postgresql':
        disposable.verify()
    labels = ODG if args.suite == 'odg-sqlite' else [*ODG, 'tools.lot1ter_cases.OdgSafety', *TARGETS]
    if args.suite == 'order':
        labels = ['tools.lot1ter_cases.CarryOrder.test_old_order_then_two_equivalent_orders_and_real_change']
    output = WORK / (args.name or args.suite + '-' + args.order)
    output.mkdir(parents=True, exist_ok=False)
    with tempfile.TemporaryDirectory(prefix='files-', dir=output) as files:
        env = {**disposable.environment(engine), 'PYTHONPATH': str(ROOT), 'MATCHING_JOB_ROOT': files,
               'LOT1BIS_ARTIFACTS': str(output), 'LOT1BIS_CLOCK': '1', 'LOT1BIS_OBSERVE': '0',
               'LOT1TER_ORDER': args.order, 'DJANGO_SECRET_KEY': 'synthetic-lot1ter-only',
               'MATCHING_S3_BUCKET': '', 'CELLAR_ADDON_HOST': '', 'CELLAR_ADDON_KEY_ID': '',
               'CELLAR_ADDON_KEY_SECRET': '',
               'PGOPTIONS': '-c statement_timeout=20000 -c lock_timeout=10000 -c idle_in_transaction_session_timeout=60000'}
        command = [sys.executable, str(ROOT / 'app-suivi-reconciliation/manage.py'), 'test', *labels,
                   '--settings=config.import_test_settings', '--noinput', '--verbosity=2',
                   '--testrunner=tools.lot1bis_runner.DiagnosticRunner']
        disposable.write(output / 'command.json', {'engine': engine, 'labels': labels, 'order': args.order,
                                                   'timeout_seconds': 180})
        started = time.monotonic()
        with (output / 'run.log').open('w', encoding='utf-8') as log:
            process = subprocess.Popen(command, cwd=ROOT / 'app-suivi-reconciliation', env=env,
                                       stdout=log, stderr=subprocess.STDOUT)
            try:
                code = process.wait(timeout=180)
            except subprocess.TimeoutExpired:
                subprocess.run(['taskkill', '/PID', str(process.pid), '/T', '/F'], capture_output=True, check=False)
                code = 124
        disposable.write(output / 'result.json', {'exit_code': code, 'seconds': time.monotonic() - started})
    print((output / 'run.log').read_text(encoding='utf-8')[-5500:])
    raise SystemExit(code)


if __name__ == '__main__':
    main()
