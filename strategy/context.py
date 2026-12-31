"""The strategy layer's input snapshot, built by strategy/context_builder.py
and consumed by strategy/engine.py — kept separate so evaluate_signal()
stays a pure function, the same split used by the risk engine.
"""

from dataclasses import dataclass, field


@dataclass
class StrategyContext:
    symbol: str
    now: object  # tz-aware datetime, in the configured local timezone

    bid: float
    ask: float
    spread_points: float
    point: float

    h1_candles: list = field(default_factory=list)
    m15_candles: list = field(default_factory=list)
    m5_candles: list = field(default_factory=list)

    # Fed by the news/ai apps via execution/pipeline.py, which is the only
    # place that reads them from the database (context_builder.build_context
    # just takes them as arguments) — keeps this app decoupled from news/ai.
    # Left at their defaults (False/None), FR-STRAT-02 and FR-STRAT-05
    # auto-pass, which is also what happens for a symbol with no AI trade
    # plan yet.
    news_blackout_active: bool = False
    news_bias: str | None = None  # "buy", "sell" or None (no opinion yet)
    news_confidence_pct: float | None = None
    ai_suggested_sl: float | None = None  # FR-STRAT-10, only used in "ai_levels" SL/TP mode
    ai_suggested_tp: float | None = None

    # PA-09..11: the price-action summary (priceaction.summary.build_summary)
    # or None when there isn't a fresh one — every PA rule then simply does
    # not apply and the strategy behaves exactly as before.
    pa: dict | None = None
    python_only: bool = False  # PA-11, recorded with every signal/trade

    settings: dict = field(default_factory=dict)
