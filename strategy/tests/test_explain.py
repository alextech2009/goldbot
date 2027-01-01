from strategy import explain
from strategy.context import StrategyContext

SETTINGS = {
    "session_start": "00:00", "session_end": "23:59", "max_run_minutes": 1440,
    "adx_min": 20.0, "atr_percentile_min": 20.0, "atr_percentile_max": 90.0,
    "pullback_atr_mult": 0.3, "rsi_overbought": 75.0, "rsi_oversold": 25.0,
    "news_confidence_min_pct": 60.0, "spread_max_points": {}, "tp_min_r": 1.5,
    "recent_momentum_check_enabled": False,
}


def _ctx(**overrides):
    base = {
        "symbol": "XAUUSDm", "now": None, "bid": 2650.0, "ask": 2650.3, "spread_points": 10.0, "point": 0.01,
        "h1_candles": [], "m15_candles": [], "m5_candles": [],
        "news_blackout_active": False, "news_bias": None, "news_confidence_pct": None,
        "settings": dict(SETTINGS),
    }
    base.update(overrides)
    if base["now"] is None:
        from datetime import UTC, datetime
        base["now"] = datetime(2026, 1, 7, 14, 30, tzinfo=UTC)
    return StrategyContext(**base)


def test_explain_direction_includes_every_check_and_a_fix_for_each_failure():
    ctx = _ctx()
    result = explain.explain_direction(ctx, "buy")
    assert result["direction"] == "buy"
    assert not result["all_passed"]  # no candle history at all -> several checks fail
    for check in result["checks"]:
        if not check["passed"]:
            assert check["fix"] != ""


def test_explain_direction_near_miss_is_none_when_several_checks_fail():
    ctx = _ctx()
    result = explain.explain_direction(ctx, "buy")
    assert result["near_miss"] is None  # many checks fail with no candle history at all


def test_opposite_direction():
    assert explain.opposite_direction("buy") == "sell"
    assert explain.opposite_direction("sell") == "buy"
