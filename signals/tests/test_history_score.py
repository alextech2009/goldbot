from datetime import UTC, datetime, timedelta

import pytest
from django.utils import timezone

from signals.history_score import MIN_SAMPLES, adx_band, maths_score, session_label
from signals.models import Signal

pytestmark = pytest.mark.django_db

NOW = timezone.now()


def _make_signal(*, result_r, symbol="EURUSDm", direction="buy", session="London",
                  adx_at_creation=25.0, confidence_pct=70.0, prev_day_type="strong_up", created_at=None, **overrides):
    base = {
        "symbol": symbol, "direction": direction, "entry_price": 1.0500, "sl_price": 1.0490,
        "risk_status": "GREEN", "risk_reason": "ok", "suggested_volume": 0.10,
        "expires_at": timezone.now() + timedelta(hours=1), "mode": "signals_only", "status": "tp1_hit",
        "confidence_pct": confidence_pct, "provider": "gemini", "result_r": result_r,
        "resolved_at": timezone.now(), "session_label": session, "adx_at_creation": adx_at_creation,
        "pa_context": {"prev_day_type": prev_day_type},
    }
    base.update(overrides)
    sig = Signal.objects.create(**base)
    if created_at is not None:
        Signal.objects.filter(pk=sig.pk).update(created_at=created_at)
    return sig


def _matching_kwargs():
    return {"session": "London", "adx_band_label": "20-30", "confidence_band_label": "70-80%", "prev_day_type": "strong_up"}


def test_maths_score_none_below_the_minimum_sample_size():
    for _ in range(MIN_SAMPLES - 1):
        _make_signal(result_r=1.0)
    assert maths_score("EURUSDm", "buy", **_matching_kwargs(), now=NOW) is None


def test_maths_score_computed_once_the_minimum_is_reached():
    for _ in range(20):
        _make_signal(result_r=1.0)
    for _ in range(10):
        _make_signal(result_r=-1.0)
    score = maths_score("EURUSDm", "buy", **_matching_kwargs(), now=NOW)
    assert score == pytest.approx(20 / 30 * 100.0)


def test_maths_score_only_counts_matching_bucket():
    for _ in range(MIN_SAMPLES):
        _make_signal(result_r=1.0)  # matches every bucket below
    for _ in range(MIN_SAMPLES):
        _make_signal(result_r=-1.0, symbol="GBPUSDm")  # different symbol — excluded
    for _ in range(MIN_SAMPLES):
        _make_signal(result_r=-1.0, direction="sell")  # different direction — excluded
    for _ in range(MIN_SAMPLES):
        _make_signal(result_r=-1.0, session="New York")  # different session — excluded
    for _ in range(MIN_SAMPLES):
        _make_signal(result_r=-1.0, adx_at_creation=45.0)  # different ADX band — excluded
    for _ in range(MIN_SAMPLES):
        _make_signal(result_r=-1.0, confidence_pct=20.0)  # different confidence band — excluded
    for _ in range(MIN_SAMPLES):
        _make_signal(result_r=-1.0, prev_day_type="choppy")  # different day type — excluded

    score = maths_score("EURUSDm", "buy", **_matching_kwargs(), now=NOW)
    assert score == 100.0


def test_maths_score_ignores_unresolved_signals():
    for _ in range(MIN_SAMPLES):
        _make_signal(result_r=1.0)
    for _ in range(MIN_SAMPLES):
        _make_signal(result_r=None, resolved_at=None, status="active")
    score = maths_score("EURUSDm", "buy", **_matching_kwargs(), now=NOW)
    assert score == 100.0


def test_maths_score_ignores_signals_outside_the_lookback_window():
    for _ in range(MIN_SAMPLES):
        _make_signal(result_r=1.0)
    old = NOW - timedelta(days=200)
    for _ in range(MIN_SAMPLES):
        _make_signal(result_r=-1.0, created_at=old)
    score = maths_score("EURUSDm", "buy", **_matching_kwargs(), now=NOW)
    assert score == 100.0


# --- adx_band / session_label -------------------------------------------------

def test_adx_band_buckets():
    assert adx_band(None) == "Unknown"
    assert adx_band(10.0) == "<20"
    assert adx_band(25.0) == "20-30"
    assert adx_band(35.0) == "30-40"
    assert adx_band(50.0) == "40+"


def test_session_label_buckets_by_utc_hour():
    assert session_label(datetime(2026, 1, 1, 3, tzinfo=UTC)) == "Asian"
    assert session_label(datetime(2026, 1, 1, 9, tzinfo=UTC)) == "London"
    assert session_label(datetime(2026, 1, 1, 14, tzinfo=UTC)) == "London/NY overlap"
    assert session_label(datetime(2026, 1, 1, 18, tzinfo=UTC)) == "New York"
    assert session_label(datetime(2026, 1, 1, 22, tzinfo=UTC)) == "Late NY/Sydney"
