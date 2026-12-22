from analysis.money_view import money_view


def test_buy_money_view():
    result = money_view(
        direction="buy", entry_price=2650.0, sl_price=2640.0, tp_price=2670.0,
        volume=0.1, contract_size=100.0, balance=1000.0, usd_to_ngn=1500.0,
    )
    assert result["loss_at_sl_usd"] == 100.0  # 10 price points * 0.1 lot * 100 contract size
    assert result["gain_at_tp_usd"] == 200.0
    assert result["loss_at_sl_ngn"] == 150000.0
    assert result["loss_pct_of_balance"] == 10.0
    assert result["reward_risk"] == 2.0


def test_sell_money_view_uses_absolute_distances():
    result = money_view(
        direction="sell", entry_price=2650.0, sl_price=2660.0, tp_price=2630.0,
        volume=0.1, contract_size=100.0, balance=1000.0, usd_to_ngn=1500.0,
    )
    assert result["loss_at_sl_usd"] == 100.0
    assert result["gain_at_tp_usd"] == 200.0


def test_zero_balance_does_not_divide_by_zero():
    result = money_view(
        direction="buy", entry_price=100.0, sl_price=99.0, tp_price=102.0,
        volume=0.1, contract_size=100.0, balance=0.0, usd_to_ngn=1500.0,
    )
    assert result["loss_pct_of_balance"] == 0.0
