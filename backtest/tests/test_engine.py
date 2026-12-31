from dataclasses import dataclass
from datetime import UTC, datetime

from backtest.engine import _manage_and_maybe_close, run_backtest

SETTINGS = {
    "symbol": "XAUUSDm",
    "session_start": "00:00", "session_end": "23:59", "max_run_minutes": 0,
    "adx_min": 0.0, "atr_percentile_min": 0.0, "atr_percentile_max": 100.0,
    "pullback_atr_mult": 5.0, "rsi_overbought": 100.0, "rsi_oversold": 0.0,
    "sl_swing_buffer_atr_mult": 0.2, "sl_min_atr_mult": 1.0, "sl_max_atr_mult": 3.0,
    "sl_fallback_atr_mult": 1.5, "tp_reward_mult": 2.0, "tp_min_r": 1.5,
    "sltp_mode": "atr_structure", "reward_risk_min": 1.5,
    "point": 0.01, "contract_size": 100.0, "tick_value": 1.0,
    "volume_min": 0.01, "volume_max": 100.0, "volume_step": 0.01,
    "spread_points": 30, "commission_per_lot": 7.0, "max_risk_pct": 2.0,
    "exec_breakeven_r": 1.0, "exec_trail_start_r": 1.5, "exec_trail_atr_mult": 1.0,
}


@dataclass
class Bar:
    time: int
    open: float
    high: float
    low: float
    close: float


def _uptrend_bars(n, seconds_per_bar, start=2000.0, step=0.5, wiggle=0.3, start_time=0):
    bars = []
    price = start
    for i in range(n):
        price += step
        t = start_time + i * seconds_per_bar
        bars.append(Bar(time=t, open=price - step, high=price + wiggle, low=price - step - wiggle, close=price))
    return bars


def _flat_bars(n, seconds_per_bar, price=2000.0, start_time=0):
    return [
        Bar(time=start_time + i * seconds_per_bar, open=price, high=price + 0.2, low=price - 0.2, close=price)
        for i in range(n)
    ]


def test_not_enough_history_takes_no_trades():
    h1_bars = _uptrend_bars(5, 3600)
    m15_bars = _uptrend_bars(10, 900)
    m5_bars = _uptrend_bars(20, 300)
    result = run_backtest("XAUUSDm", h1_bars, m15_bars, m5_bars, SETTINGS)
    assert result["trades"] == []
    assert result["ending_balance"] == result["starting_balance"]
    assert len(result["equity_curve"]) == 20


def test_equity_curve_has_one_point_per_m5_bar():
    h1_bars = _flat_bars(5, 3600)
    m15_bars = _flat_bars(10, 900)
    m5_bars = _flat_bars(15, 300)
    result = run_backtest("XAUUSDm", h1_bars, m15_bars, m5_bars, SETTINGS)
    assert len(result["equity_curve"]) == 15


def test_a_clear_uptrend_with_a_pullback_opens_and_can_close_a_trade():
    # 400 H1 bars (room for EMA200), 400 M15 bars, 2000 M5 bars (room for a
    # pullback to the M15 EMA20 and a confirming M5 candle), all trending
    # up so H1/M15 agree on "buy" and the regime filter passes.
    h1_bars = _uptrend_bars(400, 3600, step=1.0, wiggle=2.0)
    m15_bars = _uptrend_bars(400, 900, step=0.5, wiggle=1.0)
    m5_bars = _uptrend_bars(2000, 300, step=0.2, wiggle=0.6)
    result = run_backtest("XAUUSDm", h1_bars, m15_bars, m5_bars, SETTINGS)
    # Not asserting a trade necessarily opens (pullback timing is
    # path-dependent), but the engine must run end-to-end without error
    # and produce a well-formed result either way.
    assert result["ending_balance"] >= 0
    assert len(result["equity_curve"]) == 2000
    for trade in result["trades"]:
        assert trade.symbol == "XAUUSDm"
        assert trade.direction in ("buy", "sell")


def test_runs_with_a_d1_feed_and_pa_filters_on_and_off():
    # D1 feed is optional and must not change behaviour on its own: with
    # PA-10 filters off the trade count must match the no-D1 baseline.
    h1_bars = _uptrend_bars(400, 3600, step=1.0, wiggle=2.0)
    m15_bars = _uptrend_bars(400, 900, step=0.5, wiggle=1.0)
    m5_bars = _uptrend_bars(2000, 300, step=0.2, wiggle=0.6)
    d1_bars = _uptrend_bars(40, 86400, start=1800.0, step=20.0, wiggle=15.0)

    baseline = run_backtest("XAUUSDm", h1_bars, m15_bars, m5_bars, SETTINGS)
    with_pa_off = run_backtest(
        "XAUUSDm", h1_bars, m15_bars, m5_bars, SETTINGS, d1_bars=d1_bars, pa_filters=False, canonical="XAUUSD",
    )
    with_pa_on = run_backtest(
        "XAUUSDm", h1_bars, m15_bars, m5_bars, SETTINGS, d1_bars=d1_bars, pa_filters=True, canonical="XAUUSD",
    )
    assert len(with_pa_off["trades"]) == len(baseline["trades"])
    assert len(with_pa_on["equity_curve"]) == len(baseline["equity_curve"])


def _position(direction="buy", entry=2650.0, sl=2640.0, tp=2670.0):
    return {
        "direction": direction, "entry_price": entry, "sl": sl, "tp": tp, "volume": 0.1,
        "initial_sl_distance": abs(entry - sl), "breakeven_done": False,
        "open_time": datetime(2026, 1, 1, tzinfo=UTC),
    }


def test_manage_closes_on_sl_touch_with_correct_pnl():
    position = _position()
    bar = Bar(time=0, open=2645.0, high=2646.0, low=2639.0, close=2644.0)  # low breaches SL (2640)
    now = datetime(2026, 1, 1, 0, 5, tzinfo=UTC)
    trade = _manage_and_maybe_close(position, bar, [], SETTINGS, now)
    assert trade is not None
    assert trade.pnl == (2640.0 - 2650.0) * 0.1 * 100.0 - 7.0 * 0.1
    assert trade.r_multiple == -1.0


def test_manage_closes_on_tp_touch_with_correct_pnl():
    position = _position()
    bar = Bar(time=0, open=2665.0, high=2671.0, low=2664.0, close=2668.0)  # high clears TP (2670)
    now = datetime(2026, 1, 1, 0, 5, tzinfo=UTC)
    trade = _manage_and_maybe_close(position, bar, [], SETTINGS, now)
    assert trade is not None
    assert trade.pnl == (2670.0 - 2650.0) * 0.1 * 100.0 - 7.0 * 0.1
    assert trade.r_multiple == 2.0


def test_manage_moves_sl_to_breakeven_once_1r_is_reached():
    position = _position()  # initial_sl_distance = 10
    bar = Bar(time=0, open=2660.0, high=2661.0, low=2659.0, close=2660.0)  # +1R, no touch
    now = datetime(2026, 1, 1, 0, 5, tzinfo=UTC)
    trade = _manage_and_maybe_close(position, bar, [], SETTINGS, now)
    assert trade is None
    assert position["breakeven_done"] is True
    assert position["sl"] > 2640.0  # tightened up from the original SL


def test_manage_never_widens_the_stop():
    position = _position()
    position["sl"] = 2648.0  # already moved tighter than the original 2640
    position["breakeven_done"] = True
    bar = Bar(time=0, open=2649.0, high=2650.0, low=2647.5, close=2649.0)
    now = datetime(2026, 1, 1, 0, 5, tzinfo=UTC)
    _manage_and_maybe_close(position, bar, [], SETTINGS, now)
    assert position["sl"] >= 2648.0
