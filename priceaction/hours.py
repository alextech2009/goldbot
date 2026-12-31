"""PA-02 hour layer: who is in control over the last few H1 candles."""

import itertools

from marketdata.indicators import atr
from priceaction import rules
from priceaction.util import body, candle_range


def structure(candles) -> str:
    """"HH/HL", "LH/LL" or "mixed", from how consecutive candles step."""
    pairs = list(itertools.pairwise(candles))
    if not pairs:
        return "mixed"
    n = len(pairs)
    higher_highs = sum(b.high > a.high for a, b in pairs) / n
    higher_lows = sum(b.low > a.low for a, b in pairs) / n
    lower_highs = sum(b.high < a.high for a, b in pairs) / n
    lower_lows = sum(b.low < a.low for a, b in pairs) / n
    if higher_highs >= rules.STRUCTURE_PAIR_SHARE and higher_lows >= rules.STRUCTURE_PAIR_SHARE:
        return "HH/HL"
    if lower_highs >= rules.STRUCTURE_PAIR_SHARE and lower_lows >= rules.STRUCTURE_PAIR_SHARE:
        return "LH/LL"
    return "mixed"


def body_trend(candles):
    """(label, last3_avg_body, prev3_avg_body); label is growing/shrinking/flat."""
    if len(candles) < 6:
        return "flat", 0.0, 0.0
    last3 = sum(body(c) for c in candles[-3:]) / 3
    prev3 = sum(body(c) for c in candles[-6:-3]) / 3
    if prev3 > 0 and last3 > prev3 * rules.BODY_CHANGE_RATIO:
        return "growing", last3, prev3
    if last3 > 0 and prev3 > last3 * rules.BODY_CHANGE_RATIO:
        return "shrinking", last3, prev3
    return "flat", last3, prev3


def mean_overlap(candles) -> float:
    """Average share of the smaller candle's range shared with its neighbour."""
    values = []
    for a, b in itertools.pairwise(candles):
        smaller = min(candle_range(a), candle_range(b))
        if smaller <= 0:
            continue
        shared = max(0.0, min(a.high, b.high) - max(a.low, b.low))
        values.append(shared / smaller)
    return sum(values) / len(values) if values else 0.0


def analyse_hours(h1_candles, price: float, yesterday: dict | None) -> dict:
    window = h1_candles[-rules.HOUR_WINDOW:]
    h1_atr = atr(h1_candles, 14)
    if len(window) < 6 or h1_atr <= 0:
        return {"available": False, "reason": "not enough completed H1 candles"}

    trend, last3, prev3 = body_trend(window)
    overlap = mean_overlap(window)
    result = {
        "available": True,
        "structure": structure(window),
        "body_trend": trend,
        "last3_body_atr": round(last3 / h1_atr, 2),
        "prev3_body_atr": round(prev3 / h1_atr, 2),
        "overlap": round(overlap, 2),
        "pace": "overlapping" if overlap >= rules.OVERLAP_SLUGGISH else "stepping",
        "h1_atr": h1_atr,
    }
    if yesterday:
        result["vs_yesterday_atr"] = {
            name: round((price - yesterday[key]) / h1_atr, 2)
            for name, key in (("high", "high"), ("low", "low"), ("close", "close"))
        }
    return result
