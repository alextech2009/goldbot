from analysis.distance_view import distance_view


def test_distance_view_basic_maths():
    result = distance_view(
        direction="buy", entry_price=2650.0, sl_price=2640.0, tp_price=2670.0,
        point=0.01, atr14=5.0, spread_price=0.5,
    )
    assert result["sl_distance_price"] == 10.0
    assert result["tp_distance_price"] == 20.0
    assert result["sl_distance_points"] == 1000.0
    assert result["sl_distance_atr"] == 2.0
    assert result["tp_distance_atr"] == 4.0
    assert result["spread_share_of_sl_pct"] == 5.0


def test_distance_view_handles_zero_atr_and_point():
    result = distance_view(
        direction="buy", entry_price=100.0, sl_price=99.0, tp_price=102.0,
        point=0.0, atr14=0.0, spread_price=0.1,
    )
    assert result["sl_distance_points"] == 0.0
    assert result["sl_distance_atr"] == 0.0
