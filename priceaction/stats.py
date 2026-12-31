"""PA-13: win rate and expectancy split by what the price-action context
looked like when each trade opened. Pure functions over journal.models.
Trade rows (the `pa_context` JSONField written by execution/pipeline.py) —
same "closed trades only" rule journal.analytics.trade_summary uses.

A bucket thinner than MIN_TRADES_FOR_STATS says so instead of showing a
win rate nobody should act on yet.
"""

MIN_TRADES_FOR_STATS = 10


def _bucket_stats(trades) -> dict:
    closed = [t for t in trades if t.pnl is not None]
    if len(closed) < MIN_TRADES_FOR_STATS:
        return {
            "count": len(closed), "available": False,
            "reason": f"not enough trades yet (n={len(closed)}, need {MIN_TRADES_FOR_STATS})",
        }
    wins = [t for t in closed if t.pnl > 0]
    r_values = [t.r_multiple for t in closed if t.r_multiple is not None]
    return {
        "count": len(closed),
        "available": True,
        "win_rate_pct": len(wins) / len(closed) * 100,
        "expectancy_r": (sum(r_values) / len(r_values)) if r_values else None,
    }


def stats_by_day_type(trades) -> dict:
    """Win rate/expectancy for each previous-day type seen (PA-01), skipping
    trades with no price-action context recorded at all.
    """
    buckets: dict[str, list] = {}
    for trade in trades:
        label = (trade.pa_context or {}).get("prev_day_type")
        if label is None:
            continue
        buckets.setdefault(label, []).append(trade)
    return {label: _bucket_stats(ts) for label, ts in buckets.items()}


def stats_by_pattern_presence(trades) -> dict:
    """With vs without a PA-05 pattern recorded at the level at entry time."""
    with_pattern, without_pattern = [], []
    for trade in trades:
        ctx = trade.pa_context
        if ctx is None:
            continue
        (with_pattern if ctx.get("patterns") else without_pattern).append(trade)
    return {"with_pattern": _bucket_stats(with_pattern), "without_pattern": _bucket_stats(without_pattern)}


def stats_by_mode(trades) -> dict:
    """AI mode vs Python-only mode (PA-11)."""
    python_only, ai_mode = [], []
    for trade in trades:
        ctx = trade.pa_context
        if ctx is None:
            continue
        (python_only if ctx.get("python_only") else ai_mode).append(trade)
    return {"python_only": _bucket_stats(python_only), "ai_mode": _bucket_stats(ai_mode)}
