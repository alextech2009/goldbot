"""SIG-02: a genuinely fresh install (no dashboard User yet) must read the
"signals_only" default from config.DEFAULTS untouched; an install that
already has a User (i.e. was already running, presumably auto-trading)
must come out of the upgrade on "auto" instead, via this migration's data
step — never silently flipped to signals-only.

Runs the migration's own function directly against the real app registry
rather than replaying historical migration state: the models it touches
(auth.User, core.Setting) haven't changed shape since, and this project
has no other precedent for full migration-state reversal tests.
"""

import importlib
import json

import pytest
from django.apps import apps
from django.contrib.auth import get_user_model

from core.settings_store import get_setting

_migration = importlib.import_module("signals.migrations.0002_existing_install_preserves_auto_mode")
preserve_auto_mode_for_existing_installs = _migration.preserve_auto_mode_for_existing_installs

pytestmark = pytest.mark.django_db


def test_fresh_install_writes_no_override():
    preserve_auto_mode_for_existing_installs(apps, None)
    assert not apps.get_model("core", "Setting").objects.filter(key="trading_mode").exists()
    assert get_setting("trading_mode") == "signals_only"


def test_existing_install_with_a_user_preserves_auto_mode():
    get_user_model().objects.create_user(username="trader", password="correct-horse-battery")
    preserve_auto_mode_for_existing_installs(apps, None)
    setting = apps.get_model("core", "Setting").objects.get(key="trading_mode")
    assert json.loads(setting.value) == "auto"
    assert get_setting("trading_mode") == "auto"
