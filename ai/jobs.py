"""Periodic AI trade-plan, briefing and risk-view generation (FR-AI-03/04,
message-2 item 4), run from run_bot's loop. Each symbol only gets a fresh
call once its last one is stale, so this never calls Gemini more than it
needs to (FR-AI-06) — the same interval setting also governs FR-STRAT-05's
staleness check in execution/pipeline.py.
"""

import logging

from django.utils import timezone

from ai.accuracy import evaluate_briefings, evaluate_predictions
from ai.models import Briefing, RiskView, TradePlan
from ai.router import get_briefing, get_risk_view, get_trade_plan
from core.settings_store import get_setting
from news.symbols import CANONICAL_SYMBOLS, canonical_symbol
from signals.card import build_signal_card
from strategy.context_builder import build_context

logger = logging.getLogger(__name__)


def _is_stale(latest, now, interval_minutes) -> bool:
    return latest is None or (now - latest.created_at).total_seconds() >= interval_minutes * 60


def _broker_symbol_for(canonical: str, active_symbols: list[str]) -> str | None:
    return next((s for s in active_symbols if canonical_symbol(s) == canonical), None)


def refresh_trade_plans_and_briefings(mt5_client, *, now=None):
    """CC-09: each task is routed independently (ai/router.py) — a symbol
    with no AI provider configured at all behaves exactly as before
    (no TradePlan/Briefing row), it's just discovered per-task now instead
    of via one early "no Gemini key" exit, since Claude Code/Claude API
    might be configured even without Gemini.
    """
    now = now or timezone.now()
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
            get_trade_plan(ctx, canonical, now=now)

        latest_briefing = Briefing.objects.filter(symbol=canonical).order_by("-created_at").first()
        if _is_stale(latest_briefing, now, interval_minutes):
            get_briefing(ctx, canonical, now=now)


def refresh_risk_views(*, now=None):
    """message-2 item 4: refreshes the AI risk view for every active
    symbol's current signal card (signals.card.build_signal_card — cached
    data only, no mt5_client needed here either). Skipped entirely for a
    WAIT card (no direction): there's nothing concrete yet for the AI to
    explain. Same staleness interval as trade plans/briefings above, PLUS
    — screenshot-fixes round item 2 — regenerated immediately once the
    signal itself is newer than its last risk view (a fresh freeze or a
    Refresh signal), so it's never still explaining a stale setup for up
    to a full interval after a brand new one appears.
    """
    now = now or timezone.now()
    interval_minutes = get_setting("ai_briefing_interval_minutes")
    active_symbols = get_setting("active_symbols")

    for broker_symbol in active_symbols:
        canonical = canonical_symbol(broker_symbol)
        if canonical is None:
            continue
        card = build_signal_card(broker_symbol, now=now)
        if card is None or card.direction is None:
            continue

        latest_view = (
            RiskView.objects.filter(symbol=canonical, direction=card.direction).order_by("-created_at").first()
        )
        signal_is_newer = (
            card.created_at is not None and latest_view is not None and latest_view.created_at < card.created_at
        )
        if signal_is_newer or _is_stale(latest_view, now, interval_minutes):
            get_risk_view(card, canonical, now=now)


def generate_briefing_now(mt5_client, broker_symbol: str, *, now=None) -> bool:
    """FR-AI-04's "on demand": forces a fresh briefing for one symbol right
    away, regardless of the interval. Returns False if no provider is
    configured at all, the symbol isn't recognized, or every provider in
    the chain failed to produce a usable briefing.
    """
    now = now or timezone.now()
    canonical = canonical_symbol(broker_symbol)
    if canonical is None:
        return False
    try:
        ctx = build_context(mt5_client, broker_symbol, now=now)
    except Exception as exc:
        logger.warning("Could not build AI context for %s: %s", broker_symbol, exc)
        return False
    return get_briefing(ctx, canonical, now=now) is not None


def evaluate_ai_accuracy(*, now=None):
    """FR-AI-07: compares past AI predictions against what actually
    happened. Reads only cached Tick prices — no MT5 or Gemini call."""
    now = now or timezone.now()
    try:
        evaluate_predictions(now=now)
        evaluate_briefings(now=now)
    except Exception:
        logger.warning("AI accuracy evaluation failed", exc_info=True)
