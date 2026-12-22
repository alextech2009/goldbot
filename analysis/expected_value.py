"""FR-ANL-04: expected value per trade and per 20 trades, after costs, plus
the breakeven win rate vs. the historical win rate.
"""


def expected_value(*, win_rate: float | None, loss_usd: float, gain_usd: float,
                    commission_usd: float = 0.0, reward_risk: float = 0.0) -> dict:
    breakeven_win_rate = 1 / (1 + reward_risk) if reward_risk > 0 else None

    if win_rate is None:
        return {
            "ev_per_trade_usd": None,
            "ev_per_20_trades_usd": None,
            "breakeven_win_rate_pct": (breakeven_win_rate * 100) if breakeven_win_rate is not None else None,
            "historical_win_rate_pct": None,
        }

    ev_per_trade = win_rate * gain_usd - (1 - win_rate) * loss_usd - commission_usd
    return {
        "ev_per_trade_usd": ev_per_trade,
        "ev_per_20_trades_usd": ev_per_trade * 20,
        "breakeven_win_rate_pct": (breakeven_win_rate * 100) if breakeven_win_rate is not None else None,
        "historical_win_rate_pct": win_rate * 100,
    }
