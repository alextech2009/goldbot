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

    # News/AI aren't wired in until Phase 5. news_blackout_active stays
    # False and news_bias/news_confidence stay None until then, which makes
    # FR-STRAT-02 and FR-STRAT-05 auto-pass (see strategy/engine.py).
    news_blackout_active: bool = False
    news_bias: str | None = None  # "buy", "sell" or None (no opinion yet)
    news_confidence_pct: float | None = None

    settings: dict = field(default_factory=dict)
