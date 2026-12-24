"""Exercises core/backups.py against plain sqlite3 files in a tmp_path,
independent of Django's own test database — this module's job is file
copying, not the ORM, and Django test runs wrap each test in an open
transaction that a raw second sqlite3 connection wouldn't see anyway.
"""

import sqlite3
from pathlib import Path

import pytest

from core import backups


def _make_sqlite_file(path: Path, rows: list[str]) -> None:
    conn = sqlite3.connect(str(path))
    conn.execute("CREATE TABLE t (value TEXT)")
    conn.executemany("INSERT INTO t (value) VALUES (?)", [(r,) for r in rows])
    conn.commit()
    conn.close()


def _read_rows(path: Path) -> list[str]:
    conn = sqlite3.connect(str(path))
    rows = [r[0] for r in conn.execute("SELECT value FROM t ORDER BY value")]
    conn.close()
    return rows


@pytest.fixture
def wired(tmp_path, monkeypatch):
    db_path = tmp_path / "db.sqlite3"
    backups_dir = tmp_path / "backups"
    backups_dir.mkdir()
    _make_sqlite_file(db_path, ["alpha", "beta"])

    monkeypatch.setattr(backups, "_db_path", lambda: db_path)
    monkeypatch.setattr(backups, "_backups_dir", lambda: backups_dir)
    return db_path, backups_dir


def test_create_backup_copies_current_data(wired):
    _db_path, backups_dir = wired
    dest = backups.create_backup()
    assert dest.parent == backups_dir
    assert _read_rows(dest) == ["alpha", "beta"]


def test_restore_backup_overwrites_the_live_database(wired):
    db_path, _backups_dir = wired
    dest = backups.create_backup()  # snapshot with alpha/beta

    conn = sqlite3.connect(str(db_path))
    conn.execute("INSERT INTO t (value) VALUES ('gamma')")
    conn.commit()
    conn.close()
    assert _read_rows(db_path) == ["alpha", "beta", "gamma"]

    backups.restore_backup(dest)
    assert _read_rows(db_path) == ["alpha", "beta"]


def test_restore_refuses_a_path_outside_the_backups_folder(wired, tmp_path):
    outside = tmp_path / "not-a-backup.sqlite3"
    _make_sqlite_file(outside, ["evil"])
    with pytest.raises(ValueError):
        backups.restore_backup(outside)


def test_restore_refuses_a_missing_backup(wired, tmp_path):
    with pytest.raises(FileNotFoundError):
        backups.restore_backup(tmp_path / "backups" / "goldbot-19990101-000000.sqlite3")


def test_prune_keeps_only_the_last_seven(wired):
    _db_path, backups_dir = wired
    for i in range(10):
        _make_sqlite_file(backups_dir / f"goldbot-2026010{i}-000000.sqlite3", ["x"])

    removed = backups.prune_old_backups()

    assert removed == 3
    assert len(backups.list_backups()) == 7


def test_create_backup_prunes_down_to_seven(wired):
    _db_path, backups_dir = wired
    for i in range(9):
        _make_sqlite_file(backups_dir / f"goldbot-2026010{i}-000000.sqlite3", ["x"])

    backups.create_backup()  # the 10th backup — should trigger a prune back to 7

    assert len(backups.list_backups()) == 7


def test_run_daily_backup_if_due_only_backs_up_once_per_day(wired):
    import datetime

    now = datetime.datetime(2026, 3, 1, 9, 0, 0)
    assert backups.run_daily_backup_if_due(now=now) is True
    assert backups.run_daily_backup_if_due(now=now.replace(hour=15)) is False
    assert len(backups.list_backups()) == 1
