import pytest

from core.models import NotificationEvent
from core.settings_store import set_setting
from signals.alerts import notify_signal_event

pytestmark = pytest.mark.django_db


def test_notifies_when_toggle_is_on():
    set_setting("sig_alert_tp_hit", True)

    notify_signal_event("tp_hit", "EURUSDm target 1 reached.", symbol="EURUSDm")

    assert NotificationEvent.objects.filter(kind="tp_hit", symbol="EURUSDm").exists()


def test_stays_silent_when_toggle_is_off():
    set_setting("sig_alert_tp_hit", False)

    notify_signal_event("tp_hit", "EURUSDm target 1 reached.", symbol="EURUSDm")

    assert not NotificationEvent.objects.filter(kind="tp_hit").exists()


def test_unknown_event_type_always_notifies():
    notify_signal_event("trade_opened", "Some generic event.", symbol="EURUSDm")

    assert NotificationEvent.objects.filter(kind="trade_opened").exists()


@pytest.mark.parametrize("event_type,setting_key", [
    ("new_signal", "sig_alert_new_signal"),
    ("entry_triggered", "sig_alert_entry_triggered"),
    ("tp_hit", "sig_alert_tp_hit"),
    ("sl_moved", "sig_alert_sl_moved"),
    ("sl_hit", "sig_alert_sl_hit"),
    ("expired", "sig_alert_expired"),
    ("news_exit", "sig_alert_news_exit"),
])
def test_each_lifecycle_event_respects_its_own_toggle(event_type, setting_key):
    set_setting(setting_key, False)
    notify_signal_event(event_type, "message", symbol="EURUSDm")
    assert not NotificationEvent.objects.filter(kind=event_type).exists()

    set_setting(setting_key, True)
    notify_signal_event(event_type, "message", symbol="EURUSDm")
    assert NotificationEvent.objects.filter(kind=event_type).exists()
