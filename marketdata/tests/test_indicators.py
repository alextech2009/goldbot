from mt5.client import Candle
from marketdata.indicators import (
    adx,
    atr,
    atr_series,
    ema,
    ema_series,
    percentile_rank,
    recent_swing_high,
    recent_swing_low,
    rsi,
)


def _candle(high, low, close, time=0):
    return Candle(time=time, open=close, high=high, low=low, close=close, volume=1)


def _trend_candles(n, start=100.0, step=1.0):
    """A clean, steadily rising series: high trend strength, no chop."""
    candles = []
    price = start
    for i in range(n):
        candles.append(_candle(price + 0.5, price - 0.5, price, time=i))
        price += step
    return candles


def _choppy_candles(n, base=100.0, amplitude=0.5):
    """Oscillates around a flat level: no real trend, high/low alternating."""
    candles = []
    for i in range(n):
        price = base + (amplitude if i % 2 == 0 else -amplitude)
        candles.append(_candle(price + 0.2, price - 0.2, price, time=i))
    return candles


def test_atr_needs_at_least_period_plus_one_candles():
    candles = [_candle(10, 9, 9.5) for _ in range(10)]
    assert atr(candles, period=14) == 0.0


def test_atr_of_flat_candles_is_their_range():
    candles = [_candle(10, 9, 9.5) for _ in range(20)]
    assert atr(candles, period=14) == 1.0


def test_atr_reflects_gap_between_candles():
    candles = [_candle(10, 9, 9.5) for _ in range(14)]
    candles.append(_candle(20, 19, 19.5))  # gap up from previous close of 9.5
    value = atr(candles, period=14)
    assert value > 1.0


def test_atr_series_length_and_last_value_matches_atr():
    candles = [_candle(10, 9, 9.5) for _ in range(20)]
    series = atr_series(candles, period=14)
    assert len(series) == 20 - 14
    assert series[-1] == atr(candles, period=14)


def test_atr_series_empty_with_insufficient_data():
    candles = [_candle(10, 9, 9.5) for _ in range(5)]
    assert atr_series(candles, period=14) == []


def test_percentile_rank_of_median_value():
    values = [1.0, 2.0, 3.0, 4.0, 5.0]
    assert percentile_rank(values, 3.0) == 60.0  # 3 of 5 values are <= 3.0


def test_percentile_rank_empty_series_is_neutral():
    assert percentile_rank([], 3.0) == 50.0


def test_ema_series_needs_at_least_period_values():
    assert ema_series([1.0, 2.0, 3.0], period=5) == []


def test_ema_series_seed_is_sma_of_first_period():
    values = [1.0, 2.0, 3.0, 4.0, 5.0]
    series = ema_series(values, period=5)
    assert series == [3.0]  # only the seed, since there's nothing after it


def test_ema_tracks_a_rising_series():
    candles = _trend_candles(30)
    fast = ema(candles, period=5)
    slow = ema(candles, period=20)
    assert fast > slow  # a faster EMA sits above a slower one in an uptrend


def test_ema_is_none_with_insufficient_data():
    candles = _trend_candles(5)
    assert ema(candles, period=20) is None


def test_rsi_is_neutral_with_insufficient_data():
    assert rsi(_trend_candles(5), period=14) == 50.0


def test_rsi_is_high_in_a_strong_uptrend():
    assert rsi(_trend_candles(30), period=14) > 70


def test_rsi_is_low_in_a_strong_downtrend():
    candles = _trend_candles(30, start=200.0, step=-1.0)
    assert rsi(candles, period=14) < 30


def test_adx_needs_roughly_double_the_period():
    assert adx(_trend_candles(20), period=14) == 0.0


def test_adx_is_high_for_a_clean_trend():
    assert adx(_trend_candles(60), period=14) > 25


def test_adx_is_low_for_a_choppy_range():
    assert adx(_choppy_candles(60), period=14) < 20


def test_recent_swing_low_finds_a_local_minimum():
    # Price dips then recovers: a clear swing low in the middle.
    candles = [_candle(c + 1, c - 1, c, time=i) for i, c in enumerate([10, 9, 8, 7, 8, 9, 10, 11, 12])]
    low = recent_swing_low(candles, lookback=20, arm=2)
    assert low == 6  # candle at value 7 has low = 7 - 1


def test_recent_swing_low_none_on_a_one_directional_run():
    candles = _trend_candles(10)
    assert recent_swing_low(candles, lookback=10, arm=2) is None


def test_recent_swing_high_finds_a_local_maximum():
    candles = [_candle(c + 1, c - 1, c, time=i) for i, c in enumerate([10, 11, 12, 13, 12, 11, 10, 9, 8])]
    high = recent_swing_high(candles, lookback=20, arm=2)
    assert high == 14  # candle at value 13 has high = 13 + 1
