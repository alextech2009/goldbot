import pytest
from django.utils import timezone

from ai.context_text import recent_scored_news, upcoming_events
from news.models import CalendarEvent, Headline, HeadlineSymbolEffect


@pytest.mark.django_db
def test_recent_scored_news_lists_relevant_analyzed_headlines():
    gold = Headline.objects.create(
        source="Reuters", headline="Gold news", url="https://a", content_hash="a",
        published_at=timezone.now(), analyzed=True, impact_score=70, confidence_pct=60,
    )
    HeadlineSymbolEffect.objects.create(headline=gold, symbol="XAUUSD", affects=True, direction="bullish")
    unrelated = Headline.objects.create(
        source="Reuters", headline="Unrelated", url="https://b", content_hash="b",
        published_at=timezone.now(), analyzed=True,
    )
    HeadlineSymbolEffect.objects.create(headline=unrelated, symbol="XAUUSD", affects=False)
    text = recent_scored_news("XAUUSD")
    assert "Gold news" in text
    assert "Unrelated" not in text


@pytest.mark.django_db
def test_recent_scored_news_with_nothing_relevant():
    assert recent_scored_news("XAUUSD") == "(none)"


@pytest.mark.django_db
def test_upcoming_events_lists_only_relevant_future_events():
    now = timezone.now()
    CalendarEvent.objects.create(
        external_id="usd-future", event_time=now + timezone.timedelta(hours=2),
        currency="USD", title="FOMC", impact="high",
    )
    CalendarEvent.objects.create(
        external_id="usd-past", event_time=now - timezone.timedelta(hours=2),
        currency="USD", title="Old FOMC", impact="high",
    )
    CalendarEvent.objects.create(
        external_id="aud-future", event_time=now + timezone.timedelta(hours=1),
        currency="AUD", title="Australia CPI", impact="high", pairs="AUD/USD",
    )
    text = upcoming_events("XAUUSD", now)
    assert "FOMC" in text
    assert "Old FOMC" not in text
    assert "Australia CPI" not in text


@pytest.mark.django_db
def test_upcoming_events_with_nothing_relevant():
    assert upcoming_events("XAUUSD", timezone.now()) == "(none)"
