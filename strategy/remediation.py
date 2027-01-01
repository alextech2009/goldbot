"""Plain-English "what would fix it" text and near-miss detection for
`strategy.engine.evaluate_direction_verbose`'s check results. UI/
explanation only — the real gating path never reads this module, so
nothing here can loosen a rule; it only describes, in words, the gap a
check's own numbers already show.
"""

from strategy.engine import CheckResult

_NEAR_MISS_FRACTION = 0.10

# rule_id -> (value key, limit key) in CheckResult.data, for checks whose
# failure is "one number below/above one limit." Checks without a clean
# single (value, limit) pair (market hours, news blackout, missing
# history, ...) are never flagged as near misses — guessing a percentage
# for those would be more misleading than saying nothing.
_NEAR_MISS_PAIRS = {
    "STRAT-03": ("adx", "adx_min"),
    "STRAT-05": ("confidence_pct", "min_confidence_pct"),
    "STRAT-06": ("rsi", "rsi_limit"),
    "STRAT-07": ("spread_points", "max_points"),
    "STRAT-RR": ("r_multiple", "min_r"),
}


def is_near_miss(check: CheckResult) -> bool:
    """True if a failed check's value is within 10% of its own limit."""
    if check.passed:
        return False
    pair = _NEAR_MISS_PAIRS.get(check.rule_id)
    if pair is None:
        return False
    value_key, limit_key = pair
    value = check.data.get(value_key)
    limit = check.data.get(limit_key)
    if value is None or limit is None or limit == 0:
        return False
    return abs(value - limit) / abs(limit) <= _NEAR_MISS_FRACTION


def near_miss_summary(checks: list[CheckResult]) -> str | None:
    """"Almost: only X is short (18.9 / 20)" when exactly one check
    failed and it was a near miss — None otherwise (including when
    several checks failed, per the spec: only a single near miss counts).
    """
    failed = [c for c in checks if not c.passed]
    if len(failed) != 1 or not is_near_miss(failed[0]):
        return None
    check = failed[0]
    value_key, limit_key = _NEAR_MISS_PAIRS[check.rule_id]
    value, limit = check.data[value_key], check.data[limit_key]
    return f"Almost: only {check.label} is short ({value:.1f} / {limit:.1f})."


def suggest_fix(check: CheckResult, settings: dict) -> str:
    """One plain-English line on what would make this specific failed
    check pass. Returns "" for a passed check or one with no known fix
    text yet (never raises on an unrecognised rule_id).
    """
    if check.passed:
        return ""
    data = check.data

    if check.rule_id == "STRAT-00":
        return "Wait for the market to open."
    if check.rule_id == "STRAT-JPY":
        pause_hours = settings.get("jpy_intervention_pause_hours", 2.0)
        return f"Wait out the intervention-risk pause (up to {pause_hours:g}h after the spike)."
    if check.rule_id == "STRAT-01":
        start = settings.get("session_start", "14:00")
        end = settings.get("session_end", "18:00")
        return f"Try again inside the trading session window ({start}-{end})."
    if check.rule_id == "STRAT-02":
        return "Try again once the news blackout window passes."
    if check.rule_id == "STRAT-03":
        if "adx_min" in data:
            return f"Wait for ADX above {data['adx_min']:.0f} (usually picks up at London/New York open)."
        if "atr_percentile_min" in data:
            return "Wait for volatility to come back into its normal range."
        return "Wait for enough price history to assess the market regime."
    if check.rule_id == "STRAT-04":
        wanted = data.get("h1_direction") or data.get("m15_direction")
        return f"Wait for H1 and M15 trend to agree{f' on {wanted}' if wanted else ''}."
    if check.rule_id == "STRAT-MOM":
        return "Wait for the last 10 minutes' momentum to stop moving against this direction."
    if check.rule_id == "STRAT-05":
        if "min_confidence_pct" in data:
            return f"Wait for AI/news confidence above {data['min_confidence_pct']:.0f}%."
        return "Wait for AI/news bias to agree with this direction."
    if check.rule_id == "STRAT-06":
        if "rsi_limit" in data:
            return "Wait for RSI to come off the extreme."
        if "touch_distance" in data:
            return "Wait for price to pull back to the M15 EMA20."
        return "Wait for the next M5 candle to close back in this direction."
    if check.rule_id == "STRAT-07":
        return f"Try again once the spread is back under {data.get('max_points', 0):.0f} points."
    if check.rule_id == "STRAT-PA":
        return "Wait for a stronger AI vote, or for yesterday's day-type filter to age out."
    if check.rule_id == "STRAT-RR":
        r_multiple = data.get("r_multiple", 0)
        min_r = data.get("min_r", 0)
        return f"Reward:risk {r_multiple:.2f} is below the {min_r:.1f} minimum — needs a different stop or target."
    return ""
