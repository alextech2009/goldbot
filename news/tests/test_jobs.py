from unittest.mock import Mock, patch

import pytest
from django.utils import timezone

from core.secrets_store import set_secret
from news.jobs import refresh_calendar, refresh_headlines_and_scores
from news.models import CalendarEvent, Headline, NewsScoreSnapshot
from news.symbols import CANONICAL_SYMBOLS

pytestmark = pytest.mark.django_db

FINNHUB_ITEM = {
    "headline": "Gold rallies on safe-haven demand",
    "url": "https://example.com/a",
    "source": "CNBC",
    "summary": "...",
    "datetime": 1700000000,
}

CALENDAR_CSV = (
    "id,date,uk_time,datetime_uk,local_time,local_tz,country,currency,event,"
    "title,detail,impact,status,pairs,gold_relevant,source_url,forexuro_guide\n"
    "fomc-2027-01-28,2027-01-28,18:00,2027-01-28T18:00:00+00:00,14:00,"
    "America/New_York,United States,USD,fomc,FOMC rate decision,,high,"
    "confirmed,\"EUR/USD GBP/USD USD/JPY XAU/USD\",yes,"
    "https://www.federalreserve.gov,https://forexuro.com/fomc\n"
)


def test_refresh_without_any_keys_still_records_neutral_scores():
    refresh_headlines_and_scores()
    assert NewsScoreSnapshot.objects.filter(symbol="XAUUSD").exists()
    assert NewsScoreSnapshot.objects.filter(symbol="EURUSD").exists()
    assert Headline.objects.count() == 0


@patch("news.jobs.fetch_crypto_news")
@patch("news.jobs.fetch_general_news")
def test_refresh_ingests_headlines_when_a_finnhub_key_is_set(mock_fetch, mock_fetch_crypto):
    mock_fetch.return_value = [FINNHUB_ITEM]
    mock_fetch_crypto.return_value = []
    set_secret("news_finnhub_api_key", "fake-key")
    refresh_headlines_and_scores()
    assert Headline.objects.count() == 1
    mock_fetch.assert_called_once_with("fake-key")
    mock_fetch_crypto.assert_called_once_with("fake-key")


@patch("news.jobs.fetch_crypto_news")
@patch("news.jobs.fetch_general_news")
def test_refresh_ingests_crypto_headlines_too(mock_fetch, mock_fetch_crypto):
    crypto_item = dict(FINNHUB_ITEM, headline="BTC ETF sees record inflows", url="https://example.com/btc")
    mock_fetch.return_value = []
    mock_fetch_crypto.return_value = [crypto_item]
    set_secret("news_finnhub_api_key", "fake-key")
    refresh_headlines_and_scores()
    assert Headline.objects.filter(headline="BTC ETF sees record inflows").exists()


@patch("news.jobs.fetch_crypto_news")
@patch("news.jobs.fetch_general_news")
def test_refresh_handles_a_finnhub_failure_gracefully(mock_fetch, mock_fetch_crypto):
    from news.finnhub_client import NewsFetchError

    mock_fetch.side_effect = NewsFetchError("boom")
    mock_fetch_crypto.side_effect = NewsFetchError("boom")
    set_secret("news_finnhub_api_key", "fake-key")
    refresh_headlines_and_scores()  # must not raise
    assert Headline.objects.count() == 0


@patch("news.jobs.fetch_crypto_news")
@patch("news.jobs.fetch_general_news")
def test_refresh_crypto_failure_does_not_block_general_news(mock_fetch, mock_fetch_crypto):
    from news.finnhub_client import NewsFetchError

    mock_fetch.return_value = [FINNHUB_ITEM]
    mock_fetch_crypto.side_effect = NewsFetchError("boom")
    set_secret("news_finnhub_api_key", "fake-key")
    refresh_headlines_and_scores()  # must not raise
    assert Headline.objects.count() == 1


@patch("ai.router.get_configured_client")
def test_refresh_analyzes_pending_headlines_when_an_ai_key_is_set(mock_get_client):
    Headline.objects.create(
        source="CNBC", headline="Gold rallies", url="https://a", content_hash="a",
        published_at=timezone.now(),
    )
    mock_client = Mock()
    mock_client.generate_json.return_value = {
        "analyses": [
            {
                "index": 0,
                "effects": {
                    symbol: {"affects": symbol == "XAUUSD", "direction": "bullish" if symbol == "XAUUSD" else "neutral"}
                    for symbol in CANONICAL_SYMBOLS
                },
                "why": "w", "impact_score": 70, "confidence_pct": 60, "horizon": "hours",
                "trade_effect": "not_relevant", "trade_effect_why": "n/a",
            },
        ]
    }
    mock_get_client.return_value = mock_client

    refresh_headlines_and_scores()

    headline = Headline.objects.get()
    assert headline.analyzed is True
    assert NewsScoreSnapshot.objects.filter(symbol="XAUUSD", score__gt=0).exists()


@patch("ai.router.get_configured_client", return_value=None)
def test_refresh_without_an_ai_key_leaves_headlines_unanalyzed(mock_get_client):
    Headline.objects.create(
        source="CNBC", headline="Gold rallies", url="https://a", content_hash="a",
        published_at=timezone.now(),
    )
    refresh_headlines_and_scores()
    assert Headline.objects.get().analyzed is False


@patch("news.calendar_client.requests.get")
def test_refresh_calendar_ingests_rows(mock_get):
    mock_get.return_value = Mock(status_code=200, text=CALENDAR_CSV)
    refresh_calendar()
    assert CalendarEvent.objects.filter(external_id="fomc-2027-01-28").exists()


@patch("news.calendar_client.requests.get")
def test_refresh_calendar_handles_a_fetch_failure_gracefully(mock_get):
    mock_get.return_value = Mock(status_code=500)
    refresh_calendar()  # must not raise
    assert CalendarEvent.objects.count() == 0
