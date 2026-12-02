"""Read-only diagnostics from a Clever Task, without shell or database access."""

import json

from django.core.management.base import BaseCommand, CommandError

from imports_app.models import MatchingJob
from imports_app.resumable import verify_source
from imports_app.storage import artifact


class Command(BaseCommand):
    help = "Afficher les derniers imports ou vérifier la source d'un UUID sans le modifier."

    def add_arguments(self, parser):
        parser.add_argument("job_id", nargs="?")
        parser.add_argument("--verify-source", action="store_true")

    def handle(self, *args, **options):
        if options["verify_source"] and not options["job_id"]:
            raise CommandError("--verify-source exige un UUID")
        jobs = MatchingJob.objects.order_by("-created_at")
        if options["job_id"]:
            jobs = jobs.filter(pk=options["job_id"])
            if not jobs.exists():
                raise CommandError("Import introuvable")
        for job in jobs[:20]:
            source = artifact(job, "propositions.jsonl")
            data = {
                "id": str(job.pk),
                "state": job.state,
                "active": job.active,
                "backend": job.storage_backend,
                "bucket": job.storage_bucket,
                "phase": job.phase,
                "offset": job.next_offset,
                "line": job.line_number,
                "batches": job.committed_batches,
                "attempts": job.attempts,
                "heartbeat": str(job.heartbeat_at),
                "error": job.error,
                "checkpoint": job.checkpoint,
            }
            try:
                data["source_exists"] = source.is_file()
                if options["verify_source"]:
                    _, _, size, digest, _ = verify_source(source, job)
                    data.update(source_verified=True, size=size, sha256=digest)
            except Exception as exc:
                data["source_error"] = str(exc)
                self.stdout.write(json.dumps(data, ensure_ascii=False))
                raise CommandError("La source ne peut pas être vérifiée") from exc
            self.stdout.write(json.dumps(data, ensure_ascii=False))
