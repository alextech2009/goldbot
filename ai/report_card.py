"""FR-AI-07 + FR-DASH-13: aggregate query helpers for the AI Report Card
page. Every number here is labelled an *estimate* in the UI — this module
just computes them from PredictionOutcome/BriefingOutcome/AiCallLog rows.
"""

from datetime import timedelta

from django.db.models import F
from django.utils import timezone

from ai.models import AiCallLog, BriefingOutcome, PredictionOutcome
from core.settings_store import get_setting
from news.symbols import CANONICAL_SYMBOLS

CONFIDENCE_BANDS = [(50, 60), (60, 70), (70, 80), (80, 90), (90, 101)]


def accuracy_by_symbol() -> dict:
    """Hit rate at 1h and 4h per symbol, among evaluated predictions."""
    result = {}
    for symbol in CANONICAL_SYMBOLS:
        outcomes = PredictionOutcome.objects.filter(trade_plan__symbol=symbol)
        evaluated_1h = outcomes.filter(evaluated_1h=True)
        evaluated_4h = outcomes.filter(evaluated_4h=True)
        result[symbol] = {
            "sample_size_1h": evaluated_1h.count(),
            "hit_rate_1h_pct": _pct(evaluated_1h.filter(correct_1h=True).count(), evaluated_1h.count()),
            "sample_size_4h": evaluated_4h.count(),
            "hit_rate_4h_pct": _pct(evaluated_4h.filter(correct_4h=True).count(), evaluated_4h.count()),
        }
    return result


def accuracy_by_direction() -> dict:
    """A proxy for "accuracy by news type" (FR-AI-07): this project has no
    separate news-category taxonomy, so predictions are instead broken
    down by their own predicted direction, at the 4h horizon.
    """
    result = {}
    for bias in ("bullish", "bearish"):
        outcomes = PredictionOutcome.objects.filter(trade_plan__bias=bias, evaluated_4h=True)
        result[bias] = {
            "sample_size": outcomes.count(),
            "hit_rate_pct": _pct(outcomes.filter(correct_4h=True).count(), outcomes.count()),
        }
    return result


def calibration_buckets() -> list[dict]:
    """Stated confidence (banded) vs. actual 4h hit rate — the classic
    calibration check: a well-calibrated model's 70-80%-confidence calls
    should be right about 70-80% of the time, not 95% or 40%.
    """
    buckets = []
    for low, high in CONFIDENCE_BANDS:
        outcomes = PredictionOutcome.objects.filter(
            evaluated_4h=True, trade_plan__confidence_pct__gte=low, trade_plan__confidence_pct__lt=high,
        )
        count = outcomes.count()
        if count == 0:
            continue
        buckets.append({
            "confidence_band": f"{low}-{high}%",
            "sample_size": count,
            "actual_hit_rate_pct": _pct(outcomes.filter(correct_4h=True).count(), count),
        })
    return buckets


def scenario_accuracy() -> dict:
    total = BriefingOutcome.objects.count()
    matched = BriefingOutcome.objects.filter(predicted_scenario=F("actual_scenario")).count() if total else 0
    return {
        "sample_size": total,
        "predicted_scenario_matched_pct": _pct(matched, total),
    }


def call_budget_status() -> dict:
    """FR-AI-06: today's call count and rate-limit status."""
    now = timezone.now()
    today_start = now.replace(hour=0, minute=0, second=0, microsecond=0)
    last_minute = now - timedelta(minutes=1)

    today_calls = AiCallLog.objects.filter(created_at__gte=today_start)
    return {
        "calls_today": today_calls.count(),
        "calls_failed_today": today_calls.filter(success=False).count(),
        "daily_cap": get_setting("ai_daily_call_cap"),
        "calls_last_minute": AiCallLog.objects.filter(created_at__gte=last_minute).count(),
        "rate_limit_per_minute": get_setting("ai_rate_limit_per_minute"),
    }


def _pct(count: int, total: int):
    return (count / total * 100) if total else None
