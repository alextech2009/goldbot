from pathlib import Path
from unittest.mock import patch

import pytest
from django.utils import timezone

from core.data_purge import preview_mock_data, purge_mock_data
from core.models import AccountSnapshot, Tick
from journal.models import DailyStats, Trade
from marketdata.models import CandleBar, SymbolSpec

pytestmark = pytest.mark.django_db


def _seed_one_mock_and_one_real_row_per_table():
    Tick.objects.create(symbol="EURUSDm", bid=1.05, ask=1.0501, is_mock=True)
    Tick.objects.create(symbol="EURUSDm", bid=1.06, ask=1.0601, is_mock=False)
    AccountSnapshot.objects.create(
        balance=33.0, equity=33.0, currency="USD", is_mock=True,
    )
    CandleBar.objects.create(
        symbol="EURUSDm", timeframe="M5", time=1, open=1, high=1, low=1, close=1, is_mock=True,
    )
    CandleBar.objects.create(
        symbol="EURUSDm", timeframe="M5", time=2, open=1, high=1, low=1, close=1, is_mock=False,
    )
    SymbolSpec.objects.create(
        symbol="EURUSDm", point=0.00001, contract_size=100000.0, tick_value=1.0, trade_stops_level=50,
        volume_min=0.01, volume_max=100.0, volume_step=0.01, is_mock=True,
    )
    Trade.objects.create(
        symbol="EURUSDm", direction="buy", volume=0.1, open_price=1.05, opened_at=timezone.now(), source="mock",
    )
    Trade.objects.create(
        symbol="EURUSDm", direction="buy", volume=0.1, open_price=1.05, opened_at=timezone.now(), source="",
    )
    DailyStats.objects.create(date="2026-12-22", starting_balance=33.0, source="mock")
    DailyStats.objects.create(date="2026-12-31", starting_balance=100.0, source="")


def test_preview_is_zero_for_every_table_with_nothing_tagged():
    preview = preview_mock_data()
    assert len(preview) == 6
    assert all(row["count"] == 0 for row in preview)


def test_preview_counts_only_mock_tagged_rows_never_real_ones():
    _seed_one_mock_and_one_real_row_per_table()
    preview = {row["table"]: row["count"] for row in preview_mock_data()}
    assert preview == {
        "core_tick": 1,
        "core_accountsnapshot": 1,
        "marketdata_candlebar": 1,
        "marketdata_symbolspec": 1,
        "journal_trade": 1,
        "journal_dailystats": 1,
    }


def test_purge_is_a_noop_without_any_mock_tagged_rows():
    with patch("core.data_purge.create_backup") as mock_backup:
        result = purge_mock_data()
    mock_backup.assert_not_called()
    assert result == {"backup_path": None, "deleted": {}, "total_deleted": 0}


def test_purge_backs_up_then_deletes_only_mock_tagged_rows():
    # _checkpoint_and_vacuum is mocked here too: VACUUM/a WAL checkpoint
    # can't run inside a transaction, and pytest-django wraps every test
    # in one — covered for real by test_purge_runs_a_wal_checkpoint_and_vacuum.
    _seed_one_mock_and_one_real_row_per_table()
    with (
        patch("core.data_purge.create_backup", return_value=Path("/tmp/goldbot-backup.sqlite3")) as mock_backup,
        patch("core.data_purge._checkpoint_and_vacuum"),
    ):
        result = purge_mock_data()

    mock_backup.assert_called_once()
    assert result["total_deleted"] == 6
    assert result["deleted"]["journal_trade"] == 1
    assert result["backup_path"] == "/tmp/goldbot-backup.sqlite3"

    assert Tick.objects.count() == 1
    assert not Tick.objects.filter(is_mock=True).exists()
    assert AccountSnapshot.objects.count() == 0
    assert CandleBar.objects.count() == 1
    assert SymbolSpec.objects.count() == 0
    assert Trade.objects.count() == 1
    assert Trade.objects.get().source == ""
    assert DailyStats.objects.count() == 1
    assert DailyStats.objects.get().source == ""


def test_purge_runs_a_wal_checkpoint_and_vacuum():
    _seed_one_mock_and_one_real_row_per_table()
    with (
        patch("core.data_purge.create_backup", return_value=Path("/tmp/x.sqlite3")),
        patch("core.data_purge._checkpoint_and_vacuum") as mock_checkpoint,
    ):
        purge_mock_data()
    mock_checkpoint.assert_called_once()
