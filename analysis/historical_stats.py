"""FR-ANL-03: simulate many historical trades over M15 data to estimate,
for a given symbol/direction/SL-distance/hour-of-day, how often TP is
touched before SL, and how long that typically takes. This is a cached,
run_bot-computed estimate, never a live calculation — see
`analysis/jobs.py`.
"""

from collections import defaultdict
from datetime import datetime

from django.utils import timezone as dj_timezone

from marketdata.indicators import atr_series
from analysis.simulate import simulate_trade_forward

ATR_MULTIPLES = [1.0, 1.5, 2.0, 2.5, 3.0]


def compute_historical_stats(bars, symbol: str, *, reward_risk: float = 2.0, max_bars: int = 100) -> list[dict]:
    """`bars` are M15 candles, oldest first, each with .time (unix seconds)
    and OHLC. Returns a list of dicts ready to upsert into
    HistoricalProbabilityStat, one per (direction, atr_multiple, hour)
    combination that had at least one resolved (non-timeout) sample.
    """
    series = atr_series(bars, period=14)
    if not series:
        return []
    offset = len(bars) - len(series)  # series[i] corresponds to bars[i + offset]

    buckets = defaultdict(lambda: {"tp": 0, "total": 0, "bars_sum": 0})
    for i, atr_value in enumerate(series):
        if atr_value <= 0:
            continue
        bar_index = i + offset
        hour = datetime.fromtimestamp(bars[bar_index].time, tz=dj_timezone.get_current_timezone()).hour
        for direction in ("buy", "sell"):
            for mult in ATR_MULTIPLES:
                sl_distance = mult * atr_value
                tp_distance = reward_risk * sl_distance
                outcome = simulate_trade_forward(bars, bar_index, direction, sl_distance, tp_distance, max_bars=max_bars)
                if outcome.result == "timeout":
                    continue
                key = (direction, mult, hour)
                buckets[key]["total"] += 1
                buckets[key]["bars_sum"] += outcome.bars_to_resolve
                if outcome.result == "tp":
                    buckets[key]["tp"] += 1

    results = []
    for (direction, mult, hour), agg in buckets.items():
        results.append({
            "symbol": symbol,
            "direction": direction,
            "atr_multiple": mult,
            "hour": hour,
            "sample_size": agg["total"],
            "tp_first_rate": agg["tp"] / agg["total"],
            "avg_bars_to_resolve": agg["bars_sum"] / agg["total"],
        })
    return results
