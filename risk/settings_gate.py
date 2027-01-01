"""FR-RISK-19: a risk setting change that tightens a limit takes effect
immediately; a change that loosens a limit only takes effect from the next
trading day. This is about *writing* a setting (unlike risk/engine.py,
which only ever reads settings while evaluating a trade).

"Tighter" means more restrictive — risking less, requiring more confidence,
needing more margin headroom, and so on — never about the raw direction of
the number itself, since some settings get tighter as they go up (minimum
reward:risk, say) and others as they go down (max risk %).
"""

from datetime import timedelta

from django.utils import timezone

from core.settings_store import get_setting, set_setting

# Settings where a smaller number is the tighter (more restrictive) limit.
_LOWER_IS_TIGHTER = {
    "max_risk_pct",
    "max_risk_abs_usd",
    "daily_loss_pct",
    "weekly_loss_pct",
    "drawdown_pct",
    "losing_streak_count",
    "max_positions_per_symbol",
    "max_positions_total",
    "margin_usage_max_pct",
    "max_trades_per_day",
    "sl_atr_max_mult",
    "global_open_risk_pct",
}

# Settings where a larger number is the tighter (more restrictive) limit.
_HIGHER_IS_TIGHTER = {
    "reward_min",
    "losing_streak_cooldown_minutes",
    "revenge_cooldown_minutes",
    "margin_level_min_pct",
    "balance_floor_usd",
    "ai_confidence_min_pct",
    "min_demo_trades_for_live",
    "sl_atr_min_mult",
}

# Per-symbol dict settings, compared key by key.
_DICT_SETTINGS = {"spread_max_points"}


def _spread_limits_tighter_or_equal(old_value: dict, new_value: dict) -> bool:
    for symbol in set(old_value) | set(new_value):
        old_limit = old_value.get(symbol, float("inf"))
        new_limit = new_value.get(symbol, float("inf"))
        if new_limit > old_limit:
            return False
    return True


def _is_tighter_or_equal(bare_key: str, old_value, new_value) -> bool:
    if bare_key in _DICT_SETTINGS:
        return _spread_limits_tighter_or_equal(old_value, new_value)
    if bare_key in _LOWER_IS_TIGHTER:
        return new_value <= old_value
    if bare_key in _HIGHER_IS_TIGHTER:
        return new_value >= old_value
    raise KeyError(f"No tighten/loosen direction registered for risk setting {bare_key!r}")


def _next_trading_day_start(now):
    next_day = (now + timedelta(days=1)).replace(hour=0, minute=0, second=0, microsecond=0)
    while next_day.weekday() >= 5:  # Saturday=5, Sunday=6 — forex markets are closed.
        next_day += timedelta(days=1)
    return next_day


def set_risk_setting(key: str, value, user=None, now=None):
    """Write a risk_* setting, applying FR-RISK-19's tighten-now /
    loosen-next-trading-day rule. `key` may be given with or without the
    "risk_" prefix.
    """
    bare_key = key.removeprefix("risk_")
    full_key = f"risk_{bare_key}"

    now = now or timezone.now()
    try:
        current = get_setting(full_key)
    except KeyError:
        current = None

    if current is None or _is_tighter_or_equal(bare_key, current, value):
        effective_from = now
    else:
        effective_from = _next_trading_day_start(now)

    return set_setting(full_key, value, user=user, effective_from=effective_from)
