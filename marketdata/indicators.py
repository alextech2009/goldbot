"""Pure-Python technical indicators (FR-DATA-02).

No pandas/numpy: at this app's tick volume, plain Python is simpler to
reason about and avoids depending on packages that may lack prebuilt
wheels for a given Python version (see the Phase 1 autobahn/cbor2 issue).

All functions take candles oldest-first, as copy_rates()/CandleBar querysets
already return them.
"""


def atr(candles, period=14):
    """Wilder's Average True Range, as of the most recent candle.

    Returns 0.0 if there isn't enough data to compute it.
    """
    series = atr_series(candles, period)
    return series[-1] if series else 0.0


def atr_series(candles, period=14):
    """The full Wilder-smoothed ATR series, one value per candle from the
    (period + 1)th candle onward. Used by FR-STRAT-03 to compare the
    current ATR against its own recent distribution, not just its latest
    value. Returns [] if there isn't enough data.
    """
    if len(candles) < period + 1:
        return []

    true_ranges = []
    for i in range(1, len(candles)):
        prev_close = candles[i - 1].close
        high, low = candles[i].high, candles[i].low
        true_ranges.append(max(high - low, abs(high - prev_close), abs(low - prev_close)))

    values = [sum(true_ranges[:period]) / period]
    for tr in true_ranges[period:]:
        values.append((values[-1] * (period - 1) + tr) / period)
    return values


def percentile_rank(values, x):
    """What % of `values` are <= x. Returns 50.0 (undefined, treated as
    neutral) for an empty series.
    """
    if not values:
        return 50.0
    return 100 * sum(1 for v in values if v <= x) / len(values)


def ema_series(values, period):
    """Classic EMA, seeded with a plain SMA of the first `period` values.
    Returns [] if there isn't enough data.
    """
    if len(values) < period:
        return []
    multiplier = 2 / (period + 1)
    result = [sum(values[:period]) / period]
    for value in values[period:]:
        result.append((value - result[-1]) * multiplier + result[-1])
    return result


def ema(candles, period):
    """The latest EMA of candle closes, or None if there isn't enough data."""
    series = ema_series([c.close for c in candles], period)
    return series[-1] if series else None


def rsi(candles, period=14):
    """Wilder's RSI(14). Returns 50.0 (neutral) if there isn't enough data."""
    if len(candles) < period + 1:
        return 50.0

    closes = [c.close for c in candles]
    gains, losses = [], []
    for i in range(1, len(closes)):
        change = closes[i] - closes[i - 1]
        gains.append(max(change, 0.0))
        losses.append(max(-change, 0.0))

    avg_gain = sum(gains[:period]) / period
    avg_loss = sum(losses[:period]) / period
    for i in range(period, len(gains)):
        avg_gain = (avg_gain * (period - 1) + gains[i]) / period
        avg_loss = (avg_loss * (period - 1) + losses[i]) / period

    if avg_loss == 0:
        return 100.0
    rs = avg_gain / avg_loss
    return 100 - (100 / (1 + rs))


def adx(candles, period=14):
    """Wilder's ADX(14): trend strength regardless of direction.

    Returns 0.0 if there isn't enough data (needs roughly 2x period candles
    for the smoothing to settle).
    """
    if len(candles) < period * 2 + 1:
        return 0.0

    plus_dm, minus_dm, true_ranges = [], [], []
    for i in range(1, len(candles)):
        high, low = candles[i].high, candles[i].low
        prev_high, prev_low, prev_close = candles[i - 1].high, candles[i - 1].low, candles[i - 1].close
        up_move = high - prev_high
        down_move = prev_low - low
        plus_dm.append(up_move if (up_move > down_move and up_move > 0) else 0.0)
        minus_dm.append(down_move if (down_move > up_move and down_move > 0) else 0.0)
        true_ranges.append(max(high - low, abs(high - prev_close), abs(low - prev_close)))

    def wilder_smooth(series):
        smoothed = [sum(series[:period])]
        for value in series[period:]:
            smoothed.append(smoothed[-1] - (smoothed[-1] / period) + value)
        return smoothed

    smoothed_tr = wilder_smooth(true_ranges)
    smoothed_plus_dm = wilder_smooth(plus_dm)
    smoothed_minus_dm = wilder_smooth(minus_dm)

    dx_values = []
    for tr, pdm, mdm in zip(smoothed_tr, smoothed_plus_dm, smoothed_minus_dm, strict=True):
        if tr == 0:
            dx_values.append(0.0)
            continue
        plus_di = 100 * pdm / tr
        minus_di = 100 * mdm / tr
        di_sum = plus_di + minus_di
        dx_values.append(0.0 if di_sum == 0 else 100 * abs(plus_di - minus_di) / di_sum)

    if len(dx_values) < period:
        return 0.0
    return sum(dx_values[-period:]) / period


def recent_swing_low(candles, lookback=30, arm=2):
    """The most recent local-minimum low in the last `lookback` candles: one
    whose low is at or below every low within `arm` candles on each side.
    Returns None if no such point exists (not enough data, or a strictly
    one-directional run with no pullback).
    """
    window = candles[-lookback:]
    for i in range(len(window) - 1 - arm, arm - 1, -1):
        low = window[i].low
        neighbours = window[i - arm:i] + window[i + 1:i + 1 + arm]
        if all(low <= c.low for c in neighbours):
            return low
    return None


def recent_swing_high(candles, lookback=30, arm=2):
    """The most recent local-maximum high in the last `lookback` candles.
    Mirror of recent_swing_low(). Returns None if none exists.
    """
    window = candles[-lookback:]
    for i in range(len(window) - 1 - arm, arm - 1, -1):
        high = window[i].high
        neighbours = window[i - arm:i] + window[i + 1:i + 1 + arm]
        if all(high >= c.high for c in neighbours):
            return high
    return None
