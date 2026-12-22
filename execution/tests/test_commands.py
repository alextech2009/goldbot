import pytest

from core.models import Command
from core.settings_store import get_setting
from execution.commands import process_pending_commands
from execution.tests.test_pipeline import BiggerBalanceClient
from marketdata.models import CandleBar
from mt5.mock_client import MockMT5Client

pytestmark = pytest.mark.django_db


def connected_client():
    client = MockMT5Client()
    client.connect(login=1, password="x", server="demo")
    return client


def connected_client_with_a_real_balance():
    client = BiggerBalanceClient()
    client.connect(login=1, password="x", server="demo")
    return client


def seed_candles(symbol="EURUSDm", count=20):
    base_time = 1_700_000_000
    rows = [
        CandleBar(
            symbol=symbol, timeframe="M15", time=base_time + i * 900,
            open=1.05, high=1.0505, low=1.0495, close=1.0502, volume=10,
        )
        for i in range(count)
    ]
    CandleBar.objects.bulk_create(rows)


def test_buy_command_opens_a_trade_and_marks_done():
    client = connected_client_with_a_real_balance()
    seed_candles()
    command = Command.objects.create(action="buy", symbol="EURUSDm")

    process_pending_commands(client)

    command.refresh_from_db()
    assert command.status == "done"
    assert "Trade opened" in command.result_detail


def test_buy_command_with_no_valid_trade_marks_done_with_detail():
    client = connected_client()  # no candles seeded -> ATR unavailable
    command = Command.objects.create(action="buy", symbol="EURUSDm")

    process_pending_commands(client)

    command.refresh_from_db()
    assert command.status == "done"
    assert "No trade opened" in command.result_detail


def test_close_all_command_marks_done():
    client = connected_client()
    client.open_position("XAUUSDm", "buy", 0.1, 2650.0, sl=2640.0)
    command = Command.objects.create(action="close_all")

    process_pending_commands(client)

    command.refresh_from_db()
    assert command.status == "done"
    assert client.positions_get() == []


def test_pause_and_resume_commands_toggle_the_setting():
    client = connected_client()
    Command.objects.create(action="pause")
    process_pending_commands(client)
    assert get_setting("bot_paused") is True

    Command.objects.create(action="resume")
    process_pending_commands(client)
    assert get_setting("bot_paused") is False


def test_generate_briefing_command_with_no_ai_key_marks_done_with_detail():
    client = connected_client()
    seed_candles()
    command = Command.objects.create(action="generate_briefing", symbol="EURUSDm")

    process_pending_commands(client)

    command.refresh_from_db()
    assert command.status == "done"
    assert "Could not generate a briefing" in command.result_detail


def test_unknown_action_marks_failed():
    client = connected_client()
    command = Command.objects.create(action="not_a_real_action")
    process_pending_commands(client)
    command.refresh_from_db()
    assert command.status == "failed"


def test_an_exception_marks_the_command_failed_without_crashing():
    client = connected_client()
    command = Command.objects.create(action="buy", symbol="NOT_A_SYMBOL")

    process_pending_commands(client)  # must not raise

    command.refresh_from_db()
    assert command.status == "failed"
    assert command.result_detail


def test_only_pending_commands_are_processed():
    client = connected_client()
    done_command = Command.objects.create(action="pause", status="done")
    process_pending_commands(client)
    done_command.refresh_from_db()
    assert done_command.result_detail == ""  # untouched
