from unittest.mock import patch

import pytest
from django.utils import timezone

from core.models import AccountSnapshot, BotHeartbeat, Tick
from marketdata.engine import (
    build_snapshot,
    prune_old_ticks,
    refresh_candles,
    refresh_symbol_specs,
    stream_ticks,
    update_account_snapshot,
)
from marketdata.models import CandleBar, SymbolSpec
from mt5.client import AccountInfo, Candle, SymbolInfo
from mt5.client import Tick as MT5Tick
from mt5.mock_client import MockMT5Client


@pytest.fixture
def connected_client():
    client = MockMT5Client()
    client.connect(login=1, password="hunter2", server="Mock")
    return client


class FakeRealClient:
    """A stand-in for a real terminal's client — deliberately not a
    MockMT5Client subclass — so the data-purge item 1 tagging
    (marketdata/engine.py's `isinstance(client, MockMT5Client)` checks)
    can be tested against a genuinely non-mock backend too.
    """

    def symbol_info_tick(self, symbol):
        return MT5Tick(symbol=symbol, bid=1.0, ask=1.0001, time=0.0)

    def account_info(self):
        return AccountInfo(login=1, balance=1000.0, equity=1000.0, currency="USD", leverage=100, is_demo=True)

    def symbols_get(self):
        return [SymbolInfo(name="XAUUSDm", description="Gold", digits=2)]

    def copy_rates(self, symbol, timeframe, count):
        return [Candle(time=i, open=1, high=1, low=1, close=1, volume=1) for i in range(count)]


@pytest.mark.django_db
def test_stream_ticks_writes_a_row_per_symbol(connected_client):
    stream_ticks(connected_client, ["XAUUSDm", "EURUSDm"])
    assert Tick.objects.filter(symbol="XAUUSDm").count() == 1
    assert Tick.objects.filter(symbol="EURUSDm").count() == 1


@pytest.mark.django_db
def test_stream_ticks_returns_the_last_tick_fetched(connected_client):
    tick = stream_ticks(connected_client, ["XAUUSDm", "EURUSDm"])
    assert tick is not None
    assert tick.symbol == "EURUSDm"


@pytest.mark.django_db
def test_stream_ticks_with_no_symbols_returns_none(connected_client):
    assert stream_ticks(connected_client, []) is None


@pytest.mark.django_db
def test_update_account_snapshot_upserts_single_row(connected_client):
    update_account_snapshot(connected_client)
    update_account_snapshot(connected_client)
    assert AccountSnapshot.objects.count() == 1
    snap = AccountSnapshot.objects.get(pk=1)
    assert snap.currency == "USD"


@pytest.mark.django_db
def test_peak_equity_never_shrinks(connected_client):
    connected_client.open_position("XAUUSDm", "buy", 0.1, 2650.0, profit=50.0)
    update_account_snapshot(connected_client)
    peak_after_gain = AccountSnapshot.objects.get(pk=1).peak_equity

    connected_client._positions[0].profit = -20.0  # floating loss
    update_account_snapshot(connected_client)
    snap = AccountSnapshot.objects.get(pk=1)

    assert snap.equity < peak_after_gain
    assert snap.peak_equity == peak_after_gain


@pytest.mark.django_db
def test_update_account_snapshot_records_is_demo_from_the_broker(connected_client):
    update_account_snapshot(connected_client)
    assert AccountSnapshot.objects.get(pk=1).is_demo is True


@pytest.mark.django_db
def test_update_account_snapshot_records_a_live_account_as_not_demo():
    class FakeLiveClient(FakeRealClient):
        def account_info(self):
            return AccountInfo(login=1, balance=1000.0, equity=1000.0, currency="USD", leverage=100, is_demo=False)

    update_account_snapshot(FakeLiveClient())
    assert AccountSnapshot.objects.get(pk=1).is_demo is False


@pytest.mark.django_db
def test_update_account_snapshot_caches_margin_fields(connected_client):
    update_account_snapshot(connected_client)
    snap = AccountSnapshot.objects.get(pk=1)
    account = connected_client.account_info()
    assert snap.margin_used == account.margin
    assert snap.margin_free == account.margin_free
    assert snap.margin_level_pct == account.margin_level
    assert snap.leverage == account.leverage


@pytest.mark.django_db
def test_refresh_symbol_specs_upserts_one_row_per_symbol(connected_client):
    refresh_symbol_specs(connected_client, ["XAUUSDm", "EURUSDm"])
    assert SymbolSpec.objects.count() == 2
    gold = SymbolSpec.objects.get(symbol="XAUUSDm")
    assert gold.point == 0.01
    assert gold.contract_size == 100.0

    refresh_symbol_specs(connected_client, ["XAUUSDm", "EURUSDm"])
    assert SymbolSpec.objects.count() == 2  # upsert, not duplicate


@pytest.mark.django_db
def test_refresh_symbol_specs_skips_an_unknown_symbol(connected_client):
    refresh_symbol_specs(connected_client, ["NOPE"])
    assert SymbolSpec.objects.count() == 0


@pytest.mark.django_db
def test_refresh_candles_replaces_old_rows(connected_client):
    refresh_candles(connected_client, ["XAUUSDm"], timeframes=["M15"], count=50)
    assert CandleBar.objects.filter(symbol="XAUUSDm", timeframe="M15").count() == 50

    refresh_candles(connected_client, ["XAUUSDm"], timeframes=["M15"], count=50)
    assert CandleBar.objects.filter(symbol="XAUUSDm", timeframe="M15").count() == 50


@pytest.mark.django_db
def test_refresh_candles_logs_a_warning_when_the_broker_returns_too_few_bars(connected_client, caplog):
    # Screenshot-fixes round item 7: a real cause, not silence, when the
    # backfill falls short of what was asked for.
    short_bars = connected_client.copy_rates("XAUUSDm", "M15", 50)[:20]
    with patch.object(connected_client, "copy_rates", return_value=short_bars), caplog.at_level("WARNING"):
        refresh_candles(connected_client, ["XAUUSDm"], timeframes=["M15"], count=50)
    assert CandleBar.objects.filter(symbol="XAUUSDm", timeframe="M15").count() == 20
    assert "XAUUSDm" in caplog.text and "M15" in caplog.text
    assert "20" in caplog.text and "50" in caplog.text


@pytest.mark.django_db
def test_prune_old_ticks_removes_only_stale_rows():
    fresh = Tick.objects.create(symbol="XAUUSDm", bid=1, ask=1.1)
    stale = Tick.objects.create(symbol="XAUUSDm", bid=1, ask=1.1)
    Tick.objects.filter(pk=stale.pk).update(created_at=timezone.now() - timezone.timedelta(hours=2))

    prune_old_ticks(older_than_seconds=3600)

    remaining = set(Tick.objects.values_list("pk", flat=True))
    assert remaining == {fresh.pk}


@pytest.mark.django_db
def test_build_snapshot_reports_new_tick_once():
    Tick.objects.create(symbol="XAUUSDm", bid=2650.1, ask=2650.4)
    last_ids = {}

    first = build_snapshot(last_ids)
    assert "XAUUSDm" in first["ticks"]

    second = build_snapshot(last_ids)
    assert "XAUUSDm" not in second["ticks"]


@pytest.mark.django_db
def test_build_snapshot_bot_online_reflects_recent_heartbeat():
    BotHeartbeat.beat(mt5_connected=True)
    snapshot = build_snapshot({})
    assert snapshot["bot_online"] is True
    assert snapshot["mt5_connected"] is True


@pytest.mark.django_db
def test_build_snapshot_reports_the_heartbeat_detail_message():
    BotHeartbeat.beat(mt5_connected=False, detail="Reconnecting to MT5… attempt 3")
    snapshot = build_snapshot({})
    assert snapshot["heartbeat_detail"] == "Reconnecting to MT5… attempt 3"


@pytest.mark.django_db
def test_build_snapshot_bot_offline_when_heartbeat_stale():
    BotHeartbeat.objects.create(pk=1, last_seen=timezone.now() - timezone.timedelta(minutes=5), mt5_connected=True)
    snapshot = build_snapshot({})
    assert snapshot["bot_online"] is False


@pytest.mark.django_db
def test_stream_ticks_tags_mock_rows(connected_client):
    stream_ticks(connected_client, ["XAUUSDm"])
    assert Tick.objects.get().is_mock is True


@pytest.mark.django_db
def test_stream_ticks_never_tags_a_real_client_as_mock():
    stream_ticks(FakeRealClient(), ["XAUUSDm"])
    assert Tick.objects.get().is_mock is False


@pytest.mark.django_db
def test_update_account_snapshot_tags_mock_rows(connected_client):
    update_account_snapshot(connected_client)
    assert AccountSnapshot.objects.get(pk=1).is_mock is True


@pytest.mark.django_db
def test_update_account_snapshot_never_tags_a_real_client_as_mock():
    update_account_snapshot(FakeRealClient())
    assert AccountSnapshot.objects.get(pk=1).is_mock is False


@pytest.mark.django_db
def test_refresh_symbol_specs_tags_mock_rows(connected_client):
    refresh_symbol_specs(connected_client, ["XAUUSDm"])
    assert SymbolSpec.objects.get(symbol="XAUUSDm").is_mock is True


@pytest.mark.django_db
def test_refresh_symbol_specs_never_tags_a_real_client_as_mock():
    refresh_symbol_specs(FakeRealClient(), ["XAUUSDm"])
    assert SymbolSpec.objects.get(symbol="XAUUSDm").is_mock is False


@pytest.mark.django_db
def test_refresh_candles_tags_mock_rows(connected_client):
    refresh_candles(connected_client, ["XAUUSDm"], timeframes=["M15"], count=5)
    assert all(CandleBar.objects.filter(symbol="XAUUSDm", timeframe="M15").values_list("is_mock", flat=True))


@pytest.mark.django_db
def test_refresh_candles_never_tags_a_real_client_as_mock():
    refresh_candles(FakeRealClient(), ["XAUUSDm"], timeframes=["M15"], count=5)
    assert not any(CandleBar.objects.filter(symbol="XAUUSDm", timeframe="M15").values_list("is_mock", flat=True))
