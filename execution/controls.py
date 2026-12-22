"""FR-EXEC-05: Close all and Pause bot — always available, always audited."""

from core.models import AuditLog
from core.settings_store import set_setting
from execution.trade_management import reconcile_closed_trades


def close_all(mt5_client, user=None) -> list:
    """Closes every open position, across every symbol. Returns the list of
    (ticket, OrderResult) pairs attempted.
    """
    results = [(position.ticket, mt5_client.close_position(position.ticket)) for position in mt5_client.positions_get()]
    reconcile_closed_trades(mt5_client)
    AuditLog.objects.create(user=user, action="close_all", detail=f"Closed {len(results)} position(s).")
    return results


def set_bot_paused(paused: bool, user=None) -> None:
    set_setting("bot_paused", paused)
    AuditLog.objects.create(user=user, action="bot_paused" if paused else "bot_resumed", detail="")
