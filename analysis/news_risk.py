"""FR-ANL-06: news risk — calendar events expected before the trade's
likely resolution time, and whether the news score agrees or conflicts
with the trade's direction.
"""

from datetime import timedelta

from news.models import CalendarEvent, NewsScoreSnapshot

M15_MINUTES = 15


def news_risk_view(*, symbol: str, direction: str, now, avg_bars_to_resolve: float | None) -> dict:
    resolve_minutes = (avg_bars_to_resolve or 8) * M15_MINUTES  # default: ~2 hours if unknown
    resolve_by = now + timedelta(minutes=resolve_minutes)

    events = list(
        CalendarEvent.objects.filter(event_time__gte=now, event_time__lte=resolve_by).order_by("event_time")
    )
    relevant_events = [e for e in events if e.affects(symbol)]

    snapshot = NewsScoreSnapshot.objects.filter(symbol=symbol).order_by("-computed_at").first()
    score = snapshot.score if snapshot else 0.0
    direction_sign = 1 if direction == "buy" else -1
    score_sign = 1 if score > 0 else (-1 if score < 0 else 0)

    if score_sign == 0:
        agreement = "neutral"
    elif score_sign == direction_sign:
        agreement = "agrees"
    else:
        agreement = "conflicts"

    return {
        "events_before_resolution": relevant_events,
        "news_score": score,
        "agreement": agreement,
    }
