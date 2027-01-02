from contextlib import contextmanager
from datetime import UTC, datetime, timedelta
from unittest.mock import patch

import pytest
from django.utils import timezone

from core.models import Command
from core.settings_store import get_setting
from execution.commands import process_pending_commands
from execution.tests.test_pipeline import BiggerBalanceClient, seed_analysis_cache
from journal.models import Trade
from marketdata.models import CandleBar
from mt5.mock_client import MockMT5Client
from signals.tests.test_trading import published_signal

pytestmark = pytest.mark.django_db

# A fixed, ordinary Wednesday — never near FR-RISK-16's Friday-close/weekend
# edge, so trades placed through the command queue don't flip to a risk
# rejection depending on what day or time it's actually run. The command
# queue's own staleness/duplicate checks (execution.commands) stay on the
# real wall clock, since they compare against Command.created_at, which is
# also real.
_NOW = datetime(2025, 6, 4, 14, 0, tzinfo=UTC)


@contextmanager
def frozen_now():
    """Pins both clocks a manual/signal trade's risk evaluation can read
    from: django.utils.timezone.now() (risk/strategy context builders,
    signal publishing) and the mock MT5 client's own tick timestamp,
    which execution.pipeline._broker_now uses instead of the PC's clock.
    """
    with (
        patch("django.utils.timezone.now", return_value=_NOW),
        patch("mt5.mock_client.time.time", return_value=_NOW.timestamp()),
    ):
        yield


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

    with frozen_now():
        process_pending_commands(client)

    command.refresh_from_db()
    assert command.status == "done"
    assert "Trade opened" in command.result_detail


def test_buy_command_with_a_source_tags_the_resulting_trade():
    client = connected_client_with_a_real_balance()
    seed_candles()
    command = Command.objects.create(action="buy", symbol="EURUSDm", source="manual_override")

    with frozen_now():
        process_pending_commands(client)

    command.refresh_from_db()
    assert command.status == "done"
    trade = Trade.objects.get()
    assert trade.source == "manual_override"


def test_buy_command_with_no_valid_trade_marks_done_with_detail():
    client = connected_client()  # no candles seeded -> ATR unavailable
    command = Command.objects.create(action="buy", symbol="EURUSDm")

    process_pending_commands(client)

    command.refresh_from_db()
    assert command.status == "done"
    assert "No trade opened" in command.result_detail


def test_generate_signal_command_publishes_a_signal_and_marks_done():
    client = connected_client_with_a_real_balance()
    seed_candles()
    seed_analysis_cache()
    command = Command.objects.create(action="generate_signal", symbol="EURUSDm", direction="buy")

    process_pending_commands(client)

    command.refresh_from_db()
    assert command.status == "done"
    assert "Signal #" in command.result_detail
    assert "published" in command.result_detail


def test_generate_signal_command_with_no_valid_signal_marks_done_with_detail():
    client = connected_client()  # no candles seeded -> ATR unavailable
    command = Command.objects.create(action="generate_signal", symbol="EURUSDm", direction="buy")

    process_pending_commands(client)

    command.refresh_from_db()
    assert command.status == "done"
    assert "No signal published" in command.result_detail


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


def test_a_stale_command_expires_without_executing(django_user_model):
    client = connected_client_with_a_real_balance()
    seed_candles()
    user = django_user_model.objects.create_user(username="trader", password="x")
    command = Command.objects.create(action="buy", symbol="EURUSDm", created_by=user)
    Command.objects.filter(pk=command.pk).update(created_at=timezone.now() - timedelta(seconds=45))

    process_pending_commands(client)

    command.refresh_from_db()
    assert command.status == "failed"
    assert "Expired" in command.result_detail
    assert client.positions_get() == []  # never actually executed


def test_a_double_submitted_command_is_suppressed_as_a_duplicate(django_user_model):
    client = connected_client_with_a_real_balance()
    seed_candles()
    user = django_user_model.objects.create_user(username="trader", password="x")
    first = Command.objects.create(action="buy", symbol="EURUSDm", created_by=user)
    with frozen_now():
        process_pending_commands(client)
    first.refresh_from_db()
    assert first.status == "done"

    duplicate = Command.objects.create(action="buy", symbol="EURUSDm", created_by=user)
    process_pending_commands(client)

    duplicate.refresh_from_db()
    assert duplicate.status == "failed"
    assert "Duplicate" in duplicate.result_detail
    assert len(client.positions_get()) == 1  # only the first one actually opened a trade


def test_take_signal_command_opens_a_trade_and_links_it():
    client = connected_client_with_a_real_balance()
    with frozen_now():
        sig = published_signal(client)
        command = Command.objects.create(action="take_signal", signal=sig, confirm_amber=True)
        process_pending_commands(client)

    command.refresh_from_db()
    assert command.status == "done"
    assert "Trade opened" in command.result_detail
    sig.refresh_from_db()
    assert sig.trade_id is not None
    assert Trade.objects.filter(pk=sig.trade_id).exists()


def test_take_signal_command_with_a_red_signal_marks_done_with_a_reason():
    client = connected_client_with_a_real_balance()
    sig = published_signal(client, margin_free=0.01)  # FR-RISK-13: still a hard block
    assert sig.risk_status == "RED"
    command = Command.objects.create(action="take_signal", signal=sig)

    process_pending_commands(client)

    command.refresh_from_db()
    assert command.status == "done"  # processed cleanly, just didn't open a trade
    assert "not active" in command.result_detail
    assert Trade.objects.count() == 0


def test_a_queued_trade_is_processed_before_an_older_generate_signal_command():
    """Screenshot-fixes follow-up: a real trade jumps the queue ahead of
    a non-trade command queued earlier, so a slow generate_signal/
    generate_briefing ahead of it can't itself push the trade past
    COMMAND_EXPIRY_SECONDS.
    """
    client = connected_client_with_a_real_balance()
    seed_candles()
    seed_analysis_cache()
    older_generate = Command.objects.create(action="generate_signal", symbol="EURUSDm", direction="buy")
    newer_buy = Command.objects.create(action="buy", symbol="EURUSDm")
    original_save = Command.save
    processed_order = []

    def recording_save(self, *args, **kwargs):
        if self.status in ("done", "failed"):
            processed_order.append(self.pk)
        return original_save(self, *args, **kwargs)

    with frozen_now(), patch.object(Command, "save", recording_save):
        process_pending_commands(client)

    assert processed_order[0] == newer_buy.pk
    assert processed_order[1] == older_generate.pk


def test_the_same_action_from_a_different_user_is_not_a_duplicate(django_user_model):
    client = connected_client_with_a_real_balance()
    seed_candles()
    alice = django_user_model.objects.create_user(username="alice", password="x")
    bob = django_user_model.objects.create_user(username="bob", password="x")
    Command.objects.create(action="buy", symbol="EURUSDm", created_by=alice)
    process_pending_commands(client)

    bobs_command = Command.objects.create(action="buy", symbol="EURUSDm", created_by=bob)
    process_pending_commands(client)

    bobs_command.refresh_from_db()
    # Whatever the strategy/risk engine decides about a second position on
    # the same symbol is its own call — the only thing this test checks is
    # that the duplicate check itself never fired for a different user.
    assert "Duplicate" not in bobs_command.result_detail
