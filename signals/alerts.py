"""SIG-28/29: one place that maps a signal lifecycle event to its own
`sig_alert_*` toggle, so every call site (signals.pipeline, outcome,
trade_management, jobs, execution.news_exit) asks the same question the
same way instead of each re-reading a setting key by hand — and, if one
passes, also mirrors it to Telegram (SIG-29), if that's enabled too.
"""

from core.notifications import notify
from core.settings_store import get_setting
from core.telegram import send_signal_alert

_SETTING_BY_EVENT = {
    "new_signal": "sig_alert_new_signal",
    "entry_triggered": "sig_alert_entry_triggered",
    "tp_hit": "sig_alert_tp_hit",
    "sl_moved": "sig_alert_sl_moved",
    "sl_hit": "sig_alert_sl_hit",
    "expired": "sig_alert_expired",
    "news_exit": "sig_alert_news_exit",
    "news_exit_alert": "sig_alert_news_exit",  # NX-08: one toggle for the whole news-exit feature
}


def notify_signal_event(event_type: str, message: str, *, symbol: str = "") -> None:
    setting_key = _SETTING_BY_EVENT.get(event_type)
    if setting_key is not None and not get_setting(setting_key):
        return
    notify(event_type, message, symbol=symbol)
    send_signal_alert(message)  # SIG-29: mirrors the same alert to Telegram, if enabled
