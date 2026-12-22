"""Processes Command rows queued by the dashboard (FR-EXEC-04/05). Only
run_bot calls this — it's the only process that talks to MT5 (architecture
section 2), so a manual Buy/Sell, Close all or Pause/Resume from the web
process has to be queued here rather than acted on directly.
"""

from django.utils import timezone

from core.models import Command
from execution.controls import close_all, set_bot_paused
from execution.pipeline import execute_manual_trade


def process_pending_commands(mt5_client) -> None:
    for command in Command.objects.filter(status="pending").order_by("created_at"):
        try:
            if command.action in ("buy", "sell"):
                trade = execute_manual_trade(mt5_client, command.symbol, command.action)
                command.result_detail = f"Trade opened (#{trade.id})." if trade else "No trade opened — see the signal log."
            elif command.action == "close_all":
                results = close_all(mt5_client, user=command.created_by)
                command.result_detail = f"Closed {len(results)} position(s)."
            elif command.action == "pause":
                set_bot_paused(True, user=command.created_by)
                command.result_detail = "Bot paused."
            elif command.action == "resume":
                set_bot_paused(False, user=command.created_by)
                command.result_detail = "Bot resumed."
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
