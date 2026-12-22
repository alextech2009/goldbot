from datetime import timedelta

import pytest
from django.utils import timezone

from analysis.news_risk import news_risk_view
from news.models import CalendarEvent, NewsScoreSnapshot


@pytest.mark.django_db
def test_finds_a_relevant_event_before_resolution():
    now = timezone.now()
    CalendarEvent.objects.create(
        external_id="e1", event_time=now + timedelta(hours=1), country="US", currency="USD",
        title="NFP", impact="high", status="confirmed", pairs="XAU/USD EUR/USD", gold_relevant=True,
    )
    result = news_risk_view(symbol="XAUUSD", direction="buy", now=now, avg_bars_to_resolve=8)  # 8*15min = 2h
    assert len(result["events_before_resolution"]) == 1


@pytest.mark.django_db
def test_excludes_an_irrelevant_event():
    now = timezone.now()
    CalendarEvent.objects.create(
        external_id="e2", event_time=now + timedelta(hours=1), country="AU", currency="AUD",
        title="Australia CPI", impact="high", status="confirmed", pairs="AUD/USD", gold_relevant=False,
    )
    result = news_risk_view(symbol="XAUUSD", direction="buy", now=now, avg_bars_to_resolve=8)
    assert result["events_before_resolution"] == []


@pytest.mark.django_db
def test_agreement_when_score_and_direction_match():
    NewsScoreSnapshot.objects.create(symbol="XAUUSD", score=40.0)
    result = news_risk_view(symbol="XAUUSD", direction="buy", now=timezone.now(), avg_bars_to_resolve=None)
    assert result["agreement"] == "agrees"


@pytest.mark.django_db
def test_conflict_when_score_opposes_direction():
    NewsScoreSnapshot.objects.create(symbol="XAUUSD", score=-40.0)
    result = news_risk_view(symbol="XAUUSD", direction="buy", now=timezone.now(), avg_bars_to_resolve=None)
    assert result["agreement"] == "conflicts"


@pytest.mark.django_db
def test_neutral_when_no_score_exists():
    result = news_risk_view(symbol="XAUUSD", direction="buy", now=timezone.now(), avg_bars_to_resolve=None)
    assert result["agreement"] == "neutral"
