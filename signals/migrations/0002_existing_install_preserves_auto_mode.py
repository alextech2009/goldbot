"""SIG-02's fresh-install default ("signals_only") must never silently
flip an existing, already-running install's bot from auto-trading to
signals-only. "Already existing" is detected the same way
core.middleware.FirstRunRedirectMiddleware detects a fresh install: no
dashboard User exists yet. If one does, this writes an explicit
trading_mode="auto" Setting override, preserving today's behaviour
exactly; a genuinely fresh install writes nothing and reads the
"signals_only" default from config.DEFAULTS.
"""

import json

from django.db import migrations
from django.utils import timezone


def preserve_auto_mode_for_existing_installs(apps, schema_editor):
    User = apps.get_model("auth", "User")
    Setting = apps.get_model("core", "Setting")
    if not User.objects.exists():
        return
    Setting.objects.create(key="trading_mode", value=json.dumps("auto"), effective_from=timezone.now())


def reverse_noop(apps, schema_editor):
    pass


class Migration(migrations.Migration):

    dependencies = [
        ("signals", "0001_initial"),
        ("core", "0001_initial"),
        ("auth", "0001_initial"),
    ]

    operations = [
        migrations.RunPython(preserve_auto_mode_for_existing_installs, reverse_noop),
    ]
