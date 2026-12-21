from datetime import timedelta

import pytest
from django.utils import timezone

from core.models import AuditLog
from core.settings_store import get_setting, set_setting


@pytest.mark.django_db
def test_falls_back_to_config_default():
    assert get_setting("theme") == "dark"


@pytest.mark.django_db
def test_set_setting_overrides_default_and_audits():
    set_setting("theme", "light")
    assert get_setting("theme") == "light"
    assert AuditLog.objects.filter(action="setting_changed").exists()


@pytest.mark.django_db
def test_future_effective_from_not_applied_yet():
    set_setting("theme", "light")
    set_setting("theme", "midnight", effective_from=timezone.now() + timedelta(days=1))
    assert get_setting("theme") == "light"


@pytest.mark.django_db
def test_unknown_key_without_default_raises():
    with pytest.raises(KeyError):
        get_setting("does_not_exist")
