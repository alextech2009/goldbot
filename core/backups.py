"""FR-SET-08: Backup now, Restore, and an automatic daily backup keeping
the last 7. This is a pure SQLite-file operation, not an MT5 call, so —
unlike almost everything else that touches shared state — the dashboard
process is allowed to run it directly (architecture section 2's "only
run_bot touches MT5" rule is about MT5 and external services, not the
database file itself).

Uses sqlite3's own online backup API (Connection.backup()) rather than a
plain file copy, so a backup taken while WAL-mode writes are in flight
(NFR-REL-03) is still consistent — a raw `cp` of the live file could catch
it mid-write.
"""

import sqlite3
from datetime import datetime
from pathlib import Path

from django.conf import settings

from core.paths import get_data_dir

BACKUP_NAME_FORMAT = "goldbot-%Y%m%d-%H%M%S.sqlite3"
KEEP_LAST = 7


def _backups_dir() -> Path:
    path = get_data_dir() / "backups"
    path.mkdir(parents=True, exist_ok=True)
    return path


def _db_path() -> Path:
    return Path(settings.DATABASES["default"]["NAME"])


def list_backups() -> list[Path]:
    return sorted(_backups_dir().glob("goldbot-*.sqlite3"), reverse=True)


def prune_old_backups(keep: int = KEEP_LAST) -> int:
    backups = list_backups()
    removed = 0
    for path in backups[keep:]:
        path.unlink(missing_ok=True)
        removed += 1
    return removed


def create_backup(*, now=None) -> Path:
    now = now or datetime.now()
    dest = _backups_dir() / now.strftime(BACKUP_NAME_FORMAT)

    source = sqlite3.connect(str(_db_path()))
    try:
        destination = sqlite3.connect(str(dest))
        try:
            source.backup(destination)
        finally:
            destination.close()
    finally:
        source.close()

    prune_old_backups()
    return dest


def restore_backup(backup_path: Path) -> None:
    """Overwrites the live database with a backup file. The caller is
    responsible for the sensitive-action re-authentication this needs
    (NFR-SEC-03) — this function only does the file operation, and the
    app should be restarted afterward since every open connection still
    has the old file's state cached.
    """
    backup_path = Path(backup_path)
    if backup_path.parent != _backups_dir():
        raise ValueError("Refusing to restore from outside the backups folder.")
    if not backup_path.exists():
        raise FileNotFoundError(f"No such backup: {backup_path.name}")

    source = sqlite3.connect(str(backup_path))
    try:
        destination = sqlite3.connect(str(_db_path()))
        try:
            source.backup(destination)
        finally:
            destination.close()
    finally:
        source.close()


def run_daily_backup_if_due(*, now=None) -> bool:
    """Called from run_bot's loop — cheap enough to check every cycle.
    "Due" means no backup exists yet for today's date.
    """
    now = now or datetime.now()
    today_prefix = now.strftime("goldbot-%Y%m%d")
    if any(p.name.startswith(today_prefix) for p in list_backups()):
        return False
    create_backup(now=now)
    return True
