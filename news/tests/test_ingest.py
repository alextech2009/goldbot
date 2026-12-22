import pytest

from news.ingest import ingest_calendar_rows, ingest_finnhub_items, prune_old_calendar_events
from news.models import CalendarEvent, Headline

FINNHUB_ITEM_A = {
    "headline": "Fed signals rate path uncertainty",
    "url": "https://example.com/a",
    "source": "Reuters",
    "summary": "...",
    "datetime": 1700000000,
}
FINNHUB_ITEM_B = {
    "headline": "Gold rallies on safe-haven demand",
    "url": "https://example.com/b",
    "source": "CNBC",
    "summary": "...",
    "datetime": 1700000100,
}

CALENDAR_ROW = {
    "id": "fomc-2026-10-28",
    "datetime_uk": "2026-10-28T18:00:00+00:00",
    "country": "United States",
    "currency": "USD",
    "title": "FOMC rate decision",
    "detail": "",
    "impact": "high",
    "status": "confirmed",
    "pairs": "EUR/USD GBP/USD USD/JPY XAU/USD",
    "gold_relevant": "yes",
    "source_url": "https://www.federalreserve.gov",
}


@pytest.mark.django_db
def test_ingest_creates_new_headlines():
    created = ingest_finnhub_items([FINNHUB_ITEM_A, FINNHUB_ITEM_B])
    assert created == 2
    assert Headline.objects.count() == 2


@pytest.mark.django_db
def test_ingest_skips_duplicate_url():
    ingest_finnhub_items([FINNHUB_ITEM_A])
    created = ingest_finnhub_items([FINNHUB_ITEM_A])
    assert created == 0
    assert Headline.objects.count() == 1


@pytest.mark.django_db
def test_ingest_skips_duplicate_headline_text_under_a_different_url():
    ingest_finnhub_items([FINNHUB_ITEM_A])
    reposted = dict(FINNHUB_ITEM_A, url="https://example.com/a-reposted")
    created = ingest_finnhub_items([reposted])
    assert created == 0
    assert Headline.objects.count() == 1


@pytest.mark.django_db
def test_ingest_skips_items_missing_headline_or_url():
    created = ingest_finnhub_items([{"headline": "", "url": "https://x"}, {"headline": "x", "url": ""}])
    assert created == 0


@pytest.mark.django_db
def test_ingest_calendar_rows_creates_event():
    affected = ingest_calendar_rows([CALENDAR_ROW])
    assert affected == 1
    event = CalendarEvent.objects.get(external_id="fomc-2026-10-28")
    assert event.currency == "USD"
    assert event.impact == "high"
    assert event.gold_relevant is True
    assert event.affects("XAUUSD") is True
    assert event.affects("EURUSD") is True  # USD events affect both (FR-STRAT-02)


@pytest.mark.django_db
def test_ingest_calendar_rows_updates_existing_event():
    ingest_calendar_rows([CALENDAR_ROW])
    updated_row = dict(CALENDAR_ROW, status="provisional")
    ingest_calendar_rows([updated_row])
    assert CalendarEvent.objects.count() == 1
    assert CalendarEvent.objects.get().status == "provisional"


@pytest.mark.django_db
def test_ingest_calendar_rows_skips_rows_without_a_parseable_time():
    bad_row = dict(CALENDAR_ROW, datetime_uk="not-a-date")
    affected = ingest_calendar_rows([bad_row])
    assert affected == 0
    assert CalendarEvent.objects.count() == 0


@pytest.mark.django_db
def test_prune_old_calendar_events():
    from django.utils import timezone

    CalendarEvent.objects.create(
        external_id="old-event", event_time=timezone.now() - timezone.timedelta(days=10),
        currency="USD", title="Old event", impact="high",
    )
    CalendarEvent.objects.create(
        external_id="new-event", event_time=timezone.now() + timezone.timedelta(days=1),
        currency="USD", title="New event", impact="high",
    )
    prune_old_calendar_events(older_than_days=2)
    remaining = set(CalendarEvent.objects.values_list("external_id", flat=True))
    assert remaining == {"new-event"}
