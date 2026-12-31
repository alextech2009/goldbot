"""Recomputes the Phase-12 summary from candle slices for the backtester,
with no look-ahead: the caller passes only candles up to the current bar,
same discipline as backtest/engine.py's h1_slice/m15_slice/m5_slice. Live
trading reads the stored PriceActionSnapshot instead
(strategy/context_builder.load_pa_summary) — this module is backtest-only.
"""

from priceaction.summary import build_summary


class SummaryCache:
    """The day/hour layers can't change inside an hour, so recomputing on
    every M5 bar would be pure waste — only recompute when a new H1 bar
    has opened since the last call.
    """

    def __init__(self, symbol: str, canonical: str | None):
        self.symbol = symbol
        self.canonical = canonical or symbol
        self._h1_time = None
        self._summary = None

    def at(self, *, d1, h1, m15, m5, now_ts: float, price: float) -> dict:
        current_h1_time = h1[-1].time if h1 else None
        if self._summary is None or current_h1_time != self._h1_time:
            self._summary = build_summary(
                self.symbol, self.canonical, d1=d1, h1=h1, m15=m15, m5=m5, now_ts=now_ts, price=price,
            )
            self._h1_time = current_h1_time
        return self._summary
