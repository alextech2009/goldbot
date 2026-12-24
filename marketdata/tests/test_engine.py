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
from mt5.mock_client import MockMT5Client


@pytest.fixture
def connected_client():
    client = MockMT5Client()
    client.connect(login=1, password="hunter2", server="Mock")
    return client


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
