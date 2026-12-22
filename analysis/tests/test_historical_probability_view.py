import pytest
from django.utils import timezone

from analysis.historical_probability_view import historical_probability_view
from analysis.models import HistoricalProbabilityStat


@pytest.mark.django_db
def test_returns_unavailable_when_no_stat_exists():
    result = historical_probability_view(symbol="XAUUSD", direction="buy", sl_distance_atr=1.4, hour=15)
    assert result["available"] is False
    assert result["sample_size"] == 0


@pytest.mark.django_db
def test_rounds_to_the_nearest_atr_bucket():
    HistoricalProbabilityStat.objects.create(
        symbol="XAUUSD", direction="buy", atr_multiple=1.5, hour=15,
        sample_size=40, tp_first_rate=0.55, avg_bars_to_resolve=12.0, computed_at=timezone.now(),
    )
    result = historical_probability_view(symbol="XAUUSD", direction="buy", sl_distance_atr=1.4, hour=15)
    assert result["available"] is True
    assert result["sample_size"] == 40
    assert result["tp_first_rate"] == 0.55


@pytest.mark.django_db
def test_different_hour_or_direction_does_not_match():
    HistoricalProbabilityStat.objects.create(
        symbol="XAUUSD", direction="buy", atr_multiple=1.5, hour=15,
        sample_size=40, tp_first_rate=0.55, avg_bars_to_resolve=12.0, computed_at=timezone.now(),
    )
    result = historical_probability_view(symbol="XAUUSD", direction="sell", sl_distance_atr=1.5, hour=15)
    assert result["available"] is False
