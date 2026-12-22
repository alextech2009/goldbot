from analysis.expected_value import expected_value


def test_positive_ev_when_win_rate_beats_breakeven():
    result = expected_value(win_rate=0.6, loss_usd=100.0, gain_usd=200.0, commission_usd=1.0, reward_risk=2.0)
    # 0.6*200 - 0.4*100 - 1 = 120 - 40 - 1 = 79
    assert result["ev_per_trade_usd"] == 79.0
    assert result["ev_per_20_trades_usd"] == 1580.0
    assert round(result["breakeven_win_rate_pct"], 2) == 33.33
    assert result["historical_win_rate_pct"] == 60.0


def test_negative_ev_when_win_rate_below_breakeven():
    result = expected_value(win_rate=0.2, loss_usd=100.0, gain_usd=200.0, reward_risk=2.0)
    assert result["ev_per_trade_usd"] < 0


def test_unknown_win_rate_returns_none_ev():
    result = expected_value(win_rate=None, loss_usd=100.0, gain_usd=200.0, reward_risk=2.0)
    assert result["ev_per_trade_usd"] is None
    assert result["historical_win_rate_pct"] is None
    assert result["breakeven_win_rate_pct"] is not None


def test_zero_reward_risk_gives_no_breakeven_rate():
    result = expected_value(win_rate=0.5, loss_usd=100.0, gain_usd=0.0, reward_risk=0.0)
    assert result["breakeven_win_rate_pct"] is None
