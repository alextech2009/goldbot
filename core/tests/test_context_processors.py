from unittest.mock import patch

import pytest
from django.contrib.auth import get_user_model
from django.test import RequestFactory
from django.utils import timezone

from core.context_processors import dashboard_globals
from core.models import BotHeartbeat, BotProcess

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
