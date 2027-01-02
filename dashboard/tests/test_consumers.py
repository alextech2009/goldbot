from datetime import UTC, datetime
from unittest.mock import patch

import pytest
from asgiref.sync import async_to_sync
from channels.testing import WebsocketCommunicator
from django.contrib.auth import get_user_model
from django.contrib.auth.models import AnonymousUser

from core.models import AccountSnapshot, Command
from dashboard.consumers import TradeSignalsConsumer, build_realtime_snapshot
from journal.models import Trade
from signals.card import SignalCard
from signals.models import Signal as SignalsSignal
from signals.models import Watch
from strategy.models import Signal as StrategyDecisionLog

_NOW = datetime(2025, 6, 4, 14, 0, tzinfo=UTC)

pytestmark = pytest.mark.django_db


async def _connect_and_disconnect(user):
    communicator = WebsocketCommunicator(TradeSignalsConsumer.as_asgi(), "/ws/trade-signals/")
    communicator.scope["user"] = user
    communicator.scope["cookies"] = {}
    connected, _ = await communicator.connect()
    await communicator.disconnect()
    return connected


def test_anonymous_connection_is_rejected():
    connected = async_to_sync(_connect_and_disconnect)(AnonymousUser())
    assert connected is False


def test_authenticated_connection_is_accepted():
    user = get_user_model().objects.create_user(username="trader", password="correct-horse-battery")
    connected = async_to_sync(_connect_and_disconnect)(user)
    assert connected is True


def test_snapshot_has_every_fragment_the_pages_can_show():
    snapshot = build_realtime_snapshot()
    assert set(snapshot) == {
        "signal_cards", "open_trades", "recent_commands", "recent_signals", "active_signals", "active_watches",
    }
    assert all(isinstance(html, str) for html in snapshot.values())


def _fake_signal_card():
    return SignalCard(
        symbol="EURUSDm", direction="buy", status="GREEN", status_reason="ok",
        entry_price=1.0500, sl_price=1.0490, tp_price=1.0520, volume=0.01,
    )


def test_snapshot_shows_the_live_account_banner_when_the_connected_account_is_live():
    # Message-2's red "LIVE ACCOUNT: real money" banner has to survive
    # every real-time poll, not just the page's own initial render —
    # core.context_processors.dashboard_globals computes this same flag
    # for that initial render, but this websocket path renders fragments
    # without going through Django's context processors at all.
    AccountSnapshot.objects.create(balance=100.0, equity=100.0, currency="USD", is_demo=False)
    with patch("dashboard.consumers._build_signal_cards", return_value=[_fake_signal_card()]):
        snapshot = build_realtime_snapshot()
    assert "LIVE ACCOUNT" in snapshot["signal_cards"]


def test_snapshot_has_no_live_account_banner_on_a_demo_snapshot():
    AccountSnapshot.objects.create(balance=100.0, equity=100.0, currency="USD", is_demo=True)
    with patch("dashboard.consumers._build_signal_cards", return_value=[_fake_signal_card()]):
        snapshot = build_realtime_snapshot()
    assert "LIVE ACCOUNT" not in snapshot["signal_cards"]


def test_snapshot_reflects_an_active_watch():
    Watch.objects.create(symbol="XAUUSDm", direction="buy", expires_at=_NOW)
    snapshot = build_realtime_snapshot()
    assert "XAUUSDm" in snapshot["active_watches"]


def test_snapshot_reflects_an_open_trade():
    Trade.objects.create(
        ticket=1, symbol="EURUSDm", direction="buy", volume=0.1, open_price=1.05,
        sl=1.04, tp=1.06, opened_at=_NOW,
    )
    snapshot = build_realtime_snapshot()
    assert "EURUSDm" in snapshot["open_trades"]
    assert "No open trades right now." not in snapshot["open_trades"]


def test_snapshot_reflects_a_recent_command():
    Command.objects.create(action="pause")
    snapshot = build_realtime_snapshot()
    assert "Pause" in snapshot["recent_commands"]


def test_snapshot_reflects_a_recent_logged_signal():
    StrategyDecisionLog.objects.create(symbol="XAUUSDm", reason="Bot is paused — not considering new trades.")
    snapshot = build_realtime_snapshot()
    assert "Bot is paused" in snapshot["recent_signals"]


def test_snapshot_reflects_an_active_published_signal_with_a_working_csrf_token():
    """The Take/Cancel forms inside this fragment are real POST forms —
    without a real csrf_token in the render context they'd submit with
    no csrfmiddlewaretoken field at all and just 403.
    """
    SignalsSignal.objects.create(
        symbol="EURUSDm", direction="buy", entry_price=1.0500, sl_price=1.0490,
        risk_status="GREEN", risk_reason="ok", suggested_volume=0.1,
        expires_at=_NOW, mode="signals_only", status="active",
    )
    snapshot = build_realtime_snapshot(csrf_token="a-real-looking-token")
    assert "EURUSDm" in snapshot["active_signals"]
    assert "a-real-looking-token" in snapshot["active_signals"]


def test_snapshot_without_a_csrf_token_still_renders_without_crashing():
    SignalsSignal.objects.create(
        symbol="EURUSDm", direction="buy", entry_price=1.0500, sl_price=1.0490,
        risk_status="GREEN", risk_reason="ok", suggested_volume=0.1,
        expires_at=_NOW, mode="signals_only", status="active",
    )
    snapshot = build_realtime_snapshot(csrf_token="")
    assert "EURUSDm" in snapshot["active_signals"]
