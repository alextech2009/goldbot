from contextlib import ExitStack
from datetime import UTC, datetime
from unittest.mock import patch

from mt5.client import Candle
from strategy import engine
from strategy.context import StrategyContext

WEDNESDAY_IN_SESSION = datetime(2026, 1, 7, 14, 30, tzinfo=UTC)
WEDNESDAY_BEFORE_SESSION = datetime(2026, 1, 7, 10, 0, tzinfo=UTC)
WEDNESDAY_PAST_MAX_RUN = datetime(2026, 1, 7, 16, 30, tzinfo=UTC)

FRIDAY_BEFORE_CLOSE = datetime(2026, 1, 2, 20, 0, tzinfo=UTC)
FRIDAY_AFTER_CLOSE = datetime(2026, 1, 2, 21, 30, tzinfo=UTC)
SATURDAY = datetime(2026, 1, 3, 12, 0, tzinfo=UTC)
SUNDAY_BEFORE_OPEN = datetime(2026, 1, 4, 20, 0, tzinfo=UTC)
SUNDAY_AFTER_OPEN = datetime(2026, 1, 4, 22, 0, tzinfo=UTC)


def _candle(close, high=None, low=None, open_=None, time=0):
    return Candle(
        time=time, open=close if open_ is None else open_,
        high=close + 0.5 if high is None else high,
        low=close - 0.5 if low is None else low,
        close=close, volume=1,
    )


def _trend_candles(n, start=100.0, step=1.0, time_start=0):
    # A slightly varying wick width keeps the ATR series from being
    # perfectly flat (which would make its own percentile rank degenerate
    # at 0% or 100%), while the strong directional move keeps ADX high.
    candles = []
    price = start
    for i in range(n):
        width = 1.0 + 0.5 * ((i % 7) / 7)
        candles.append(_candle(price, high=price + width / 2, low=price - width / 2, time=time_start + i))
        price += step
    return candles


def _choppy_candles(n, base=100.0, amplitude=0.5, time_start=0):
    candles = []
    for i in range(n):
        price = base + (amplitude if i % 2 == 0 else -amplitude)
        candles.append(_candle(price, time=time_start + i))
    return candles


DEFAULT_SETTINGS = {
    "session_start": "14:00", "session_end": "18:00", "max_run_minutes": 60,
    "adx_min": 20.0, "atr_percentile_min": 20.0, "atr_percentile_max": 90.0,
    "pullback_atr_mult": 0.3, "rsi_overbought": 75.0, "rsi_oversold": 25.0,
    "news_confidence_min_pct": 60.0, "spread_max_points": {"XAUUSDm": 50, "EURUSDm": 20},
}


def make_ctx(**overrides):
    base = {
        "symbol": "XAUUSDm", "now": WEDNESDAY_IN_SESSION, "bid": 2650.0, "ask": 2650.3, "spread_points": 10.0, "point": 0.01,
        "h1_candles": [], "m15_candles": [], "m5_candles": [],
        "news_blackout_active": False, "news_bias": None, "news_confidence_pct": None,
        "settings": dict(DEFAULT_SETTINGS),
    }
    base.update(overrides)
    return StrategyContext(**base)


# --- check_strat_00_market_hours: real weekend/24-7 detection -------------

def test_market_hours_passes_on_a_weekday_for_forex():
    assert engine.check_strat_00_market_hours(make_ctx(now=FRIDAY_BEFORE_CLOSE))[0]


def test_market_hours_fails_after_the_friday_close_for_forex():
    ctx = make_ctx(now=FRIDAY_AFTER_CLOSE)
    assert not engine.check_strat_00_market_hours(ctx)[0]


def test_market_hours_fails_on_saturday_for_forex():
    ctx = make_ctx(now=SATURDAY)
    assert not engine.check_strat_00_market_hours(ctx)[0]


def test_market_hours_fails_before_the_sunday_open_for_forex():
    ctx = make_ctx(now=SUNDAY_BEFORE_OPEN)
    assert not engine.check_strat_00_market_hours(ctx)[0]


def test_market_hours_passes_after_the_sunday_open_for_forex():
    assert engine.check_strat_00_market_hours(make_ctx(now=SUNDAY_AFTER_OPEN))[0]


def test_market_hours_passes_for_gold_on_saturday_is_still_false():
    ctx = make_ctx(symbol="XAUUSDm", now=SATURDAY)
    assert not engine.check_strat_00_market_hours(ctx)[0]


def test_market_hours_passes_for_btc_on_saturday_by_default():
    ctx = make_ctx(symbol="BTCUSDm", now=SATURDAY)
    assert engine.check_strat_00_market_hours(ctx)[0]


def test_market_hours_fails_for_btc_on_saturday_when_weekend_toggle_is_off():
    settings = dict(DEFAULT_SETTINGS, allow_btc_weekend_trading=False)
    ctx = make_ctx(symbol="BTCUSDm", now=SATURDAY, settings=settings)
    assert not engine.check_strat_00_market_hours(ctx)[0]


def test_market_hours_session_override_bypasses_the_weekend_check():
    settings = dict(DEFAULT_SETTINGS, ignore_session_window=True)
    ctx = make_ctx(now=SATURDAY, settings=settings)
    assert engine.check_strat_00_market_hours(ctx)[0]


def test_evaluate_signal_rejects_a_weekend_forex_trade():
    ctx = make_ctx(now=SATURDAY)
    result = engine.evaluate_signal(ctx)
    assert not result.took_trade
    assert "weekend" in result.reason.lower()


# --- FR-STRAT-01: session filter -------------------------------------------

def test_strat_01_passes_within_session():
    assert engine.check_strat_01_session_filter(make_ctx())[0]


def test_strat_01_fails_outside_session():
    ctx = make_ctx(now=WEDNESDAY_BEFORE_SESSION)
    assert not engine.check_strat_01_session_filter(ctx)[0]


def test_strat_01_fails_past_max_run_time():
    ctx = make_ctx(now=WEDNESDAY_PAST_MAX_RUN)
    assert not engine.check_strat_01_session_filter(ctx)[0]


def test_strat_01_override_passes_outside_session():
    ctx = make_ctx(now=WEDNESDAY_BEFORE_SESSION, settings={**DEFAULT_SETTINGS, "ignore_session_window": True})
    assert engine.check_strat_01_session_filter(ctx)[0]


def test_strat_01_override_passes_past_max_run_time():
    ctx = make_ctx(now=WEDNESDAY_PAST_MAX_RUN, settings={**DEFAULT_SETTINGS, "ignore_session_window": True})
    assert engine.check_strat_01_session_filter(ctx)[0]


def test_strat_01_override_off_still_enforces_the_window():
    ctx = make_ctx(now=WEDNESDAY_BEFORE_SESSION, settings={**DEFAULT_SETTINGS, "ignore_session_window": False})
    assert not engine.check_strat_01_session_filter(ctx)[0]


# --- FR-STRAT-02: news blackout (stubbed) -----------------------------------

def test_strat_02_passes_with_no_blackout():
    assert engine.check_strat_02_news_blackout(make_ctx())[0]


def test_strat_02_fails_during_blackout():
    ctx = make_ctx(news_blackout_active=True)
    assert not engine.check_strat_02_news_blackout(ctx)[0]


# --- FR-STRAT-03: market regime filter --------------------------------------

def test_strat_03_passes_for_a_clean_trend():
    ctx = make_ctx(m15_candles=_trend_candles(60))
    passed, reason, data = engine.check_strat_03_regime_filter(ctx)
    assert passed, reason
    assert data["adx"] >= 20.0


def test_strat_03_fails_for_a_choppy_range():
    ctx = make_ctx(m15_candles=_choppy_candles(60))
    assert not engine.check_strat_03_regime_filter(ctx)[0]


def test_strat_03_fails_with_insufficient_history():
    ctx = make_ctx(m15_candles=_trend_candles(5))
    assert not engine.check_strat_03_regime_filter(ctx)[0]


def test_strat_03_fails_when_atr_percentile_is_extreme():
    candles = _trend_candles(59)
    last = candles[-1]
    spike = Candle(time=last.time + 1, open=last.close, high=last.close + 15.0, low=last.close - 15.0,
                    close=last.close + 1.0, volume=1)
    ctx = make_ctx(m15_candles=candles + [spike])
    passed, reason, data = engine.check_strat_03_regime_filter(ctx)
    assert not passed
    assert "percentile" in reason.lower()
    # screenshot-fixes item 8: a correct ordinal suffix ("2nd", not "2th").
    from core.formatting import ordinal
    assert f"{ordinal(round(data['atr_percentile']))} percentile" in reason


# --- FR-STRAT-04: multi-timeframe trend agreement ---------------------------

def test_strat_04_passes_when_both_timeframes_agree_uptrend():
    ctx = make_ctx(h1_candles=_trend_candles(250), m15_candles=_trend_candles(60))
    passed, reason, data = engine.check_strat_04_trend_agreement(ctx)
    assert passed, reason
    assert data["direction"] == "buy"


def test_strat_04_passes_when_both_timeframes_agree_downtrend():
    ctx = make_ctx(
        h1_candles=_trend_candles(250, start=300.0, step=-1.0),
        m15_candles=_trend_candles(60, start=300.0, step=-1.0),
    )
    passed, reason, data = engine.check_strat_04_trend_agreement(ctx)
    assert passed, reason
    assert data["direction"] == "sell"


def test_strat_04_fails_when_timeframes_disagree():
    ctx = make_ctx(
        h1_candles=_trend_candles(250, start=100.0, step=1.0),       # H1 uptrend
        m15_candles=_trend_candles(60, start=300.0, step=-1.0),      # M15 downtrend
    )
    assert not engine.check_strat_04_trend_agreement(ctx)[0]


def test_strat_04_fails_with_insufficient_history():
    ctx = make_ctx(h1_candles=_trend_candles(10), m15_candles=_trend_candles(10))
    assert not engine.check_strat_04_trend_agreement(ctx)[0]


def test_strat_04_fails_when_h1_is_flat():
    flat_h1 = [_candle(100.0, time=i) for i in range(250)]  # ema50 == ema200, no clear direction
    ctx = make_ctx(h1_candles=flat_h1, m15_candles=_trend_candles(60))
    assert not engine.check_strat_04_trend_agreement(ctx)[0]


# --- screenshot-fixes round item 10: pick_best_direction ("Best side") -----

def test_pick_best_direction_uses_trend_agreement_when_no_ai_bias():
    ctx = make_ctx(h1_candles=_trend_candles(250, start=300.0, step=-1.0), m15_candles=_trend_candles(60, start=300.0, step=-1.0))
    assert engine.pick_best_direction(ctx) == "sell"


def test_pick_best_direction_prefers_ai_bias_over_trend():
    ctx = make_ctx(
        h1_candles=_trend_candles(250), m15_candles=_trend_candles(60),  # trend agrees on "buy"
        news_bias="sell",
    )
    assert engine.pick_best_direction(ctx) == "sell"


def test_pick_best_direction_is_none_without_trend_agreement_or_ai_bias():
    ctx = make_ctx(
        h1_candles=_trend_candles(250, start=100.0, step=1.0),
        m15_candles=_trend_candles(60, start=300.0, step=-1.0),
    )
    assert engine.pick_best_direction(ctx) is None


# --- recent momentum filter: optional, off by default -----------------------

def test_recent_momentum_is_off_by_default_even_with_a_sharp_reversal():
    candles = _trend_candles(20)  # uptrend
    candles[-1] = _candle(candles[-3].close - 50, time=candles[-1].time)
    ctx = make_ctx(m5_candles=candles)
    passed, reason, _ = engine.check_strat_recent_momentum(ctx, "buy")
    assert passed
    assert "off" in reason.lower()


def test_recent_momentum_blocks_a_buy_after_a_sharp_reversal_down():
    candles = _trend_candles(20)
    candles[-1] = _candle(candles[-3].close - 50, time=candles[-1].time)
    ctx = make_ctx(
        m5_candles=candles,
        settings={**DEFAULT_SETTINGS, "recent_momentum_check_enabled": True, "recent_momentum_atr_mult": 0.5},
    )
    passed, reason, _ = engine.check_strat_recent_momentum(ctx, "buy")
    assert not passed
    assert "against this buy" in reason.lower()


def test_recent_momentum_blocks_a_sell_after_a_sharp_reversal_up():
    candles = _trend_candles(20, start=300.0, step=-1.0)  # downtrend
    candles[-1] = _candle(candles[-3].close + 50, time=candles[-1].time)
    ctx = make_ctx(
        m5_candles=candles,
        settings={**DEFAULT_SETTINGS, "recent_momentum_check_enabled": True, "recent_momentum_atr_mult": 0.5},
    )
    passed, reason, _ = engine.check_strat_recent_momentum(ctx, "sell")
    assert not passed
    assert "against this sell" in reason.lower()


def test_recent_momentum_passes_when_recent_move_agrees_with_direction():
    candles = _trend_candles(20)  # uptrend, recent move also up
    ctx = make_ctx(
        m5_candles=candles,
        settings={**DEFAULT_SETTINGS, "recent_momentum_check_enabled": True, "recent_momentum_atr_mult": 0.5},
    )
    assert engine.check_strat_recent_momentum(ctx, "buy")[0]


def test_recent_momentum_fails_with_too_few_m5_candles():
    ctx = make_ctx(
        m5_candles=_trend_candles(2),
        settings={**DEFAULT_SETTINGS, "recent_momentum_check_enabled": True},
    )
    assert not engine.check_strat_recent_momentum(ctx, "buy")[0]


def test_recent_momentum_skips_when_atr_is_zero():
    flat = [_candle(100.0, high=100.0, low=100.0, time=i) for i in range(20)]
    ctx = make_ctx(
        m5_candles=flat,
        settings={**DEFAULT_SETTINGS, "recent_momentum_check_enabled": True},
    )
    passed, reason, _ = engine.check_strat_recent_momentum(ctx, "buy")
    assert passed
    assert "skipped" in reason.lower()


# --- STRAT-JPY-01: USD/JPY intervention-risk pause --------------------------

JPY_INTERVENTION_SETTINGS = {"jpy_intervention_atr_mult": 2.0, "jpy_intervention_pause_hours": 2.0}


def _m15_bars(*moves, base=150.0, time_start=0):
    """One bar per (open, close) pair in `moves`, each a (delta_open,
    delta_close) offset from `base` so the bar's own close-open move is
    exactly what the test wants, independent of _trend_candles' open==close
    convention.
    """
    bars = []
    for i, (open_, close) in enumerate(moves):
        bars.append(_candle(close + base, open_=open_ + base, time=time_start + i))
    return bars


def test_jpy_intervention_detects_a_sharp_move_against_an_uptrend():
    h1_candles = _trend_candles(250, start=100.0, step=1.0)  # H1 uptrend
    m15_candles = _m15_bars(*([(0, 0)] * 7 + [(0, -10.0)]))  # last bar: sharp drop
    spike = engine.detect_jpy_intervention_move(h1_candles, m15_candles, JPY_INTERVENTION_SETTINGS)
    assert spike is not None


def test_jpy_intervention_ignores_a_small_move():
    h1_candles = _trend_candles(250, start=100.0, step=1.0)
    m15_candles = _m15_bars(*([(0, 0)] * 7 + [(0, -0.3)]))  # well under 2x ATR(H1)
    assert engine.detect_jpy_intervention_move(h1_candles, m15_candles, JPY_INTERVENTION_SETTINGS) is None


def test_jpy_intervention_ignores_a_sharp_move_with_the_trend():
    h1_candles = _trend_candles(250, start=100.0, step=1.0)  # H1 uptrend
    m15_candles = _m15_bars(*([(0, 0)] * 7 + [(0, 10.0)]))  # sharp rise, same direction as trend
    assert engine.detect_jpy_intervention_move(h1_candles, m15_candles, JPY_INTERVENTION_SETTINGS) is None


def test_jpy_intervention_ignores_a_flat_h1_trend():
    flat_h1 = [_candle(100.0, time=i) for i in range(250)]
    m15_candles = _m15_bars(*([(0, 0)] * 7 + [(0, -10.0)]))
    assert engine.detect_jpy_intervention_move(flat_h1, m15_candles, JPY_INTERVENTION_SETTINGS) is None


def test_jpy_intervention_spike_rolls_out_of_the_pause_window():
    h1_candles = _trend_candles(250, start=100.0, step=1.0)
    # 9 bars total; the spike is the oldest one, outside the last 8
    # (2 hours x 4 M15 bars/hour) the pause window actually scans.
    m15_candles = _m15_bars(*([(0, -10.0)] + [(0, 0)] * 8))
    assert engine.detect_jpy_intervention_move(h1_candles, m15_candles, JPY_INTERVENTION_SETTINGS) is None


def test_strat_jpy_intervention_pause_fails_on_a_spike():
    h1_candles = _trend_candles(250, start=100.0, step=1.0)
    m15_candles = _m15_bars(*([(0, 0)] * 7 + [(0, -10.0)]))
    settings = dict(DEFAULT_SETTINGS, **JPY_INTERVENTION_SETTINGS)
    ctx = make_ctx(symbol="USDJPYm", h1_candles=h1_candles, m15_candles=m15_candles, settings=settings)
    assert not engine.check_strat_jpy_intervention_pause(ctx)[0]


def test_strat_jpy_intervention_pause_passes_without_a_spike():
    h1_candles = _trend_candles(250, start=100.0, step=1.0)
    m15_candles = _m15_bars(*([(0, 0)] * 8))
    settings = dict(DEFAULT_SETTINGS, **JPY_INTERVENTION_SETTINGS)
    ctx = make_ctx(symbol="USDJPYm", h1_candles=h1_candles, m15_candles=m15_candles, settings=settings)
    assert engine.check_strat_jpy_intervention_pause(ctx)[0]


def test_strat_jpy_intervention_pause_does_not_apply_to_other_symbols():
    settings = dict(DEFAULT_SETTINGS, **JPY_INTERVENTION_SETTINGS)
    ctx = make_ctx(symbol="EURUSDm", settings=settings)
    assert engine.check_strat_jpy_intervention_pause(ctx)[0]


# --- FR-STRAT-05: news/AI agreement -----------------------------------------

def test_strat_05_auto_passes_with_no_news_bias():
    assert engine.check_strat_05_news_agreement(make_ctx(), "buy")[0]


def test_strat_05_fails_when_bias_disagrees():
    ctx = make_ctx(news_bias="sell")
    assert not engine.check_strat_05_news_agreement(ctx, "buy")[0]


def test_strat_05_fails_when_confidence_too_low():
    ctx = make_ctx(news_bias="buy", news_confidence_pct=40.0)
    assert not engine.check_strat_05_news_agreement(ctx, "buy")[0]


def test_strat_05_passes_when_bias_agrees_with_enough_confidence():
    ctx = make_ctx(news_bias="buy", news_confidence_pct=80.0)
    assert engine.check_strat_05_news_agreement(ctx, "buy")[0]


# --- FR-STRAT-06: entry trigger ----------------------------------------------

def _pullback_m15_candles():
    # Rises for a while, then pulls back over several bars to land close to
    # the M15 EMA20 with RSI cooled off from its earlier high — a genuine
    # pullback, not just a single-bar wiggle.
    closes = [100.0 + i * 0.5 for i in range(12)]
    top = closes[-1]
    closes += [top - i * 0.3 for i in range(1, 9)]
    return [_candle(c, time=i) for i, c in enumerate(closes)]


def test_strat_06_fails_with_insufficient_history():
    ctx = make_ctx(m15_candles=_trend_candles(5))
    assert not engine.check_strat_06_entry_trigger(ctx, "buy")[0]


def test_strat_06_fails_when_rsi_overbought_for_a_buy():
    ctx = make_ctx(m15_candles=_trend_candles(30, start=100.0, step=2.0))
    passed, reason, _ = engine.check_strat_06_entry_trigger(ctx, "buy")
    assert not passed
    assert "overbought" in reason.lower()


def test_strat_06_fails_when_rsi_oversold_for_a_sell():
    ctx = make_ctx(m15_candles=_trend_candles(30, start=200.0, step=-2.0))
    passed, reason, _ = engine.check_strat_06_entry_trigger(ctx, "sell")
    assert not passed
    assert "oversold" in reason.lower()


def test_strat_06_fails_when_price_hasnt_pulled_back():
    # An uptrend with a small two-steps-forward-one-back wobble: it keeps
    # RSI moderate (not overbought) while price stays well clear of the
    # EMA20 — i.e. genuinely no pullback, as opposed to an extreme RSI.
    closes = [100.0]
    for i in range(1, 30):
        closes.append(closes[-1] - 0.3 if i % 2 == 0 else closes[-1] + 0.5)
    candles = [_candle(c, time=i) for i, c in enumerate(closes)]
    ctx = make_ctx(m15_candles=candles, m5_candles=[_candle(101.0, open_=100.0)])
    passed, reason, _ = engine.check_strat_06_entry_trigger(ctx, "buy")
    assert not passed
    assert "pulled back" in reason.lower()


def test_strat_06_fails_without_an_m5_confirmation_candle():
    ctx = make_ctx(m15_candles=_pullback_m15_candles(), m5_candles=[])
    assert not engine.check_strat_06_entry_trigger(ctx, "buy")[0]


def test_strat_06_fails_when_m5_hasnt_confirmed_yet():
    ctx = make_ctx(
        m15_candles=_pullback_m15_candles(),
        m5_candles=[_candle(100.0, open_=101.0)],  # closed down, not back up
    )
    assert not engine.check_strat_06_entry_trigger(ctx, "buy")[0]


def test_strat_06_passes_on_a_confirmed_pullback():
    ctx = make_ctx(
        m15_candles=_pullback_m15_candles(),
        m5_candles=[_candle(101.0, open_=100.0)],  # closed up, confirms the buy
    )
    assert engine.check_strat_06_entry_trigger(ctx, "buy")[0]


def test_strat_06_always_reports_the_m15_ema20_pullback_level():
    # screenshot-fixes round item 4: the "Limit price" pre-fill needs this
    # regardless of which branch the check actually returns from.
    from marketdata.indicators import ema

    candles = _pullback_m15_candles()
    expected = ema(candles, 20)
    _passed, _reason, data = engine.check_strat_06_entry_trigger(
        make_ctx(m15_candles=candles, m5_candles=[_candle(101.0, open_=100.0)]), "buy",
    )
    assert data["m15_ema20"] == expected


# --- FR-STRAT-07: spread filter ----------------------------------------------

def test_strat_07_passes_within_limit():
    assert engine.check_strat_07_spread_filter(make_ctx())[0]


def test_strat_07_fails_over_limit():
    ctx = make_ctx(spread_points=100.0)
    assert not engine.check_strat_07_spread_filter(ctx)[0]


def test_strat_07_passes_when_symbol_has_no_configured_limit():
    ctx = make_ctx(symbol="GBPUSDm", spread_points=1000.0)
    assert engine.check_strat_07_spread_filter(ctx)[0]


# --- evaluate_signal() orchestration -----------------------------------------

def test_evaluate_signal_stops_at_the_first_failing_layer():
    ctx = make_ctx(now=WEDNESDAY_BEFORE_SESSION)
    result = engine.evaluate_signal(ctx)
    assert result.direction is None
    assert "session" in result.reason.lower()


def test_evaluate_signal_no_trade_has_no_price_levels():
    ctx = make_ctx(now=WEDNESDAY_BEFORE_SESSION)
    result = engine.evaluate_signal(ctx)
    assert result.entry_price is None
    assert result.sl_price is None
    assert not result.took_trade


def test_evaluate_signal_returns_a_full_trade_when_every_layer_agrees():
    with (
        patch.object(engine, "check_strat_01_session_filter", return_value=(True, "ok", {})),
        patch.object(engine, "check_strat_02_news_blackout", return_value=(True, "ok", {})),
        patch.object(engine, "check_strat_03_regime_filter", return_value=(True, "ok", {})),
        patch.object(engine, "check_strat_04_trend_agreement", return_value=(True, "ok", {"direction": "buy"})),
        patch.object(engine, "check_strat_05_news_agreement", return_value=(True, "ok", {})),
        patch.object(engine, "check_strat_06_entry_trigger", return_value=(True, "ok", {})),
        patch.object(engine, "check_strat_07_spread_filter", return_value=(True, "ok", {})),
    ):
        ctx = make_ctx(m15_candles=_pullback_m15_candles())
        result = engine.evaluate_signal(ctx)

    assert result.direction == "buy"
    assert result.entry_price == ctx.ask
    assert result.sl_price is not None
    assert result.tp_price is not None
    assert result.took_trade


def _patched_early_layers():
    return (
        patch.object(engine, "check_strat_01_session_filter", return_value=(True, "ok", {})),
        patch.object(engine, "check_strat_02_news_blackout", return_value=(True, "ok", {})),
        patch.object(engine, "check_strat_03_regime_filter", return_value=(True, "ok", {})),
    )


def test_evaluate_signal_stops_at_trend_disagreement():
    p1, p2, p3 = _patched_early_layers()
    with p1, p2, p3, patch.object(engine, "check_strat_04_trend_agreement", return_value=(False, "no trend agreement", {})):
        result = engine.evaluate_signal(make_ctx())
    assert result.direction is None
    assert result.reason == "no trend agreement"
    assert result.candidate_direction is None  # no side ever agreed on a direction


def test_evaluate_signal_stops_at_recent_momentum():
    p1, p2, p3 = _patched_early_layers()
    with (
        p1, p2, p3,
        patch.object(engine, "check_strat_04_trend_agreement", return_value=(True, "ok", {"direction": "buy"})),
        patch.object(engine, "check_strat_recent_momentum", return_value=(False, "sharp reversal", {})),
    ):
        result = engine.evaluate_signal(make_ctx())
    assert result.direction is None
    assert result.reason == "sharp reversal"
    assert result.candidate_direction == "buy"  # a real direction was agreed, just blocked here


def test_evaluate_signal_stops_at_news_disagreement():
    p1, p2, p3 = _patched_early_layers()
    with (
        p1, p2, p3,
        patch.object(engine, "check_strat_04_trend_agreement", return_value=(True, "ok", {"direction": "buy"})),
        patch.object(engine, "check_strat_recent_momentum", return_value=(True, "ok", {})),
        patch.object(engine, "check_strat_05_news_agreement", return_value=(False, "no news agreement", {})),
    ):
        result = engine.evaluate_signal(make_ctx())
    assert result.direction is None
    assert result.reason == "no news agreement"
    assert result.candidate_direction == "buy"


def test_evaluate_signal_stops_at_entry_trigger():
    p1, p2, p3 = _patched_early_layers()
    with (
        p1, p2, p3,
        patch.object(engine, "check_strat_04_trend_agreement", return_value=(True, "ok", {"direction": "buy"})),
        patch.object(engine, "check_strat_05_news_agreement", return_value=(True, "ok", {})),
        patch.object(engine, "check_strat_06_entry_trigger", return_value=(False, "no entry trigger", {})),
    ):
        result = engine.evaluate_signal(make_ctx())
    assert result.direction is None
    assert result.reason == "no entry trigger"
    assert result.candidate_direction == "buy"


def test_evaluate_signal_stops_at_spread_filter():
    p1, p2, p3 = _patched_early_layers()
    with (
        p1, p2, p3,
        patch.object(engine, "check_strat_04_trend_agreement", return_value=(True, "ok", {"direction": "buy"})),
        patch.object(engine, "check_strat_05_news_agreement", return_value=(True, "ok", {})),
        patch.object(engine, "check_strat_06_entry_trigger", return_value=(True, "ok", {})),
        patch.object(engine, "check_strat_07_spread_filter", return_value=(False, "spread too wide", {})),
    ):
        result = engine.evaluate_signal(make_ctx())
    assert result.direction is None
    assert result.reason == "spread too wide"
    assert result.candidate_direction == "buy"


def test_evaluate_signal_no_trade_when_sl_tp_cannot_be_sized():
    with (
        patch.object(engine, "check_strat_01_session_filter", return_value=(True, "ok", {})),
        patch.object(engine, "check_strat_02_news_blackout", return_value=(True, "ok", {})),
        patch.object(engine, "check_strat_03_regime_filter", return_value=(True, "ok", {})),
        patch.object(engine, "check_strat_04_trend_agreement", return_value=(True, "ok", {"direction": "buy"})),
        patch.object(engine, "check_strat_05_news_agreement", return_value=(True, "ok", {})),
        patch.object(engine, "check_strat_06_entry_trigger", return_value=(True, "ok", {})),
        patch.object(engine, "check_strat_07_spread_filter", return_value=(True, "ok", {})),
    ):
        ctx = make_ctx(m15_candles=[])  # no candle history at all -> ATR unavailable
        result = engine.evaluate_signal(ctx)

    assert result.direction is None
    assert not result.took_trade
    assert result.candidate_direction == "buy"


# --- PA-10/PA-13: price-action filters wired into evaluate_signal ----------

def test_evaluate_signal_blocked_by_a_pa_direction_filter():
    with (
        patch.object(engine, "check_strat_01_session_filter", return_value=(True, "ok", {})),
        patch.object(engine, "check_strat_02_news_blackout", return_value=(True, "ok", {})),
        patch.object(engine, "check_strat_03_regime_filter", return_value=(True, "ok", {})),
        patch.object(engine, "check_strat_04_trend_agreement", return_value=(True, "ok", {"direction": "sell"})),
    ):
        ctx = make_ctx(pa={"day": {"available": True, "yesterday": {"label": "strong_bull"}}, "levels": {}})
        result = engine.evaluate_signal(ctx)

    assert result.direction is None
    assert result.pa_context["filter_blocked"] == "strong_day"
    assert result.pa_context["prev_day_type"] == "strong_bull"
    assert result.candidate_direction == "sell"


def test_evaluate_signal_records_pa_context_on_a_full_trade():
    with (
        patch.object(engine, "check_strat_01_session_filter", return_value=(True, "ok", {})),
        patch.object(engine, "check_strat_02_news_blackout", return_value=(True, "ok", {})),
        patch.object(engine, "check_strat_03_regime_filter", return_value=(True, "ok", {})),
        patch.object(engine, "check_strat_04_trend_agreement", return_value=(True, "ok", {"direction": "buy"})),
        patch.object(engine, "check_strat_05_news_agreement", return_value=(True, "ok", {})),
        patch.object(engine, "check_strat_06_entry_trigger", return_value=(True, "ok", {})),
        patch.object(engine, "check_strat_07_spread_filter", return_value=(True, "ok", {})),
    ):
        ctx = make_ctx(
            m15_candles=_pullback_m15_candles(),
            pa={"day": {"available": True, "yesterday": {"label": "normal"}}, "levels": {}},
        )
        result = engine.evaluate_signal(ctx)

    assert result.took_trade
    assert result.pa_context["prev_day_type"] == "normal"
    assert result.pa_context["filter_blocked"] is None


def test_evaluate_signal_skips_when_sluggish_target_is_too_close():
    with (
        patch.object(engine, "check_strat_01_session_filter", return_value=(True, "ok", {})),
        patch.object(engine, "check_strat_02_news_blackout", return_value=(True, "ok", {})),
        patch.object(engine, "check_strat_03_regime_filter", return_value=(True, "ok", {})),
        patch.object(engine, "check_strat_04_trend_agreement", return_value=(True, "ok", {"direction": "buy"})),
        patch.object(engine, "check_strat_05_news_agreement", return_value=(True, "ok", {})),
        patch.object(engine, "check_strat_06_entry_trigger", return_value=(True, "ok", {})),
        patch.object(engine, "check_strat_07_spread_filter", return_value=(True, "ok", {})),
    ):
        m15 = _pullback_m15_candles()
        ctx = make_ctx(
            m15_candles=m15,
            pa={
                "day": {"available": True, "yesterday": {"label": "sluggish"}},
                "levels": {"y_high": 2650.31},  # just barely ahead of the 2650.3 ask, far below 1.5R
            },
        )
        result = engine.evaluate_signal(ctx)

    assert result.direction is None
    assert result.pa_context["filter_blocked"] == "sluggish_day"


# --- _trend_agreement_for_direction: explicit-side trend check -------------

def test_trend_agreement_for_direction_passes_for_the_agreed_side():
    ctx = make_ctx(h1_candles=_trend_candles(250), m15_candles=_trend_candles(60))
    passed, reason, data = engine._trend_agreement_for_direction(ctx, "buy")
    assert passed, reason
    assert data["h1_direction"] == "buy"


def test_trend_agreement_for_direction_fails_for_the_opposite_side():
    ctx = make_ctx(h1_candles=_trend_candles(250), m15_candles=_trend_candles(60))
    passed, reason, _data = engine._trend_agreement_for_direction(ctx, "sell")
    assert not passed
    assert "buy" in reason and "sell" in reason


def test_trend_agreement_for_direction_fails_both_sides_when_trend_disagrees():
    ctx = make_ctx(
        h1_candles=_trend_candles(250, start=300.0, step=-1.0),  # H1 downtrend
        m15_candles=_trend_candles(60, start=100.0, step=1.0),  # M15 uptrend
    )
    buy_passed, _r1, _d1 = engine._trend_agreement_for_direction(ctx, "buy")
    sell_passed, _r2, _d2 = engine._trend_agreement_for_direction(ctx, "sell")
    assert not buy_passed
    assert not sell_passed


def test_trend_agreement_for_direction_fails_with_insufficient_history():
    ctx = make_ctx(h1_candles=_trend_candles(10), m15_candles=_trend_candles(10))
    passed, reason, _data = engine._trend_agreement_for_direction(ctx, "buy")
    assert not passed
    assert "not enough" in reason.lower()


# --- evaluate_direction_verbose: every check runs, nothing short-circuits --

def _all_checks_passing_patches():
    return (
        patch.object(engine, "check_strat_00_market_hours", return_value=(True, "ok", {})),
        patch.object(engine, "check_strat_jpy_intervention_pause", return_value=(True, "ok", {})),
        patch.object(engine, "check_strat_01_session_filter", return_value=(True, "ok", {})),
        patch.object(engine, "check_strat_02_news_blackout", return_value=(True, "ok", {})),
        patch.object(engine, "check_strat_03_regime_filter", return_value=(True, "ok", {})),
        patch.object(engine, "_trend_agreement_for_direction", return_value=(True, "ok", {"h1_direction": "buy"})),
        patch.object(engine, "check_strat_recent_momentum", return_value=(True, "ok", {})),
        patch.object(engine, "check_strat_05_news_agreement", return_value=(True, "ok", {})),
        patch.object(engine, "check_strat_06_entry_trigger", return_value=(True, "ok", {})),
        patch.object(engine, "check_strat_07_spread_filter", return_value=(True, "ok", {})),
    )


def test_evaluate_direction_verbose_runs_every_check_even_after_a_failure():
    patches = _all_checks_passing_patches()
    with (
        patches[0], patches[1],
        patch.object(engine, "check_strat_01_session_filter", return_value=(False, "outside session", {})),
        patches[3], patches[4], patches[5], patches[6], patches[7], patches[8], patches[9],
    ):
        ctx = make_ctx(m15_candles=_pullback_m15_candles())
        results = engine.evaluate_direction_verbose(ctx, "buy")

    by_id = {r.rule_id: r for r in results}
    assert not by_id["STRAT-01"].passed
    # Every later check still ran and passed — no short-circuit.
    assert by_id["STRAT-07"].passed
    assert by_id["STRAT-06"].passed
    assert "STRAT-RR" in by_id


def test_evaluate_direction_verbose_includes_a_reward_risk_item():
    with ExitStack() as stack:
        for p in _all_checks_passing_patches():
            stack.enter_context(p)
        ctx = make_ctx(m15_candles=_pullback_m15_candles())
        results = engine.evaluate_direction_verbose(ctx, "buy")
    rr = next(r for r in results if r.rule_id == "STRAT-RR")
    assert rr.passed
    assert rr.data["r_multiple"] >= rr.data["min_r"]


def test_evaluate_direction_verbose_reward_risk_fails_below_the_minimum():
    with ExitStack() as stack:
        for p in _all_checks_passing_patches():
            stack.enter_context(p)
        ctx = make_ctx(
            m15_candles=_pullback_m15_candles(),
            settings={**DEFAULT_SETTINGS, "tp_reward_mult": 1.0, "tp_min_r": 1.5},
        )
        results = engine.evaluate_direction_verbose(ctx, "buy")
    rr = next(r for r in results if r.rule_id == "STRAT-RR")
    assert not rr.passed


def test_evaluate_direction_verbose_reward_risk_fails_without_enough_atr_history():
    with ExitStack() as stack:
        for p in _all_checks_passing_patches():
            stack.enter_context(p)
        ctx = make_ctx(m15_candles=[])
        results = engine.evaluate_direction_verbose(ctx, "buy")
    rr = next(r for r in results if r.rule_id == "STRAT-RR")
    assert not rr.passed
    assert "stop loss" in rr.reason.lower()


# --- screenshot-fixes round item 5: hide checks irrelevant to the symbol --

def test_evaluate_direction_verbose_hides_the_jpy_check_for_other_symbols():
    with ExitStack() as stack:
        for p in _all_checks_passing_patches():
            stack.enter_context(p)
        ctx = make_ctx(symbol="XAUUSDm", m15_candles=_pullback_m15_candles())
        results = engine.evaluate_direction_verbose(ctx, "buy")
    assert "STRAT-JPY" not in {r.rule_id for r in results}


def test_evaluate_direction_verbose_shows_the_jpy_check_for_usdjpy():
    with ExitStack() as stack:
        for p in _all_checks_passing_patches():
            stack.enter_context(p)
        ctx = make_ctx(symbol="USDJPYm", m15_candles=_pullback_m15_candles())
        results = engine.evaluate_direction_verbose(ctx, "buy")
    assert "STRAT-JPY" in {r.rule_id for r in results}


def test_evaluate_direction_verbose_relabels_market_hours_for_btc():
    with ExitStack() as stack:
        for p in _all_checks_passing_patches():
            stack.enter_context(p)
        ctx = make_ctx(symbol="BTCUSDm", m15_candles=_pullback_m15_candles())
        results = engine.evaluate_direction_verbose(ctx, "buy")
    by_id = {r.rule_id: r for r in results}
    assert by_id["STRAT-00"].label == "24/7 market"


def test_evaluate_direction_verbose_does_not_repeat_the_session_override_text():
    # Leaves check_strat_00_market_hours/check_strat_01_session_filter
    # real (both short-circuit identically on the override) — every
    # other check is mocked out as usual.
    patches = _all_checks_passing_patches()
    with ExitStack() as stack:
        for p in (patches[1], *patches[3:]):
            stack.enter_context(p)
        ctx = make_ctx(
            symbol="XAUUSDm", m15_candles=_pullback_m15_candles(),
            settings={**DEFAULT_SETTINGS, "ignore_session_window": True},
        )
        results = engine.evaluate_direction_verbose(ctx, "buy")
    texts = [r.reason for r in results if "override" in r.reason.lower()]
    assert len(texts) == 1
