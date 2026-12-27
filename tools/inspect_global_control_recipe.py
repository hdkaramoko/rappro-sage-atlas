"""Observation locale de la visibilité atomique depuis une autre connexion."""

import json
from datetime import datetime, timezone

import recipe_global_controls_import as recipe
from django.db import connection, transaction
from imports_app.jobs import job_directory
from imports_app.models import MatchingJob
from reconciliation.models import Campaign


def main():
    report = json.loads((recipe.ROOT / "docs/global_controls_recipe.json").read_text(encoding="utf-8"))
    with transaction.atomic():
        with connection.cursor() as c:
            c.execute("SET TRANSACTION ISOLATION LEVEL REPEATABLE READ, READ ONLY")
        job = MatchingJob.objects.get(pk=report["job_id"])
        snapshot = {"at": datetime.now(timezone.utc).isoformat(), "state": job.state,
            "phase": job.phase, "counts": job.checkpoint.get("counts", {}),
            "visible_current": list(Campaign.objects.filter(is_current=True).values_list("id", flat=True)),
            "imported_campaign": list(Campaign.all_objects.filter(job=job).values("id", "published", "is_current"))}
    progress = job_directory(job) / "progress.json"
    if progress.exists():
        snapshot["live_progress"] = json.loads(progress.read_text(encoding="utf-8"))
    path = recipe.ROOT / "docs/global_controls_atomic_visibility.json"
    samples = json.loads(path.read_text(encoding="utf-8")) if path.exists() else []
    samples.append(snapshot)
    path.write_text(json.dumps(samples, indent=2, ensure_ascii=False), encoding="utf-8")
    print(json.dumps(snapshot, ensure_ascii=True))


if __name__ == "__main__":
    main()
