import pytest
from django.utils import timezone

from signals.models import Signal, SignalEvent, SignalTarget

pytestmark = pytest.mark.django_db


def _make_signal(**overrides):
    base = {
        "symbol": "EURUSDm", "direction": "buy", "entry_price": 1.0500, "sl_price": 1.0490,
        "risk_status": "GREEN", "risk_reason": "ok", "suggested_volume": 0.1,
        "expires_at": timezone.now() + timezone.timedelta(hours=1), "mode": "signals_only",
    }
    base.update(overrides)
    return Signal.objects.create(**base)


def test_signal_created_with_defaults():
    sig = _make_signal()
    assert sig.status == "active"
    assert sig.risk_checks == []
    assert sig.money == {}
    assert sig.trade is None


def test_every_status_choice_can_be_saved():
    sig = _make_signal()
    for value, _label in Signal._meta.get_field("status").choices:
        sig.status = value
        sig.save(update_fields=["status"])
        sig.refresh_from_db()
        assert sig.status == value


def test_signal_target_and_event_link_back_to_their_signal():
    sig = _make_signal()
    target = SignalTarget.objects.create(signal=sig, target_index=1, price=1.0520, close_pct=100.0, lot=0.1)
    event = SignalEvent.objects.create(signal=sig, event_type="created", detail="Published.")
    assert list(sig.targets.all()) == [target]
    assert list(sig.events.all()) == [event]


def test_deleting_a_signal_cascades_to_targets_and_events():
    sig = _make_signal()
    SignalTarget.objects.create(signal=sig, target_index=1, price=1.0520, close_pct=100.0, lot=0.1)
    SignalEvent.objects.create(signal=sig, event_type="created")
    sig.delete()
    assert SignalTarget.objects.count() == 0
    assert SignalEvent.objects.count() == 0
