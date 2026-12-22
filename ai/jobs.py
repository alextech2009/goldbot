"""Periodic AI trade-plan and briefing generation (FR-AI-03/04), run from
run_bot's loop. Each symbol only gets a fresh call once its last one is
stale, so this never calls Gemini more than it needs to (FR-AI-06) — the
same interval setting also governs FR-STRAT-05's staleness check in
execution/pipeline.py.
"""

import logging

from django.utils import timezone

from ai.accuracy import evaluate_briefings, evaluate_predictions
from ai.briefing import generate_briefing
from ai.gemini_client import AiClientError, get_configured_client
from ai.models import Briefing, TradePlan
from ai.trade_plan import generate_trade_plan
from core.settings_store import get_setting
from news.symbols import CANONICAL_SYMBOLS, canonical_symbol
from strategy.context_builder import build_context

logger = logging.getLogger(__name__)


def _is_stale(latest, now, interval_minutes) -> bool:
    return latest is None or (now - latest.created_at).total_seconds() >= interval_minutes * 60


def _broker_symbol_for(canonical: str, active_symbols: list[str]) -> str | None:
    return next((s for s in active_symbols if canonical_symbol(s) == canonical), None)


def refresh_trade_plans_and_briefings(mt5_client, *, now=None):
    now = now or timezone.now()
    client = get_configured_client()
    if client is None:
        return

    interval_minutes = get_setting("ai_briefing_interval_minutes")
    active_symbols = get_setting("active_symbols")

    for canonical in CANONICAL_SYMBOLS:
        broker_symbol = _broker_symbol_for(canonical, active_symbols)
        if broker_symbol is None:
            continue
        try:
            ctx = build_context(mt5_client, broker_symbol, now=now)
        except Exception as exc:
            logger.warning("Could not build AI context for %s: %s", broker_symbol, exc)
            continue

        latest_plan = TradePlan.objects.filter(symbol=canonical).order_by("-created_at").first()
        if _is_stale(latest_plan, now, interval_minutes):
            try:
                generate_trade_plan(client, canonical, ctx, now=now)
            except AiClientError as exc:
                logger.warning("Trade plan generation failed for %s: %s", canonical, exc)

        latest_briefing = Briefing.objects.filter(symbol=canonical).order_by("-created_at").first()
        if _is_stale(latest_briefing, now, interval_minutes):
            try:
                generate_briefing(client, canonical, ctx, now=now)
            except AiClientError as exc:
                logger.warning("Briefing generation failed for %s: %s", canonical, exc)


def generate_briefing_now(mt5_client, broker_symbol: str, *, now=None) -> bool:
    """FR-AI-04's "on demand": forces a fresh briefing for one symbol right
    away, regardless of the interval. Returns False if there's no AI key
    configured, the symbol isn't recognized, or the call didn't produce a
    usable briefing.
    """
    now = now or timezone.now()
    canonical = canonical_symbol(broker_symbol)
    if canonical is None:
        return False
    client = get_configured_client()
    if client is None:
        return False
    try:
        ctx = build_context(mt5_client, broker_symbol, now=now)
    except Exception as exc:
        logger.warning("Could not build AI context for %s: %s", broker_symbol, exc)
        return False
    return generate_briefing(client, canonical, ctx, now=now) is not None


def evaluate_ai_accuracy(*, now=None):
    """FR-AI-07: compares past AI predictions against what actually
    happened. Reads only cached Tick prices — no MT5 or Gemini call."""
    now = now or timezone.now()
    try:
        evaluate_predictions(now=now)
        evaluate_briefings(now=now)
    except Exception:
        logger.warning("AI accuracy evaluation failed", exc_info=True)
