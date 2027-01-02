"""FR-STRAT-09: SL/TP modes.

"atr_structure" (compute_sl_tp, built in Phase 4) and "ai_levels" (clamp_ai_
levels, Phase 5) are both built; `resolve_sl_tp` is what evaluate_signal and
a manual trade both call, so the mode setting (`strategy_sltp_mode`) governs
both the same way. "My dollar targets" (FR-STRAT-09's third mode) is a
dashboard-driven input, not something the bot computes, and still waits.
"""

from core.formatting import round_to_tick
from marketdata.indicators import atr, recent_swing_high, recent_swing_low
from strategy.pa_filters import nearest_level_ahead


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

    # "...or the next key level if it's closer but still >= 1.5R." (PA-09)
    # With a fresh price-action summary the next key level is a real PA-04
    # level (yesterday/day-before/week/Asia/round); with none yet — or no
    # PA data at all — it falls back to the pre-Phase-13 approximation (the
    # opposite-direction swing point), so behaviour is unchanged.
    min_r = ctx.settings.get("tp_min_r", 1.5)
    if ctx.pa and ctx.pa.get("levels"):
        key_level = nearest_level_ahead(ctx.pa["levels"], direction, entry_price)
    else:
        key_level = recent_swing_high(ctx.m15_candles) if direction == "buy" else recent_swing_low(ctx.m15_candles)
    if key_level is not None:
        on_correct_side = key_level > entry_price if direction == "buy" else key_level < entry_price
        key_distance = abs(key_level - entry_price)
        if on_correct_side and key_distance < tp_distance and key_distance >= min_r * sl_distance:
            tp = key_level

    return sl, tp


def clamp_ai_levels(ctx, direction: str, entry_price: float, ai_sl, ai_tp):
    """FR-STRAT-10: the AI's suggested SL/TP must be on the correct side of
    price and pass the same distance/reward bounds the risk engine enforces
    (FR-RISK-04/05/06) — not trade_stops_level, which only MT5 knows and the
    risk engine still checks authoritatively regardless of this pre-check.
    Fails either check → fall back to the ATR/structure defaults (FR-STRAT-
    09) rather than abandoning the trade, and say why.

    Returns (sl, tp, note) — note always says which levels were used.
    """
    fallback_sl, fallback_tp = compute_sl_tp(ctx, direction, entry_price)

    if ai_sl is None or ai_tp is None:
        return fallback_sl, fallback_tp, "AI gave no SL/TP suggestion — used ATR/structure defaults."

    atr_m15 = atr(ctx.m15_candles, period=14)
    if atr_m15 <= 0:
        return fallback_sl, fallback_tp, "Not enough ATR history to clamp AI levels — used ATR/structure defaults."

    side_ok = (ai_sl < entry_price < ai_tp) if direction == "buy" else (ai_tp < entry_price < ai_sl)
    if not side_ok:
        return (
            fallback_sl, fallback_tp,
            f"AI levels (SL {ai_sl}, TP {ai_tp}) were on the wrong side of price — used ATR/structure defaults.",
        )

    sl_distance = abs(entry_price - ai_sl)
    spread = abs(ctx.ask - ctx.bid)
    min_distance = max(3 * spread, 0.5 * atr_m15)
    max_distance = 3 * atr_m15
    if not (min_distance <= sl_distance <= max_distance):
        return (
            fallback_sl, fallback_tp,
            (
                f"AI SL distance {sl_distance:.2f} is outside the allowed "
                f"{min_distance:.2f}-{max_distance:.2f} range — used ATR/structure defaults."
            ),
        )

    tp_distance = abs(ai_tp - entry_price)
    reward_risk_min = ctx.settings.get("reward_risk_min", 1.5)
    if tp_distance / sl_distance < reward_risk_min:
        return (
            fallback_sl, fallback_tp,
            (
                f"AI reward:risk {tp_distance / sl_distance:.2f} is below the {reward_risk_min:.1f} minimum — "
                "used ATR/structure defaults."
            ),
        )

    return ai_sl, ai_tp, f"Used AI-suggested levels (SL {ai_sl}, TP {ai_tp})."


def resolve_sl_tp(ctx, direction: str, entry_price: float):
    """Picks ATR/structure or AI-clamped levels per `strategy_sltp_mode`
    (FR-STRAT-09), shared by the automated signal path and manual trades so
    both price SL/TP the same way. Returns (sl, tp, note) — sl/tp rounded
    to this symbol's own tick size (screenshot-fixes round item 3): every
    caller (cards, confirm boxes, copy text, the order itself) goes
    through here, so rounding once at this one choke point is enough.
    """
    mode = ctx.settings.get("sltp_mode", "atr_structure")
    if mode == "ai_levels":
        sl, tp, note = clamp_ai_levels(ctx, direction, entry_price, ctx.ai_suggested_sl, ctx.ai_suggested_tp)
    else:
        sl, tp = compute_sl_tp(ctx, direction, entry_price)
        note = None
    sl = round_to_tick(sl, ctx.point) if sl is not None else None
    tp = round_to_tick(tp, ctx.point) if tp is not None else None
    return sl, tp, note
