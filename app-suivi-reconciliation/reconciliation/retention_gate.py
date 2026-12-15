"""Exclusion de session commune aux requêtes, imports et réduction manuelle."""

from contextlib import contextmanager

from django.db import DatabaseError, connection
from django.http import HttpResponse

PUBLICATION_KEY = 734129827
WORKER_KEY = 734129826
RETENTION_KEY = 734129828


def assert_no_reduction():
    from .reduction_models import CampaignReduction

    if CampaignReduction.objects.filter(state="RUNNING").exists():
        raise BlockingIOError("Réduction interrompue : reprise ou contrôle opérateur requis.")


@contextmanager
def consumer():
    if connection.vendor != "postgresql":
        yield
        return
    session = connection.connection
    with connection.cursor() as cursor:
        cursor.execute("SELECT pg_try_advisory_lock_shared(%s)", [RETENTION_KEY])
        if not cursor.fetchone()[0]:
            raise BlockingIOError("Maintenance de conservation en cours.")
        session = connection.connection
    try:
        assert_no_reduction()
        yield
    finally:
        if connection.connection is session:
            with connection.cursor() as cursor:
                cursor.execute("SELECT pg_advisory_unlock_shared(%s)", [RETENTION_KEY])


@contextmanager
def exclusive():
    if connection.vendor != "postgresql" or connection.in_atomic_block:
        raise ValueError("Session PostgreSQL indépendante requise")
    session = None
    acquired = []
    try:
        for key in (WORKER_KEY, RETENTION_KEY, PUBLICATION_KEY):
            with connection.cursor() as cursor:
                cursor.execute("SELECT pg_try_advisory_lock(%s)", [key])
                if not cursor.fetchone()[0]:
                    raise BlockingIOError("Consommateur, publication ou réduction concurrente.")
                session = connection.connection
                acquired.append(key)
        yield
    finally:
        if connection.connection is session:
            for key in reversed(acquired):
                with connection.cursor() as cursor:
                    cursor.execute("SELECT pg_advisory_unlock(%s)", [key])


def assert_exclusion():
    with connection.cursor() as cursor:
        cursor.execute(
            "SELECT count(DISTINCT objid) FROM pg_locks WHERE locktype='advisory' "
            "AND pid=pg_backend_pid() AND classid=0 AND granted AND mode='ExclusiveLock' "
            "AND objid IN (%s,%s,%s)",
            [WORKER_KEY, RETENTION_KEY, PUBLICATION_KEY],
        )
        if cursor.fetchone()[0] != 3:
            raise BlockingIOError("Session des verrous perdue : arrêt avant toute écriture")


class RetentionGateMiddleware:
    def __init__(self, get_response):
        self.get_response = get_response

    def __call__(self, request):
        if request.path_info == "/health/live/" or request.path_info.startswith("/static/"):
            return self.get_response(request)
        try:
            with consumer():
                return self.get_response(request)
        except (BlockingIOError, DatabaseError):
            request.maintenance_stateless = True
            return HttpResponse(
                "Maintenance de conservation en cours ; accès temporairement suspendu.", status=503
            )
