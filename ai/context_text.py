"""Shared prompt-building text for trade_plan.py and briefing.py: compact,
real-data-only summaries of recent scored news and upcoming calendar
events, so neither AI call sends more than it needs (FR-AI-06) nor invents
levels that aren't actually there (FR-AI-04's "never invented").
"""

from news.models import CalendarEvent, Headline


def recent_scored_news(canonical_symbol: str, limit: int = 5) -> str:
    field = "affects_xauusd" if canonical_symbol == "XAUUSD" else "affects_eurusd"
    direction_field = "direction_xauusd" if canonical_symbol == "XAUUSD" else "direction_eurusd"
    headlines = Headline.objects.filter(analyzed=True, **{field: True}).order_by("-published_at")[:limit]
    lines = [
        f"- [{h.impact_score:.0f} impact, {h.confidence_pct:.0f}% confidence, "
        f"{getattr(h, direction_field)}] {h.headline}"
        for h in headlines
    ]
    return "\n".join(lines) if lines else "(none)"


def upcoming_events(canonical_symbol: str, now, limit: int = 5) -> str:
    events = CalendarEvent.objects.filter(event_time__gte=now).order_by("event_time")[:50]
    relevant = [e for e in events if e.affects(canonical_symbol)][:limit]
    lines = [f"- {e.event_time.isoformat()} [{e.impact}] {e.title} ({e.currency})" for e in relevant]
    return "\n".join(lines) if lines else "(none)"
