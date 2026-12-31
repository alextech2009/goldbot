"""Small helpers shared by the price-action rules. Candles are anything
with .time (unix seconds, broker time) and .open/.high/.low/.close, oldest
first — CandleBar rows or mt5.client.Candle alike.
"""


def completed(candles, seconds: int, now_ts: float) -> list:
    """Drops a still-forming last candle: one whose period hasn't ended."""
    return [c for c in candles if c.time + seconds <= now_ts]


def candle_range(c) -> float:
    return c.high - c.low


def body(c) -> float:
    return abs(c.close - c.open)


def body_ratio(c) -> float:
    r = candle_range(c)
    return body(c) / r if r > 0 else 0.0


def upper_wick(c) -> float:
    return c.high - max(c.open, c.close)


def lower_wick(c) -> float:
    return min(c.open, c.close) - c.low


def close_position(c) -> float:
    """0.0 = closed on the low, 1.0 = closed on the high."""
    r = candle_range(c)
    return (c.close - c.low) / r if r > 0 else 0.5
