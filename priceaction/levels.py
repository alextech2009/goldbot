"""PA-04 key levels: yesterday's and the day before's extremes, this week's
range, today's Asian range and round numbers. Only real data — a level that
can't be measured is left out, never invented.
"""

import math
from datetime import UTC, datetime, timedelta

from priceaction import rules
from priceaction.util import completed


def round_step(canonical: str, h1_atr: float) -> float:
    if canonical in rules.ROUND_NUMBER_STEP:
        return rules.ROUND_NUMBER_STEP[canonical]
    magnitude = 10 ** math.floor(math.log10(max(h1_atr * rules.DEFAULT_ROUND_STEP_ATR, 1e-9)))
    return magnitude


def _week_start_ts(now_ts: float) -> float:
    now = datetime.fromtimestamp(now_ts, tz=UTC)
    monday = (now - timedelta(days=now.weekday())).replace(hour=0, minute=0, second=0, microsecond=0)
    return monday.timestamp()


def _asia_range(candles, now_ts: float):
    now = datetime.fromtimestamp(now_ts, tz=UTC)
    day_start = now.replace(hour=0, minute=0, second=0, microsecond=0).timestamp()
    start = day_start + rules.ASIA_START_HOUR * 3600
    end = day_start + rules.ASIA_END_HOUR * 3600
    inside = [c for c in candles if start <= c.time < end]
    if not inside:
        return None
    return {"high": max(c.high for c in inside), "low": min(c.low for c in inside)}


def build_levels(d1_candles, intraday_candles, now_ts: float, price: float, canonical: str, h1_atr: float) -> dict:
    days = completed(d1_candles, rules.DAY_SECONDS, now_ts)
    levels = {}
    if days:
        y = days[-1]
        levels.update(y_high=y.high, y_low=y.low, y_close=y.close)
    if len(days) >= 2:
        levels.update(dby_high=days[-2].high, dby_low=days[-2].low)

    week_bars = [c for c in d1_candles if c.time >= _week_start_ts(now_ts)]
    if week_bars:
        levels.update(week_high=max(c.high for c in week_bars), week_low=min(c.low for c in week_bars))

    asia = _asia_range(intraday_candles, now_ts)
    if asia:
        levels.update(asia_high=asia["high"], asia_low=asia["low"])

    step = round_step(canonical, h1_atr)
    if step > 0 and price > 0:
        levels.update(
            round_below=math.floor(price / step) * step,
            round_above=math.ceil(price / step) * step,
        )
    return levels
