from analysis.survival_view import survival_view


def test_losses_to_hit_limits_round_up():
    result = survival_view(
        risk_pct_per_trade=2.0, daily_loss_pct=5.0, weekly_loss_pct=10.0,
        drawdown_pct=15.0, win_rate=0.5,
    )
    assert result["losses_to_hit_daily_limit"] == 3  # ceil(5/2)
    assert result["losses_to_hit_weekly_limit"] == 5  # ceil(10/2)
    assert result["losses_to_hit_kill_switch"] == 8  # ceil(15/2)


def test_historical_chance_of_streak_uses_loss_rate_power():
    result = survival_view(
        risk_pct_per_trade=2.0, daily_loss_pct=4.0, weekly_loss_pct=4.0,
        drawdown_pct=4.0, win_rate=0.5,
    )
    # losses_to_hit == 2, loss rate 0.5 -> 0.5**2 == 25%
    assert round(result["historical_chance_of_daily_streak_pct"], 2) == 25.0


def test_no_win_rate_gives_no_historical_chance():
    result = survival_view(
        risk_pct_per_trade=2.0, daily_loss_pct=5.0, weekly_loss_pct=10.0,
        drawdown_pct=15.0, win_rate=None,
    )
    assert result["historical_chance_of_daily_streak_pct"] is None


def test_zero_risk_per_trade_returns_none_counts():
    result = survival_view(
        risk_pct_per_trade=0.0, daily_loss_pct=5.0, weekly_loss_pct=10.0,
        drawdown_pct=15.0, win_rate=0.5,
    )
    assert result["losses_to_hit_daily_limit"] is None
