import pytest
from django.utils import timezone

from news.models import Headline, HeadlineSymbolEffect
from news.scoring import compute_news_score, record_news_score_snapshot


def _headline(*, affects_xauusd=False, direction_xauusd="neutral", affects_eurusd=False, direction_eurusd="neutral", **kwargs):
    defaults = {
        "source": "Reuters", "headline": f"headline {kwargs.get('url', 'x')}", "url": kwargs.get("url", "https://x"),
        "content_hash": kwargs.get("url", "https://x"), "published_at": timezone.now(),
        "analyzed": True,
        "impact_score": 50.0, "confidence_pct": 80.0, "horizon": "hours", "trade_effect": "not_relevant",
    }
    defaults.update(kwargs)
    headline = Headline.objects.create(**defaults)
    HeadlineSymbolEffect.objects.create(headline=headline, symbol="XAUUSD", affects=affects_xauusd, direction=direction_xauusd)
    HeadlineSymbolEffect.objects.create(headline=headline, symbol="EURUSD", affects=affects_eurusd, direction=direction_eurusd)
    return headline


@pytest.mark.django_db
def test_no_relevant_headlines_is_neutral():
    assert compute_news_score("XAUUSD") == 0.0


@pytest.mark.django_db
def test_unanalyzed_headlines_are_ignored():
    _headline(url="a", affects_xauusd=True, direction_xauusd="bullish", analyzed=False)
    assert compute_news_score("XAUUSD") == 0.0


@pytest.mark.django_db
def test_irrelevant_symbol_is_ignored():
    _headline(url="a", affects_xauusd=False, affects_eurusd=True, direction_eurusd="bullish")
    assert compute_news_score("XAUUSD") == 0.0


@pytest.mark.django_db
def test_single_bullish_headline_gives_positive_score():
    _headline(url="a", affects_xauusd=True, direction_xauusd="bullish", impact_score=80.0, confidence_pct=100.0)
    score = compute_news_score("XAUUSD", half_life_hours=2.0)
    assert 79.0 < score <= 80.0  # ~fresh, so decay is near 1.0


@pytest.mark.django_db
def test_single_bearish_headline_gives_negative_score():
    _headline(url="a", affects_xauusd=True, direction_xauusd="bearish", impact_score=80.0, confidence_pct=100.0)
    score = compute_news_score("XAUUSD")
    assert score < 0


@pytest.mark.django_db
def test_old_headline_decays_toward_neutral():
    now = timezone.now()
    old = now - timezone.timedelta(hours=10)  # 5 half-lives at 2h half-life
    _headline(
        url="a", affects_xauusd=True, direction_xauusd="bullish",
        impact_score=100.0, confidence_pct=100.0, published_at=old,
    )
    score = compute_news_score("XAUUSD", now=now, half_life_hours=2.0)
    assert 0 < score < 5.0  # decayed to ~1/32 of full weight


@pytest.mark.django_db
def test_opposing_headlines_partially_cancel():
    _headline(
        url="a", affects_xauusd=True, direction_xauusd="bullish",
        impact_score=80.0, confidence_pct=100.0,
    )
    _headline(
        url="b", affects_xauusd=True, direction_xauusd="bearish",
        impact_score=80.0, confidence_pct=100.0,
    )
    score = compute_news_score("XAUUSD")
    assert abs(score) < 5.0  # roughly cancels out


@pytest.mark.django_db
def test_score_never_exceeds_100():
    _headline(url="a", affects_xauusd=True, direction_xauusd="bullish", impact_score=100.0, confidence_pct=100.0)
    assert compute_news_score("XAUUSD") <= 100.0


@pytest.mark.django_db
def test_record_news_score_snapshot_persists():
    _headline(url="a", affects_xauusd=True, direction_xauusd="bullish", impact_score=80.0, confidence_pct=100.0)
    snapshot = record_news_score_snapshot("XAUUSD")
    assert snapshot.pk is not None
    assert snapshot.symbol == "XAUUSD"
    assert snapshot.score > 0
