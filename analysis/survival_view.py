"""FR-ANL-05: how many losses in a row at this trade's size would hit the
daily loss limit, the weekly loss limit and the drawdown kill switch, and
the historical chance of a streak that long (given this symbol's
historical win rate as a Bernoulli probability).
"""

import math


def _losses_to_hit(limit_pct: float, risk_pct_per_trade: float) -> int | None:
    if risk_pct_per_trade <= 0:
        return None
    return math.ceil(limit_pct / risk_pct_per_trade)


def survival_view(*, risk_pct_per_trade: float, daily_loss_pct: float,
                   weekly_loss_pct: float, drawdown_pct: float, win_rate: float | None) -> dict:
    losses_to_daily = _losses_to_hit(daily_loss_pct, risk_pct_per_trade)
    losses_to_weekly = _losses_to_hit(weekly_loss_pct, risk_pct_per_trade)
    losses_to_kill_switch = _losses_to_hit(drawdown_pct, risk_pct_per_trade)

    def chance_of_streak(n):
        if n is None or win_rate is None:
            return None
        return (1 - win_rate) ** n * 100

    return {
        "losses_to_hit_daily_limit": losses_to_daily,
        "losses_to_hit_weekly_limit": losses_to_weekly,
        "losses_to_hit_kill_switch": losses_to_kill_switch,
        "historical_chance_of_daily_streak_pct": chance_of_streak(losses_to_daily),
        "historical_chance_of_weekly_streak_pct": chance_of_streak(losses_to_weekly),
        "historical_chance_of_kill_switch_streak_pct": chance_of_streak(losses_to_kill_switch),
    }
