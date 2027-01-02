"""The "Maths (history)" score (message-2 item 3): % of similar past
signals that reached TP before SL, grouped by symbol/direction/session/
ADX band/confidence band/previous-day type.

Deliberately *not* a new synthetic backtest (`analysis/historical_stats.py`
already runs one, keyed differently — see the plan's flag #2): this reads
this feature's own accumulating `signals.Signal` history instead, which is
exactly where the real session/ADX-band/confidence-band/previous-day-type
combination already lives once a signal is logged. That means it starts
at "not enough history" and fills in over the months the spec itself
expects, rather than estimating instantly from an unrelated dataset.
"""

from datetime import UTC, timedelta

from django.utils import timezone

from signals.models import Signal
from signals.stats import _confidence_band_label

MIN_SAMPLES = 30
LOOKBACK_DAYS = 180


def session_label(now) -> str:
    """A simplified, non-overlapping UTC-hour session bucket — good enough
    to group history by "roughly which session this was," not a precise
    desk-hours definition.
    """
    hour = now.astimezone(UTC).hour
    if 0 <= hour < 7:
        return "Asian"
    if 7 <= hour < 12:
        return "London"
    if 12 <= hour < 16:
        return "London/NY overlap"
    if 16 <= hour < 21:
        return "New York"
    return "Late NY/Sydney"


def adx_band(adx_value: float | None) -> str:
    if adx_value is None:
        return "Unknown"
    if adx_value < 20:
        return "<20"
    if adx_value < 30:
        return "20-30"
    if adx_value < 40:
        return "30-40"
    return "40+"


def _matching_signals(
    symbol: str, direction: str, *, session: str, adx_band_label: str,
    confidence_band_label: str, prev_day_type, now,
) -> list:
    since = now - timedelta(days=LOOKBACK_DAYS)
    candidates = Signal.objects.filter(
        symbol=symbol, direction=direction, session_label=session,
        created_at__gte=since, resolved_at__isnull=False, result_r__isnull=False,
    )
    return [
        s for s in candidates
        if adx_band(s.adx_at_creation) == adx_band_label
        and _confidence_band_label(s.confidence_pct) == confidence_band_label
        and (s.pa_context or {}).get("prev_day_type") == prev_day_type
    ]


def maths_score(
    symbol: str, direction: str, *, session: str, adx_band_label: str,
    confidence_band_label: str, prev_day_type, now=None,
) -> float | None:
    """% of matching resolved past signals (any source) with a positive
    result, in the last `LOOKBACK_DAYS`. None ("Not enough history") below
    `MIN_SAMPLES` matches — never a guess from a smaller sample.
    """
    now = now or timezone.now()
    matches = _matching_signals(
        symbol, direction, session=session, adx_band_label=adx_band_label,
        confidence_band_label=confidence_band_label, prev_day_type=prev_day_type, now=now,
    )
    if len(matches) < MIN_SAMPLES:
        return None
    wins = sum(1 for s in matches if s.result_r > 0)
    return wins / len(matches) * 100.0


def maths_score_sample_count(
    symbol: str, direction: str, *, session: str, adx_band_label: str,
    confidence_band_label: str, prev_day_type, now=None,
) -> int:
    """Screenshot-fixes round item 9: how many matching past signals exist
    so far for this exact bucket — shown as "Not enough history yet (N
    similar trades, needs 30)" instead of a bare "—" while maths_score()
    is still None.
    """
    now = now or timezone.now()
    return len(_matching_signals(
        symbol, direction, session=session, adx_band_label=adx_band_label,
        confidence_band_label=confidence_band_label, prev_day_type=prev_day_type, now=now,
    ))
