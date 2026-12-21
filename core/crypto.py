"""Encryption for secrets at rest (NFR-SEC-01).

The Fernet key itself is kept in the Windows Credential Manager via
`keyring` on Windows. On non-Windows dev machines (section 1.3: the app
never runs live MT5 trading on the Mac) it falls back to a key file under
the data directory with owner-only permissions, so Mac development and
automated tests never trigger an interactive macOS Keychain prompt.
"""

import stat
import sys

import keyring
from cryptography.fernet import Fernet

from core.paths import get_data_dir

SERVICE_NAME = "GoldBot"
KEY_USERNAME = "db_encryption_key"


def _file_key_path():
    return get_data_dir() / "secret" / "db_key.bin"


def _get_or_create_file_key() -> bytes:
    path = _file_key_path()
    path.parent.mkdir(parents=True, exist_ok=True)
    if path.exists():
        return path.read_bytes()
    key = Fernet.generate_key()
    path.write_bytes(key)
    path.chmod(stat.S_IRUSR | stat.S_IWUSR)
    return key


def _get_or_create_keyring_key() -> bytes:
    key = keyring.get_password(SERVICE_NAME, KEY_USERNAME)
    if key is None:
        key = Fernet.generate_key().decode()
        keyring.set_password(SERVICE_NAME, KEY_USERNAME, key)
    return key.encode()


def get_encryption_key() -> bytes:
    if sys.platform == "win32":
        return _get_or_create_keyring_key()
    return _get_or_create_file_key()


def encrypt(plaintext: str) -> str:
    return Fernet(get_encryption_key()).encrypt(plaintext.encode()).decode()


def decrypt(token: str) -> str:
    return Fernet(get_encryption_key()).decrypt(token.encode()).decode()
