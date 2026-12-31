"""Every threshold the price-action layer uses (PA-01 to PA-06), in one
place. These are fixed rules, not settings: a day-type label has to mean
the same thing on every run so it can be tested and later compared against
trade results (PA-13).
"""

DAY_SECONDS = 86400
ADR_PERIOD = 20  # days averaged for the average daily range
MIN_DAYS_FOR_LABEL = ADR_PERIOD + 1  # a day plus the 20 before it
LAST_DAYS_SHOWN = 10

# Day types (PA-01)
STRONG_RANGE_ADR = 1.2
STRONG_BODY_RATIO = 0.60
STRONG_CLOSE_ZONE = 0.20  # close in the top/bottom 20% of the range
SLUGGISH_RANGE_ADR = 0.7
SLUGGISH_BODY_RATIO = 0.30
SLUGGISH_OPEN_CROSSINGS = 3  # H1 closes crossing the day's open
CHOPPY_RANGE_ADR = 1.2
CHOPPY_BODY_RATIO = 0.35
REVERSAL_CLOSE_THIRD = 1 / 3

# Hour layer (PA-02)
HOUR_WINDOW = 8  # H1 candles read, inside the spec's 6-12
STRUCTURE_PAIR_SHARE = 0.60  # share of consecutive pairs that must step the same way
BODY_CHANGE_RATIO = 1.15  # last-3 avg body vs previous-3 avg to call it growing/shrinking
OVERLAP_SLUGGISH = 0.60  # mean overlap of consecutive candles above this = overlapping

# Entry layer (PA-03)
EMA_PERIOD = 20
EMA_SLOW_PERIOD = 50
PULLBACK_NEAR_ATR = 0.5
PULLBACK_AWAY_ATR = 1.0  # must have been this far from the EMA20 within PULLBACK_LOOKBACK
PULLBACK_LOOKBACK = 10
REJECTION_WICK_RATIO = 0.50

# Patterns (PA-05)
LEVEL_PROXIMITY_ATR = 0.3
PATTERN_SCAN_CANDLES = 3
PIN_WICK_RATIO = 0.60
PIN_BODY_RATIO = 0.30
PIN_OPPOSITE_WICK_RATIO = 0.20
DOJI_BODY_RATIO = 0.10
STRONG_CANDLE_BODY_RATIO = 0.60

# Levels (PA-04)
ASIA_START_HOUR = 0  # broker time; Exness servers run on UTC
ASIA_END_HOUR = 7
ROUND_NUMBER_STEP = {"XAUUSD": 50.0, "EURUSD": 0.0050}
DEFAULT_ROUND_STEP_ATR = 10  # unknown symbols: a round step of ~10 H1 ATRs, rounded

# Energy (PA-06)
ENERGY_MIN_DAY_FRACTION = 0.10  # earlier than this, today's pace says nothing
ENERGY_BELOW_NORMAL = 35
ENERGY_ABOVE_NORMAL = 65

# PA-09 / PA-10 (strategy use)
TARGET_MAX_R = 3.0  # a key level farther than this many R is not "the next target"; use the reward multiple
CHOPPY_EXTRA_ADX = 5.0  # "regime filter clearly passes" = ADX at least adx_min + this
SNAPSHOT_MAX_AGE_SECONDS = 1800  # a stored summary older than this is not used for decisions
