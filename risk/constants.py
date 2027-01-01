"""Hard ceilings for the risk engine.

Per the spec's risk-engine intro: settings are configurable in the dashboard,
but none of them can ever push a check past these numbers. The engine code
in risk/engine.py clamps every configurable threshold against the matching
constant here before using it.
"""

# FR-RISK-03: per-trade risk can be configured lower, never higher than this.
HARD_CEILING_MAX_RISK_PCT = 5.0

# FR-RISK-07 / FR-RISK-08: daily/weekly loss limits can be configured tighter,
# never looser than these.
HARD_CEILING_DAILY_LOSS_PCT = 10.0
HARD_CEILING_WEEKLY_LOSS_PCT = 20.0

# FR-RISK-09: max drawdown before the kill switch locks trading, hard floor.
HARD_CEILING_DRAWDOWN_PCT = 25.0

# FR-RISK-12: position-count caps can be configured lower, never higher.
HARD_CEILING_MAX_POSITIONS_PER_SYMBOL = 1
HARD_CEILING_MAX_POSITIONS_TOTAL = 2

# FR-RISK-13: margin safety floor/ceiling.
HARD_CEILING_MARGIN_LEVEL_MIN_PCT = 150.0
HARD_CEILING_MARGIN_USAGE_MAX_PCT = 50.0

# FR-RISK-21: trades per day can be configured lower, never higher.
HARD_CEILING_MAX_TRADES_PER_DAY = 10

# Multi-instrument addon: total open risk across every symbol at once can
# be configured lower, never higher than this.
HARD_CEILING_GLOBAL_OPEN_RISK_PCT = 10.0
