"""Annulation coopérative ; le verrou du worker reste réservé à l'exécution."""

from django.utils import timezone

from .models import MatchingJob


class ImportCancelled(Exception):
    pass


def check_cancelled(job):
    if MatchingJob.objects.filter(pk=job.pk, cancel_requested_at__isnull=False).exists():
        raise ImportCancelled("Abandon demandé par un administrateur.")


def finish_cancelled(job):
    """À appeler uniquement par le propriétaire du verrou global."""
    MatchingJob.objects.filter(pk=job.pk).exclude(
        state__in=["SUCCESS", "DUPLICATE", "ABANDONED"]
    ).update(
        state="ABANDONED", active=False, finished_at=timezone.now(),
        next_attempt_at=None, error="", phase="Import abandonné",
    )
    job.refresh_from_db()
