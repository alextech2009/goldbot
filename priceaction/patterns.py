"""PA-05 candle patterns, explicit rules, reported only when the candle sits
within LEVEL_PROXIMITY_ATR x ATR of a key level — the same pattern in the
middle of nowhere is ignored.
"""

from marketdata.indicators import atr
from priceaction import rules
from priceaction.util import body, body_ratio, candle_range, lower_wick, upper_wick


def _is_bull(c) -> bool:
    return c.close > c.open


def _is_bear(c) -> bool:
    return c.close < c.open


def detect_at(candles, i: int) -> list[tuple[str, str]]:
    """(pattern, direction) pairs that candle i completes. direction is
    bullish, bearish or neutral. Needs candles before i for the two-candle
    and three-candle patterns.
    """
    c = candles[i]
    rng = candle_range(c)
    found = []
    if rng <= 0:
        return found

    if i >= 1:
        p = candles[i - 1]
        if _is_bear(p) and _is_bull(c) and c.open <= p.close and c.close >= p.open and body(c) > body(p):
            found.append(("engulfing", "bullish"))
        if _is_bull(p) and _is_bear(c) and c.open >= p.close and c.close <= p.open and body(c) > body(p):
            found.append(("engulfing", "bearish"))
        if c.high <= p.high and c.low >= p.low and rng < candle_range(p):
            found.append(("inside_bar", "neutral"))

    ratio = body_ratio(c)
    if ratio <= rules.PIN_BODY_RATIO:
        if lower_wick(c) / rng >= rules.PIN_WICK_RATIO and upper_wick(c) / rng <= rules.PIN_OPPOSITE_WICK_RATIO:
            found.append(("pin_bar", "bullish"))  # hammer
        elif upper_wick(c) / rng >= rules.PIN_WICK_RATIO and lower_wick(c) / rng <= rules.PIN_OPPOSITE_WICK_RATIO:
            found.append(("pin_bar", "bearish"))  # shooting star
    if ratio <= rules.DOJI_BODY_RATIO:
        found.append(("doji", "neutral"))

    if i >= 2:
        last3 = candles[i - 2:i + 1]
        strong = all(body_ratio(x) >= rules.STRONG_CANDLE_BODY_RATIO for x in last3)
        if strong and all(_is_bull(x) for x in last3) and last3[0].close < last3[1].close < last3[2].close:
            found.append(("three_strong", "bullish"))
        if strong and all(_is_bear(x) for x in last3) and last3[2].close < last3[1].close < last3[0].close:
            found.append(("three_strong", "bearish"))
    return found


def _distance_to_level(c, level: float) -> float:
    """0 if the level is inside the candle's range, else the gap to it."""
    return max(0.0, c.low - level, level - c.high)


def detect_patterns(candles, timeframe: str, levels: dict) -> list[dict]:
    """Patterns on the last PATTERN_SCAN_CANDLES completed candles that sit
    at a key level, with type, direction, level and strength.
    """
    candle_atr = atr(candles, 14)
    if candle_atr <= 0 or len(candles) < 15:
        return []

    out = []
    first = max(0, len(candles) - rules.PATTERN_SCAN_CANDLES)
    for i in range(first, len(candles)):
        c = candles[i]
        rng = candle_range(c)
        for name, direction in detect_at(candles, i):
            nearest = min(
                ((lname, lvalue, _distance_to_level(c, lvalue)) for lname, lvalue in levels.items()),
                key=lambda t: t[2], default=None,
            )
            if nearest is None or nearest[2] > rules.LEVEL_PROXIMITY_ATR * candle_atr:
                continue
            wick = upper_wick(c) if direction == "bearish" else lower_wick(c) if direction == "bullish" else 0.0
            out.append({
                "type": name,
                "direction": direction,
                "timeframe": timeframe,
                "time": int(c.time),
                "level": nearest[0],
                "level_price": nearest[1],
                "strength": {
                    "size_atr": round(rng / candle_atr, 2),
                    "wick_ratio": round(wick / rng, 2),
                },
            })
    return out
