"""FR-AI-07: the AI report card's data collection — did price move in the
predicted direction after 1h/4h, and which scenario of a briefing actually
happened. Runs from run_bot's loop (ai/jobs.py) on cached Tick prices only
— no fresh AI call and no MT5 call, just comparing a past prediction to
what the market has since done.
"""

import logging

from django.utils import timezone

from ai.models import Briefing, BriefingOutcome, PredictionOutcome, TradePlan
from core.models import Tick

logger = logging.getLogger(__name__)

_BIAS_SIGN = {"bullish": 1, "bearish": -1}
SCENARIO_MOVE_THRESHOLD_PCT = 0.1  # below this, call it "base" (roughly flat)


def _latest_price(canonical_symbol: str) -> float | None:
    tick = Tick.objects.filter(symbol__startswith=canonical_symbol).order_by("-created_at").first()
    return tick.bid if tick else None


def evaluate_predictions(*, now=None) -> int:
    """Fills in PredictionOutcome.correct_1h/correct_4h for every
    directional (non-neutral) TradePlan old enough to check, once per
    horizon. Returns how many outcome rows were touched.
    """
    now = now or timezone.now()
    touched = 0

    plans = TradePlan.objects.filter(bias__in=("bullish", "bearish"), price_at_call__isnull=False)
    for plan in plans:
        age = (now - plan.created_at).total_seconds() / 3600
        outcome, _ = PredictionOutcome.objects.get_or_create(trade_plan=plan)

        if not outcome.evaluated_1h and age >= 1:
            price = _latest_price(plan.symbol)
            if price is not None:
                moved = (price - plan.price_at_call) * _BIAS_SIGN[plan.bias]
                outcome.price_after_1h = price
                outcome.correct_1h = moved > 0
                outcome.evaluated_1h = True
                touched += 1

        if not outcome.evaluated_4h and age >= 4:
            price = _latest_price(plan.symbol)
            if price is not None:
                moved = (price - plan.price_at_call) * _BIAS_SIGN[plan.bias]
                outcome.price_after_4h = price
                outcome.correct_4h = moved > 0
                outcome.evaluated_4h = True
                touched += 1

        outcome.save()

    return touched


def _actual_scenario(price_change_pct: float) -> str:
    if price_change_pct > SCENARIO_MOVE_THRESHOLD_PCT:
        return "bullish"
    if price_change_pct < -SCENARIO_MOVE_THRESHOLD_PCT:
        return "bearish"
    return "base"


def evaluate_briefings(*, evaluation_hours: float = 4.0, now=None) -> int:
    """Records which scenario (bullish/base/bearish) actually matched
    price action `evaluation_hours` after each briefing was written.
    """
    now = now or timezone.now()
    written = 0

    briefings = Briefing.objects.filter(outcome__isnull=True, price_at_call__isnull=False)
    for briefing in briefings:
        age = (now - briefing.created_at).total_seconds() / 3600
        if age < evaluation_hours or not briefing.scenarios:
            continue

        price_now = _latest_price(briefing.symbol)
        if price_now is None:
            continue

        price_change_pct = (price_now - briefing.price_at_call) / briefing.price_at_call * 100
        predicted = max(briefing.scenarios, key=lambda s: s.get("probability_pct", 0))

        BriefingOutcome.objects.create(
            briefing=briefing,
            predicted_scenario=predicted.get("label", ""),
            actual_scenario=_actual_scenario(price_change_pct),
            price_change_pct=price_change_pct,
        )
        written += 1

    return written
