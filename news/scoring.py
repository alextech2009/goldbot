"""FR-NEWS-04: the news score per symbol, an impact- and confidence-weighted
average of recent analyzed headlines with time decay.

Decay is applied to each headline's own contribution (sign * impact * decay)
*before* averaging, not folded into the averaging weight itself — a
weighted average is invariant to uniformly scaling all its weights, so if
decay were part of the weight, a single headline's decay would cancel out
of its own score entirely (dividing a value by its own weight), making an
old lone headline score exactly as strongly as a fresh one. Confidence, by
contrast, is kept as the averaging weight: it's a genuinely *relative*
measure of how much to trust one headline against another, which is what
"confidence-weighted average" means; decay is a per-headline fade that
should apply regardless of how many other headlines exist.
"""

from django.utils import timezone

from news.models import Headline, NewsScoreSnapshot

_DIRECTION_SIGN = {"bullish": 1.0, "bearish": -1.0, "neutral": 0.0}
_RECENT_WINDOW_HOURS = 48  # headlines older than this don't meaningfully move the score anyway


def compute_news_score(symbol: str, *, now=None, half_life_hours: float = 2.0) -> float:
    """Returns a score from -100 (bearish) to +100 (bullish) for the given
    canonical symbol ("XAUUSD" or "EURUSD"). 0.0 (neutral) if there's
    nothing relevant and recent.
    """
    now = now or timezone.now()
    cutoff = now - timezone.timedelta(hours=_RECENT_WINDOW_HOURS)
    field = "affects_xauusd" if symbol == "XAUUSD" else "affects_eurusd"
    direction_field = "direction_xauusd" if symbol == "XAUUSD" else "direction_eurusd"

    headlines = Headline.objects.filter(
        analyzed=True, **{field: True}, published_at__gte=cutoff,
    ).exclude(published_at__isnull=True)

    weighted_sum = 0.0
    weight_total = 0.0
    for headline in headlines:
        age_hours = max(0.0, (now - headline.published_at).total_seconds() / 3600.0)
        decay = 0.5 ** (age_hours / half_life_hours) if half_life_hours > 0 else 1.0
        confidence = (headline.confidence_pct or 0.0) / 100.0
        sign = _DIRECTION_SIGN.get(getattr(headline, direction_field), 0.0)
        decayed_value = sign * (headline.impact_score or 0.0) * decay
        weighted_sum += decayed_value * confidence
        weight_total += confidence

    if weight_total <= 0:
        return 0.0
    score = weighted_sum / weight_total
    return max(-100.0, min(100.0, score))


def record_news_score_snapshot(symbol: str, *, now=None, half_life_hours: float = 2.0) -> NewsScoreSnapshot:
    score = compute_news_score(symbol, now=now, half_life_hours=half_life_hours)
    return NewsScoreSnapshot.objects.create(symbol=symbol, score=score)
