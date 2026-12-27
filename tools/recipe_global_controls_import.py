"""Recette finale sur la copie locale du dump du 24/12, jamais une base distante."""
import argparse
import json
import os
from pathlib import Path
import sys
import time

ROOT = Path(__file__).resolve().parents[1]
FOLDER = ROOT / '.work_app/global-control-recipe'
FOLDER.mkdir(exist_ok=True)
sys.path[:0] = [str(ROOT / 'app-suivi-reconciliation'), str(ROOT)]
os.environ.update(DJANGO_SETTINGS_MODULE='config.import_test_settings', IMPORT_TEST_POSTGRES='1',
    IMPORT_TEST_HOST='127.0.0.1', IMPORT_TEST_PORT='55455', IMPORT_TEST_DB='controls_recipe_2412',
    IMPORT_TEST_USER='controls_bench', IMPORT_TEST_PASSWORD='benchmark_local_only', DJANGO_DEBUG='false',
    MATCHING_STORAGE_BACKEND='filesystem', MATCHING_JOB_ROOT=str(FOLDER / 'jobs'),
    EXPORT_ROOT=str(FOLDER / 'exports'), EXPORT_TEMP_ROOT=str(FOLDER / 'export-tmp'),
    MATCHING_IMPORT_DIAGNOSTICS='true', AWS_EC2_METADATA_DISABLED='true')
import django
django.setup()
from django.core.management import call_command
from django.db import connection
from imports_app.jobs import run_job, job_directory
from imports_app.metrics import import_metrics
from imports_app.models import MatchingJob
from reconciliation.models import Campaign


def historical_snapshot(ids):
    result = {}
    with connection.cursor() as c:
        for table, fields in (
            ('campaigninventory', 'data::text || control_key || business_key'),
            ('campaignsageentry', 'data::text || control_key || record_id'),
            ('campaignglobalcontrol', "data::text || coalesce(current_data::text,'') || key || current_version::text"),
            ('campaignreview', 'source::text || decision::text || fingerprint'),
        ):
            c.execute(f"""SELECT campaign_id,count(*),
                sum(('x'||substr(md5({fields}),1,15))::bit(60)::bigint)::text
                FROM reconciliation_{table} WHERE campaign_id=ANY(%s) GROUP BY campaign_id ORDER BY campaign_id""", [ids])
            result[table] = [list(row) for row in c.fetchall()]
    return result


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--resume', action='store_true', help='Reprendre le job local et ses inventaires déjà validés')
    args = parser.parse_args()
    assert connection.settings_dict['NAME'] == 'controls_recipe_2412'
    assert connection.settings_dict['HOST'] == '127.0.0.1'
    call_command('migrate', interactive=False, verbosity=1)
    with connection.cursor() as c:
        c.execute("SET statement_timeout='30min'")
        c.execute("SET work_mem='4MB'")
    source = ROOT / 'data/outputs/campagne_25122026.jsonl'
    with source.open('rb') as f:
        header = json.loads(f.readline())
        f.seek(-262144, 2)
        footer = json.loads(f.read().splitlines()[-1])
    target = ROOT / 'docs/global_controls_recipe.json'
    if args.resume:
        report = json.loads(target.read_text(encoding='utf-8'))
        assert report['footer'] == footer and report['source_bytes'] == source.stat().st_size
        ids = report['previous_campaign_ids']
        job = MatchingJob.objects.get(pk=report['job_id'])
        assert job.state in ('IMPORTING', 'INTERRUPTED', 'RETRYABLE')
        report['resume_checkpoint'] = {'committed_batches': job.committed_batches,
            'section': job.checkpoint.get('section'), 'counts': job.checkpoint.get('counts')}
        progress_path = job_directory(job) / 'progress.json'
        if progress_path.exists():
            previous_progress = report.get('prior_attempt_progress')
            interrupted = report.setdefault('interrupted_attempts', [])
            interrupted[:] = [event for index, event in enumerate(interrupted) if event not in interrupted[:index]]
            if previous_progress and previous_progress not in interrupted:
                interrupted.append(previous_progress)
            report['prior_attempt_progress'] = json.loads(progress_path.read_text(encoding='utf-8'))
            if report['prior_attempt_progress'] not in interrupted:
                interrupted.append(report['prior_attempt_progress'])
    else:
        ids = list(Campaign.objects.values_list('pk', flat=True))
        report = {'source': source.name, 'source_bytes': source.stat().st_size,
                  'generated_at': header.get('generated_at'), 'footer': footer,
                  'previous_campaign_ids': ids, 'work_mem_mib': 4, 'historical_before': historical_snapshot(ids)}
    def save():
        target.write_text(json.dumps(report, ensure_ascii=False, indent=2, default=str), encoding='utf-8')
    save()
    if not args.resume:
        # Les anciens jobs appartiennent à cette copie de recette uniquement.
        MatchingJob.objects.filter(active=True).update(active=False)
        job = MatchingJob.objects.create(state='QUEUED', active=True, bundle_name=source.name,
                                        atlas_name='', sage_name='', storage_backend='filesystem')
        directory = job_directory(job)
        directory.mkdir(parents=True)
        os.link(source, directory / 'propositions.jsonl')
        report['job_id'] = str(job.pk)
    save()
    print(json.dumps({'job_id': str(job.pk), 'source_bytes': source.stat().st_size}), flush=True)
    started = time.perf_counter()
    with import_metrics('global-controls-final-recipe') as metrics:
        run_job(str(job.pk), resume=args.resume)
    job.refresh_from_db()
    report.update(state=job.state, error=job.error, seconds=time.perf_counter()-started,
                  metrics=metrics.snapshot(), historical_after=historical_snapshot(ids))
    report['historical_unchanged'] = report['historical_before'] == report['historical_after']
    if args.resume:
        report['staging_reused'] = (job.committed_batches == report['resume_checkpoint']['committed_batches'])
    campaign = Campaign.all_objects.filter(job=job).first()
    if campaign:
        report['campaign'] = dict(id=campaign.pk, published=campaign.published, is_current=campaign.is_current,
            atlas=campaign.inventory.count(), sage=campaign.sage_inventory.count(),
            global_controls=campaign.global_controls.count(), reviews=campaign.reviews.count())
    save()
    assert job.state == 'SUCCESS', job.error
    assert report['historical_unchanged'], 'Photographies historiques modifiées'
    assert campaign.inventory.count() >= footer['inventory_count']
    assert campaign.sage_inventory.count() == footer['sage_inventory_count']
    from reconciliation.review_import import import_bundle
    before = Campaign.all_objects.count(), campaign.global_controls.count()
    import_bundle(source)
    report['idempotence_verified'] = before == (Campaign.all_objects.count(), campaign.global_controls.count())
    save()
    assert report['idempotence_verified']
    print(json.dumps({'state': job.state, 'seconds': report['seconds'], 'campaign': report['campaign']}), flush=True)


if __name__ == '__main__':
    main()
