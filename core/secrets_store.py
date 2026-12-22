"""Encrypted read/write for secret settings (API keys) (NFR-SEC-01).

Secrets are stored in the same Setting table as everything else (FR-SET-01:
no .env files, ever), just with the value passed through core.crypto first,
so they're never written to the database in plain text. There's no
Settings-page UI to edit these yet (that lands with the FR-SET-07 Settings
page in Phase 7) — for now they're set via `manage.py shell`.
"""

from core.crypto import decrypt, encrypt
from core.settings_store import get_setting, set_setting


def get_secret(key: str) -> str:
    token = get_setting(key)
    if not token:
        return ""
    return decrypt(token)


def set_secret(key: str, value: str, user=None):
    token = encrypt(value) if value else ""
    return set_setting(key, token, user=user)
