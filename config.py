"""Default values for settings stored in the Setting model (FR-SET-01).

get_setting() falls back to these when no Setting row exists for a key yet,
so a fresh install works before the setup wizard has written anything.
"""

DEFAULTS = {
    "theme": "dark",
    "display_currency": "both",  # NGN, USD or both (FR-SET-02 step 5)
    "session_idle_timeout_minutes": 30,  # NFR-SEC-03
    "active_symbols": ["XAUUSDm", "EURUSDm"],
    "tick_stream_interval_ms": 500,  # FR-DATA-01
}
