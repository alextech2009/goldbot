from datetime import UTC, datetime, timedelta

import pytest
from django.utils import timezone

from core.models import NotificationEvent, Tick
from core.settings_store import set_setting
from marketdata.models import CandleBar, SymbolSpec
from signals.models import Signal, SignalEvent, SignalTarget
from signals.outcome import resolve_signal_outcomes

pytestmark = pytest.mark.django_db

BASE_TS = 1_700_000_000


def _make_signal(**overrides):
    base = {
        "symbol": "EURUSDm", "direction": "buy", "entry_price": 1.0500, "sl_price": 1.0490,
        "risk_status": "GREEN", "risk_reason": "ok", "suggested_volume": 0.10,
        "expires_at": timezone.now() + timedelta(hours=4), "mode": "signals_only", "status": "active",
    }
    base.update(overrides)
    sig = Signal.objects.create(**base)
    Signal.objects.filter(pk=sig.pk).update(created_at=datetime.fromtimestamp(BASE_TS, tz=UTC))
    sig.refresh_from_db()
    return sig


def _target(sig, index, price, close_pct=100.0, lot=None):
    return SignalTarget.objects.create(
        signal=sig, target_index=index, price=price, close_pct=close_pct, lot=lot or sig.suggested_volume,
    )


def _candle(offset_bars, o, h, low, c, timeframe="M15"):
    step = 900 if timeframe == "M15" else 60
    t = BASE_TS + offset_bars * step
    return CandleBar.objects.create(symbol="EURUSDm", timeframe=timeframe, time=t, open=o, high=h, low=low, close=c, volume=1)


def _seed_spec():
    SymbolSpec.objects.update_or_create(
        symbol="EURUSDm", defaults={
            "point": 0.00001, "contract_size": 100000.0, "tick_value": 1.0, "trade_stops_level": 50,
            "volume_min": 0.01, "volume_max": 100.0, "volume_step": 0.01,
        },
    )
    Tick.objects.create(symbol="EURUSDm", bid=1.0500, ask=1.0501)


def test_entry_not_yet_triggered_stays_active():
    sig = _make_signal()
    _target(sig, 1, 1.0515)
    # A candle that never revisits the entry price — price gapped away.
    _candle(0, o=1.0700, h=1.0720, low=1.0695, c=1.0710)
    resolve_signal_outcomes()
    sig.refresh_from_db()
    assert sig.status == "active"
    assert sig.entry_triggered_at is None


def test_sl_hit_before_any_target():
    sig = _make_signal()
    _target(sig, 1, 1.0515)
    _candle(0, o=1.0500, h=1.0505, low=1.0498, c=1.0500)  # triggers entry
    _candle(1, o=1.0498, h=1.0499, low=1.0485, c=1.0488)  # SL only
    resolve_signal_outcomes()
    sig.refresh_from_db()
    assert sig.status == "sl_hit"
    assert sig.resolved_at is not None
    assert sig.result_r == pytest.approx(-1.0, rel=0.05)


def test_single_target_hit_closes_with_positive_r():
    sig = _make_signal()
    _target(sig, 1, 1.0515)
    _seed_spec()
    _candle(0, o=1.0500, h=1.0502, low=1.0499, c=1.0501)  # triggers entry
    _candle(1, o=1.0501, h=1.0518, low=1.0500, c=1.0516)  # hits TP1
    resolve_signal_outcomes()
    sig.refresh_from_db()
    assert sig.status == "tp1_hit"
    target = sig.targets.get(target_index=1)
    assert target.reached is True
    assert sig.result_r == pytest.approx(1.5, rel=0.05)
    assert sig.result_usd == pytest.approx((1.0515 - 1.0500) * 0.10 * 100000.0, rel=0.01)


def test_multi_target_tp1_then_stopped_at_breakeven():
    sig = _make_signal()
    _target(sig, 1, 1.0515, lot=0.05)
    _target(sig, 2, 1.0530, lot=0.05)
    _seed_spec()
    _candle(0, o=1.0500, h=1.0502, low=1.0499, c=1.0501)  # triggers entry
    _candle(1, o=1.0501, h=1.0518, low=1.0500, c=1.0516)  # hits TP1
    resolve_signal_outcomes()
    sig.refresh_from_db()
    assert sig.status == "tp1_hit"
    assert sig.current_sl > sig.entry_price  # breakeven + spread, buy direction

    # Price returns to breakeven without ever reaching TP2.
    _candle(2, o=1.0516, h=1.0517, low=sig.current_sl - 0.0001, c=sig.current_sl - 0.00005)
    resolve_signal_outcomes()
    sig.refresh_from_db()
    assert sig.status == "stopped_breakeven"
    assert sig.targets.get(target_index=1).reached is True
    assert sig.targets.get(target_index=2).reached is False


def test_same_candle_ambiguous_without_m1_data():
    sig = _make_signal()
    _target(sig, 1, 1.0515)
    _candle(0, o=1.0500, h=1.0502, low=1.0499, c=1.0501)  # triggers entry
    # Same M15 candle touches both SL and TP1, with no M1 candles seeded.
    _candle(1, o=1.0501, h=1.0518, low=1.0485, c=1.0505)
    resolve_signal_outcomes()
    sig.refresh_from_db()
    assert sig.status == "ambiguous"


def test_same_candle_resolved_with_m1_data():
    sig = _make_signal()
    _target(sig, 1, 1.0515)
    _candle(0, o=1.0500, h=1.0502, low=1.0499, c=1.0501)  # triggers entry
    _candle(1, o=1.0501, h=1.0518, low=1.0485, c=1.0505)  # ambiguous at M15
    # M1 bars inside that M15 window show SL touched first.
    CandleBar.objects.create(symbol="EURUSDm", timeframe="M1", time=BASE_TS + 900, open=1.0501, high=1.0502, low=1.0485, close=1.0490, volume=1)
    CandleBar.objects.create(symbol="EURUSDm", timeframe="M1", time=BASE_TS + 960, open=1.0490, high=1.0518, low=1.0489, close=1.0510, volume=1)
    resolve_signal_outcomes()
    sig.refresh_from_db()
    assert sig.status == "sl_hit"


def test_buy_entry_trigger_uses_the_ask_side_of_the_spread():
    # Point 4: a buy fills at ask = bid + spread, so its entry trigger
    # must touch on the shifted (ask) side of the bid-based candle, not
    # just the raw bid range. SL is kept well clear so this candle only
    # exercises the entry check, not an exit too.
    sig = _make_signal(entry_price=1.0500, sl_price=1.0480)
    _target(sig, 1, 1.0515)
    Tick.objects.create(symbol="EURUSDm", bid=1.0495, ask=1.0500)  # spread 0.0005
    # Bid range [1.0490, 1.0497] never reaches 1.0500 unshifted, but
    # shifted by the spread it becomes [1.0495, 1.0502], which does.
    _candle(0, o=1.0493, h=1.0497, low=1.0490, c=1.0495)
    resolve_signal_outcomes()
    sig.refresh_from_db()
    assert sig.entry_triggered_at is not None
    assert sig.status == "entry_triggered"


def test_sell_entry_trigger_does_not_shift_by_the_spread():
    # Mirror of the above: a sell fills at bid, so the exact same
    # candle/tick/price must NOT trigger it.
    sig = _make_signal(direction="sell", entry_price=1.0500, sl_price=1.0510)
    _target(sig, 1, 1.0485)
    Tick.objects.create(symbol="EURUSDm", bid=1.0495, ask=1.0500)
    _candle(0, o=1.0493, h=1.0497, low=1.0490, c=1.0495)
    resolve_signal_outcomes()
    sig.refresh_from_db()
    assert sig.entry_triggered_at is None
    assert sig.status == "active"


def test_buy_exit_checks_stay_on_the_bid_side_no_shift():
    # Point 4: closing a buy sells at bid, so its TP/SL checks must
    # compare the raw candle range, never shifted by the spread.
    sig = _make_signal(entry_price=1.0500, sl_price=1.0480)
    _target(sig, 1, 1.0515)
    _seed_spec()
    Tick.objects.create(symbol="EURUSDm", bid=1.0495, ask=1.0500)  # spread 0.0005
    # Same entry-trigger candle as the test above — the ask-shifted
    # range [1.0495, 1.0502] reaches the 1.0500 entry; the unshifted
    # range [1.0490, 1.0497] touches neither the SL nor the target.
    _candle(0, o=1.0493, h=1.0497, low=1.0490, c=1.0495)
    # Unshifted high (1.05148) never reaches TP 1.0515, only the shifted
    # one (1.05198) would — must NOT count as a touch for a buy's exit.
    _candle(1, o=1.0505, h=1.05148, low=1.0505, c=1.0510)
    resolve_signal_outcomes()
    sig.refresh_from_db()
    assert sig.status == "entry_triggered"
    assert sig.targets.get(target_index=1).reached is False


def test_sell_exit_checks_shift_by_the_spread_to_the_ask_side():
    # Mirror of the above: closing a sell buys back at ask, so its TP/SL
    # checks must shift by the spread — a candle whose raw bid range
    # never reaches the target, but does once shifted, must still count.
    sig = _make_signal(direction="sell", entry_price=1.0500, sl_price=1.0510)
    _target(sig, 1, 1.0485)
    _seed_spec()
    Tick.objects.create(symbol="EURUSDm", bid=1.0495, ask=1.0500)  # spread 0.0005
    _candle(0, o=1.0500, h=1.0502, low=1.0498, c=1.0500)  # triggers entry (bid side, no shift)
    # Unshifted range [1.0478, 1.0483] never reaches TP 1.0485, but
    # shifted by the spread it becomes [1.0483, 1.0488], which does.
    _candle(1, o=1.0482, h=1.0483, low=1.0478, c=1.0480)
    resolve_signal_outcomes()
    sig.refresh_from_db()
    assert sig.status == "tp1_hit"
    assert sig.targets.get(target_index=1).reached is True


def test_resumes_correctly_across_two_calls():
    sig = _make_signal()
    _target(sig, 1, 1.0515, lot=0.05)
    _target(sig, 2, 1.0530, lot=0.05)
    _seed_spec()
    _candle(0, o=1.0500, h=1.0502, low=1.0499, c=1.0501)
    _candle(1, o=1.0501, h=1.0518, low=1.0500, c=1.0516)  # TP1 hit
    resolve_signal_outcomes()
    sig.refresh_from_db()
    assert sig.status == "tp1_hit"

    # A later call, with a further candle added, should progress from here.
    _candle(2, o=1.0516, h=1.0532, low=1.0515, c=1.0531)  # TP2 hit
    resolve_signal_outcomes()
    sig.refresh_from_db()
    assert sig.status == "tp2_hit"
    assert sig.resolved_at is not None
    assert sig.targets.get(target_index=2).reached is True


def test_a_live_signals_resolution_also_sets_virtual_outcome_for_consistency():
    sig = _make_signal()
    _target(sig, 1, 1.0515)
    _seed_spec()
    _candle(0, o=1.0500, h=1.0502, low=1.0499, c=1.0501)
    _candle(1, o=1.0501, h=1.0518, low=1.0500, c=1.0516)
    resolve_signal_outcomes()
    sig.refresh_from_db()
    assert sig.status == "tp1_hit"
    assert sig.virtual_outcome == "would_hit_tp"
    assert sig.resolved_at is not None


def test_a_replaced_signal_keeps_tracking_and_shows_would_have_hit_tp():
    # User's explicit acceptance test: a replaced/expired signal whose
    # grace window hasn't elapsed keeps being tracked exactly like a
    # live one, and "Would have hit TP" carries a real R and $ — status
    # itself stays "replaced" forever, never touched again.
    replaced_at = datetime.fromtimestamp(BASE_TS, tz=UTC) + timedelta(minutes=1)
    sig = _make_signal(status="replaced", replaced_at=replaced_at)
    _target(sig, 1, 1.0515)
    _seed_spec()
    _candle(0, o=1.0500, h=1.0502, low=1.0499, c=1.0501)  # triggers entry
    _candle(1, o=1.0501, h=1.0518, low=1.0500, c=1.0516)  # would hit TP1
    resolve_signal_outcomes(now=replaced_at + timedelta(minutes=5))
    sig.refresh_from_db()
    assert sig.status == "replaced"
    assert sig.virtual_outcome == "would_hit_tp"
    assert sig.result_r == pytest.approx(1.5, rel=0.05)
    assert sig.result_usd == pytest.approx((1.0515 - 1.0500) * 0.10 * 100000.0, rel=0.01)
    assert sig.resolved_at is None


def test_a_replaced_signal_keeps_tracking_and_shows_would_have_hit_sl():
    replaced_at = datetime.fromtimestamp(BASE_TS, tz=UTC) + timedelta(minutes=1)
    sig = _make_signal(status="replaced", replaced_at=replaced_at)
    _target(sig, 1, 1.0515)
    _candle(0, o=1.0500, h=1.0505, low=1.0498, c=1.0500)  # triggers entry
    _candle(1, o=1.0498, h=1.0499, low=1.0485, c=1.0488)  # would hit SL
    resolve_signal_outcomes(now=replaced_at + timedelta(minutes=5))
    sig.refresh_from_db()
    assert sig.status == "replaced"
    assert sig.virtual_outcome == "would_hit_sl"
    assert sig.result_r == pytest.approx(-1.0, rel=0.05)


def test_a_replaced_signal_past_its_grace_window_with_no_touch_is_neither_reached():
    replaced_at = datetime.fromtimestamp(BASE_TS, tz=UTC)
    sig = _make_signal(status="replaced", replaced_at=replaced_at)
    _target(sig, 1, 1.0515)
    _candle(0, o=1.0500, h=1.0502, low=1.0499, c=1.0501)  # triggers entry, no TP/SL touch
    set_setting("sig_post_lifecycle_tracking_hours", 1.0)
    later = replaced_at + timedelta(hours=2)
    resolve_signal_outcomes(now=later)
    sig.refresh_from_db()
    assert sig.status == "replaced"
    assert sig.virtual_outcome == "neither_reached"
    assert sig.entry_triggered_at is not None
    assert sig.result_r is None


def test_an_expired_signal_past_its_grace_window_with_no_entry_trigger_is_entry_never_reached():
    expired_at = datetime.fromtimestamp(BASE_TS, tz=UTC)
    sig = _make_signal(status="expired", expired_at=expired_at)
    _target(sig, 1, 1.0515)
    _candle(0, o=1.0700, h=1.0720, low=1.0695, c=1.0710)  # never revisits entry
    set_setting("sig_post_lifecycle_tracking_hours", 1.0)
    later = expired_at + timedelta(hours=2)
    resolve_signal_outcomes(now=later)
    sig.refresh_from_db()
    assert sig.status == "expired"
    assert sig.virtual_outcome == "entry_never_reached"
    assert sig.entry_triggered_at is None


def test_resolve_signal_outcomes_ignores_terminal_statuses():
    sig = _make_signal(status="cancelled")
    _target(sig, 1, 1.0515)
    _candle(0, o=1.0500, h=1.0502, low=1.0499, c=1.0501)
    count = resolve_signal_outcomes()
    assert count == 0
    sig.refresh_from_db()
    assert sig.status == "cancelled"


def test_resolve_signal_outcomes_never_touches_a_signal_with_a_real_trade():
    # Never-overwrite-signals feature: a taken signal is managed for
    # real by signals.trade_management — the candle simulator used to
    # race it, sometimes overwriting a real result with a simulated one.
    from journal.models import Trade

    trade = Trade.objects.create(
        symbol="EURUSDm", direction="buy", volume=0.10, open_price=1.0500, opened_at=timezone.now(), is_demo=True,
    )
    sig = _make_signal(status="entry_triggered", trade=trade, entry_triggered_at=timezone.now())
    _target(sig, 1, 1.0515)
    _candle(0, o=1.0500, h=1.0520, low=1.0499, c=1.0516)  # would otherwise close it tp1_hit
    count = resolve_signal_outcomes()
    assert count == 0
    sig.refresh_from_db()
    assert sig.status == "entry_triggered"
    assert sig.result_r is None


def test_resolve_signal_outcomes_never_touches_a_signal_with_a_working_limit_order():
    # Never-overwrite-signals feature, point 3: only a real fill may
    # move a signal backed by a not-yet-filled limit order.
    sig = _make_signal(status="active", order_pending=True)
    _target(sig, 1, 1.0515)
    _candle(0, o=1.0500, h=1.0502, low=1.0499, c=1.0501)  # would otherwise trigger entry
    count = resolve_signal_outcomes()
    assert count == 0
    sig.refresh_from_db()
    assert sig.status == "active"
    assert sig.entry_triggered_at is None


def test_events_are_logged_for_entry_trigger_and_target_hit():
    sig = _make_signal()
    _target(sig, 1, 1.0515)
    _seed_spec()
    _candle(0, o=1.0500, h=1.0502, low=1.0499, c=1.0501)
    _candle(1, o=1.0501, h=1.0518, low=1.0500, c=1.0516)
    resolve_signal_outcomes()
    event_types = set(SignalEvent.objects.filter(signal=sig).values_list("event_type", flat=True))
    assert "entry_triggered" in event_types
    assert "tp1_hit" in event_types


def test_entry_trigger_and_target_hit_notify_by_default():
    sig = _make_signal()
    _target(sig, 1, 1.0515)
    _seed_spec()
    _candle(0, o=1.0500, h=1.0502, low=1.0499, c=1.0501)
    _candle(1, o=1.0501, h=1.0518, low=1.0500, c=1.0516)
    resolve_signal_outcomes()
    assert NotificationEvent.objects.filter(kind="entry_triggered", symbol="EURUSDm").exists()
    assert NotificationEvent.objects.filter(kind="tp_hit", symbol="EURUSDm").exists()


def test_sl_hit_notification_respects_its_toggle():
    set_setting("sig_alert_sl_hit", False)
    sig = _make_signal()
    _target(sig, 1, 1.0515)
    _candle(0, o=1.0500, h=1.0502, low=1.0499, c=1.0501)
    _candle(1, o=1.0498, h=1.0499, low=1.0485, c=1.0488)
    resolve_signal_outcomes()
    sig.refresh_from_db()
    assert sig.status == "sl_hit"
    assert not NotificationEvent.objects.filter(kind="sl_hit").exists()
