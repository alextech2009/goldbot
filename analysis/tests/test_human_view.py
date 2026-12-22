from datetime import timedelta

import pytest
from django.utils import timezone

from ai.models import TradePlan
from analysis.human_view import human_view


@pytest.mark.django_db
def test_no_plan_yet():
    result = human_view(symbol="XAUUSD", now=timezone.now())
    assert result["available"] is False


@pytest.mark.django_db
def test_returns_the_latest_plan_with_its_age():
    now = timezone.now()
    plan = TradePlan.objects.create(
        symbol="XAUUSD", bias="bullish", confidence_pct=70.0,
        reason="Trend and news both point up.", scenario="Breakout continuation.",
    )
    TradePlan.objects.filter(pk=plan.pk).update(created_at=now - timedelta(minutes=20))
    result = human_view(symbol="XAUUSD", now=now)
    assert result["available"] is True
    assert result["text"] == "Trend and news both point up."
    assert round(result["age_minutes"]) == 20
