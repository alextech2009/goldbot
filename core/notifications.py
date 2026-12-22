"""FR-DASH-19: writes the NotificationEvent rows the dashboard polls to
toast/sound/desktop-notify. A thin helper so every call site (trade opened/
closed, SL moved, a limit or the kill switch hit, MT5 connect/disconnect)
looks the same and nothing has to import the model directly.
"""

from core.models import NotificationEvent


def notify(kind: str, message: str, symbol: str = "") -> NotificationEvent:
    return NotificationEvent.objects.create(kind=kind, symbol=symbol, message=message)
