import pytest
from django.utils import timezone

from news.models import CalendarEvent, Headline, HeadlineSymbolEffect

pytestmark = pytest.mark.django_db


def _headline(**effects):
    headline = Headline.objects.create(
        source="Reuters", headline="h", url="https://x", content_hash="x",
        published_at=timezone.now(), analyzed=True,
    )
    for symbol, (affects, direction) in effects.items():
        HeadlineSymbolEffect.objects.create(headline=headline, symbol=symbol, affects=affects, direction=direction)
    return headline


def test_headline_affects_and_direction_for_a_relevant_symbol():
    headline = _headline(XAUUSD=(True, "bullish"))
    assert headline.affects("XAUUSD") is True
    assert headline.direction_for("XAUUSD") == "bullish"


def test_headline_affects_is_false_with_no_effect_row():
    headline = _headline()
    assert headline.affects("BTCUSD") is False
    assert headline.direction_for("BTCUSD") == ""


def test_headline_affecting_symbols_lists_only_the_affected_ones_in_order():
    headline = _headline(XAUUSD=(False, "neutral"), EURUSD=(True, "bearish"), BTCUSD=(True, "bullish"))
    assert headline.affecting_symbols() == ["EURUSD", "BTCUSD"]


def _event(currency="USD", pairs=""):
    return CalendarEvent.objects.create(
        external_id=f"evt-{currency}-{pairs}", event_time=timezone.now(), currency=currency, title="t", impact="high",
        pairs=pairs,
    )


def test_usd_events_affect_every_symbol_including_btc():
    event = _event(currency="USD")
    assert event.affects("XAUUSD") is True
    assert event.affects("EURUSD") is True
    assert event.affects("USDJPY") is True
    assert event.affects("BTCUSD") is True


def test_jpy_events_affect_only_usdjpy():
    event = _event(currency="JPY")
    assert event.affects("USDJPY") is True
    assert event.affects("XAUUSD") is False
    assert event.affects("BTCUSD") is False


def test_non_usd_event_falls_back_to_the_pairs_column():
    event = _event(currency="AUD", pairs="AUD/USD USD/JPY")
    assert event.affects("USDJPY") is True
    assert event.affects("XAUUSD") is False
    assert event.affects("BTCUSD") is False
