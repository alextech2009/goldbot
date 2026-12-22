"""FR-STRAT-09: default SL/TP in ATR/structure mode.

This is the only mode built in Phase 4 ("no AI yet" per the build plan) —
"AI levels (clamped)" and the AI-clamping of FR-STRAT-10 land with the AI
work in Phase 5. "My dollar targets" (FR-STRAT-09's other manual mode) is a
dashboard-driven input, not something the bot computes, and also waits.
"""

from marketdata.indicators import atr, recent_swing_high, recent_swing_low


def compute_sl_tp(ctx, direction: str, entry_price: float):
    """Returns (sl, tp), or (None, None) if there isn't even enough ATR
    history to size a fallback stop.
    """
    atr_m15 = atr(ctx.m15_candles, period=14)
    if atr_m15 <= 0:
        return None, None

    buffer = ctx.settings.get("sl_swing_buffer_atr_mult", 0.2) * atr_m15
    min_mult = ctx.settings.get("sl_min_atr_mult", 1.0)
    max_mult = ctx.settings.get("sl_max_atr_mult", 3.0)
    fallback_mult = ctx.settings.get("sl_fallback_atr_mult", 1.5)

    if direction == "buy":
        swing = recent_swing_low(ctx.m15_candles)
        sl = (swing - buffer) if swing is not None else None
    else:
        swing = recent_swing_high(ctx.m15_candles)
        sl = (swing + buffer) if swing is not None else None

    if sl is not None:
        distance = abs(entry_price - sl)
        if distance < min_mult * atr_m15 or distance > max_mult * atr_m15:
            sl = None  # swing-based distance is out of the allowed band — fall back

    if sl is None:
        distance = fallback_mult * atr_m15
        sl = entry_price - distance if direction == "buy" else entry_price + distance

    sl_distance = abs(entry_price - sl)
    tp_distance = ctx.settings.get("tp_reward_mult", 2.0) * sl_distance
    tp = entry_price + tp_distance if direction == "buy" else entry_price - tp_distance

    # "...or the next key level if it's closer but still >= 1.5R." The next
    # key level ahead of price is approximated as the opposite-direction
    # swing point (the last swing high ahead of a buy, the last swing low
    # ahead of a sell) — if it's on the right side of price, closer than
    # the reward-multiple TP, and still clears the minimum R, use it.
    min_r = ctx.settings.get("tp_min_r", 1.5)
    key_level = recent_swing_high(ctx.m15_candles) if direction == "buy" else recent_swing_low(ctx.m15_candles)
    if key_level is not None:
        on_correct_side = key_level > entry_price if direction == "buy" else key_level < entry_price
        key_distance = abs(key_level - entry_price)
        if on_correct_side and key_distance < tp_distance and key_distance >= min_r * sl_distance:
            tp = key_level

    return sl, tp
