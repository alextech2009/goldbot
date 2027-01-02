"""Data-purge item 1: preview, back up, then delete every row this app
has itself tagged as coming from the simulator rather than a real broker
connection — never a heuristic over untagged data. `Tick`/`AccountSnapshot`/
`CandleBar`/`SymbolSpec` carry `is_mock`, stamped at write time in
marketdata/engine.py; `journal.Trade`/`journal.DailyStats` carry
`source="mock"`, stamped in execution/pipeline.py and journal/stats.py
(plus a one-time backfill for rows older than those fields — see
journal/migrations/0007_tag_known_mock_rows.py). A real demo-broker row
never matches either tag, so this never touches it.
"""

from django.db import connection

from core.backups import create_backup
from core.models import AccountSnapshot, Tick
from journal.models import DailyStats, Trade
from marketdata.models import CandleBar, SymbolSpec

TABLE_LABELS = {
    "core_tick": "Ticks",
    "core_accountsnapshot": "Account snapshot",
    "marketdata_candlebar": "Candles",
    "marketdata_symbolspec": "Symbol specs",
    "journal_trade": "Trades",
    "journal_dailystats": "Daily stats",
}


def _mock_querysets() -> dict:
    return {
        "core_tick": Tick.objects.filter(is_mock=True),
        "core_accountsnapshot": AccountSnapshot.objects.filter(is_mock=True),
        "marketdata_candlebar": CandleBar.objects.filter(is_mock=True),
        "marketdata_symbolspec": SymbolSpec.objects.filter(is_mock=True),
        "journal_trade": Trade.objects.filter(source="mock"),
        "journal_dailystats": DailyStats.objects.filter(source="mock"),
    }


def preview_mock_data() -> list[dict]:
    """One row per table, even at zero, so the page can show every table
    it would ever touch rather than only the ones with something to show.
    """
    return [
        {"table": table, "label": TABLE_LABELS[table], "count": qs.count()}
        for table, qs in _mock_querysets().items()
    ]


def purge_mock_data(*, now=None) -> dict:
    """Backs up the live database, deletes every previewed row, then runs
    a WAL checkpoint and VACUUM so the file on disk actually shrinks. A
    no-op (no backup taken) when there's nothing to delete.
    """
    preview = preview_mock_data()
    if not any(row["count"] for row in preview):
        return {"backup_path": None, "deleted": {}, "total_deleted": 0}

    backup_path = create_backup(now=now)
    deleted = {}
    for table, qs in _mock_querysets().items():
        deleted_count, _ = qs.delete()
        deleted[table] = deleted_count

    _checkpoint_and_vacuum()
    return {"backup_path": str(backup_path), "deleted": deleted, "total_deleted": sum(deleted.values())}


def _checkpoint_and_vacuum() -> None:
    # VACUUM first: it writes its own WAL frames, so checkpointing before
    # it would leave exactly what this is meant to clear up sitting in
    # the WAL file again. TRUNCATE (not FULL) shrinks that file back down
    # on disk afterward, rather than just flushing it into the main file.
    with connection.cursor() as cursor:
        cursor.execute("VACUUM;")
        cursor.execute("PRAGMA wal_checkpoint(TRUNCATE);")
