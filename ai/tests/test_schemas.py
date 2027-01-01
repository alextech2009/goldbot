from ai.schemas import validate_briefing, validate_headline_batch, validate_risk_view, validate_trade_plan
from news.symbols import CANONICAL_SYMBOLS

VALID_HEADLINE_ITEM = {
    "index": 0,
    "effects": {
        symbol: {"affects": symbol == "XAUUSD", "direction": "bullish" if symbol == "XAUUSD" else "neutral"}
        for symbol in CANONICAL_SYMBOLS
    },
    "why": "Fed hints at cuts", "impact_score": 70,
    "confidence_pct": 65, "horizon": "hours", "trade_effect": "not_relevant", "trade_effect_why": "n/a",
}

VALID_TRADE_PLAN = {
    "bias": "bullish", "confidence_pct": 70, "reason": "Trend plus news agree.",
    "scenario": "Price breaks above resistance.", "suggested_sl_price": 2600.0, "suggested_tp_price": 2650.0,
}

VALID_BRIEFING = {
    "drivers": "Markets are driven by Fed expectations.",
    "big_players": "Funds are likely long.",
    "scenarios": [
        {"label": "bullish", "probability_pct": 35, "trigger": "break above 2650", "target_zone": "2680-2700"},
        {"label": "base", "probability_pct": 40, "trigger": "range bound", "target_zone": "2620-2650"},
        {"label": "bearish", "probability_pct": 25, "trigger": "break below 2600", "target_zone": "2570-2590"},
    ],
    "key_levels": [{"label": "Swing high", "price": 2650.0}],
    "stay_out_reason": "Ahead of FOMC.",
}


def test_valid_headline_batch_passes():
    assert validate_headline_batch({"analyses": [VALID_HEADLINE_ITEM]}, {0})


def test_headline_batch_missing_index_fails():
    assert not validate_headline_batch({"analyses": [{}]}, {0})


def test_headline_batch_wrong_indices_fails():
    assert not validate_headline_batch({"analyses": [VALID_HEADLINE_ITEM]}, {0, 1})


def test_headline_batch_not_a_dict_fails():
    assert not validate_headline_batch([VALID_HEADLINE_ITEM], {0})


def test_headline_batch_bad_direction_fails():
    bad_effects = dict(VALID_HEADLINE_ITEM["effects"], XAUUSD={"affects": True, "direction": "up"})
    item = dict(VALID_HEADLINE_ITEM, effects=bad_effects)
    assert not validate_headline_batch({"analyses": [item]}, {0})


def test_headline_batch_missing_a_symbol_in_effects_fails():
    incomplete_effects = dict(VALID_HEADLINE_ITEM["effects"])
    del incomplete_effects["EURUSD"]
    item = dict(VALID_HEADLINE_ITEM, effects=incomplete_effects)
    assert not validate_headline_batch({"analyses": [item]}, {0})


def test_headline_batch_impact_out_of_range_fails():
    item = dict(VALID_HEADLINE_ITEM, impact_score=150)
    assert not validate_headline_batch({"analyses": [item]}, {0})


def test_valid_trade_plan_passes():
    assert validate_trade_plan(VALID_TRADE_PLAN)


def test_trade_plan_bad_bias_fails():
    assert not validate_trade_plan(dict(VALID_TRADE_PLAN, bias="up"))


def test_trade_plan_null_sl_tp_is_ok():
    assert validate_trade_plan(dict(VALID_TRADE_PLAN, suggested_sl_price=None, suggested_tp_price=None))


def test_trade_plan_non_numeric_sl_fails():
    assert not validate_trade_plan(dict(VALID_TRADE_PLAN, suggested_sl_price="2600"))


def test_trade_plan_confidence_out_of_range_fails():
    assert not validate_trade_plan(dict(VALID_TRADE_PLAN, confidence_pct=150))


def test_valid_briefing_passes():
    assert validate_briefing(VALID_BRIEFING)


def test_briefing_probabilities_not_summing_to_100_fails():
    bad = dict(VALID_BRIEFING, scenarios=[dict(s) for s in VALID_BRIEFING["scenarios"]])
    bad["scenarios"][0]["probability_pct"] = 10
    assert not validate_briefing(bad)


def test_briefing_missing_scenarios_fails():
    assert not validate_briefing(dict(VALID_BRIEFING, scenarios=[]))


def test_briefing_bad_key_level_fails():
    bad = dict(VALID_BRIEFING, key_levels=[{"label": "x", "price": "not a number"}])
    assert not validate_briefing(bad)


def test_briefing_not_a_dict_fails():
    assert not validate_briefing(["not", "a", "dict"])


def test_valid_risk_view_passes():
    assert validate_risk_view({"view": "This trade looks reasonable but ADX is just under the floor."})


def test_risk_view_too_short_fails():
    assert not validate_risk_view({"view": "short"})


def test_risk_view_too_long_fails():
    assert not validate_risk_view({"view": "x" * 1501})


def test_risk_view_missing_text_fails():
    assert not validate_risk_view({})


def test_risk_view_not_a_dict_fails():
    assert not validate_risk_view("a string, not a dict")
