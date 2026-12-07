"""Refresh PostgreSQL estimates at bulk-load boundaries, in the writing session."""

import logging
import time

from django.db import DatabaseError, connection, transaction

logger = logging.getLogger(__name__)
MIN_ANALYZE_ROWS = 10_000


def analyze_import_tables(*tables):
    """Accept (model, imported row count) pairs; SQLite and small loads are skipped.

    Running in the caller's session is essential for controls inserted inside
    the publication transaction: another connection cannot see those rows.
    Statistics never require committing or exposing an unpublished campaign.
    """
    if connection.vendor != "postgresql":
        return
    for model, count in tables:
        if count < MIN_ANALYZE_ROWS:
            continue
        table = model._meta.db_table
        started = time.monotonic()
        try:
            # A denied administrative command must not poison publication.
            with transaction.atomic(), connection.cursor() as cursor:
                cursor.execute("ANALYZE " + connection.ops.quote_name(table))
        except DatabaseError as exc:
            cause = exc.__cause__
            if getattr(cause, "sqlstate", getattr(cause, "pgcode", None)) != "42501":
                raise
            logger.warning("import_analyze permission_denied table=%s", table)
        else:
            logger.info(
                "import_analyze table=%s rows=%s seconds=%.3f",
                table, count, time.monotonic() - started,
            )
