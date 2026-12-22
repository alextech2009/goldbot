"""FR-PKG-08: Export diagnostics — a single ZIP a non-programmer can attach
to a support request, with every secret stripped out first (NFR-SEC-02).

Three kinds of content go in:
  - the rotating log files (core.paths.get_logs_dir())
  - every Setting row EXCEPT the known secret keys (API keys are stored in
    the same table as everything else, just encrypted — see
    core/secrets_store.py — so they're excluded by key, not just left
    encrypted)
  - a plain-text system/health summary (platform, GoldBot version, DEBUG,
    the latest BotHeartbeat, and BrokerAccount rows with password_encrypted
    left out)
"""

import json
import platform
import sys
import zipfile
from pathlib import Path

from django.utils import timezone

from core.models import BotHeartbeat, BrokerAccount, Setting
from core.paths import get_logs_dir
from core.version import __version__

SECRET_SETTING_KEYS = {"news_finnhub_api_key", "ai_gemini_api_key"}


def _settings_dump() -> str:
    rows = []
    for row in Setting.objects.exclude(key__in=SECRET_SETTING_KEYS).order_by("key", "effective_from"):
        rows.append({
            "key": row.key,
            "value": row.value,
            "effective_from": row.effective_from.isoformat(),
        })
    return json.dumps(rows, indent=2)


def _accounts_dump() -> str:
    rows = []
    for account in BrokerAccount.objects.all():
        rows.append({
            "nickname": account.nickname,
            "server": account.server,
            "is_demo": account.is_demo,
            "is_active": account.is_active,
            "last_test_at": account.last_test_at.isoformat() if account.last_test_at else None,
            "last_test_ok": account.last_test_ok,
            "last_test_detail": account.last_test_detail,
            "last_currency": account.last_currency,
            "last_leverage": account.last_leverage,
            # Deliberately excluded: login (account number) and
            # password_encrypted — never shown, even encrypted (NFR-SEC-02).
        })
    return json.dumps(rows, indent=2)


def _system_summary() -> str:
    heartbeat = BotHeartbeat.objects.filter(pk=1).first()
    lines = [
        f"GoldBot version: {__version__}",
        f"Generated at: {timezone.now().isoformat()}",
        f"Platform: {platform.platform()}",
        f"Python: {sys.version}",
        f"Bot heartbeat: {heartbeat.last_seen.isoformat() if heartbeat else 'never'}",
        f"MT5 connected (per last heartbeat): {heartbeat.mt5_connected if heartbeat else 'unknown'}",
        f"Heartbeat detail: {heartbeat.detail if heartbeat else ''}",
    ]
    return "\n".join(lines)


def export_diagnostics(destination: Path) -> Path:
    """Writes a ZIP at `destination` and returns it. Caller picks the path
    (the dashboard uses a temp file it streams back; the launcher uses a
    Save-As dialog).
    """
    with zipfile.ZipFile(destination, "w", zipfile.ZIP_DEFLATED) as zf:
        zf.writestr("system_summary.txt", _system_summary())
        zf.writestr("settings.json", _settings_dump())
        zf.writestr("broker_accounts.json", _accounts_dump())
        logs_dir = get_logs_dir()
        for log_file in sorted(logs_dir.glob("goldbot.log*")):
            zf.write(log_file, arcname=f"logs/{log_file.name}")
    return destination
