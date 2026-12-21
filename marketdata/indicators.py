"""Pure-Python technical indicators (FR-DATA-02).

No pandas/numpy: at this app's tick volume, plain Python is simpler to
reason about and avoids depending on packages that may lack prebuilt
wheels for a given Python version (see the Phase 1 autobahn/cbor2 issue).
"""


def atr(candles, period=14):
    """Wilder's Average True Range over the given candles (oldest first).

    Returns 0.0 if there isn't enough data to compute it.
    """
    if len(candles) < period + 1:
        return 0.0

    true_ranges = []
    for i in range(1, len(candles)):
        prev_close = candles[i - 1].close
        high, low = candles[i].high, candles[i].low
        true_ranges.append(max(high - low, abs(high - prev_close), abs(low - prev_close)))

    recent = true_ranges[-period:]
    return sum(recent) / len(recent)
