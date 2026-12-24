import pytest
from django.utils import timezone

from core.models import NotificationEvent
from core.settings_store import set_setting
from execution.trade_management import manage_open_trades, reconcile_closed_trades
from journal.models import Trade
from marketdata.models import CandleBar
from mt5.mock_client import MockMT5Client

pytestmark = pytest.mark.django_db


def connected_client():
    client = MockMT5Client()
    client.connect(login=1, password="x", server="demo")
    return client


def seed_m15_candles(symbol="XAUUSDm", count=20, width=1.0):
    base_time = 1_700_000_000
    rows = [
        CandleBar(
            symbol=symbol, timeframe="M15", time=base_time + i * 900,
            open=2650.0, high=2650.0 + width / 2, low=2650.0 - width / 2, close=2650.0, volume=10,
        )
        for i in range(count)
    ]
    CandleBar.objects.bulk_create(rows)


def make_trade(client, *, direction="buy", open_price=2650.0, sl=2640.0, volume=0.1, symbol="XAUUSDm"):
    position = client.open_position(symbol, direction, volume, open_price, sl=sl, tp=2670.0)
    trade = Trade.objects.create(
        ticket=position.ticket, symbol=symbol, direction=direction, volume=volume,
        open_price=open_price, sl=sl, tp=2670.0, initial_sl_distance=abs(open_price - sl),
        opened_at=timezone.now(), is_demo=True,
    )
    return trade, position


def test_no_action_below_breakeven_threshold():
    client = connected_client()
    trade, _position = make_trade(client)
    set_setting("exec_breakeven_r", 1.0)
    set_setting("exec_partial_enabled", False)
    set_setting("exec_trail_start_r", 1.5)

    manage_open_trades(client)

    trade.refresh_from_db()
    assert not trade.breakeven_done
    assert trade.sl == 2640.0


def test_moves_to_breakeven_plus_spread_at_1r():
    client = connected_client()
    trade, _position = make_trade(client, open_price=2650.0, sl=2640.0)  # 1R = 10
    set_setting("exec_breakeven_r", 1.0)
    set_setting("exec_partial_enabled", False)
    set_setting("exec_trail_start_r", 100.0)  # keep trailing out of the way

    # Push the simulated price up by at least 1R.
    client._prices["XAUUSDm"] = 2661.0

    manage_open_trades(client)

    trade.refresh_from_db()
    assert trade.breakeven_done
    assert trade.sl > 2650.0  # breakeven + spread, strictly above open
    updated_position = client.positions_get()[0]
    assert updated_position.sl == trade.sl
    assert NotificationEvent.objects.filter(kind="sl_moved", symbol="XAUUSDm").exists()


def test_never_moves_sl_backward():
    client = connected_client()
    trade, _position = make_trade(client, open_price=2650.0, sl=2655.0, direction="sell")  # 1R = 5, sell
    set_setting("exec_breakeven_r", 100.0)  # never trips breakeven
    set_setting("exec_partial_enabled", False)
    set_setting("exec_trail_start_r", 100.0)  # never trips trailing

    manage_open_trades(client)

    trade.refresh_from_db()
    assert trade.sl == 2655.0  # untouched


def test_takes_partial_profit_at_configured_r():
    client = connected_client()
    trade, _position = make_trade(client, open_price=2650.0, sl=2640.0, volume=0.1)
    set_setting("exec_breakeven_r", 100.0)
    set_setting("exec_partial_enabled", True)
    set_setting("exec_partial_r", 1.0)
    set_setting("exec_partial_close_pct", 50.0)
    set_setting("exec_trail_start_r", 100.0)

    client._prices["XAUUSDm"] = 2661.0

    manage_open_trades(client)

    trade.refresh_from_db()
    assert trade.partial_done
    remaining = client.positions_get()[0]
    assert remaining.volume == pytest.approx(0.05)


def test_trails_sl_by_atr_multiple_past_trail_threshold():
    client = connected_client()
    trade, _position = make_trade(client, open_price=2650.0, sl=2640.0)
    seed_m15_candles(width=1.0)  # ATR(14) == 1.0 for this flat series
    set_setting("exec_breakeven_r", 100.0)
    set_setting("exec_partial_enabled", False)
    set_setting("exec_trail_start_r", 1.0)
    set_setting("exec_trail_atr_mult", 2.0)

    client._prices["XAUUSDm"] = 2665.0  # +1.5R

    manage_open_trades(client)

    trade.refresh_from_db()
    assert trade.sl == pytest.approx(2665.0 - 2.0 * 1.0, abs=0.5)


def test_skips_trades_with_no_matching_open_position():
    client = connected_client()
    Trade.objects.create(
        ticket=9999, symbol="XAUUSDm", direction="buy", volume=0.1, open_price=2650.0,
        sl=2640.0, initial_sl_distance=10.0, opened_at=timezone.now(), is_demo=True,
    )
    manage_open_trades(client)  # should not raise


def test_reconcile_closes_a_trade_whose_position_disappeared():
    client = connected_client()
    trade, position = make_trade(client)
    client.close_position(position.ticket)  # simulate the broker closing it (SL/TP hit)

    reconcile_closed_trades(client)

    trade.refresh_from_db()
    assert trade.is_closed
    assert trade.close_price is not None
    assert trade.pnl is not None
    assert trade.r_multiple is not None
    assert NotificationEvent.objects.filter(kind="trade_closed", symbol="XAUUSDm").exists()


def test_reconcile_leaves_open_trades_alone():
    client = connected_client()
    trade, _position = make_trade(client)
    reconcile_closed_trades(client)
    trade.refresh_from_db()
    assert not trade.is_closed
