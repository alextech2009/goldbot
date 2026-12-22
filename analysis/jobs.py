"""Periodic job, called from run_bot's loop, that refreshes FR-ANL-03's
historical-probability table. Only run_bot touches MT5 (architecture
section 2), so this is the only place deep history is ever fetched —
`marketdata.models.CandleBar`'s rolling cache only keeps a few hundred
recent bars, nowhere near enough for this.
"""

import logging

from django.utils import timezone

from analysis.historical_stats import compute_historical_stats
from analysis.models import HistoricalProbabilityStat
from core.settings_store import get_setting
from news.symbols import canonical_symbol

logger = logging.getLogger(__name__)

BARS_PER_MONTH_M15 = 30 * 24 * 4  # ~2,880 M15 bars/month, ignoring weekends/holidays


def refresh_historical_stats(mt5_client, *, symbols=None, now=None) -> int:
    """Fetches deep M15 history per symbol directly from MT5 (not the
    rolling CandleBar cache) and recomputes HistoricalProbabilityStat rows.
    Returns the number of rows written. Never raises — a feed error for one
    symbol just skips that symbol.
    """
    now = now or timezone.now()
    symbols = symbols if symbols is not None else get_setting("active_symbols")
    months = get_setting("analysis_history_months")
    reward_risk = get_setting("analysis_reward_risk_default")
    count = max(months, 1) * BARS_PER_MONTH_M15

    written = 0
    for symbol in symbols:
        try:
            bars = mt5_client.copy_rates(symbol, "M15", count)
        except Exception:
            logger.warning("Historical-stats fetch failed for %s", symbol, exc_info=True)
            continue
        if not bars:
            continue

        canonical = canonical_symbol(symbol)
        if canonical is None:
            continue
        stats = compute_historical_stats(list(bars), canonical, reward_risk=reward_risk)
        for row in stats:
            HistoricalProbabilityStat.objects.update_or_create(
                symbol=row["symbol"], direction=row["direction"],
                atr_multiple=row["atr_multiple"], hour=row["hour"],
                defaults={
                    "sample_size": row["sample_size"],
                    "tp_first_rate": row["tp_first_rate"],
                    "avg_bars_to_resolve": row["avg_bars_to_resolve"],
                    "computed_at": now,
                },
            )
            written += 1
    return written
