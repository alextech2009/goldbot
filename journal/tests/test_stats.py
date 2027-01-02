from datetime import date, timedelta

import pytest
from django.utils import timezone

from journal.models import DailyStats, Trade
from journal.stats import (
    consecutive_losses,
    demo_trades_completed_count,
    get_or_create_daily_stats,
    last_closed_trade,
    last_loss_at,
    trades_opened_today_count,
    week_start_balance,
)


def _closed_trade(symbol="XAUUSDm", pnl=-5.0, days_ago=0, volume=0.01):
    closed = timezone.now() - timedelta(days=days_ago)
    return Trade.objects.create(
        symbol=symbol,
        direction="buy",
        volume=volume,
        open_price=2650.0,
        close_price=2645.0,
        opened_at=closed - timedelta(minutes=30),
        closed_at=closed,
        pnl=pnl,
    )


@pytest.mark.django_db
def test_get_or_create_daily_stats_creates_once():
    first = get_or_create_daily_stats(current_balance=100.0, today=date(2026, 1, 5))
    second = get_or_create_daily_stats(current_balance=999.0, today=date(2026, 1, 5))
    assert first.pk == second.pk
    assert second.starting_balance == 100.0  # not overwritten by the later call


@pytest.mark.django_db
def test_get_or_create_daily_stats_tags_mock_source():
    stats = get_or_create_daily_stats(current_balance=100.0, today=date(2026, 1, 6), is_mock=True)
    assert stats.source == "mock"


@pytest.mark.django_db
def test_get_or_create_daily_stats_defaults_to_no_source():
    stats = get_or_create_daily_stats(current_balance=100.0, today=date(2026, 1, 7))
    assert stats.source == ""


@pytest.mark.django_db
def test_week_start_balance_uses_monday_row():
    monday = date(2026, 1, 5)  # a Monday
    DailyStats.objects.create(date=monday, starting_balance=200.0)
    wednesday = monday + timedelta(days=2)
    assert week_start_balance(current_balance=999.0, today=wednesday) == 200.0


@pytest.mark.django_db
def test_week_start_balance_falls_back_to_earliest_day_this_week():
    monday = date(2026, 1, 5)
    tuesday = monday + timedelta(days=1)
    DailyStats.objects.create(date=tuesday, starting_balance=150.0)
    wednesday = monday + timedelta(days=2)
    assert week_start_balance(current_balance=999.0, today=wednesday) == 150.0


@pytest.mark.django_db
def test_week_start_balance_falls_back_to_current_balance_when_no_data():
    assert week_start_balance(current_balance=42.0, today=date(2026, 1, 7)) == 42.0


@pytest.mark.django_db
def test_trades_opened_today_count():
    today = timezone.localdate()
    Trade.objects.create(
        symbol="XAUUSDm", direction="buy", volume=0.01, open_price=2650.0,
        opened_at=timezone.now(),
    )
    Trade.objects.create(
        symbol="XAUUSDm", direction="buy", volume=0.01, open_price=2650.0,
        opened_at=timezone.now() - timedelta(days=2),
    )
    assert trades_opened_today_count(today) == 1


@pytest.mark.django_db
def test_consecutive_losses_stops_at_first_win():
    _closed_trade(pnl=-5.0, days_ago=0)
    _closed_trade(pnl=-3.0, days_ago=1)
    _closed_trade(pnl=10.0, days_ago=2)  # a win, breaks the streak
    _closed_trade(pnl=-1.0, days_ago=3)
    assert consecutive_losses() == 2


@pytest.mark.django_db
def test_consecutive_losses_zero_when_no_trades():
    assert consecutive_losses() == 0


@pytest.mark.django_db
def test_last_loss_at_filters_by_symbol():
    _closed_trade(symbol="XAUUSDm", pnl=-5.0, days_ago=0)
    _closed_trade(symbol="EURUSDm", pnl=-5.0, days_ago=5)
    assert last_loss_at("EURUSDm") is not None
    assert last_loss_at("EURUSDm") < last_loss_at("XAUUSDm")


@pytest.mark.django_db
def test_last_loss_at_none_when_no_losses():
    assert last_loss_at("XAUUSDm") is None


@pytest.mark.django_db
def test_last_closed_trade_returns_most_recent():
    _closed_trade(volume=0.01, days_ago=3)
    latest = _closed_trade(volume=0.05, days_ago=0)
    found = last_closed_trade("XAUUSDm")
    assert found.pk == latest.pk


@pytest.mark.django_db
def test_demo_trades_completed_count_excludes_live_and_open():
    _closed_trade()
    _closed_trade()
    Trade.objects.create(
        symbol="XAUUSDm", direction="buy", volume=0.01, open_price=2650.0,
        opened_at=timezone.now(), is_demo=False, closed_at=timezone.now(), pnl=1.0,
    )
    Trade.objects.create(
        symbol="XAUUSDm", direction="buy", volume=0.01, open_price=2650.0,
        opened_at=timezone.now(),  # still open
    )
    assert demo_trades_completed_count() == 2
