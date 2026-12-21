"""Generates and persists the Django SECRET_KEY on first run (NFR-SEC-05)."""

import stat

from django.core.management.utils import get_random_secret_key

from core.paths import get_data_dir


def get_or_create_secret_key() -> str:
    path = get_data_dir() / "secret" / "django_secret.key"
    path.parent.mkdir(parents=True, exist_ok=True)
    if path.exists():
        return path.read_text().strip()
    key = get_random_secret_key()
    path.write_text(key)
    path.chmod(stat.S_IRUSR | stat.S_IWUSR)
    return key
