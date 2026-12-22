from analysis.sl_preview import is_tighter, preview_sl_move


def test_is_tighter_for_buy():
    assert is_tighter("buy", candidate_sl=2645.0, existing_sl=2640.0) is True
    assert is_tighter("buy", candidate_sl=2635.0, existing_sl=2640.0) is False


def test_is_tighter_for_sell():
    assert is_tighter("sell", candidate_sl=2655.0, existing_sl=2660.0) is True
    assert is_tighter("sell", candidate_sl=2665.0, existing_sl=2660.0) is False


def test_preview_rejects_a_widening_move():
    result = preview_sl_move(
        direction="buy", entry_price=2650.0, existing_sl=2640.0, candidate_sl=2635.0,
        tp_price=2670.0, volume=0.1, contract_size=100.0, balance=1000.0,
        usd_to_ngn=1500.0, point=0.01, atr14=5.0, spread_price=0.5,
    )
    assert result["allowed"] is False


def test_preview_allows_a_tightening_move():
    result = preview_sl_move(
        direction="buy", entry_price=2650.0, existing_sl=2640.0, candidate_sl=2645.0,
        tp_price=2670.0, volume=0.1, contract_size=100.0, balance=1000.0,
        usd_to_ngn=1500.0, point=0.01, atr14=5.0, spread_price=0.5,
    )
    assert result["allowed"] is True
    assert result["money"]["loss_at_sl_usd"] == 50.0
