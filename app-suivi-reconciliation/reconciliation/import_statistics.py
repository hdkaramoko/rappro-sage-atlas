"""Refresh PostgreSQL estimates at bulk-load boundaries, in the writing session."""

import logging
import time
from contextlib import contextmanager

from django.db import DatabaseError, connection, transaction

logger = logging.getLogger(__name__)
MIN_ANALYZE_ROWS = 10_000


@contextmanager
def analyze_notices(raw):
    """Ne conserve que l'état/code d'avertissement, jamais son texte SQL."""
    outcome = {"supported": False, "warning": False, "sqlstate": None}

    def notice(message):
        if getattr(message, "severity_nonlocalized", None) == "WARNING":
            outcome["warning"] = True
            outcome["sqlstate"] = getattr(message, "sqlstate", None)

    supported = callable(getattr(raw, "add_notice_handler", None)) and callable(
        getattr(raw, "remove_notice_handler", None)
    )
    if supported:
        raw.add_notice_handler(notice)
        outcome["supported"] = True
    try:
        yield outcome
    finally:
        if supported:
            raw.remove_notice_handler(notice)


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
                with analyze_notices(connection.connection) as outcome:
                    cursor.execute("ANALYZE " + connection.ops.quote_name(table))
        except DatabaseError as exc:
            cause = exc.__cause__
            if getattr(cause, "sqlstate", getattr(cause, "pgcode", None)) != "42501":
                raise
            logger.warning("import_analyze permission_denied table=%s", table)
        else:
            if outcome["warning"] or not outcome["supported"]:
                logger.warning(
                    "import_analyze warning_unverified table=%s sqlstate=%s notices_supported=%s",
                    table, outcome["sqlstate"], outcome["supported"],
                )
            else:
                logger.info(
                    "import_analyze table=%s rows=%s seconds=%.3f",
                    table, count, time.monotonic() - started,
                )
