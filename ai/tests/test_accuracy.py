from datetime import timedelta

import pytest
from django.utils import timezone

from ai.accuracy import evaluate_briefings, evaluate_predictions
from ai.models import Briefing, BriefingOutcome, PredictionOutcome, TradePlan
from core.models import Tick


def _make_plan(bias, price_at_call, age_hours):
    plan = TradePlan.objects.create(
        symbol="XAUUSD", bias=bias, confidence_pct=70.0, reason="r", price_at_call=price_at_call,
    )
    TradePlan.objects.filter(pk=plan.pk).update(created_at=timezone.now() - timedelta(hours=age_hours))
    return TradePlan.objects.get(pk=plan.pk)


@pytest.mark.django_db
def test_correct_bullish_prediction_after_1h():
    plan = _make_plan("bullish", price_at_call=2650.0, age_hours=1.5)
    Tick.objects.create(symbol="XAUUSDm", bid=2660.0, ask=2660.3)
    evaluate_predictions()
    outcome = PredictionOutcome.objects.get(trade_plan=plan)
    assert outcome.evaluated_1h is True
    assert outcome.correct_1h is True
    assert outcome.evaluated_4h is False  # not old enough yet


@pytest.mark.django_db
def test_incorrect_bearish_prediction_after_4h():
    plan = _make_plan("bearish", price_at_call=2650.0, age_hours=5)
    Tick.objects.create(symbol="XAUUSDm", bid=2660.0, ask=2660.3)  # price rose — wrong for a bearish call
    evaluate_predictions()
    outcome = PredictionOutcome.objects.get(trade_plan=plan)
    assert outcome.evaluated_4h is True
    assert outcome.correct_4h is False


@pytest.mark.django_db
def test_neutral_plans_are_never_evaluated():
    TradePlan.objects.create(symbol="XAUUSD", bias="neutral", confidence_pct=20.0, reason="r", price_at_call=2650.0)
    Tick.objects.create(symbol="XAUUSDm", bid=2660.0, ask=2660.3)
    evaluate_predictions()
    assert PredictionOutcome.objects.count() == 0


@pytest.mark.django_db
def test_too_young_a_plan_is_not_yet_evaluated():
    _make_plan("bullish", price_at_call=2650.0, age_hours=0.2)
    Tick.objects.create(symbol="XAUUSDm", bid=2660.0, ask=2660.3)
    evaluate_predictions()
    outcome = PredictionOutcome.objects.first()
    assert outcome.evaluated_1h is False
    assert outcome.evaluated_4h is False


@pytest.mark.django_db
def test_no_tick_data_leaves_it_unevaluated():
    _make_plan("bullish", price_at_call=2650.0, age_hours=5)
    evaluate_predictions()
    outcome = PredictionOutcome.objects.first()
    assert outcome.evaluated_1h is False


def _make_briefing(price_at_call, age_hours, scenarios):
    briefing = Briefing.objects.create(
        symbol="XAUUSD", drivers="d", scenarios=scenarios, price_at_call=price_at_call,
    )
    Briefing.objects.filter(pk=briefing.pk).update(created_at=timezone.now() - timedelta(hours=age_hours))
    return Briefing.objects.get(pk=briefing.pk)


@pytest.mark.django_db
def test_briefing_outcome_records_a_bullish_move():
    scenarios = [
        {"label": "bullish", "probability_pct": 50},
        {"label": "base", "probability_pct": 30},
        {"label": "bearish", "probability_pct": 20},
    ]
    briefing = _make_briefing(price_at_call=2650.0, age_hours=5, scenarios=scenarios)
    Tick.objects.create(symbol="XAUUSDm", bid=2670.0, ask=2670.3)  # +0.75%, above the 0.1% threshold
    evaluate_briefings()
    outcome = BriefingOutcome.objects.get(briefing=briefing)
    assert outcome.actual_scenario == "bullish"
    assert outcome.predicted_scenario == "bullish"


@pytest.mark.django_db
def test_briefing_too_young_is_skipped():
    scenarios = [{"label": "bullish", "probability_pct": 50}]
    _make_briefing(price_at_call=2650.0, age_hours=1, scenarios=scenarios)
    Tick.objects.create(symbol="XAUUSDm", bid=2670.0, ask=2670.3)
    evaluate_briefings()
    assert BriefingOutcome.objects.count() == 0
