"""SQLite WAL mode + busy timeout (NFR-REL-03), so the bot engine and web
process can both hold the database open at once without "database is
locked" errors under concurrent writes.

Also logs a warning for any write that takes longer than
SLOW_WRITE_THRESHOLD_SECONDS, as a signal of lock contention worth
investigating. The elapsed time measured is wall-clock around the whole
execute() call, so it bundles genuine execution time together with any
time spent blocked on the busy-timeout retry above — that combined figure
is exactly what's worth knowing about here, not just one half of it.
"""

import logging
import time

from django.db.backends.signals import connection_created

logger = logging.getLogger(__name__)

BUSY_TIMEOUT_MS = 15000
SLOW_WRITE_THRESHOLD_SECONDS = 2.0
_WRITE_PREFIXES = ("insert", "update", "delete", "replace")


def _log_slow_writes(execute, sql, params, many, context):
    start = time.monotonic()
    try:
        return execute(sql, params, many, context)
    finally:
        elapsed = time.monotonic() - start
        if elapsed > SLOW_WRITE_THRESHOLD_SECONDS and sql.lstrip().lower().startswith(_WRITE_PREFIXES):
            logger.warning(
                "Slow write took %.2fs (busy_timeout is %ds): %s",
                elapsed, BUSY_TIMEOUT_MS // 1000, sql[:200],
            )


def configure_sqlite(sender, connection, **kwargs):
    if connection.vendor != "sqlite":
        return
    with connection.cursor() as cursor:
        cursor.execute("PRAGMA journal_mode=WAL;")
        cursor.execute(f"PRAGMA busy_timeout={BUSY_TIMEOUT_MS};")
    if _log_slow_writes not in connection.execute_wrappers:
        connection.execute_wrappers.append(_log_slow_writes)


connection_created.connect(configure_sqlite)
