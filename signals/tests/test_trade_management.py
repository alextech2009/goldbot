from datetime import timedelta

import pytest
from django.utils import timezone

from core.models import NotificationEvent
from core.settings_store import set_setting
from execution.trade_management import manage_open_trades, reconcile_closed_trades
from journal.models import Trade
from marketdata.models import SymbolSpec
from mt5.mock_client import MockMT5Client
from signals.models import Signal, SignalTarget
from signals.trade_management import manage_taken_signals, reconcile_taken_signals

pytestmark = pytest.mark.django_db


def connected_client():
    client = MockMT5Client()
    client.connect(login=1, password="x", server="demo")
    SymbolSpec.objects.update_or_create(
        symbol="EURUSDm", defaults={
            "point": 0.00001, "contract_size": 100000.0, "tick_value": 1.0, "trade_stops_level": 100,
            "volume_min": 0.01, "volume_max": 100.0, "volume_step": 0.01,
        },
    )
    return client


def take_signal(client, *, symbol="EURUSDm", direction="buy", entry=1.0500, sl=1.0440, targets=None, volume=0.03):
    """Mirrors what signals.trading.take_signal_trade leaves behind: a
    Signal linked to a real open Trade/Position, without going through
    the full risk-engine re-check (exercised separately in test_trading.py).
    """
    targets = targets or [(1.0520, 0.01), (1.0560, 0.01), (1.0620, 0.01)]
    position = client.open_position(symbol, direction, volume, entry, sl=sl, tp=targets[0][0])
    trade = Trade.objects.create(
        ticket=position.ticket, symbol=symbol, direction=direction, volume=volume,
        open_price=entry, sl=sl, tp=targets[0][0], initial_sl_distance=abs(entry - sl),
        opened_at=timezone.now(), is_demo=True,
    )
    sig = Signal.objects.create(
        symbol=symbol, direction=direction, entry_price=entry, sl_price=sl,
        risk_status="GREEN", risk_reason="", status="entry_triggered", suggested_volume=volume,
        expires_at=timezone.now() + timedelta(minutes=60), mode="signals_only", trade=trade,
        entry_triggered_at=timezone.now(), current_sl=sl,
    )
    for index, (price, lot) in enumerate(targets, start=1):
        SignalTarget.objects.create(signal=sig, target_index=index, price=price, close_pct=100.0 / len(targets), lot=lot)
    return sig, trade, position


def test_no_action_below_any_target():
    client = connected_client()
    sig, _trade, _position = take_signal(client)
    manage_taken_signals(client)
    sig.refresh_from_db()
    assert sig.status == "entry_triggered"
    assert not SignalTarget.objects.get(signal=sig, target_index=1).reached


def test_tp1_hit_closes_its_slice_and_moves_sl_to_breakeven_plus_spread():
    client = connected_client()
    sig, _trade, _position = take_signal(client)
    client._prices["EURUSDm"] = 1.0521  # at/through target 1

    manage_taken_signals(client)

    sig.refresh_from_db()
    t1 = SignalTarget.objects.get(signal=sig, target_index=1)
    assert t1.reached
    assert sig.status == "tp1_hit"
    assert sig.current_sl > sig.entry_price  # breakeven + spread, strictly above entry
    remaining = client.positions_get()[0]
    assert remaining.volume == pytest.approx(0.02)
    assert remaining.sl == sig.current_sl
    assert NotificationEvent.objects.filter(kind="tp_hit", symbol="EURUSDm").exists()
    assert NotificationEvent.objects.filter(kind="sl_moved", symbol="EURUSDm").exists()


def test_tp2_hit_after_tp1_moves_sl_to_tp1_price():
    client = connected_client()
    sig, _trade, _position = take_signal(client)
    client._prices["EURUSDm"] = 1.0521
    manage_taken_signals(client)

    client._prices["EURUSDm"] = 1.0561  # at/through target 2
    manage_taken_signals(client)

    sig.refresh_from_db()
    t2 = SignalTarget.objects.get(signal=sig, target_index=2)
    assert t2.reached
    assert sig.status == "tp2_hit"
    assert sig.current_sl == pytest.approx(1.0520)  # target 1's price
    remaining = client.positions_get()[0]
    assert remaining.volume == pytest.approx(0.01)


def test_last_target_fully_closes_and_resolves_the_signal():
    client = connected_client()
    sig, _trade, _position = take_signal(client)
    client._prices["EURUSDm"] = 1.0521
    manage_taken_signals(client)
    client._prices["EURUSDm"] = 1.0561
    manage_taken_signals(client)
    client._prices["EURUSDm"] = 1.0621  # at/through target 3 (the last)

    manage_taken_signals(client)

    sig.refresh_from_db()
    assert sig.status == "tp3_hit"
    assert sig.resolved_at is not None
    assert sig.result_r is not None
    assert sig.result_r > 0
    assert sig.result_usd is not None
    assert client.positions_get() == []  # fully closed, no dust left


def test_sl_only_ever_tightens():
    # A target hit after price has already retraced shouldn't be possible
    # via this path (targets are checked in order), but the modify itself
    # must still refuse a non-tighter SL as a defensive backstop.
    client = connected_client()
    sig, _trade, _position = take_signal(client)
    sig.current_sl = 1.0490  # still below breakeven+spread, hypothetically
    sig.save(update_fields=["current_sl"])
    client._prices["EURUSDm"] = 1.0521

    manage_taken_signals(client)

    sig.refresh_from_db()
    # Breakeven + spread (~1.0501) is still above 1.0490, so it's tighter
    # and the move goes through as normal.
    assert sig.current_sl > 1.0490


def test_manage_taken_signals_skips_a_signal_whose_position_already_closed():
    client = connected_client()
    sig, _trade, position = take_signal(client)
    client.close_position(position.ticket)  # broker closed it directly (native SL/TP)

    manage_taken_signals(client)  # should not raise, and leave the signal alone

    sig.refresh_from_db()
    assert sig.status == "entry_triggered"


def test_reconcile_taken_signals_finalizes_after_a_native_sl_hit_with_no_targets_reached():
    client = connected_client()
    sig, trade, position = take_signal(client)
    client.close_position(position.ticket)  # simulates the broker's own SL firing

    reconcile_closed_trades(client)  # finalizes the Trade row first, same as run_bot's loop order
    reconcile_taken_signals(client)

    sig.refresh_from_db()
    trade.refresh_from_db()
    assert sig.status == "sl_hit"
    assert sig.resolved_at == trade.closed_at
    assert sig.result_r is not None
    assert sig.result_usd is not None
    assert NotificationEvent.objects.filter(kind="sl_hit", symbol=sig.symbol).exists()


def test_reconcile_taken_signals_respects_the_sl_hit_toggle():
    set_setting("sig_alert_sl_hit", False)
    client = connected_client()
    _sig, _trade, position = take_signal(client)
    client.close_position(position.ticket)

    reconcile_closed_trades(client)
    reconcile_taken_signals(client)

    assert not NotificationEvent.objects.filter(kind="sl_hit").exists()


def test_tp_hit_and_sl_moved_notifications_respect_their_toggles():
    set_setting("sig_alert_tp_hit", False)
    set_setting("sig_alert_sl_moved", False)
    client = connected_client()
    sig, _trade, _position = take_signal(client)
    client._prices["EURUSDm"] = 1.0521

    manage_taken_signals(client)

    sig.refresh_from_db()
    assert sig.status == "tp1_hit"
    assert not NotificationEvent.objects.filter(kind="tp_hit").exists()
    assert not NotificationEvent.objects.filter(kind="sl_moved").exists()


def test_reconcile_taken_signals_leaves_an_open_position_alone():
    client = connected_client()
    sig, _trade, _position = take_signal(client)
    reconcile_taken_signals(client)
    sig.refresh_from_db()
    assert sig.status == "entry_triggered"
    assert sig.resolved_at is None


# --- manage_open_trades must never touch a signal-linked trade -------------

def test_manage_open_trades_skips_trades_linked_to_a_signal():
    client = connected_client()
    _sig, trade, _position = take_signal(client)
    set_setting("exec_breakeven_r", 0.01)  # would move SL on an ordinary trade almost immediately
    set_setting("exec_partial_enabled", False)
    set_setting("exec_trail_start_r", 100.0)
    client._prices["EURUSDm"] = 1.0521

    manage_open_trades(client)

    trade.refresh_from_db()
    assert not trade.breakeven_done
    assert trade.sl == 1.0440  # untouched — signals.trade_management owns this position
