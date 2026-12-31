"""PA-03 entry layer: is price pulling back to the EMA20 on M15/M5, and did
the last candle reject it with a wick.
"""

from marketdata.indicators import atr, ema, ema_series
from priceaction import rules
from priceaction.util import candle_range, lower_wick, upper_wick


def analyse_entry(candles, timeframe: str) -> dict:
    needed = rules.EMA_SLOW_PERIOD + 1
    candle_atr = atr(candles, 14)
    if len(candles) < needed or candle_atr <= 0:
        return {"available": False, "timeframe": timeframe, "reason": "not enough completed candles"}

    fast, slow = ema(candles, rules.EMA_PERIOD), ema(candles, rules.EMA_SLOW_PERIOD)
    side = "up" if fast > slow else "down"
    last = candles[-1]
    distance = (last.close - fast) / candle_atr

    fast_series = ema_series([c.close for c in candles], rules.EMA_PERIOD)
    recent = list(zip(candles[-rules.PULLBACK_LOOKBACK:], fast_series[-rules.PULLBACK_LOOKBACK:], strict=False))
    away = max(
        ((c.close - e) if side == "up" else (e - c.close)) / candle_atr for c, e in recent
    )
    pulling_back = abs(distance) <= rules.PULLBACK_NEAR_ATR and away >= rules.PULLBACK_AWAY_ATR

    rng = candle_range(last)
    rejection = None
    if rng > 0 and abs(distance) <= rules.PULLBACK_NEAR_ATR:
        if lower_wick(last) / rng >= rules.REJECTION_WICK_RATIO:
            rejection = "bullish"
        elif upper_wick(last) / rng >= rules.REJECTION_WICK_RATIO:
            rejection = "bearish"

    return {
        "available": True,
        "timeframe": timeframe,
        "ema20": fast,
        "trend_side": side,
        "distance_atr": round(distance, 2),
        "pullback_in_progress": pulling_back,
        "rejection_wick": rejection,
    }
