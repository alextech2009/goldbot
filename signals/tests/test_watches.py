from datetime import UTC, datetime, timedelta
from unittest.mock import patch

import pytest

from core.models import NotificationEvent
from signals import watches
from signals.models import Watch
from signals.tests.test_card import seed_analysis_cache, seed_m15_candles
from strategy.engine import CheckResult

pytestmark = pytest.mark.django_db

_NOW = datetime(2025, 6, 4, 14, 0, tzinfo=UTC)


def _passing_checklist():
    return [CheckResult("STRAT-00", "Market hours", True, "ok", {})]


def _failing_checklist():
    return [CheckResult("STRAT-03", "Market regime (ADX/ATR)", False, "ADX 18.9 is below the 20.0 minimum.", {})]


def _make_watch(**overrides):
    defaults = {
        "symbol": "EURUSDm", "direction": "buy", "expires_at": _NOW + timedelta(hours=4),
    }
    defaults.update(overrides)
    return Watch.objects.create(**defaults)


def test_does_nothing_without_enough_cached_data():
    watch = _make_watch()
    fired = watches.check_watches(now=_NOW)
    assert fired == 0
    watch.refresh_from_db()
    assert watch.fired_at is None
    assert watch.cancelled_at is None


def test_fires_once_when_every_check_passes():
    seed_analysis_cache()
    seed_m15_candles()
    watch = _make_watch()
    with patch.object(watches, "evaluate_direction_verbose", return_value=_passing_checklist()):
        fired = watches.check_watches(now=_NOW)
    assert fired == 1
    watch.refresh_from_db()
    assert watch.fired_at == _NOW
    assert watch.cancelled_at is None
    assert NotificationEvent.objects.filter(kind="watch_fired", symbol="EURUSDm").exists()


def test_never_fires_twice_for_the_same_watch():
    seed_analysis_cache()
    seed_m15_candles()
    _make_watch(fired_at=_NOW - timedelta(minutes=5))
    with patch.object(watches, "evaluate_direction_verbose", return_value=_passing_checklist()):
        fired = watches.check_watches(now=_NOW)
    assert fired == 0
    assert NotificationEvent.objects.filter(kind="watch_fired").count() == 0


def test_does_not_fire_while_a_check_still_fails():
    seed_analysis_cache()
    seed_m15_candles()
    watch = _make_watch()
    with patch.object(watches, "evaluate_direction_verbose", return_value=_failing_checklist()):
        fired = watches.check_watches(now=_NOW)
    assert fired == 0
    watch.refresh_from_db()
    assert watch.fired_at is None


def test_cancels_silently_once_past_its_own_expiry():
    watch = _make_watch(expires_at=_NOW - timedelta(minutes=1))
    fired = watches.check_watches(now=_NOW)
    assert fired == 0
    watch.refresh_from_db()
    assert watch.cancelled_at == _NOW
    assert watch.fired_at is None
    assert NotificationEvent.objects.filter(kind="watch_fired").count() == 0


def test_ignores_an_already_cancelled_watch():
    watch = _make_watch(cancelled_at=_NOW - timedelta(minutes=1))
    fired = watches.check_watches(now=_NOW)
    assert fired == 0
    watch.refresh_from_db()
    assert watch.fired_at is None


def test_watch_is_active_property():
    watch = _make_watch()
    assert watch.is_active is True
    watch.fired_at = _NOW
    assert watch.is_active is False
