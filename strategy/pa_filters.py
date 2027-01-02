"""PA-10 day-type filters and the PA-13 context record. Pure functions over
a StrategyContext whose `pa` is the priceaction summary. With no `pa`
nothing here applies.

Each filter is switchable (`strategy_pa_filter_*`, on by default); the
backtester can also switch them all off at once with settings["pa_filters_on"].
"""

from marketdata.indicators import adx
from priceaction import rules

_REVERSAL_DIRECTION = {"reversal_bull": "buy", "reversal_bear": "sell"}
_STRONG_DIRECTION = {"strong_bull": "buy", "strong_bear": "sell"}


def yesterday_type(pa) -> str | None:
    if not pa:
        return None
    day = pa.get("day") or {}
    if not day.get("available"):
        return None
    return day["yesterday"]["label"]


def _enabled(ctx, name: str) -> bool:
    if ctx.pa is None:
        return False
    if not ctx.settings.get("pa_filters_on", True):
        return False
    return bool(ctx.settings.get(f"pa_filter_{name}", True))


def _days_history_caveat(days_used: int | None) -> str:
    """Screenshot-fixes follow-up: flags a short D1 history (e.g. a
    recently-listed symbol) on the card instead of silently treating it
    as a normal, fully-confident day classification.
    """
    if days_used is None or days_used >= rules.MIN_DAYS_FOR_LABEL:
        return ""
    plural = "" if days_used == 1 else "s"
    return f" Day filter uses only {days_used} day{plural} of history (needs {rules.MIN_DAYS_FOR_LABEL})."


def check_direction_filters(ctx, direction: str):
    """Filters that need only the trend direction and the AI vote.
    Returns (passed, reason, filter_name). Screenshot-fixes round item 6:
    every branch, including the trivial passes, states its real result —
    the day type and why it didn't block — instead of a blank reason.
    """
    day = (ctx.pa or {}).get("day") or {}
    label = yesterday_type(ctx.pa)
    if label is None:
        days_used = day.get("days_used", 0)
        plural = "" if days_used == 1 else "s"
        reason = (
            f"Not applicable — only {days_used} day{plural} of daily candle history, "
            "not enough to classify yesterday (needs at least 2)."
        )
        return True, reason, None

    caveat = _days_history_caveat(day.get("days_used"))

    if label in _STRONG_DIRECTION and _enabled(ctx, "strong_day") and direction != _STRONG_DIRECTION[label]:
        need = ctx.settings.get("pa_strong_day_min_conf", 75.0)
        has_vote = ctx.news_bias == direction and (ctx.news_confidence_pct or 0.0) >= need
        if not has_vote:
            return (
                False,
                (
                    f"Yesterday was a {label.replace('_', ' ')} day; a counter-trend {direction} needs AI confidence "
                    f"of {need:.0f}% or more (none available)."
                ) + caveat,
                "strong_day",
            )

    if label in _REVERSAL_DIRECTION and _enabled(ctx, "reversal_day") and direction != _REVERSAL_DIRECTION[label]:
        return (
            False,
            (
                f"Yesterday was a {label.replace('_', ' ')} day; H1 and M15 haven't both turned "
                f"{_REVERSAL_DIRECTION[label]} yet."
            ) + caveat,
            "reversal_day",
        )

    if label == "choppy" and _enabled(ctx, "choppy_day"):
        adx_min = ctx.settings.get("adx_min", 20.0) + rules.CHOPPY_EXTRA_ADX
        value = adx(ctx.m15_candles, period=14)
        if value < adx_min:
            return (
                False,
                f"Yesterday was a choppy day; ADX {value:.1f} doesn't clearly pass (needs {adx_min:.0f})." + caveat,
                "choppy_day",
            )
    return (
        True,
        f"Yesterday was a {label.replace('_', ' ')} day; no extra restriction applies to a {direction} trade." + caveat,
        None,
    )


def nearest_level_ahead(levels: dict, direction: str, entry_price: float):
    """The closest key level beyond entry in the trade direction, or None."""
    if direction == "buy":
        ahead = [v for v in levels.values() if v > entry_price]
        return min(ahead) if ahead else None
    ahead = [v for v in levels.values() if v < entry_price]
    return max(ahead) if ahead else None


def apply_sluggish_cap(ctx, direction: str, entry_price: float, sl: float, tp: float):
    """After a sluggish day price tends to travel less, so aim for the
    nearer key level. Returns (tp, skip_reason); skip_reason is set when
    that nearer level can't give the minimum reward.
    """
    if yesterday_type(ctx.pa) != "sluggish" or not _enabled(ctx, "sluggish_day"):
        return tp, None
    near = nearest_level_ahead(ctx.pa.get("levels", {}), direction, entry_price)
    if near is None or abs(near - entry_price) >= abs(tp - entry_price):
        return tp, None
    risk = abs(entry_price - sl)
    min_r = ctx.settings.get("tp_min_r", 1.5)
    if risk <= 0 or abs(near - entry_price) < min_r * risk:
        return tp, (
            "Yesterday was a sluggish day and the nearest target is closer than "
            f"{min_r:.1f}R — skipping."
        )
    return near, None


def build_pa_context(ctx, blocked_by: str | None) -> dict:
    """The compact record stored with every Signal/Trade (PA-13)."""
    pa = ctx.pa or {}
    hour = pa.get("hour") or {}
    energy = pa.get("energy") or {}
    return {
        "prev_day_type": yesterday_type(ctx.pa),
        "hour_structure": hour.get("structure") if hour.get("available") else None,
        "energy": energy.get("energy") if energy.get("available") else None,
        "patterns": sorted({p["type"] for p in pa.get("patterns", [])}),
        "python_only": bool(ctx.python_only),
        "filter_blocked": blocked_by,
    }
