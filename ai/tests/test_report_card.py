import pytest

from ai.models import AiCallLog, Briefing, BriefingOutcome, PredictionOutcome, TradePlan
from ai.report_card import (
    accuracy_by_direction,
    accuracy_by_provider,
    accuracy_by_symbol,
    calibration_buckets,
    call_budget_status,
    scenario_accuracy,
    usage_by_provider_and_task,
)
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


@pytest.mark.django_db
def test_call_budget_status_claude_api_tracks_monthly_spend_and_warns_at_80_pct():
    set_setting("ai_claude_api_monthly_budget_usd", 4.0)
    AiCallLog.objects.create(purpose="trade_plan", provider="claude_api", success=True, cost_usd=3.3)
    result = call_budget_status()
    assert result["claude_api"]["spent_this_month_usd"] == 3.3
    assert result["claude_api"]["monthly_budget_usd"] == 4.0
    assert result["claude_api"]["warning"] is True


@pytest.mark.django_db
def test_call_budget_status_claude_api_no_warning_under_80_pct():
    set_setting("ai_claude_api_monthly_budget_usd", 4.0)
    AiCallLog.objects.create(purpose="trade_plan", provider="claude_api", success=True, cost_usd=1.0)
    result = call_budget_status()
    assert result["claude_api"]["warning"] is False


@pytest.mark.django_db
def test_call_budget_status_claude_api_ignores_gemini_rows():
    set_setting("ai_claude_api_monthly_budget_usd", 4.0)
    AiCallLog.objects.create(purpose="trade_plan", provider="gemini", success=True, cost_usd=100.0)
    result = call_budget_status()
    assert result["claude_api"]["spent_this_month_usd"] == 0.0


@pytest.mark.django_db
def test_accuracy_by_provider_groups_by_base_provider_name():
    plan_a = TradePlan.objects.create(symbol="XAUUSD", bias="bullish", confidence_pct=70, reason="r", provider="gemini")
    PredictionOutcome.objects.create(trade_plan=plan_a, evaluated_4h=True, correct_4h=True)
    plan_b = TradePlan.objects.create(symbol="XAUUSD", bias="bullish", confidence_pct=70, reason="r", provider="claude_code:sonnet")
    PredictionOutcome.objects.create(trade_plan=plan_b, evaluated_4h=True, correct_4h=False)
    plan_c = TradePlan.objects.create(symbol="XAUUSD", bias="bullish", confidence_pct=70, reason="r", provider="claude_code:haiku")
    PredictionOutcome.objects.create(trade_plan=plan_c, evaluated_4h=True, correct_4h=True)

    result = accuracy_by_provider()

    assert result["gemini"]["sample_size"] == 1
    assert result["gemini"]["hit_rate_pct"] == 100.0
    # both claude_code:sonnet and claude_code:haiku roll up under "claude_code"
    assert result["claude_code"]["sample_size"] == 2
    assert result["claude_code"]["hit_rate_pct"] == 50.0


@pytest.mark.django_db
def test_accuracy_by_provider_handles_no_data():
    assert accuracy_by_provider() == {}


@pytest.mark.django_db
def test_usage_by_provider_and_task_groups_and_averages():
    AiCallLog.objects.create(
        purpose="trade_plan", provider="claude_api", success=True, cost_usd=0.01, tokens_input=100, tokens_output=50,
    )
    AiCallLog.objects.create(
        purpose="trade_plan", provider="claude_api", success=True, cost_usd=0.03, tokens_input=300, tokens_output=150,
    )
    AiCallLog.objects.create(purpose="briefing", provider="gemini", success=True, tokens_input=None, tokens_output=None)
    # a failed call never counts toward the averages
    AiCallLog.objects.create(purpose="trade_plan", provider="claude_api", success=False, error="boom")

    rows = usage_by_provider_and_task()
    claude_row = next(r for r in rows if r["provider"] == "claude_api" and r["purpose"] == "trade_plan")
    assert claude_row["sample_size"] == 2
    assert claude_row["avg_tokens_input"] == 200
    assert claude_row["avg_cost_usd"] == pytest.approx(0.02)

    gemini_row = next(r for r in rows if r["provider"] == "gemini" and r["purpose"] == "briefing")
    assert gemini_row["avg_tokens_input"] is None
