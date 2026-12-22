import pytest
from django.utils import timezone

from analysis.jobs import refresh_historical_stats
from analysis.models import HistoricalProbabilityStat
from core.settings_store import set_setting
from mt5.mock_client import MockMT5Client


@pytest.fixture
def connected_client():
    client = MockMT5Client()
    client.connect(login=1, password="hunter2", server="Mock")
    return client


@pytest.mark.django_db
def test_refresh_writes_stats_for_each_active_symbol(connected_client):
    set_setting("active_symbols", ["XAUUSDm", "EURUSDm"])
    set_setting("analysis_history_months", 1)
    written = refresh_historical_stats(connected_client, now=timezone.now())
    assert written > 0
    assert HistoricalProbabilityStat.objects.filter(symbol="XAUUSD").exists()
    assert HistoricalProbabilityStat.objects.filter(symbol="EURUSD").exists()


@pytest.mark.django_db
def test_refresh_upserts_rather_than_duplicating(connected_client):
    set_setting("active_symbols", ["XAUUSDm"])
    set_setting("analysis_history_months", 1)
    refresh_historical_stats(connected_client, now=timezone.now())
    count_after_first = HistoricalProbabilityStat.objects.count()
    refresh_historical_stats(connected_client, now=timezone.now())
    assert HistoricalProbabilityStat.objects.count() == count_after_first


@pytest.mark.django_db
def test_refresh_skips_a_symbol_the_client_cannot_fetch(connected_client):
    written = refresh_historical_stats(connected_client, symbols=["NOPE"], now=timezone.now())
    assert written == 0
