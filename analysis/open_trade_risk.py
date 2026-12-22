"""A live, three-word read on an already-open trade — Normal / Fair / Risky
— shown on the dashboard while the trade is running, with a drill-down
into the news and analysis behind it.

This is not a parallel engine: it reuses analyze_trade() (FR-ANL) exactly
as it is, called with the trade's own open_price/sl/tp/direction/volume,
so the same verdict, news-agreement and AI-view machinery used for the
pre-trade preview backs this too. The one thing analyze_trade() has no
notion of — because it was built for a trade that hasn't happened yet —
is how far price has *already* moved against the trade since it opened,
which is the one genuinely "real time" signal a trader watching an open
position actually wants. That's computed here and used to nudge the
verdict's RED/AMBER/GREEN up or down into the three-word label.
"""

from dataclasses import dataclass, field

from django.utils import timezone

from analysis.trade_impact import analyze_trade
from core.models import Tick

LEVELS = ["normal", "fair", "risky"]  # least to most concerning

# How a trade's price verdict (GREEN/AMBER/RED, from the same rules used
# before the trade was placed) maps onto the three-word label by default,
# before the live price-movement nudge below is applied.
_VERDICT_TO_LEVEL = {"GREEN": "normal", "AMBER": "fair", "RED": "risky"}


@dataclass
class OpenTradeRisk:
    available: bool
    reason: str = ""
    level: str = ""  # "normal" / "fair" / "risky"
    level_reason: str = ""
    r_now: float | None = None  # unrealized R-multiple right now (negative = underwater)
    impact: object = None  # the full analyze_trade() TradeImpactResult, for the drill-down


def _current_r_multiple(trade, tick) -> float | None:
    sl_distance = trade.initial_sl_distance or (abs(trade.open_price - trade.sl) if trade.sl else None)
    if not sl_distance:
        return None
    current_price = tick.bid if trade.direction == "buy" else tick.ask
    moved = (current_price - trade.open_price) if trade.direction == "buy" else (trade.open_price - current_price)
    return moved / sl_distance


def assess_open_trade(trade, *, now=None) -> OpenTradeRisk:
    now = now or timezone.now()

    if trade.sl is None or trade.tp is None:
        return OpenTradeRisk(available=False, reason="This trade has no stop loss or take profit set yet.")

    impact = analyze_trade(
        symbol=trade.symbol, direction=trade.direction, entry_price=trade.open_price,
        sl_price=trade.sl, tp_price=trade.tp, volume=trade.volume, now=now,
    )
    if not impact.available:
        return OpenTradeRisk(available=False, reason=impact.reason)

    tick = Tick.objects.filter(symbol=trade.symbol).order_by("-created_at").first()
    r_now = _current_r_multiple(trade, tick) if tick else None

    level = _VERDICT_TO_LEVEL.get(impact.verdict, "fair")
    reasons = [impact.verdict_reason]

    if r_now is not None:
        index = LEVELS.index(level)
        if r_now <= -0.5:
            level = LEVELS[min(index + 1, len(LEVELS) - 1)]
            reasons.append(f"price has already given back {abs(round(r_now, 1))}R toward the stop loss.")
        elif r_now >= 0.5:
            level = LEVELS[max(index - 1, 0)]
            reasons.append(f"price is running {round(r_now, 1)}R in this trade's favour.")

    return OpenTradeRisk(
        available=True, level=level, level_reason=" ".join(reasons),
        r_now=round(r_now, 2) if r_now is not None else None, impact=impact,
    )
