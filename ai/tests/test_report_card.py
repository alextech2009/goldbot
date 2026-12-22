import pytest
from django.utils import timezone

from ai.models import AiCallLog, Briefing, BriefingOutcome, PredictionOutcome, TradePlan
from ai.report_card import accuracy_by_direction, accuracy_by_symbol, calibration_buckets, call_budget_status, scenario_accuracy
from core.settings_store import set_setting


def _outcome(symbol, bias, confidence_pct, correct_4h):
    plan = TradePlan.objects.create(symbol=symbol, bias=bias, confidence_pct=confidence_pct, reason="r")
    return PredictionOutcome.objects.create(trade_plan=plan, evaluated_4h=True, correct_4h=correct_4h)


@pytest.mark.django_db
def test_accuracy_by_symbol_computes_hit_rate():
    _outcome("XAUUSD", "bullish", 70, True)
    _outcome("XAUUSD", "bearish", 70, False)
    result = accuracy_by_symbol()
    assert result["XAUUSD"]["sample_size_4h"] == 2
    assert result["XAUUSD"]["hit_rate_4h_pct"] == 50.0


@pytest.mark.django_db
def test_accuracy_by_symbol_handles_no_data():
    result = accuracy_by_symbol()
    assert result["EURUSD"]["hit_rate_4h_pct"] is None


@pytest.mark.django_db
def test_accuracy_by_direction_splits_bullish_and_bearish():
    _outcome("XAUUSD", "bullish", 70, True)
    _outcome("XAUUSD", "bullish", 70, True)
    _outcome("XAUUSD", "bearish", 70, False)
    result = accuracy_by_direction()
    assert result["bullish"]["hit_rate_pct"] == 100.0
    assert result["bearish"]["hit_rate_pct"] == 0.0


@pytest.mark.django_db
def test_calibration_buckets_group_by_confidence_band():
    _outcome("XAUUSD", "bullish", 65, True)
    _outcome("XAUUSD", "bullish", 68, False)
    buckets = calibration_buckets()
    band = next(b for b in buckets if b["confidence_band"] == "60-70%")
    assert band["sample_size"] == 2
    assert band["actual_hit_rate_pct"] == 50.0


@pytest.mark.django_db
def test_scenario_accuracy_counts_matches():
    briefing = Briefing.objects.create(symbol="XAUUSD", drivers="d", scenarios=[])
    BriefingOutcome.objects.create(briefing=briefing, predicted_scenario="bullish", actual_scenario="bullish", price_change_pct=1.0)
    result = scenario_accuracy()
    assert result["sample_size"] == 1
    assert result["predicted_scenario_matched_pct"] == 100.0


@pytest.mark.django_db
def test_call_budget_status_counts_todays_calls():
    set_setting("ai_daily_call_cap", 200)
    set_setting("ai_rate_limit_per_minute", 10)
    AiCallLog.objects.create(purpose="trade_plan", success=True)
    AiCallLog.objects.create(purpose="briefing", success=False, error="boom")
    result = call_budget_status()
    assert result["calls_today"] == 2
    assert result["calls_failed_today"] == 1
    assert result["daily_cap"] == 200
