from unittest.mock import Mock, patch

import pytest

from ai.claude_api_client import ClaudeApiError
from ai.models import AiCallLog, Briefing, RiskView, TradePlan
from ai.router import (
    _ordered_chain,
    _resolve_primary,
    analyze_headlines_routed,
    get_briefing,
    get_risk_view,
    get_trade_plan,
)
from core.settings_store import set_setting
from news.models import Headline, HeadlineSymbolEffect
from signals.card import SignalCard

pytestmark = pytest.mark.django_db


def _ctx():
    return Mock(bid=2650.0, ask=2650.5, m15_candles=[], h1_candles=[], pa=None)


def _card(**overrides):
    base = {
        "symbol": "XAUUSDm", "direction": "buy", "status": "AMBER", "status_reason": "r",
        "entry_price": 2650.0, "sl_price": 2640.0, "tp_price": 2670.0, "volume": 0.1, "r_multiple": 2.0,
        "checklist": [], "ai_score_pct": 65.0, "maths_score_pct": None, "checklist_score_pct": 50.0,
        "news_score_pct": 60.0, "overall_score_pct": 58.0,
    }
    base.update(overrides)
    return SignalCard(**base)


def test_ordered_chain_puts_primary_first_and_keeps_the_rest_in_order():
    chain = ["a", "b", "c"]
    assert _ordered_chain(chain, "c") == ["c", "a", "b"]


def test_ordered_chain_is_a_noop_when_primary_is_not_in_the_chain():
    chain = ["a", "b", "c"]
    assert _ordered_chain(chain, "unknown") == chain


def test_resolve_primary_translates_generic_claude_api_choice_per_task():
    assert _resolve_primary("trade_decision", "claude_api") == "claude_api_sonnet"
    assert _resolve_primary("briefing", "claude_api") == "claude_api_sonnet"
    assert _resolve_primary("news_tagging", "claude_api") == "claude_api_haiku"


def test_resolve_primary_leaves_other_choices_alone():
    assert _resolve_primary("trade_decision", "gemini") == "gemini"
    assert _resolve_primary("trade_decision", "claude_code") == "claude_code"


@patch("ai.router.get_configured_client")
@patch("ai.router._claude_api_client")
@patch("ai.router._claude_code_client")
def test_get_trade_plan_falls_through_to_the_first_provider_that_succeeds(
    mock_claude_code, mock_claude_api, mock_get_client,
):
    set_setting("ai_route_trade_decision", "claude_code")
    mock_claude_code.return_value = None  # disabled/unconfigured
    mock_claude_api.return_value = None  # neither tier configured
    mock_gemini_client = Mock()
    mock_gemini_client.generate_json.return_value = {
        "bias": "bullish", "confidence_pct": 70, "reason": "r", "scenario": "s",
        "suggested_sl_price": None, "suggested_tp_price": None,
    }
    mock_get_client.return_value = mock_gemini_client

    plan = get_trade_plan(_ctx(), "XAUUSD")

    assert isinstance(plan, TradePlan)
    assert plan.provider == "gemini"


@patch("ai.router.get_configured_client")
@patch("ai.router._claude_api_client")
@patch("ai.router._claude_code_client")
def test_get_trade_plan_returns_none_when_every_provider_fails(
    mock_claude_code, mock_claude_api, mock_get_client,
):
    set_setting("ai_route_trade_decision", "claude_code")
    mock_claude_code.return_value = None
    mock_claude_api.return_value = None
    mock_get_client.return_value = None

    assert get_trade_plan(_ctx(), "XAUUSD") is None
    assert TradePlan.objects.count() == 0


@patch("ai.router.get_configured_client")
@patch("ai.router._claude_api_client")
@patch("ai.router._claude_code_client")
def test_get_trade_plan_continues_past_a_raised_provider_error(
    mock_claude_code, mock_claude_api, mock_get_client,
):
    set_setting("ai_route_trade_decision", "claude_code")
    mock_claude_code.return_value = None

    def api_side_effect(tier):
        raise ClaudeApiError("boom")

    mock_claude_api.side_effect = api_side_effect
    mock_gemini_client = Mock()
    mock_gemini_client.generate_json.return_value = {
        "bias": "neutral", "confidence_pct": 40, "reason": "r", "scenario": "s",
        "suggested_sl_price": None, "suggested_tp_price": None,
    }
    mock_get_client.return_value = mock_gemini_client

    plan = get_trade_plan(_ctx(), "XAUUSD")
    assert isinstance(plan, TradePlan)
    assert plan.provider == "gemini"


@patch("ai.router.get_configured_client")
@patch("ai.router._claude_api_client")
@patch("ai.router._claude_code_client")
def test_get_briefing_falls_back_to_gemini_by_default(
    mock_claude_code, mock_claude_api, mock_get_client,
):
    set_setting("ai_route_briefing", "claude_code")
    mock_claude_code.return_value = None
    mock_claude_api.return_value = None
    mock_gemini_client = Mock()
    mock_gemini_client.generate_json.return_value = {
        "drivers": "d", "big_players": "b",
        "scenarios": [
            {"label": "bullish", "probability_pct": 34, "trigger": "t", "target_zone": "z"},
            {"label": "base", "probability_pct": 33, "trigger": "t", "target_zone": "z"},
            {"label": "bearish", "probability_pct": 33, "trigger": "t", "target_zone": "z"},
        ],
        "key_levels": [], "stay_out_reason": "r",
    }
    mock_get_client.return_value = mock_gemini_client

    briefing = get_briefing(_ctx(), "XAUUSD")
    assert isinstance(briefing, Briefing)
    assert briefing.provider == "gemini"


@patch("ai.router.get_configured_client")
@patch("ai.router._claude_api_client")
@patch("ai.router._claude_code_client")
def test_get_briefing_returns_none_when_every_provider_fails(
    mock_claude_code, mock_claude_api, mock_get_client,
):
    set_setting("ai_route_briefing", "claude_code")
    mock_claude_code.return_value = None
    mock_claude_api.return_value = None
    mock_get_client.return_value = None

    assert get_briefing(_ctx(), "XAUUSD") is None
    assert Briefing.objects.count() == 0


@patch("ai.router.get_configured_client")
@patch("ai.router._claude_api_client")
@patch("ai.router._claude_code_client")
def test_get_risk_view_falls_back_to_gemini_by_default(
    mock_claude_code, mock_claude_api, mock_get_client,
):
    set_setting("ai_route_risk_view", "claude_code")
    mock_claude_code.return_value = None
    mock_claude_api.return_value = None
    mock_gemini_client = Mock()
    mock_gemini_client.generate_json.return_value = {"view": "A reasonable trade with one soft spot."}
    mock_get_client.return_value = mock_gemini_client

    view = get_risk_view(_card(), "XAUUSD")
    assert isinstance(view, RiskView)
    assert view.provider == "gemini"
    assert view.direction == "buy"
    assert view.status == "AMBER"


@patch("ai.router.get_configured_client")
@patch("ai.router._claude_api_client")
@patch("ai.router._claude_code_client")
def test_get_risk_view_returns_none_when_every_provider_fails(
    mock_claude_code, mock_claude_api, mock_get_client,
):
    set_setting("ai_route_risk_view", "claude_code")
    mock_claude_code.return_value = None
    mock_claude_api.return_value = None
    mock_get_client.return_value = None

    assert get_risk_view(_card(), "XAUUSD") is None
    assert RiskView.objects.count() == 0


@patch("ai.router.get_configured_client")
@patch("ai.router._claude_api_client")
def test_get_risk_view_continues_past_a_raised_provider_error(mock_claude_api, mock_get_client):
    set_setting("ai_route_risk_view", "claude_api")

    def api_side_effect(tier):
        raise ClaudeApiError("boom")

    mock_claude_api.side_effect = api_side_effect
    mock_gemini_client = Mock()
    mock_gemini_client.generate_json.return_value = {"view": "A reasonable trade with one soft spot."}
    mock_get_client.return_value = mock_gemini_client

    view = get_risk_view(_card(), "XAUUSD")
    assert isinstance(view, RiskView)
    assert view.provider == "gemini"


def _headline(**kwargs):
    defaults = {
        "headline": "Fed signals rate pause", "summary": "s",
        "url": f"https://x.test/{kwargs.get('content_hash', 'h')}",
        "content_hash": kwargs.get("content_hash", "h"), "analyzed": True, "impact_score": 80,
    }
    defaults.update(kwargs)
    return Headline.objects.create(**defaults)


@patch("ai.router.analyze_headlines")
@patch("ai.router.get_configured_client")
def test_analyze_headlines_routed_tries_gemini_first_and_stops_on_success(
    mock_get_client, mock_analyze,
):
    set_setting("ai_route_news_tagging", "gemini")
    set_setting("ai_news_web_search_enabled", False)
    mock_get_client.return_value = Mock()
    mock_analyze.return_value = 1
    headlines = [_headline(content_hash="a")]

    updated = analyze_headlines_routed(headlines)

    assert updated == 1
    mock_analyze.assert_called_once()


@patch("ai.router._claude_api_client")
@patch("ai.router.analyze_headlines")
@patch("ai.router.get_configured_client")
def test_analyze_headlines_routed_falls_through_to_claude_api_haiku(
    mock_get_client, mock_analyze, mock_claude_api,
):
    set_setting("ai_route_news_tagging", "gemini")
    set_setting("ai_news_web_search_enabled", False)
    mock_get_client.return_value = None  # Gemini unconfigured
    mock_claude_api_client = Mock()
    mock_claude_api.return_value = mock_claude_api_client
    mock_analyze.return_value = 1
    headlines = [_headline(content_hash="b")]

    updated = analyze_headlines_routed(headlines)

    assert updated == 1
    mock_analyze.assert_called_once_with(mock_claude_api_client, headlines, open_trade_direction=None)


@patch("ai.router._claude_api_client")
@patch("ai.router.get_configured_client")
def test_analyze_headlines_routed_returns_zero_when_every_provider_fails(
    mock_get_client, mock_claude_api,
):
    set_setting("ai_route_news_tagging", "gemini")
    mock_get_client.return_value = None
    mock_claude_api.return_value = None

    assert analyze_headlines_routed([_headline(content_hash="c")]) == 0


@patch("ai.router._claude_api_client")
@patch("ai.router.analyze_headlines")
@patch("ai.router.get_configured_client")
def test_web_search_cross_check_is_skipped_when_disabled(
    mock_get_client, mock_analyze, mock_claude_api,
):
    set_setting("ai_route_news_tagging", "gemini")
    set_setting("ai_news_web_search_enabled", False)
    mock_get_client.return_value = Mock()
    mock_analyze.return_value = 1
    headline = _headline(content_hash="d")

    analyze_headlines_routed([headline])

    mock_claude_api.assert_not_called()
    headline.refresh_from_db()
    assert headline.web_search_summary == ""


@patch("ai.router._claude_api_client")
@patch("ai.router.analyze_headlines")
@patch("ai.router.get_configured_client")
def test_web_search_cross_check_skips_headlines_below_the_impact_threshold(
    mock_get_client, mock_analyze, mock_claude_api,
):
    set_setting("ai_route_news_tagging", "gemini")
    set_setting("ai_news_web_search_enabled", True)
    set_setting("ai_news_web_search_min_impact", 70)
    set_setting("ai_news_web_search_daily_cap", 8)
    mock_get_client.return_value = Mock()
    mock_analyze.return_value = 1
    mock_search_client = Mock()
    mock_claude_api.return_value = mock_search_client
    low_impact = _headline(content_hash="e", impact_score=50)

    analyze_headlines_routed([low_impact])

    mock_search_client.generate_json_with_search.assert_not_called()
    low_impact.refresh_from_db()
    assert low_impact.web_search_summary == ""


@patch("ai.router._claude_api_client")
@patch("ai.router.analyze_headlines")
@patch("ai.router.get_configured_client")
def test_web_search_cross_check_fires_for_a_qualifying_headline_and_is_additive(
    mock_get_client, mock_analyze, mock_claude_api,
):
    set_setting("ai_route_news_tagging", "gemini")
    set_setting("ai_news_web_search_enabled", True)
    set_setting("ai_news_web_search_min_impact", 70)
    set_setting("ai_news_web_search_daily_cap", 8)
    mock_get_client.return_value = Mock()
    mock_analyze.return_value = 1
    mock_search_client = Mock()
    sources = [{"title": "Reuters", "url": "https://reuters.example/x"}]
    mock_search_client.generate_json_with_search.return_value = {"summary": "sources agree", "sources": sources}
    mock_claude_api.return_value = mock_search_client
    headline = _headline(content_hash="f", impact_score=90, why="original why")
    HeadlineSymbolEffect.objects.create(headline=headline, symbol="XAUUSD", affects=True, direction="bullish")

    analyze_headlines_routed([headline])

    headline.refresh_from_db()
    assert headline.web_search_summary == "sources agree"
    assert headline.web_search_sources == sources
    # strictly additive: ordinary analysis fields untouched by the cross-check
    assert headline.why == "original why"
    assert headline.direction_for("XAUUSD") == "bullish"


@patch("ai.router._claude_api_client")
@patch("ai.router.analyze_headlines")
@patch("ai.router.get_configured_client")
def test_web_search_cross_check_respects_the_daily_cap(
    mock_get_client, mock_analyze, mock_claude_api,
):
    set_setting("ai_route_news_tagging", "gemini")
    set_setting("ai_news_web_search_enabled", True)
    set_setting("ai_news_web_search_min_impact", 70)
    set_setting("ai_news_web_search_daily_cap", 1)
    mock_get_client.return_value = Mock()
    mock_analyze.return_value = 1
    mock_search_client = Mock()
    mock_search_client.generate_json_with_search.return_value = {"summary": "s", "sources": []}
    mock_claude_api.return_value = mock_search_client

    # One cross-check already logged today exhausts the shared daily cap.
    AiCallLog.objects.create(purpose="headline_web_search", provider="claude_api", success=True)
    headline = _headline(content_hash="g", impact_score=90)

    analyze_headlines_routed([headline])

    mock_search_client.generate_json_with_search.assert_not_called()
    headline.refresh_from_db()
    assert headline.web_search_summary == ""
