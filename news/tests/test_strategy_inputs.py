import pytest
from django.utils import timezone

from news.models import CalendarEvent
from news.strategy_inputs import news_blackout_active


def _event(event_time, currency="USD", pairs="EUR/USD GBP/USD USD/JPY XAU/USD", impact="high"):
    return CalendarEvent.objects.create(
        external_id=f"evt-{event_time.isoformat()}-{currency}", event_time=event_time,
        currency=currency, title="Some event", impact=impact, pairs=pairs,
    )


@pytest.mark.django_db
def test_no_events_means_no_blackout():
    assert news_blackout_active("XAUUSD", timezone.now()) is False


@pytest.mark.django_db
def test_within_window_before_event_is_blackout():
    now = timezone.now()
    _event(now + timezone.timedelta(minutes=20))  # within the default 30-min-before window
    assert news_blackout_active("XAUUSD", now) is True


@pytest.mark.django_db
def test_within_window_after_event_is_blackout():
    now = timezone.now()
    _event(now - timezone.timedelta(minutes=20))  # within the default 30-min-after window
    assert news_blackout_active("XAUUSD", now) is True


@pytest.mark.django_db
def test_outside_window_is_not_blackout():
    now = timezone.now()
    _event(now + timezone.timedelta(hours=5))
    assert news_blackout_active("XAUUSD", now) is False


@pytest.mark.django_db
def test_medium_impact_event_does_not_trigger_blackout():
    now = timezone.now()
    _event(now + timezone.timedelta(minutes=10), impact="medium")
    assert news_blackout_active("XAUUSD", now) is False


@pytest.mark.django_db
def test_usd_event_affects_both_symbols():
    now = timezone.now()
    _event(now, currency="USD", pairs="")  # even with no pairs listed
    assert news_blackout_active("XAUUSD", now) is True
    assert news_blackout_active("EURUSD", now) is True


@pytest.mark.django_db
def test_non_usd_event_only_affects_symbol_in_its_pairs():
    now = timezone.now()
    _event(now, currency="AUD", pairs="AUD/USD")
    assert news_blackout_active("XAUUSD", now) is False
    assert news_blackout_active("EURUSD", now) is False
