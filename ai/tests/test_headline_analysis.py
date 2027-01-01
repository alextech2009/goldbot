from unittest.mock import Mock

import pytest
from django.utils import timezone

from ai.headline_analysis import analyze_headlines
from news.models import Headline
from news.symbols import CANONICAL_SYMBOLS


def _headline(url):
    return Headline.objects.create(
        source="Reuters", headline=f"headline {url}", url=url, content_hash=url,
        published_at=timezone.now(),
    )


def _effects(**overrides):
    base = {symbol: {"affects": False, "direction": "neutral"} for symbol in CANONICAL_SYMBOLS}
    for symbol, effect in overrides.items():
        base[symbol] = effect
    return base


@pytest.mark.django_db
def test_empty_batch_does_not_call_the_client():
    client = Mock()
    updated = analyze_headlines(client, [])
    assert updated == 0
    client.generate_json.assert_not_called()


@pytest.mark.django_db
def test_successful_batch_updates_every_headline():
    h0 = _headline("https://a")
    h1 = _headline("https://b")
    client = Mock()
    client.generate_json.return_value = {
        "analyses": [
            {
                "index": 0, "effects": _effects(XAUUSD={"affects": True, "direction": "bullish"}),
                "why": "w0", "impact_score": 70, "confidence_pct": 60, "horizon": "hours",
                "trade_effect": "supports", "trade_effect_why": "ok",
            },
            {
                "index": 1, "effects": _effects(EURUSD={"affects": True, "direction": "bearish"}),
                "why": "w1", "impact_score": 40, "confidence_pct": 55, "horizon": "days",
                "trade_effect": "not_relevant", "trade_effect_why": "n/a",
            },
        ]
    }

    updated = analyze_headlines(client, [h0, h1])
    assert updated == 2
    h0.refresh_from_db()
    h1.refresh_from_db()
    assert h0.analyzed is True
    assert h0.affects("XAUUSD") is True
    assert h0.direction_for("XAUUSD") == "bullish"
    assert h1.direction_for("EURUSD") == "bearish"


@pytest.mark.django_db
def test_invalid_ai_response_updates_nothing():
    h0 = _headline("https://a")
    client = Mock()
    client.generate_json.return_value = None

    updated = analyze_headlines(client, [h0])
    assert updated == 0
    h0.refresh_from_db()
    assert h0.analyzed is False


@pytest.mark.django_db
def test_open_trade_context_is_included_in_the_prompt():
    h0 = _headline("https://a")
    client = Mock()
    client.generate_json.return_value = {
        "analyses": [
            {
                "index": 0, "effects": _effects(XAUUSD={"affects": True, "direction": "bullish"}),
                "why": "w0", "impact_score": 70, "confidence_pct": 60, "horizon": "hours",
                "trade_effect": "supports", "trade_effect_why": "ok",
            },
        ]
    }
    analyze_headlines(client, [h0], open_trade_direction={"XAUUSD": "buy"})
    prompt = client.generate_json.call_args.args[0]
    assert "XAUUSD: buy" in prompt
