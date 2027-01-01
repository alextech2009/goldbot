"""SIG-29: sends a signal alert to Telegram, when a bot token and chat id
are configured and `telegram_enabled` is on. Off by default, and silent
(never raises) when not configured or when the network call fails — a
Telegram outage must never interrupt the bot loop that calls this from
`signals.alerts.notify_signal_event`.
"""

import logging

import requests

from core.secrets_store import get_secret
from core.settings_store import get_setting

logger = logging.getLogger(__name__)

_API_URL = "https://api.telegram.org/bot{token}/sendMessage"
_TIMEOUT_SECONDS = 10


def send_telegram_message(message: str) -> tuple[bool, str]:
    """Posts `message` to the configured chat. Returns (success, detail) —
    used directly by both the real alert path and the Settings page's Test
    button, so both report the same failure reasons.
    """
    token = get_secret("telegram_bot_token")
    chat_id = get_secret("telegram_chat_id")
    if not token or not chat_id:
        return False, "Telegram bot token and chat id aren't both set."

    try:
        response = requests.post(
            _API_URL.format(token=token), data={"chat_id": chat_id, "text": message}, timeout=_TIMEOUT_SECONDS,
        )
    except requests.RequestException as exc:
        logger.warning("Telegram send failed: %s", exc)
        return False, f"Network error: {exc}"

    if response.ok:
        return True, "Sent."
    try:
        detail = response.json().get("description", response.text)
    except ValueError:
        detail = response.text
    logger.warning("Telegram send failed (%s): %s", response.status_code, detail)
    return False, detail


def send_signal_alert(message: str) -> None:
    """The alert path, called from signals.alerts — silent no-op unless
    `telegram_enabled` is on, and never lets a failure propagate.
    """
    if not get_setting("telegram_enabled"):
        return
    send_telegram_message(message)
