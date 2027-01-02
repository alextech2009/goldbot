"""Processes Command rows queued by the dashboard (FR-EXEC-04/05). Only
run_bot calls this — it's the only process that talks to MT5 (architecture
section 2), so a manual Buy/Sell, Close all or Pause/Resume from the web
process has to be queued here rather than acted on directly.
"""

from datetime import timedelta

from django.utils import timezone

from ai.jobs import generate_briefing_now
from core.models import Command
from execution.accounts import check_account_connection, switch_active_account
from execution.controls import close_all, set_bot_paused
from execution.pipeline import execute_manual_trade, generate_manual_signal
from signals.trading import TakeSignalError, take_signal_trade

# NFR-SEC-07: a command is tied to the user who queued it and timestamped
# already (Command.created_by/created_at); the two remaining pieces are
# a staleness cutoff, so a browser that was left open for a while can't
# fire an old click into a market that's since moved, and duplicate
# suppression, so a double-click (or a retried POST) can't open two
# trades instead of one.
COMMAND_EXPIRY_SECONDS = 30
DUPLICATE_WINDOW_SECONDS = 5
# Screenshot-fixes follow-up: a real trade is priced off a live tick that
# keeps moving, so it jumps the queue ahead of anything else pending — a
# generate_signal or generate_briefing (the latter can make a slow AI
# call) processed first, strictly FIFO, could itself push a trade past
# COMMAND_EXPIRY_SECONDS before it's even looked at. list.sort() is
# stable, so ties still break by created_at (the queryset's own order).
_PRIORITY_ACTIONS = {"buy", "sell", "take_signal"}


def _is_duplicate(command) -> bool:
    """Same user, same action and same target (symbol or account), queued
    within DUPLICATE_WINDOW_SECONDS just before this one — almost always a
    double-submit of the same click, never a deliberate second one.
    """
    window_start = command.created_at - timedelta(seconds=DUPLICATE_WINDOW_SECONDS)
    earlier = Command.objects.filter(
        created_by=command.created_by, action=command.action,
        symbol=command.symbol, account=command.account, signal=command.signal, direction=command.direction,
        created_at__gte=window_start, created_at__lt=command.created_at,
    ).exclude(pk=command.pk)
    return earlier.exists()


def process_pending_commands(mt5_client) -> None:
    pending = list(Command.objects.filter(status="pending").order_by("created_at"))
    pending.sort(key=lambda c: c.action not in _PRIORITY_ACTIONS)
    for command in pending:
        age_seconds = (timezone.now() - command.created_at).total_seconds()
        if age_seconds > COMMAND_EXPIRY_SECONDS:
            command.status = "failed"
            command.result_detail = f"Expired — queued {int(age_seconds)}s ago, more than the {COMMAND_EXPIRY_SECONDS}s limit."
            command.processed_at = timezone.now()
            command.save()
            continue

        if _is_duplicate(command):
            command.status = "failed"
            command.result_detail = "Duplicate — an identical command was already queued moments earlier."
            command.processed_at = timezone.now()
            command.save()
            continue

        try:
            if command.action in ("buy", "sell"):
                trade = execute_manual_trade(mt5_client, command.symbol, command.action, source=command.source)
                command.result_detail = (
                    f"Trade opened (#{trade.id})." if trade
                    else "No trade opened — see the breakdown in Recent signals below."
                )
            elif command.action == "close_all":
                results = close_all(mt5_client, user=command.created_by)
                command.result_detail = f"Closed {len(results)} position(s)."
            elif command.action == "pause":
                set_bot_paused(True, user=command.created_by)
                command.result_detail = "Bot paused."
            elif command.action == "resume":
                set_bot_paused(False, user=command.created_by)
                command.result_detail = "Bot resumed."
            elif command.action == "generate_briefing":
                ok = generate_briefing_now(mt5_client, command.symbol)
                command.result_detail = "Briefing generated." if ok else "Could not generate a briefing (no AI key configured, or the AI call failed)."
            elif command.action == "test_account":
                ok = check_account_connection(mt5_client, command.account, user=command.created_by)
                command.result_detail = command.account.last_test_detail if ok else f"Failed: {command.account.last_test_detail}"
            elif command.action == "switch_account":
                ok = switch_active_account(mt5_client, command.account, user=command.created_by)
                command.result_detail = f"Now active: {command.account.nickname}" if ok else f"Could not switch: {command.account.last_test_detail}"
            elif command.action == "take_signal":
                try:
                    trade = take_signal_trade(mt5_client, command.signal, confirmed_amber=command.confirm_amber)
                    command.result_detail = f"Trade opened (#{trade.id}) from signal #{command.signal_id}."
                except TakeSignalError as exc:
                    command.result_detail = str(exc)
            elif command.action == "generate_signal":
                created = generate_manual_signal(mt5_client, command.symbol, command.direction)
                command.result_detail = (
                    f"Signal #{created.id} published ({created.risk_status})." if created
                    else "No signal published — see the breakdown in Recent signals below."
                )
            else:
                command.status = "failed"
                command.result_detail = f"Unknown action {command.action!r}."
                command.processed_at = timezone.now()
                command.save()
                continue
            command.status = "done"
        except Exception as exc:
            command.status = "failed"
            command.result_detail = str(exc)
        command.processed_at = timezone.now()
        command.save()
