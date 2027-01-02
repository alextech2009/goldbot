import pytest
from django.utils import timezone

from core.models import NotificationEvent
from core.settings_store import set_setting
from signals.jobs import expire_stale_signals
from signals.models import Signal, SignalEvent

pytestmark = pytest.mark.django_db


def _make_signal(status="active", expires_in_minutes=60, **overrides):
    now = timezone.now()
    base = {
        "symbol": "EURUSDm", "direction": "buy", "entry_price": 1.0500, "sl_price": 1.0490,
        "risk_status": "GREEN", "risk_reason": "ok", "suggested_volume": 0.1,
        "expires_at": now + timezone.timedelta(minutes=expires_in_minutes), "mode": "signals_only",
        "status": status,
    }
    base.update(overrides)
    return Signal.objects.create(**base)


def test_expires_only_past_expiry_active_signals():
    now = timezone.now()
    stale = _make_signal(status="active", expires_in_minutes=-10)
    fresh = _make_signal(status="active", expires_in_minutes=10)

    count = expire_stale_signals(now=now)

    assert count == 1
    stale.refresh_from_db()
    fresh.refresh_from_db()
    assert stale.status == "expired"
    assert fresh.status == "active"


def test_expiring_sets_expired_at_not_resolved_at():
    # Never-overwrite-signals feature, point 1: an expired signal keeps
    # being virtually tracked (signals.outcome) rather than being given
    # a blank, final-looking resolved_at with no result.
    now = timezone.now()
    stale = _make_signal(status="active", expires_in_minutes=-10)

    expire_stale_signals(now=now)

    stale.refresh_from_db()
    assert stale.expired_at == now
    assert stale.resolved_at is None
    assert stale.result_r is None


def test_non_active_signals_are_left_untouched():
    now = timezone.now()
    cancelled = _make_signal(status="cancelled", expires_in_minutes=-10)

    expire_stale_signals(now=now)

    cancelled.refresh_from_db()
    assert cancelled.status == "cancelled"


def test_expiring_a_signal_logs_an_event():
    now = timezone.now()
    stale = _make_signal(status="active", expires_in_minutes=-10)

    expire_stale_signals(now=now)

    assert SignalEvent.objects.filter(signal=stale, event_type="expired").exists()


def test_expiring_a_signal_notifies_by_default():
    now = timezone.now()
    stale = _make_signal(status="active", expires_in_minutes=-10)

    expire_stale_signals(now=now)

    assert NotificationEvent.objects.filter(kind="expired", symbol=stale.symbol).exists()


def test_expiring_a_signal_respects_its_toggle():
    set_setting("sig_alert_expired", False)
    now = timezone.now()
    _make_signal(status="active", expires_in_minutes=-10)

    expire_stale_signals(now=now)

    assert not NotificationEvent.objects.filter(kind="expired").exists()
