import pytest
from django.utils import timezone

from core.models import AuditLog
from core.settings_store import get_setting
from execution.controls import close_all, set_bot_paused
from journal.models import Trade
from mt5.mock_client import MockMT5Client

pytestmark = pytest.mark.django_db


def connected_client():
    client = MockMT5Client()
    client.connect(login=1, password="x", server="demo")
    return client


def test_close_all_closes_every_open_position():
    client = connected_client()
    client.open_position("XAUUSDm", "buy", 0.1, 2650.0, sl=2640.0)
    client.open_position("EURUSDm", "sell", 0.1, 1.05, sl=1.06)

    results = close_all(client)

    assert len(results) == 2
    assert all(result.success for _, result in results)
    assert client.positions_get() == []


def test_close_all_reconciles_journal_trades():
    client = connected_client()
    position = client.open_position("XAUUSDm", "buy", 0.1, 2650.0, sl=2640.0)
    trade = Trade.objects.create(
        ticket=position.ticket, symbol="XAUUSDm", direction="buy", volume=0.1,
        open_price=2650.0, sl=2640.0, initial_sl_distance=10.0, opened_at=timezone.now(), is_demo=True,
    )

    close_all(client)

    trade.refresh_from_db()
    assert trade.is_closed


def test_close_all_logs_an_audit_entry():
    client = connected_client()
    client.open_position("XAUUSDm", "buy", 0.1, 2650.0, sl=2640.0)
    close_all(client)
    assert AuditLog.objects.filter(action="close_all").exists()


def test_close_all_with_nothing_open_logs_zero():
    client = connected_client()
    results = close_all(client)
    assert results == []
    entry = AuditLog.objects.get(action="close_all")
    assert "0 position" in entry.detail


def test_set_bot_paused_updates_the_setting_and_logs():
    set_bot_paused(True)
    assert get_setting("bot_paused") is True
    assert AuditLog.objects.filter(action="bot_paused").exists()

    set_bot_paused(False)
    assert get_setting("bot_paused") is False
    assert AuditLog.objects.filter(action="bot_resumed").exists()
