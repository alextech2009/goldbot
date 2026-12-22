"""A bar-by-bar forward simulation shared by FR-ANL-03's historical
probability stats and the FR-EXEC-07 backtester: given an entry bar, walk
forward checking each subsequent bar's high/low against a stop loss and
take profit price until one is touched.

If both SL and TP fall within the same bar's range, SL is assumed to have
been touched first — the conservative assumption, since OHLC bars don't
tell us which was touched first intra-bar.
"""

from dataclasses import dataclass


@dataclass
class SimulationOutcome:
    result: str  # "tp", "sl" or "timeout"
    bars_to_resolve: int


def simulate_trade_forward(bars, entry_index: int, direction: str, sl_distance: float, tp_distance: float, max_bars: int = 100) -> SimulationOutcome:
    entry_price = bars[entry_index].close
    if direction == "buy":
        sl_price = entry_price - sl_distance
        tp_price = entry_price + tp_distance
    else:
        sl_price = entry_price + sl_distance
        tp_price = entry_price - tp_distance

    window = bars[entry_index + 1:entry_index + 1 + max_bars]
    for offset, bar in enumerate(window, start=1):
        hit_sl = bar.low <= sl_price if direction == "buy" else bar.high >= sl_price
        hit_tp = bar.high >= tp_price if direction == "buy" else bar.low <= tp_price
        if hit_sl:
            return SimulationOutcome("sl", offset)
        if hit_tp:
            return SimulationOutcome("tp", offset)

    return SimulationOutcome("timeout", max_bars)
