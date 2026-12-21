"""Read/write access to Setting rows, seeded from config.DEFAULTS (FR-SET-01)."""

import json

from django.utils import timezone

from config import DEFAULTS
from core.models import AuditLog, Setting


def get_setting(key: str):
    row = Setting.objects.filter(key=key, effective_from__lte=timezone.now()).first()
    if row is not None:
        return json.loads(row.value)
    if key in DEFAULTS:
        return DEFAULTS[key]
    raise KeyError(f"No default registered for setting {key!r}")


def set_setting(key: str, value, user=None, effective_from=None):
    row = Setting.objects.create(
        key=key,
        value=json.dumps(value),
        effective_from=effective_from or timezone.now(),
        changed_by=user,
    )
    AuditLog.objects.create(
        user=user,
        action="setting_changed",
        detail=f"{key} -> {value!r} (effective {row.effective_from:%Y-%m-%d %H:%M})",
    )
    return row
