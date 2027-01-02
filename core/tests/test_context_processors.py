from unittest.mock import patch

import pytest
from django.contrib.auth import get_user_model
from django.test import RequestFactory
from django.utils import timezone

from core.context_processors import dashboard_globals
from core.models import AccountSnapshot, BotHeartbeat, BotProcess

pytestmark = pytest.mark.django_db


def authenticated_request():
    user = get_user_model().objects.create_user(username="trader", password="correct-horse-battery")
    request = RequestFactory().get("/")
    request.user = user
    return request


def test_anonymous_user_gets_no_context():
    request = RequestFactory().get("/")
    request.user = type("Anon", (), {"is_authenticated": False})()
    assert dashboard_globals(request) == {}


def test_nav_system_time_is_always_present():
    context = dashboard_globals(authenticated_request())
    assert context["nav_system_time"] is not None


def test_no_heartbeat_yet_means_no_server_time():
    context = dashboard_globals(authenticated_request())
    assert context["nav_server_time"] is None
    assert context["nav_clock_drift_is_off"] is False


def test_a_fresh_heartbeat_shows_server_time_without_a_drift_warning():
    now = timezone.now()
    BotHeartbeat.beat(mt5_connected=True, server_time=now)

    context = dashboard_globals(authenticated_request())

    assert context["nav_server_time"] == now
    assert context["nav_clock_drift_is_off"] is False


def test_a_stale_server_time_flags_the_drift():
    BotHeartbeat.beat(mt5_connected=True, server_time=timezone.now() - timezone.timedelta(hours=1))
    context = dashboard_globals(authenticated_request())
    assert context["nav_clock_drift_is_off"] is True


def test_bot_offline_and_untracked_by_default():
    context = dashboard_globals(authenticated_request())
    assert context["nav_bot_online"] is False
    assert context["nav_bot_tracked_running"] is False


def test_bot_online_reflects_a_fresh_heartbeat():
    BotHeartbeat.beat(mt5_connected=True)
    context = dashboard_globals(authenticated_request())
    assert context["nav_bot_online"] is True


def test_bot_tracked_running_reflects_a_live_tracked_pid():
    state = BotProcess.current()
    state.pid = 1
    state.save()

    with patch("core.bot_process._is_alive", return_value=True):
        context = dashboard_globals(authenticated_request())

    assert context["nav_bot_tracked_running"] is True


def test_no_heartbeat_yet_means_no_bot_start_info():
    context = dashboard_globals(authenticated_request())
    assert context["nav_bot_started_at"] is None
    assert context["nav_bot_commit_short"] == ""
    assert context["nav_bot_commit_mismatch"] is False


def test_startup_recorded_shows_start_time_and_short_commit():
    BotHeartbeat.record_startup("abc123def4567890")
    with patch("core.context_processors.current_git_commit", return_value="abc123def4567890"):
        context = dashboard_globals(authenticated_request())

    assert context["nav_bot_started_at"] is not None
    assert context["nav_bot_commit_short"] == "abc123d"
    assert context["nav_bot_commit_mismatch"] is False


def test_commit_mismatch_is_flagged_when_disk_has_moved_on():
    BotHeartbeat.record_startup("old0000000000000000000000000000000000000")
    with patch("core.context_processors.current_git_commit", return_value="new1111111111111111111111111111111111111"):
        context = dashboard_globals(authenticated_request())

    assert context["nav_bot_commit_mismatch"] is True


def test_commit_mismatch_is_never_flagged_with_no_disk_commit_to_compare():
    """A packaged build (no .git directory) must never show this warning —
    current_git_commit() returning "" there is "can't compare", not proof
    of a mismatch.
    """
    BotHeartbeat.record_startup("abc123def4567890")
    with patch("core.context_processors.current_git_commit", return_value=""):
        context = dashboard_globals(authenticated_request())

    assert context["nav_bot_commit_mismatch"] is False


def test_commit_mismatch_is_never_flagged_for_a_heartbeat_from_before_this_field_existed():
    BotHeartbeat.beat(mt5_connected=True)  # started_at/git_commit left blank, same as an old row
    with patch("core.context_processors.current_git_commit", return_value="new1111111111111111111111111111111111111"):
        context = dashboard_globals(authenticated_request())

    assert context["nav_bot_commit_mismatch"] is False


def test_no_snapshot_yet_means_no_live_account_banner():
    context = dashboard_globals(authenticated_request())
    assert context["nav_live_account"] is False


def test_a_demo_account_snapshot_shows_no_live_banner():
    AccountSnapshot.objects.create(balance=100.0, equity=100.0, currency="USD", is_demo=True)
    context = dashboard_globals(authenticated_request())
    assert context["nav_live_account"] is False


def test_a_live_account_snapshot_shows_the_live_banner():
    AccountSnapshot.objects.create(balance=100.0, equity=100.0, currency="USD", is_demo=False)
    context = dashboard_globals(authenticated_request())
    assert context["nav_live_account"] is True
