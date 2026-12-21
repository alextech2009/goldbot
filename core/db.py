"""SQLite WAL mode + busy timeout (NFR-REL-03), so the bot engine and web
process can both hold the database open at once without "database is
locked" errors under concurrent writes.
"""

from django.db.backends.signals import connection_created


def configure_sqlite(sender, connection, **kwargs):
    if connection.vendor != "sqlite":
        return
    with connection.cursor() as cursor:
        cursor.execute("PRAGMA journal_mode=WAL;")
        cursor.execute("PRAGMA busy_timeout=5000;")


connection_created.connect(configure_sqlite)
