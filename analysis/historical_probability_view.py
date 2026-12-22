"""FR-ANL-03: look up the cached HistoricalProbabilityStat nearest to a
candidate trade's symbol/direction/SL-distance/hour. The simulation itself
runs in run_bot (see historical_stats.py / jobs.py) — this just reads the
result for a dashboard preview.
"""

from analysis.historical_stats import ATR_MULTIPLES
from analysis.models import HistoricalProbabilityStat

LABEL = "Historical estimate, not a prediction."


def _nearest_atr_multiple(sl_distance_atr: float) -> float:
    return min(ATR_MULTIPLES, key=lambda m: abs(m - sl_distance_atr))


def historical_probability_view(*, symbol: str, direction: str, sl_distance_atr: float, hour: int) -> dict:
    bucket = _nearest_atr_multiple(sl_distance_atr)
    stat = HistoricalProbabilityStat.objects.filter(
        symbol=symbol, direction=direction, atr_multiple=bucket, hour=hour
    ).first()

    if stat is None:
        return {
            "available": False,
            "label": LABEL,
            "sample_size": 0,
            "tp_first_rate": None,
            "avg_bars_to_resolve": None,
        }

    return {
        "available": True,
        "label": LABEL,
        "sample_size": stat.sample_size,
        "tp_first_rate": stat.tp_first_rate,
        "avg_bars_to_resolve": stat.avg_bars_to_resolve,
        "computed_at": stat.computed_at,
    }
