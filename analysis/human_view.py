"""FR-ANL-07: a short "what a careful trader would think of this trade"
paragraph. Reuses the latest cached AI trade plan for the symbol
(ai.models.TradePlan, refreshed periodically by ai/jobs.py) rather than
making a fresh AI call per preview — the dashboard process doesn't call
Gemini directly (architecture section 2: only run_bot touches external
services), and a plan refreshed every `ai_briefing_interval_minutes` is a
reasonable, clearly-labelled estimate for this purpose.
"""

from ai.models import TradePlan

NO_PLAN_MESSAGE = "No AI view available yet for this symbol."


def human_view(*, symbol: str, now) -> dict:
    plan = TradePlan.objects.filter(symbol=symbol).order_by("-created_at").first()
    if plan is None:
        return {"available": False, "text": NO_PLAN_MESSAGE, "age_minutes": None}

    age_minutes = (now - plan.created_at).total_seconds() / 60
    return {
        "available": True,
        "text": plan.reason,
        "scenario": plan.scenario,
        "bias": plan.bias,
        "confidence_pct": plan.confidence_pct,
        "age_minutes": age_minutes,
    }
