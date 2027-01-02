from datetime import timedelta

import pytest
from django.utils import timezone

from signals.models import Signal, SignalTarget
from signals.stats import signal_csv_rows, signal_stats

pytestmark = pytest.mark.django_db


def _make_signal(*, result_r, status, resolved_at=None, confidence_pct=70.0, risk_status="GREEN",
                  provider="gemini", symbol="EURUSDm", targets=None, **overrides):
    base = {
        "symbol": symbol, "direction": "buy", "entry_price": 1.0500, "sl_price": 1.0490,
        "risk_status": risk_status, "risk_reason": "ok", "suggested_volume": 0.10,
        "expires_at": timezone.now() + timedelta(hours=1), "mode": "signals_only", "status": status,
        "confidence_pct": confidence_pct, "provider": provider, "result_r": result_r,
        "resolved_at": resolved_at or timezone.now(),
    }
    base.update(overrides)
    sig = Signal.objects.create(**base)
    for spec in (targets or [(1, 1.0515, True)]):
        index, price, reached = spec
        SignalTarget.objects.create(
            signal=sig, target_index=index, price=price, close_pct=100.0, lot=0.10, reached=reached,
        )
    return sig


def test_empty_signals_returns_empty_stats():
    stats = signal_stats(Signal.objects.none())
    assert stats["total_signals"] == 0
    assert stats["avg_r"] is None


def test_unresolved_signals_are_excluded_from_win_rate():
    _make_signal(result_r=None, status="active")
    _make_signal(result_r=None, status="expired")
    stats = signal_stats(Signal.objects.all())
    assert stats["total_signals"] == 2
    assert stats["resolved_count"] == 0


def test_basic_win_loss_and_profit_factor():
    _make_signal(result_r=1.5, status="tp1_hit")
    _make_signal(result_r=-1.0, status="sl_hit", targets=[(1, 1.0515, False)])
    stats = signal_stats(Signal.objects.all())
    assert stats["resolved_count"] == 2
    assert stats["avg_r"] == pytest.approx(0.25)
    assert stats["profit_factor"] == pytest.approx(1.5)
    assert stats["pct_stopped_before_tp1"] == pytest.approx(50.0)
    assert stats["pct_reaching_tp1"] == pytest.approx(50.0)


def test_win_rate_by_symbol_and_risk_status():
    _make_signal(result_r=1.0, status="tp1_hit", symbol="EURUSDm", risk_status="GREEN")
    _make_signal(result_r=-1.0, status="sl_hit", symbol="XAUUSDm", risk_status="AMBER", targets=[(1, 1.0515, False)])
    stats = signal_stats(Signal.objects.all())
    assert stats["win_rate_by_symbol"]["EURUSDm"]["win_rate_pct"] == 100.0
    assert stats["win_rate_by_symbol"]["XAUUSDm"]["win_rate_pct"] == 0.0
    assert stats["win_rate_by_risk_status"]["GREEN"]["count"] == 1
    assert stats["win_rate_by_risk_status"]["AMBER"]["count"] == 1


def test_confidence_band_grouping():
    _make_signal(result_r=1.0, status="tp1_hit", confidence_pct=65.0)
    _make_signal(result_r=1.0, status="tp1_hit", confidence_pct=None)
    stats = signal_stats(Signal.objects.all())
    assert "60-70%" in stats["win_rate_by_confidence_band"]
    assert "No AI opinion" in stats["win_rate_by_confidence_band"]


def test_win_rate_by_source_groups_by_display_label():
    _make_signal(result_r=1.0, status="tp1_hit", source="pipeline")
    _make_signal(result_r=-1.0, status="sl_hit", source="manual_override", targets=[(1, 1.0515, False)])
    stats = signal_stats(Signal.objects.all())
    assert stats["win_rate_by_source"]["Automatic pipeline"]["count"] == 1
    assert stats["win_rate_by_source"]["Manual override (Place anyway)"]["win_rate_pct"] == 0.0


def test_win_rate_by_score_band_covers_all_four_scores():
    _make_signal(
        result_r=1.0, status="tp1_hit", confidence_pct=65.0,
        checklist_score_pct=100.0, maths_score_pct=None, news_score_pct=55.0,
    )
    stats = signal_stats(Signal.objects.all())
    bands = stats["win_rate_by_score_band"]
    assert set(bands) == {"ai", "maths", "checklist", "news"}
    assert "60-70%" in bands["ai"]
    assert "No score" in bands["maths"]
    assert "80-100%" in bands["checklist"]
    assert "50-60%" in bands["news"]


def test_streaks_track_wins_and_losses_in_order():
    now = timezone.now()
    _make_signal(result_r=1.0, status="tp1_hit", resolved_at=now - timedelta(hours=3))
    _make_signal(result_r=1.0, status="tp1_hit", resolved_at=now - timedelta(hours=2))
    _make_signal(result_r=-1.0, status="sl_hit", resolved_at=now - timedelta(hours=1), targets=[(1, 1.0515, False)])
    stats = signal_stats(Signal.objects.all())
    assert stats["longest_win_streak"] == 2
    assert stats["longest_loss_streak"] == 1
    assert stats["current_streak"] == -1


def test_single_vs_multi_target_comparison():
    sig = _make_signal(
        result_r=1.8, status="tp2_hit",
        targets=[(1, 1.0515, True), (2, 1.0530, True)],
    )
    sig.suggested_volume = 0.10
    sig.save()
    stats = signal_stats(Signal.objects.all())
    comparison = stats["single_vs_multi_target"]
    assert comparison is not None
    assert comparison["count"] == 1
    assert comparison["single_avg_r"] == pytest.approx(1.5, rel=0.05)  # TP1-only R


def test_csv_rows_have_header_and_one_row_per_signal():
    _make_signal(result_r=1.0, status="tp1_hit")
    rows = list(signal_csv_rows(Signal.objects.all()))
    assert rows[0][0] == "created_at"
    assert len(rows) == 2
