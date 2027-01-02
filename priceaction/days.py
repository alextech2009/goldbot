"""PA-01 day layer: per-day numbers and a fixed-rule day-type label.

Label precedence when rules overlap: reversal, strong trend, choppy,
sluggish, normal. A day is only labelled once there are 20 completed days
before it to average into the ADR; fewer gives "unknown", never a guess.
"""

import itertools

from priceaction import rules
from priceaction.util import body_ratio, candle_range, close_position, completed, lower_wick, upper_wick


def adr(days) -> float | None:
    """Mean range of the last ADR_PERIOD days given, or None if too few."""
    window = days[-rules.ADR_PERIOD:]
    if len(window) < rules.ADR_PERIOD:
        return None
    return sum(candle_range(d) for d in window) / len(window)


def open_crossings(day, h1_candles) -> int:
    """How many times H1 closes switched side of the day's open."""
    closes = [
        c.close for c in h1_candles
        if day.time <= c.time < day.time + rules.DAY_SECONDS
    ]
    sides = [1 if close > day.open else -1 for close in closes if close != day.open]
    return sum(1 for a, b in itertools.pairwise(sides) if a != b)


def classify_day(day, prev_day, day_adr, crossings: int = 0) -> str:
    rng = candle_range(day)
    if day_adr is None or day_adr <= 0 or prev_day is None or rng <= 0:
        return "unknown"

    pos = close_position(day)
    ratio = body_ratio(day)
    range_adr = rng / day_adr

    if day.high > prev_day.high and pos <= rules.REVERSAL_CLOSE_THIRD:
        return "reversal_bear"
    if day.low < prev_day.low and pos >= 1 - rules.REVERSAL_CLOSE_THIRD:
        return "reversal_bull"

    if range_adr >= rules.STRONG_RANGE_ADR and ratio >= rules.STRONG_BODY_RATIO:
        if pos >= 1 - rules.STRONG_CLOSE_ZONE:
            return "strong_bull"
        if pos <= rules.STRONG_CLOSE_ZONE:
            return "strong_bear"

    if range_adr >= rules.CHOPPY_RANGE_ADR and ratio <= rules.CHOPPY_BODY_RATIO:
        return "choppy"

    if range_adr <= rules.SLUGGISH_RANGE_ADR:
        return "sluggish"
    if ratio <= rules.SLUGGISH_BODY_RATIO and crossings >= rules.SLUGGISH_OPEN_CROSSINGS:
        return "sluggish"

    return "normal"


def day_features(day, prev_day, day_adr, crossings: int = 0) -> dict:
    rng = candle_range(day)
    pos = close_position(day)
    broke_high = prev_day is not None and day.high > prev_day.high
    broke_low = prev_day is not None and day.low < prev_day.low
    return {
        "date_ts": int(day.time),
        "open": day.open, "high": day.high, "low": day.low, "close": day.close,
        "range": rng,
        "range_adr": round(rng / day_adr, 2) if day_adr else None,
        "body_ratio": round(body_ratio(day), 2),
        "close_zone": "top" if pos >= 1 - rules.STRONG_CLOSE_ZONE
        else "bottom" if pos <= rules.STRONG_CLOSE_ZONE else "middle",
        "upper_wick_ratio": round(upper_wick(day) / rng, 2) if rng else 0.0,
        "lower_wick_ratio": round(lower_wick(day) / rng, 2) if rng else 0.0,
        "broke_prev_high": broke_high,
        "broke_prev_low": broke_low,
        # a break "held" if it closed beyond the old level, "reversed" if back inside
        "prev_high_break": ("held" if day.close > prev_day.high else "reversed") if broke_high else None,
        "prev_low_break": ("held" if day.close < prev_day.low else "reversed") if broke_low else None,
        "label": classify_day(day, prev_day, day_adr, crossings),
    }


def analyse_days(d1_candles, h1_candles, now_ts: float) -> dict:
    """Yesterday plus the last LAST_DAYS_SHOWN completed days, each labelled
    against the 20 days before it, and the current ADR.
    """
    days = completed(d1_candles, rules.DAY_SECONDS, now_ts)
    if len(days) < 2:
        return {
            "available": False,
            "reason": "fewer than 2 completed daily candles",
            "days_used": len(days),
        }

    labelled = []
    for i in range(max(0, len(days) - rules.LAST_DAYS_SHOWN), len(days)):
        prior = days[:i]
        day_adr = adr(prior)
        prev = days[i - 1] if i > 0 else None
        crossings = open_crossings(days[i], h1_candles)
        labelled.append(day_features(days[i], prev, day_adr, crossings))

    return {
        "available": True,
        "adr20": adr(days),
        "yesterday": labelled[-1],
        "last_days": [d["label"] for d in labelled],
        "days": labelled,
        # Screenshot-fixes follow-up: how many completed D1 candles fed
        # this, so a short broker history (e.g. a newly listed symbol)
        # shows up on the card instead of silently passing as normal.
        "days_used": len(days),
    }
