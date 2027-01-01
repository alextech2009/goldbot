from unittest.mock import Mock, patch

import pytest
from django.utils import timezone

from ai.jobs import (
    evaluate_ai_accuracy,
    generate_briefing_now,
    refresh_risk_views,
    refresh_trade_plans_and_briefings,
)
from ai.models import Briefing, PredictionOutcome, RiskView, TradePlan
from core.settings_store import set_setting
from marketdata.models import CandleBar
from mt5.mock_client import MockMT5Client
from signals.card import SignalCard

pytestmark = pytest.mark.django_db


def _card(**overrides):
    base = {
        "symbol": "XAUUSDm", "direction": "buy", "status": "AMBER", "status_reason": "r",
        "entry_price": 2650.0, "sl_price": 2640.0, "tp_price": 2670.0, "volume": 0.1, "r_multiple": 2.0,
        "checklist": [], "ai_score_pct": 65.0, "maths_score_pct": None, "checklist_score_pct": 50.0,
        "news_score_pct": 60.0, "overall_score_pct": 58.0,
    }
    base.update(overrides)
    return SignalCard(**base)


def connected_client():
    client = MockMT5Client()
    client.connect(login=1, password="x", server="demo")
    return client


def seed_candles(symbol="XAUUSDm", count=20):
    base_time = 1_700_000_000
    rows = [
        CandleBar(
            symbol=symbol, timeframe=tf, time=base_time + i * 900,
            open=2650.0, high=2651.0, low=2649.0, close=2650.5, volume=10,
        )
        for tf in ("H1", "M15", "M5")
        for i in range(count)
    ]
    CandleBar.objects.bulk_create(rows)


def test_refresh_does_nothing_without_an_api_key():
    client = connected_client()
    seed_candles()
    refresh_trade_plans_and_briefings(client)
    assert TradePlan.objects.count() == 0
    assert Briefing.objects.count() == 0


@patch("ai.router.get_configured_client")
def test_refresh_generates_plans_and_briefings_for_each_active_symbol(mock_get_client):
    mock_client = Mock()
    mock_client.generate_json.side_effect = [
        {  # XAUUSD trade plan
            "bias": "bullish", "confidence_pct": 70, "reason": "r", "scenario": "s",
            "suggested_sl_price": None, "suggested_tp_price": None,
        },
        {  # XAUUSD briefing
            "drivers": "d", "big_players": "b",
            "scenarios": [
                {"label": "bullish", "probability_pct": 34, "trigger": "t", "target_zone": "z"},
                {"label": "base", "probability_pct": 33, "trigger": "t", "target_zone": "z"},
                {"label": "bearish", "probability_pct": 33, "trigger": "t", "target_zone": "z"},
            ],
            "key_levels": [], "stay_out_reason": "r",
        },
        {  # EURUSD trade plan
            "bias": "neutral", "confidence_pct": 40, "reason": "r", "scenario": "s",
            "suggested_sl_price": None, "suggested_tp_price": None,
        },
        {  # EURUSD briefing
            "drivers": "d", "big_players": "b",
            "scenarios": [
                {"label": "bullish", "probability_pct": 34, "trigger": "t", "target_zone": "z"},
                {"label": "base", "probability_pct": 33, "trigger": "t", "target_zone": "z"},
                {"label": "bearish", "probability_pct": 33, "trigger": "t", "target_zone": "z"},
            ],
            "key_levels": [], "stay_out_reason": "r",
        },
    ]
    mock_get_client.return_value = mock_client
    set_setting("active_symbols", ["XAUUSDm", "EURUSDm"])

    client = connected_client()
    seed_candles("XAUUSDm")
    seed_candles("EURUSDm")
    refresh_trade_plans_and_briefings(client)

    assert TradePlan.objects.filter(symbol="XAUUSD").exists()
    assert TradePlan.objects.filter(symbol="EURUSD").exists()
    assert Briefing.objects.filter(symbol="XAUUSD").exists()
    assert Briefing.objects.filter(symbol="EURUSD").exists()


@patch("ai.router.get_configured_client")
def test_refresh_skips_a_symbol_that_is_still_fresh(mock_get_client):
    mock_client = Mock()
    mock_get_client.return_value = mock_client
    TradePlan.objects.create(symbol="XAUUSD", bias="bullish", confidence_pct=70, reason="r", scenario="s")
    Briefing.objects.create(
        symbol="XAUUSD", drivers="d",
        scenarios=[{"label": "bullish", "probability_pct": 100, "trigger": "t", "target_zone": "z"}],
    )
    set_setting("active_symbols", ["XAUUSDm"])

    client = connected_client()
    seed_candles("XAUUSDm")
    refresh_trade_plans_and_briefings(client)

    mock_client.generate_json.assert_not_called()


@patch("ai.jobs.build_signal_card")
def test_refresh_risk_views_does_nothing_without_an_api_key(mock_build_card):
    mock_build_card.return_value = _card(symbol="XAUUSDm", direction="buy")
    set_setting("active_symbols", ["XAUUSDm"])

    refresh_risk_views()

    assert RiskView.objects.count() == 0


@patch("ai.router.get_configured_client")
@patch("ai.jobs.build_signal_card")
def test_refresh_risk_views_creates_a_view_for_a_symbol_with_a_direction(mock_build_card, mock_get_client):
    mock_build_card.return_value = _card(symbol="XAUUSDm", direction="buy")
    mock_client = Mock()
    mock_client.generate_json.return_value = {"view": "A reasonable trade with one soft spot."}
    mock_get_client.return_value = mock_client
    set_setting("active_symbols", ["XAUUSDm"])

    refresh_risk_views()

    assert RiskView.objects.filter(symbol="XAUUSD", direction="buy").exists()


@patch("ai.router.get_configured_client")
@patch("ai.jobs.build_signal_card")
def test_refresh_risk_views_skips_a_wait_card(mock_build_card, mock_get_client):
    mock_build_card.return_value = _card(symbol="XAUUSDm", direction=None, status="WAIT", status_reason="no trend")
    mock_client = Mock()
    mock_get_client.return_value = mock_client
    set_setting("active_symbols", ["XAUUSDm"])

    refresh_risk_views()

    mock_client.generate_json.assert_not_called()
    assert RiskView.objects.count() == 0


@patch("ai.router.get_configured_client")
@patch("ai.jobs.build_signal_card")
def test_refresh_risk_views_skips_a_symbol_that_is_still_fresh(mock_build_card, mock_get_client):
    mock_build_card.return_value = _card(symbol="XAUUSDm", direction="buy")
    mock_client = Mock()
    mock_get_client.return_value = mock_client
    RiskView.objects.create(symbol="XAUUSD", direction="buy", status="AMBER", text="already explained")
    set_setting("active_symbols", ["XAUUSDm"])

    refresh_risk_views()

    mock_client.generate_json.assert_not_called()
    assert RiskView.objects.count() == 1


def test_generate_briefing_now_returns_false_without_an_api_key():
    client = connected_client()
    seed_candles()
    assert generate_briefing_now(client, "XAUUSDm") is False


def test_generate_briefing_now_returns_false_for_unrecognized_symbol():
    client = connected_client()
    assert generate_briefing_now(client, "GBPJPYm") is False


@patch("ai.router.get_configured_client")
def test_generate_briefing_now_forces_a_fresh_one(mock_get_client):
    mock_client = Mock()
    mock_client.generate_json.return_value = {
        "drivers": "d", "big_players": "b",
        "scenarios": [{"label": "bullish", "probability_pct": 100, "trigger": "t", "target_zone": "z"}],
        "key_levels": [], "stay_out_reason": "r",
    }
    mock_get_client.return_value = mock_client
    # An existing, very fresh briefing would normally make the periodic job
    # skip this symbol — "on demand" must force a new one regardless.
    Briefing.objects.create(
        symbol="XAUUSD", drivers="old",
        scenarios=[{"label": "bullish", "probability_pct": 100, "trigger": "t", "target_zone": "z"}],
    )

    client = connected_client()
    seed_candles()
    ok = generate_briefing_now(client, "XAUUSDm")
    assert ok is True
    assert Briefing.objects.filter(symbol="XAUUSD").count() == 2


def test_evaluate_ai_accuracy_runs_both_evaluators():
    from datetime import timedelta

    from core.models import Tick

    plan = TradePlan.objects.create(symbol="XAUUSD", bias="bullish", confidence_pct=70.0, reason="r", price_at_call=2650.0)
    TradePlan.objects.filter(pk=plan.pk).update(created_at=timezone.now() - timedelta(hours=5))
    Tick.objects.create(symbol="XAUUSDm", bid=2660.0, ask=2660.3)

    evaluate_ai_accuracy()

    outcome = PredictionOutcome.objects.get(trade_plan=plan)
    assert outcome.evaluated_4h is True


def test_evaluate_ai_accuracy_never_raises(monkeypatch):
    def boom(**kwargs):
        raise RuntimeError("boom")

    monkeypatch.setattr("ai.jobs.evaluate_predictions", boom)
    evaluate_ai_accuracy()  # should log and swallow, not raise
