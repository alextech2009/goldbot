from mt5.client import Candle
from strategy.context import StrategyContext
from strategy.sltp import clamp_ai_levels, compute_sl_tp, resolve_sl_tp


def _candle(close, high=None, low=None, time=0):
    return Candle(
        time=time, open=close,
        high=close + 0.5 if high is None else high,
        low=close - 0.5 if low is None else low,
        close=close, volume=1,
    )


def _candles(closes):
    return [_candle(c, time=i) for i, c in enumerate(closes)]


def _ctx(m15_closes, *, bid=0.0, ask=0.0, ai_sl=None, ai_tp=None, **settings_overrides):
    settings = {
        "sl_swing_buffer_atr_mult": 0.2, "sl_min_atr_mult": 1.0, "sl_max_atr_mult": 3.0,
        "sl_fallback_atr_mult": 1.5, "tp_reward_mult": 2.0, "tp_min_r": 1.5,
        "reward_risk_min": 1.5, "sltp_mode": "atr_structure",
    }
    settings.update(settings_overrides)
    return StrategyContext(
        symbol="XAUUSDm", now=None, bid=bid, ask=ask, spread_points=0, point=0.01,
        m15_candles=_candles(m15_closes), settings=settings,
        ai_suggested_sl=ai_sl, ai_suggested_tp=ai_tp,
    )


def test_returns_none_with_insufficient_atr_history():
    ctx = _ctx([100.0] * 5)  # fewer than period + 1 candles
    sl, tp = compute_sl_tp(ctx, "buy", 100.0)
    assert sl is None and tp is None


def test_buy_uses_swing_low_when_within_band():
    closes = [100, 100, 100, 100, 100, 99.6, 99.2, 98.8, 98.4, 98.0, 98.4, 98.8, 99.2, 99.6, 100]
    ctx = _ctx(closes)
    sl, _tp = compute_sl_tp(ctx, "buy", 100.0)
    assert sl is not None
    assert sl < 98.0  # below the swing low (97.5), minus the ATR buffer
    assert sl > 95.0  # and not the much-wider ATR-fallback distance


def test_sell_uses_swing_high_when_within_band():
    closes = [100, 100, 100, 100, 100, 100.4, 100.8, 101.2, 101.6, 102.0, 101.6, 101.2, 100.8, 100.4, 100]
    ctx = _ctx(closes)
    sl, _tp = compute_sl_tp(ctx, "sell", 100.0)
    assert sl is not None
    assert sl > 102.0  # above the swing high (102.5), plus the ATR buffer
    assert sl < 105.0


def test_falls_back_to_atr_multiple_with_no_swing_point():
    closes = [100 + i for i in range(15)]  # one-directional run, no pullback
    ctx = _ctx(closes)
    sl, _tp = compute_sl_tp(ctx, "buy", closes[-1])
    assert sl is not None
    assert sl < closes[-1]


def test_tp_defaults_to_reward_multiple_of_sl_distance():
    closes = [100 + i for i in range(15)]
    ctx = _ctx(closes, tp_reward_mult=2.0)
    entry = closes[-1]
    sl, tp = compute_sl_tp(ctx, "buy", entry)
    sl_distance = entry - sl
    assert tp == entry + 2.0 * sl_distance


def test_tp_uses_closer_key_level_when_it_still_clears_min_r():
    # A swing low to anchor the SL, and a swing high close enough ahead of
    # price to act as a nearer take-profit target than 2x the SL distance,
    # while still clearing the 1.5R minimum.
    closes = [100, 99, 98, 97, 96, 97, 98, 99, 100, 101, 102, 101, 100, 99, 98]
    ctx = _ctx(closes, tp_reward_mult=5.0, tp_min_r=1.0)  # inflate the default TP so the key level is closer
    entry = 98.0
    sl, tp = compute_sl_tp(ctx, "buy", entry)
    assert tp < entry + 5.0 * (entry - sl)


def test_tp_uses_a_real_pa_level_when_fresh_summary_available():
    closes = [100 + i for i in range(15)]  # one-directional run, no swing point
    ctx = _ctx(closes, tp_reward_mult=5.0, tp_min_r=1.0)
    ctx.pa = {"levels": {"y_high": closes[-1] + 3.0}}  # closer than the 5R default, still >= 1R
    entry = closes[-1]
    _sl, tp = compute_sl_tp(ctx, "buy", entry)
    assert tp == closes[-1] + 3.0


def test_pa_level_too_close_for_min_r_is_ignored():
    closes = [100 + i for i in range(15)]
    ctx = _ctx(closes, tp_reward_mult=5.0, tp_min_r=4.0)
    sl, _ = compute_sl_tp(ctx, "buy", closes[-1])
    sl_distance = closes[-1] - sl
    ctx.pa = {"levels": {"y_high": closes[-1] + 0.1 * sl_distance}}  # far below 4R
    _sl2, tp = compute_sl_tp(ctx, "buy", closes[-1])
    assert tp == closes[-1] + 5.0 * sl_distance  # unchanged default


# --- FR-STRAT-10: AI level clamping -----------------------------------------

_RUN_CLOSES = [100 + i for i in range(15)]  # one-directional run, used only for its ATR


def _fallback(entry=None, **settings_overrides):
    ctx = _ctx(_RUN_CLOSES, **settings_overrides)
    entry = _RUN_CLOSES[-1] if entry is None else entry
    return compute_sl_tp(ctx, "buy", entry)


def test_clamp_falls_back_when_ai_gives_no_levels():
    ctx = _ctx(_RUN_CLOSES, ai_sl=None, ai_tp=None)
    entry = _RUN_CLOSES[-1]
    fallback_sl, fallback_tp = _fallback(entry)
    sl, tp, note = clamp_ai_levels(ctx, "buy", entry, None, None)
    assert (sl, tp) == (fallback_sl, fallback_tp)
    assert "no SL/TP" in note


def test_clamp_falls_back_when_ai_levels_on_wrong_side():
    entry = _RUN_CLOSES[-1]
    fallback_sl, fallback_tp = _fallback(entry)
    ctx = _ctx(_RUN_CLOSES, ai_sl=entry + 1.0, ai_tp=entry + 5.0)  # SL above price on a buy
    sl, tp, note = clamp_ai_levels(ctx, "buy", entry, entry + 1.0, entry + 5.0)
    assert (sl, tp) == (fallback_sl, fallback_tp)
    assert "wrong side" in note


def test_clamp_falls_back_when_ai_sl_too_tight():
    entry = _RUN_CLOSES[-1]
    fallback_sl, fallback_tp = _fallback(entry)
    ctx = _ctx(_RUN_CLOSES, ai_sl=entry - 0.0001, ai_tp=entry + 5.0)
    sl, tp, note = clamp_ai_levels(ctx, "buy", entry, entry - 0.0001, entry + 5.0)
    assert (sl, tp) == (fallback_sl, fallback_tp)
    assert "SL distance" in note


def test_clamp_falls_back_when_ai_sl_too_wide():
    entry = _RUN_CLOSES[-1]
    fallback_sl, fallback_tp = _fallback(entry)
    ctx = _ctx(_RUN_CLOSES)
    sl, tp, note = clamp_ai_levels(ctx, "buy", entry, entry - 100.0, entry + 200.0)
    assert (sl, tp) == (fallback_sl, fallback_tp)
    assert "SL distance" in note


def test_clamp_falls_back_when_reward_risk_too_low():
    entry = _RUN_CLOSES[-1]
    fallback_sl, fallback_tp = _fallback(entry)
    ctx = _ctx(_RUN_CLOSES)
    ai_sl = entry - 2.0
    ai_tp = entry + 1.0  # reward:risk 0.5, below the 1.5 minimum
    sl, tp, note = clamp_ai_levels(ctx, "buy", entry, ai_sl, ai_tp)
    assert (sl, tp) == (fallback_sl, fallback_tp)
    assert "reward:risk" in note


def test_clamp_uses_ai_levels_when_they_pass_every_check():
    entry = _RUN_CLOSES[-1]
    ctx = _ctx(_RUN_CLOSES)
    ai_sl = entry - 2.0
    ai_tp = entry + 4.0  # reward:risk 2.0, passes the 1.5 minimum
    sl, tp, note = clamp_ai_levels(ctx, "buy", entry, ai_sl, ai_tp)
    assert (sl, tp) == (ai_sl, ai_tp)
    assert "Used AI-suggested levels" in note


def test_resolve_sl_tp_uses_atr_structure_by_default():
    entry = _RUN_CLOSES[-1]
    ctx = _ctx(_RUN_CLOSES, sltp_mode="atr_structure", ai_sl=entry - 2.0, ai_tp=entry + 4.0)
    fallback_sl, fallback_tp = _fallback(entry)
    sl, tp, note = resolve_sl_tp(ctx, "buy", entry)
    assert (sl, tp) == (fallback_sl, fallback_tp)
    assert note is None


def test_resolve_sl_tp_uses_ai_levels_when_mode_is_ai_levels():
    entry = _RUN_CLOSES[-1]
    ai_sl, ai_tp = entry - 2.0, entry + 4.0
    ctx = _ctx(_RUN_CLOSES, sltp_mode="ai_levels", ai_sl=ai_sl, ai_tp=ai_tp)
    sl, tp, note = resolve_sl_tp(ctx, "buy", entry)
    assert (sl, tp) == (ai_sl, ai_tp)
    assert "Used AI-suggested levels" in note
