"""Simulation locale du 23/12/2026 : aucun accès à une connexion distante.

Les étapes sont explicites et ne relancent jamais un import automatiquement.
Le worker et toutes les règles métier proviennent de l'application courante.
"""
import argparse
import hashlib
import json
import os
import shutil
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
APP = ROOT / "app-suivi-reconciliation"
OUT = ROOT / ".work_app/simulation-preprod-23122026"
SOURCE = ROOT / "data/outputs/campagne_23122026.jsonl"
DB = "simulation_work"


def save(name, value):
    OUT.mkdir(parents=True, exist_ok=True)
    (OUT / name).write_text(json.dumps(value, ensure_ascii=False, indent=2, default=str), encoding="utf-8")


def setup():
    OUT.mkdir(parents=True, exist_ok=True)
    for key in list(os.environ):
        if key.startswith(("POSTGRES", "CELLAR_", "AWS_")):
            os.environ.pop(key)
    os.environ.update(
        DJANGO_SETTINGS_MODULE="simulation_preprod_settings", DJANGO_DEBUG="false",
        PYTHONIOENCODING="utf-8", MATCHING_JOB_RUNNER="supervised",
        MATCHING_STORAGE_BACKEND="filesystem", EXPORT_STORAGE_BACKEND="filesystem",
        MATCHING_S3_BUCKET="", EXPORT_S3_BUCKET="", CELLAR_ADDON_HOST="",
        CELLAR_ADDON_KEY_ID="", CELLAR_ADDON_KEY_SECRET="", AWS_EC2_METADATA_DISABLED="true",
        MATCHING_JOB_ROOT=str(OUT / "jobs"), EXPORT_ROOT=str(OUT / "exports"),
        EXPORT_TEMP_ROOT=str(OUT / "export-tmp"), FILE_UPLOAD_TEMP_DIR=str(OUT / "upload-tmp"),
        POSTGRES_HOST="127.0.0.1", POSTGRES_PORT="55453", POSTGRES_DB=DB,
        POSTGRES_USER="simulation", POSTGRES_PASSWORD="simulation_local_only",
    )
    settings_path = OUT / "simulation_preprod_settings.py"
    settings_path.write_text(
        "from config.settings import *\n"
        "DATABASES = {'default': {'ENGINE': 'django.db.backends.postgresql',"
        " 'HOST': '127.0.0.1', 'PORT': '55453', 'NAME': 'simulation_work',"
        " 'USER': 'simulation', 'PASSWORD': 'simulation_local_only',"
        " 'OPTIONS': {'sslmode': 'disable'}}}\n"
        "DEBUG = False\nALLOWED_HOSTS = ['testserver', 'localhost', '127.0.0.1']\n",
        encoding="utf-8",
    )
    sys.path[:0] = [str(OUT), str(APP), str(ROOT)]
    os.environ["PYTHONPATH"] = os.pathsep.join([str(OUT), str(APP), str(ROOT)])
    import django
    django.setup()
    from django.conf import settings
    from django.db import connection
    assert connection.vendor == "postgresql"
    assert connection.settings_dict["HOST"] == "127.0.0.1"
    assert connection.settings_dict["NAME"] == DB
    assert settings.MATCHING_STORAGE_BACKEND == settings.EXPORT_STORAGE_BACKEND == "filesystem"
    assert settings.MATCHING_JOB_ROOT.resolve().is_relative_to(OUT)
    with connection.cursor() as cursor:
        cursor.execute("SELECT current_database(), inet_server_port()")
        assert cursor.fetchone() == (DB, 5432)


def inspect():
    from django.apps import apps
    from django.contrib.auth import get_user_model
    from imports_app.models import MatchingJob
    from reconciliation.models import Campaign
    counts = {}
    for model in apps.get_app_config("reconciliation").get_models():
        counts[model.__name__] = model.objects.count()
    result = {
        "database": DB, "counts": counts,
        "campaigns": list(Campaign.all_objects.values()),
        "users": get_user_model().objects.count(),
        "active_jobs": list(MatchingJob.objects.filter(active=True).values()),
        "git_head": subprocess.check_output(["git", "rev-parse", "HEAD"], cwd=ROOT, text=True).strip(),
        "git_status": subprocess.check_output(["git", "status", "--short"], cwd=ROOT, text=True),
    }
    save("preflight.json", result)
    print(json.dumps({**result, "campaigns": [
        {k: c[k] for k in ("id", "name", "is_current", "published", "fiscal_year", "file_hash")}
        for c in result["campaigns"]]}, default=str, ensure_ascii=False), flush=True)


def migrate():
    from django.core.management import call_command
    from django.db import connection
    from django.db.migrations.executor import MigrationExecutor
    executor = MigrationExecutor(connection)
    plan = executor.migration_plan(executor.loader.graph.leaf_nodes())
    save("migrations.json", [{"app": m.app_label, "name": m.name, "backwards": b} for m, b in plan])
    call_command("migrate", interactive=False, verbosity=1)


def enqueue():
    from django.contrib.auth import get_user_model
    from imports_app.jobs import job_directory
    from imports_app.models import MatchingJob
    if (OUT / "job.json").exists():
        raise RuntimeError("Une simulation est déjà enregistrée ; aucune nouvelle tentative créée.")
    if MatchingJob.objects.filter(active=True).exists():
        raise RuntimeError("Un job actif existe dans le dump ; analyse nécessaire avant import.")
    user = get_user_model().objects.filter(is_superuser=True, is_active=True).first()
    if user is None:
        raise RuntimeError("Aucun administrateur actif dans le dump.")
    job = MatchingJob.objects.create(created_by=user, bundle_name=SOURCE.name, storage_backend="filesystem")
    save("job.json", {"id": job.pk, "source": str(SOURCE), "actor": user.pk})
    directory = job_directory(job)
    directory.mkdir(parents=True)
    target = directory / "propositions.jsonl"
    shutil.copyfile(SOURCE, target)
    with target.open("rb") as source:
        digest = hashlib.file_digest(source, "sha256").hexdigest()
    job.file_hash, job.source_size, job.state = digest, target.stat().st_size, "QUEUED"
    job.save(update_fields=["file_hash", "source_size", "state"])
    save("input.json", {"jsonl": SOURCE.name, "bytes": job.source_size, "sha256": digest})
    print("Job préparé", job.pk, "source inchangée", job.source_size, digest, flush=True)


def run():
    from django.core.management import call_command
    job = json.loads((OUT / "job.json").read_text(encoding="utf-8"))["id"]
    call_command("run_matching_job", job)
    status()


def status():
    from imports_app.jobs import read_progress
    from imports_app.models import MatchingJob
    from reconciliation.models import Campaign
    job = MatchingJob.objects.get(pk=json.loads((OUT / "job.json").read_text(encoding="utf-8"))["id"])
    result = {"job": {f.name: getattr(job, f.attname) for f in job._meta.fields},
              "progress": read_progress(job), "current": list(Campaign.objects.filter(is_current=True).values())}
    save("status.json", result)
    print(json.dumps({"job": result["job"], "progress": result["progress"],
                     "current": [{k: c[k] for k in ("id", "name", "is_current", "published")}
                                 for c in result["current"]]}, default=str, ensure_ascii=False), flush=True)


def verify():
    from django.db import connection, transaction
    from imports_app.models import MatchingJob
    from reconciliation.business import retained_amount
    from reconciliation.incomplete_accounting import current_manual_link
    from reconciliation.models import (
        Campaign,
        CampaignInventory,
        CampaignReview,
        LineReview,
    )
    from reconciliation.review import is_current
    from reconciliation.zero_incomplete import explicit_zero, sage_correspondence_ids
    before = json.loads((OUT / "before.json").read_text(encoding="utf-8"))
    job = MatchingJob.objects.get(pk=json.loads((OUT / "job.json").read_text(encoding="utf-8"))["id"])
    assert job.state=="SUCCESS" and not job.active and job.attempts==1
    discrepancies=[]
    with transaction.atomic():
        with connection.cursor() as cursor:
            cursor.execute("SET TRANSACTION ISOLATION LEVEL REPEATABLE READ, READ ONLY")
        campaign = Campaign.objects.get(is_current=True, job=job)
        assert campaign.previous_id==before["campaign"]["id"]
        snapshots={r.line_id:r for r in CampaignReview.objects.filter(campaign=campaign,
                   line__transaction__business_key__in=before["keys"])}
        live=[]
        for line in LineReview.objects.filter(campaign=campaign,
            transaction__business_key__in=before["keys"]).select_related(
                "transaction__project","group","inventory_link").iterator(chunk_size=100):
            line.campaign=campaign
            current=is_current(line)
            frozen=snapshots[line.pk].decision
            if current!=frozen.get("current"):
                discrepancies.append({"key":line.transaction.business_key,"frozen":frozen.get("current"),"live":current})
            live.append({"key":line.transaction.business_key,"state":line.state,"source":line.validation_source,
                         "current":current,"actor":line.updated_by_id,"validated_at":line.validated_at})
        links=[]
        for inventory in CampaignInventory.objects.filter(campaign=campaign,business_key__in=before["keys"],
            inventory_match__active=True).select_related("adjustment","inventory_match"):
            inventory.campaign=campaign
            link=current_manual_link(inventory)
            links.append({"key":inventory.business_key,"current":bool(link),"retained":retained_amount(inventory)})
        zero_correspondences=[]
        old_campaign=Campaign.objects.get(pk=before["campaign"]["id"])
        for correction in before["adjustments"]:
            if correction["amount"] not in {"0", "0.00"}:
                continue
            old=CampaignInventory.objects.select_related("adjustment").get(
                campaign=old_campaign,business_key=correction["business_key"])
            old.campaign=old_campaign
            target=CampaignInventory.objects.filter(campaign=campaign,business_key=old.business_key,present=True).first()
            if target:
                target.campaign=campaign
            zero_correspondences.append({"key":old.business_key,"explicit_zero_before":explicit_zero(old),
                "sage_before":old.pk in sage_correspondence_ids([old],old_campaign),
                "sage_after":bool(target and target.pk in sage_correspondence_ids([target],campaign))})
    input_info=json.loads((OUT / "input.json").read_text(encoding="utf-8"))
    with SOURCE.open("rb") as source:
        original_hash=hashlib.file_digest(source,"sha256").hexdigest()
    assert original_hash==input_info["sha256"]==job.file_hash
    dump=ROOT / "data/outputs/rappro_sage_atlas_prod_22122026_avant_campagne_22122026.dump"
    with dump.open("rb") as source:
        dump_hash=hashlib.file_digest(source,"sha256").hexdigest()
    result={"campaign":campaign.pk,"previous":campaign.previous_id,"attempts":job.attempts,
            "state":job.state,"live":live,"links":links,"zero_correspondences":zero_correspondences,"discrepancies":discrepancies,
            "input_unchanged":True,"jsonl_sha256":original_hash,"dump_sha256":dump_hash}
    save("functional-verification.json",result)
    print(json.dumps({"state":job.state,"live_lines":len(live),"links":len(links),
                      "discrepancies":discrepancies,"input_unchanged":True},default=str),flush=True)


def verify_before():
    from django.db import connection, connections, transaction
    from reconciliation.models import Campaign, LineReview
    from reconciliation.review import is_current
    before=json.loads((OUT / "before.json").read_text(encoding="utf-8"))
    connections.databases["before"]={**connection.settings_dict,"NAME":"simulation_before"}
    frozen={r["business_key"]:r["decision"] for r in before["reviews"]}
    result=[]
    discrepancies=[]
    with transaction.atomic(using="before"):
        with connections["before"].cursor() as cursor:
            cursor.execute("SET TRANSACTION ISOLATION LEVEL REPEATABLE READ, READ ONLY")
        campaign=Campaign.objects.using("before").get(is_current=True)
        for line in LineReview.objects.using("before").filter(campaign=campaign,
            transaction__business_key__in=before["keys"]).select_related("transaction__project","group","inventory_link"):
            line.campaign=campaign
            current=is_current(line)
            key=line.transaction.business_key
            result.append({"key":key,"state":line.state,"source":line.validation_source,"current":current})
            if current!=frozen[key].get("current"):
                discrepancies.append({"key":key,"live":current,"frozen":frozen[key].get("current")})
    save("functional-verification-before.json",{"live":result,"discrepancies":discrepancies})
    print(json.dumps({"lines":len(result),"manual_validated_current":sum(
        r["source"]=="MANUAL" and r["state"]=="VALIDATED" and r["current"] for r in result),
        "discrepancies":discrepancies}),flush=True)


def explain_sources():
    """EXPLAIN seul : ne réexécute pas la sélection lente du worker."""
    from django.db import connection, transaction
    from django.db.models import Q
    from reconciliation.models import Campaign
    job_id=json.loads((OUT/"job.json").read_text(encoding="utf-8"))["id"]
    with transaction.atomic():
        with connection.cursor() as cursor:
            cursor.execute("SET TRANSACTION READ ONLY")
        campaign=Campaign.all_objects.get(job_id=job_id)
        query=campaign.previous.reviews.filter(decision__state="VALIDATED").filter(
            Q(decision__validation_source="MANUAL") | Q(line__transaction__business_key__in=
                campaign.inventory.filter(present=True).exclude(data__bap_status="Envoyé SAGE").values("business_key"))
        ).values_list("line__transaction__business_key",flat=True)
        sql,params=query.query.get_compiler(using="default").as_sql()
        with connection.cursor() as cursor:
            cursor.execute("SHOW work_mem")
            work_mem=cursor.fetchone()[0]
            cursor.execute("EXPLAIN (FORMAT JSON) "+sql,params)
            plan=cursor.fetchone()[0]
        if isinstance(plan,str):
            plan=json.loads(plan)
        save("source-selection-plan.json",{"work_mem":work_mem,"plan":plan,
             "note":"Plan estimé en lecture seule hors transaction du worker ; aucune exécution ANALYZE."})
        print(json.dumps({"work_mem":work_mem,"plan":plan},default=str),flush=True)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("action", choices=["inspect", "migrate", "enqueue", "run", "status", "verify", "verify_before", "explain_sources"])
    args = parser.parse_args()
    setup()
    globals()[args.action]()


if __name__ == "__main__":
    main()
