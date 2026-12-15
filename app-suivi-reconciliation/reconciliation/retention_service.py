"""Point d'entrée commun du diagnostic et du précontrôle manuel, sans DML."""

from time import monotonic

from django.db import connection, transaction

from .retention import simulate
from .retention_plan import build_plan


def read_report(*, selected=None, timeout_ms=10000, max_seconds=60, report_factory=simulate):
    if connection.vendor != "postgresql":
        raise ValueError("PostgreSQL requis ; diagnostic indéterminé")
    if connection.in_atomic_block:
        raise ValueError("Une transaction indépendante est requise")
    if not 100 <= timeout_ms <= 60000 or not 1 <= max_seconds <= 600:
        raise ValueError("Délais hors des bornes autorisées")
    started = monotonic()
    with transaction.atomic():
        with connection.cursor() as cursor:
            cursor.execute("SET TRANSACTION ISOLATION LEVEL REPEATABLE READ, READ ONLY")
            cursor.execute("SELECT set_config('statement_timeout', %s, true)", [str(timeout_ms)])
            cursor.execute("SELECT set_config('lock_timeout', '2000', true)")
            cursor.execute(
                "SELECT txid_current_snapshot()::text, current_setting('transaction_read_only')"
            )
            revision, read_only = cursor.fetchone()
            if read_only != "on":
                raise ValueError("Lecture seule non établie")
        result = report_factory(selected=selected)
        remaining = max_seconds - (monotonic() - started)
        if remaining <= 0:
            raise TimeoutError("Diagnostic indéterminé : délai global dépassé")
        result["plan"] = build_plan(result, selected=selected, max_seconds=remaining)
        result["snapshot_revision"] = revision
    return result
