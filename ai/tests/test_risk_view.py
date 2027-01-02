from unittest.mock import Mock

import pytest

from ai.models import RiskView
from ai.risk_view import build_data_package, build_prompt, generate_risk_view, parse_risk_view_text
from signals.card import SignalCard

pytestmark = pytest.mark.django_db


def _card(**overrides):
    base = {
        "symbol": "XAUUSDm", "direction": "buy", "status": "AMBER",
        "status_reason": "Market regime (ADX/ATR): ADX 18.9 is below the 20.0 minimum.",
        "entry_price": 2650.0, "sl_price": 2640.0, "tp_price": 2670.0, "volume": 0.1, "r_multiple": 2.0,
        "checklist": [
            {"rule_id": "STRAT-00", "label": "Market hours", "passed": True, "reason": "ok"},
            {"rule_id": "STRAT-03", "label": "Market regime (ADX/ATR)", "passed": False,
             "reason": "ADX 18.9 is below the 20.0 minimum."},
        ],
        "near_miss": "Almost: only ADX is short (18.9 / 20.0).", "ev_usd": 5.0, "risk_rejections": [],
        "ai_score_pct": 65.0, "maths_score_pct": None, "checklist_score_pct": 50.0, "news_score_pct": 60.0,
        "overall_score_pct": 58.0,
    }
    base.update(overrides)
    return SignalCard(**base)


def test_build_prompt_includes_the_signal_scores_and_failed_checks():
    prompt = build_prompt(_card(), "XAUUSD")
    assert "BUY XAUUSD @ 2650.0" in prompt
    assert "SL 2640.0" in prompt
    assert "AMBER" in prompt
    assert "ADX 18.9 is below the 20.0 minimum." in prompt
    assert "AI confidence 65%" in prompt


def test_build_prompt_says_none_failed_when_every_check_passes():
    passing = _card(checklist=[{"rule_id": "STRAT-00", "label": "Market hours", "passed": True, "reason": "ok"}])
    prompt = build_prompt(passing, "XAUUSD")
    assert "(none — every strategy check passes)" in prompt


def test_build_prompt_handles_a_wait_card_with_no_entry_levels():
    wait_card = _card(direction=None, status="WAIT", entry_price=None, sl_price=None, tp_price=None,
                       volume=None, r_multiple=None, checklist=[])
    prompt = build_prompt(wait_card, "XAUUSD")
    assert "WAIT XAUUSD @ n/a" in prompt


def test_generate_risk_view_stores_a_view_on_success():
    client = Mock()
    client.generate_json.return_value = {"view": "A reasonable trade with one soft spot: ADX is just under the floor."}
    view = generate_risk_view(client, _card(), "XAUUSD")
    assert isinstance(view, RiskView)
    assert view.symbol == "XAUUSD"
    assert view.direction == "buy"
    assert view.status == "AMBER"
    assert RiskView.objects.count() == 1


def test_generate_risk_view_returns_none_and_stores_nothing_on_failure():
    client = Mock()
    client.generate_json.return_value = None
    assert generate_risk_view(client, _card(), "XAUUSD") is None
    assert RiskView.objects.count() == 0


def test_build_data_package_never_includes_passing_checks_as_failed():
    package = build_data_package(_card(), "XAUUSD")
    assert len(package["failed_checks"]) == 1
    assert package["failed_checks"][0]["rule_id"] == "STRAT-03"
    assert package["scores"]["ai_confidence_pct"] == 65.0


# Screenshot-fixes round item 2: the model sometimes answers with JSON
# instead of the requested plain prose — parse_risk_view_text turns that
# into the same readable parts a plain-prose answer would give.


def test_parse_risk_view_text_passes_plain_prose_through_as_reasoning():
    parsed = parse_risk_view_text("A reasonable trade with one soft spot: ADX is just under the floor.")
    assert parsed["verdict"] is None
    assert parsed["reasoning"] == "A reasonable trade with one soft spot: ADX is just under the floor."
    assert parsed["key_risks"] == []
    assert parsed["confidence_pct"] is None


def test_parse_risk_view_text_extracts_verdict_reasoning_and_key_risks_from_json():
    raw = (
        '{"verdict": "SELL", "confidence": 28, "reasoning": "Momentum has turned down.", '
        '"key_risks": ["Low liquidity", "News event in 2 hours"]}'
    )
    parsed = parse_risk_view_text(raw)
    assert parsed["verdict"] == "SELL"
    assert parsed["reasoning"] == "Momentum has turned down."
    assert parsed["key_risks"] == ["Low liquidity", "News event in 2 hours"]
    assert parsed["confidence_pct"] == 28.0


def test_parse_risk_view_text_handles_a_markdown_code_fence():
    raw = '```json\n{"verdict": "BUY", "reasoning": "Trend is up."}\n```'
    parsed = parse_risk_view_text(raw)
    assert parsed["verdict"] == "BUY"
    assert parsed["reasoning"] == "Trend is up."


def test_parse_risk_view_text_falls_back_gracefully_on_malformed_json():
    parsed = parse_risk_view_text("{not really json")
    assert parsed["verdict"] is None
    assert parsed["reasoning"] == "{not really json"
