import pytest

from core.models import AccountRiskState, NotificationEvent
from journal.models import DailyStats
from mt5.mock_client import MockMT5Client
from risk.limit_monitor import check_and_engage_limits

pytestmark = pytest.mark.django_db


def connected_client():
    client = MockMT5Client()
    client.connect(login=1, password="x", server="demo")
    return client


def test_no_notification_when_everything_is_within_limits():
    client = connected_client()
    check_and_engage_limits(client)
    assert NotificationEvent.objects.count() == 0
    assert AccountRiskState.objects.get(account_login=1).kill_switch_locked is False


def test_daily_stats_row_is_tagged_mock_for_the_simulator():
    client = connected_client()
    check_and_engage_limits(client)
    assert DailyStats.objects.get().source == "mock"


def test_daily_loss_limit_notifies_once():
    client = connected_client()
    client.open_position("XAUUSDm", "buy", 0.1, 2650.0, profit=-5.0)  # balance 33, equity 28: -15%

    check_and_engage_limits(client)
    check_and_engage_limits(client)  # second call, same day — must not duplicate

    events = NotificationEvent.objects.filter(kind="daily_limit")
    assert events.count() == 1


def test_weekly_loss_limit_notifies_once():
    client = connected_client()
    client.open_position("XAUUSDm", "buy", 0.1, 2650.0, profit=-10.0)  # -30%, past the 10% weekly limit

    check_and_engage_limits(client)
    check_and_engage_limits(client)

    assert NotificationEvent.objects.filter(kind="weekly_limit").count() == 1


def test_drawdown_engages_kill_switch_and_closes_everything():
    client = connected_client()
    # This account's own past peak (100) — not AccountSnapshot, which no
    # longer feeds the drawdown check (screenshot-fixes round item 1:
    # peak equity is per-login, AccountRiskState, so a different account
    # never inherits this one's peak).
    AccountRiskState.objects.create(account_login=1, peak_equity=100.0)
    client.open_position("XAUUSDm", "buy", 0.1, 2650.0, profit=-80.0)  # equity 33-80 = -47, way past a 100 peak's floor

    check_and_engage_limits(client)

    assert AccountRiskState.objects.get(account_login=1).kill_switch_locked is True
    assert client.positions_get() == []
    assert NotificationEvent.objects.filter(kind="kill_switch").count() == 1


def test_already_locked_kill_switch_does_not_close_again():
    client = connected_client()
    AccountRiskState.objects.create(account_login=1, peak_equity=100.0)
    client.open_position("XAUUSDm", "buy", 0.1, 2650.0, profit=-80.0)

    check_and_engage_limits(client)
    assert client.positions_get() == []

    # A second open position after the lock engaged should be left alone —
    # the monitor only acts on the transition, not every cycle.
    client.open_position("EURUSDm", "buy", 0.1, 1.05, profit=0.0)
    check_and_engage_limits(client)
    assert len(client.positions_get()) == 1
    assert NotificationEvent.objects.filter(kind="kill_switch").count() == 1
