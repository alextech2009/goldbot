"""Default values for settings stored in the Setting model (FR-SET-01).

These are read once to seed the database on first run; after that the
database value is authoritative. Nothing here is read directly at runtime.
"""

DEFAULTS = {
    "theme": "dark",
    "display_currency": "both",  # NGN, USD or both (FR-SET-02 step 5)
    "session_idle_timeout_minutes": 30,  # NFR-SEC-03
}
