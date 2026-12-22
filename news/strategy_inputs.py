"""Feeds FR-STRAT-02's real news blackout check with calendar data.

Kept out of the strategy/ app itself (which only reads whatever
StrategyContext it's handed) so that app stays decoupled from news/ai —
execution/pipeline.py is the orchestration layer that calls this and wires
the result into strategy.context_builder.build_context.
"""

from datetime import timedelta

from core.settings_store import get_setting
from news.models import CalendarEvent


def news_blackout_active(symbol: str, now) -> bool:
    """FR-STRAT-02: no new trades from `minutes_before` before to
    `minutes_after` after a high-impact event relevant to the symbol.
    """
    minutes_before = get_setting("strategy_news_blackout_minutes_before")
    minutes_after = get_setting("strategy_news_blackout_minutes_after")
    candidates = CalendarEvent.objects.filter(
        impact="high",
        event_time__gte=now - timedelta(minutes=minutes_after),
        event_time__lte=now + timedelta(minutes=minutes_before),
    )
    return any(event.affects(symbol) for event in candidates)
