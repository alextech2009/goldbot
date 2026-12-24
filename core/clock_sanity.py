"""NFR-REL-05: market-hours rules should use the broker's server time, not
the PC's — and a drifted PC clock is worth a clear warning, since it would
otherwise silently skew every local wall-clock boundary this app uses
(daily/weekly loss-limit resets, session timeouts, backup scheduling).

The real MetaTrader5 package reports server time on every tick
(`symbol_info_tick().time`), so this needs no extra API call — run_bot
already fetches a tick every loop (marketdata.engine.stream_ticks); this
just compares that timestamp against the local clock periodically.
"""

import time

CLOCK_DRIFT_WARNING_SECONDS = 60


def check_clock_drift(server_time: float, now: float | None = None) -> dict:
    now = time.time() if now is None else now
    drift_seconds = now - server_time
    return {
        "drift_seconds": drift_seconds,
        "is_off": abs(drift_seconds) > CLOCK_DRIFT_WARNING_SECONDS,
    }
