from mt5.client import Candle
from strategy.context import StrategyContext
from strategy.sltp import compute_sl_tp


def _candle(close, high=None, low=None, time=0):
    return Candle(
        time=time, open=close,
        high=close + 0.5 if high is None else high,
        low=close - 0.5 if low is None else low,
        close=close, volume=1,
    )


def _candles(closes):
    return [_candle(c, time=i) for i, c in enumerate(closes)]


def _ctx(m15_closes, **settings_overrides):
    settings = dict(
        sl_swing_buffer_atr_mult=0.2, sl_min_atr_mult=1.0, sl_max_atr_mult=3.0,
        sl_fallback_atr_mult=1.5, tp_reward_mult=2.0, tp_min_r=1.5,
    )
    settings.update(settings_overrides)
    return StrategyContext(
        symbol="XAUUSDm", now=None, bid=0, ask=0, spread_points=0, point=0.01,
        m15_candles=_candles(m15_closes), settings=settings,
    )


def test_returns_none_with_insufficient_atr_history():
    ctx = _ctx([100.0] * 5)  # fewer than period + 1 candles
    sl, tp = compute_sl_tp(ctx, "buy", 100.0)
    assert sl is None and tp is None


def test_buy_uses_swing_low_when_within_band():
    closes = [100, 100, 100, 100, 100, 99.6, 99.2, 98.8, 98.4, 98.0, 98.4, 98.8, 99.2, 99.6, 100]
    ctx = _ctx(closes)
    sl, tp = compute_sl_tp(ctx, "buy", 100.0)
    assert sl is not None
    assert sl < 98.0  # below the swing low (97.5), minus the ATR buffer
    assert sl > 95.0  # and not the much-wider ATR-fallback distance


def test_sell_uses_swing_high_when_within_band():
    closes = [100, 100, 100, 100, 100, 100.4, 100.8, 101.2, 101.6, 102.0, 101.6, 101.2, 100.8, 100.4, 100]
    ctx = _ctx(closes)
    sl, tp = compute_sl_tp(ctx, "sell", 100.0)
    assert sl is not None
    assert sl > 102.0  # above the swing high (102.5), plus the ATR buffer
    assert sl < 105.0


def test_falls_back_to_atr_multiple_with_no_swing_point():
    closes = [100 + i for i in range(15)]  # one-directional run, no pullback
    ctx = _ctx(closes)
    sl, tp = compute_sl_tp(ctx, "buy", closes[-1])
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
