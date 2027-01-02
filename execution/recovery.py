"""FR-EXEC-06: after a restart, resume managing positions MT5 already has
open under our magic number that don't yet have a journal Trade row — the
process died between placing an order and recording it, or this is the
first run after a crash with positions still open from before.
"""

from django.utils import timezone

from core.settings_store import get_setting
from journal.models import Trade


def recover_open_positions(mt5_client) -> int:
    """Creates a Trade row for every untracked open position with our
    magic number. Returns how many were recovered.
    """
    magic = get_setting("exec_magic_number")
    tracked_tickets = set(Trade.objects.filter(ticket__isnull=False).values_list("ticket", flat=True))
    account = mt5_client.account_info()

    recovered = 0
    for position in mt5_client.positions_get():
        if position.magic != magic or position.ticket in tracked_tickets:
            continue
        Trade.objects.create(
            ticket=position.ticket, symbol=position.symbol, direction=position.direction,
            volume=position.volume, open_price=position.open_price, sl=position.sl, tp=position.tp,
            initial_sl_distance=abs(position.open_price - position.sl) if position.sl else None,
            opened_at=timezone.now(), is_demo=account.is_demo, account_login=account.login,
        )
        recovered += 1
    return recovered
