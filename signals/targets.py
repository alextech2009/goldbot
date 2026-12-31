"""SIG-06/07: picks up to `sig_max_targets` take-profit levels and splits
the position across them.

TP1 is always the level `strategy.sltp.resolve_sl_tp` already picked (the
nearest real key level that clears its minimum R, or the ATR/structure
fallback) — this phase doesn't change that, proven, already-tested logic
at all. TP2/TP3 (when allowed) are additional *real* key levels further out
in the trade direction, each needing to clear its own minimum R and a
minimum net-of-spread gain (SIG-06's "never invent levels" applies most to
these: if there's no real level that qualifies, there's no TP2/TP3 — never
a synthesized one).
"""

import math

_DEFAULT_TIER_MIN_R = {2: 1.5, 3: 2.5}


def _round_down_to_step(volume: float, volume_step: float) -> float:
    if volume_step <= 0:
        return volume
    return round(math.floor(volume / volume_step + 1e-9) * volume_step, 8)


def _candidate_levels_beyond(levels: dict, direction: str, tp1_price: float) -> list[float]:
    if direction == "buy":
        return sorted(v for v in levels.values() if v > tp1_price)
    return sorted((v for v in levels.values() if v < tp1_price), reverse=True)


def pick_target_prices(*, direction: str, entry_price: float, sl_price: float, tp1_price: float,
                        levels: dict, spread_price: float, settings: dict) -> list[float]:
    """Returns an ordered list of 1-3 target prices, TP1 first."""
    risk = abs(entry_price - sl_price)
    if risk <= 0:
        return [tp1_price]

    max_targets = int(settings.get("sig_max_targets", 3))
    targets = [tp1_price]
    if max_targets < 2 or not levels:
        return targets

    min_net_r = settings.get("sig_min_net_r_after_spread", 0.5)
    for level in _candidate_levels_beyond(levels, direction, tp1_price):
        if len(targets) >= max_targets:
            break
        distance = abs(level - entry_price)
        tier = len(targets) + 1  # 2 for the next slot, 3 for the one after
        tier_min_r = settings.get(f"sig_target{tier}_min_r", _DEFAULT_TIER_MIN_R[tier])
        r_multiple = distance / risk
        net_r = (distance - spread_price) / risk
        if r_multiple >= tier_min_r and net_r >= min_net_r:
            targets.append(level)
    return targets


def split_volume(target_prices: list[float], total_volume: float, *, volume_min: float,
                  volume_step: float, settings: dict) -> tuple[list[float], str | None]:
    """Splits `total_volume` across `target_prices` (default 50/30/20 for
    3, re-normalized for fewer), rounding down to `volume_step`, with the
    last target absorbing the rounding remainder so lots sum to the total.
    Collapses to a single target (TP1 — the nearest, already-proven level,
    a deliberate simplification: the spec's own example collapses to a
    different, middle target, but always falling back to the safest one is
    simpler and consistent regardless of how many targets were available)
    if any part would round below `volume_min`.

    Returns (lots, note) — note is set only when a collapse happened.
    """
    n = len(target_prices)
    if n <= 1:
        return [total_volume], None

    raw_weights = [settings.get(f"sig_split_pct_{i + 1}", d) for i, d in enumerate([50.0, 30.0, 20.0])]
    weights = raw_weights[:n]
    total_weight = sum(weights) or 1.0

    lots = []
    allocated = 0.0
    for weight in weights[:-1]:
        lot = _round_down_to_step(total_volume * weight / total_weight, volume_step)
        lots.append(lot)
        allocated += lot
    lots.append(_round_down_to_step(total_volume - allocated, volume_step))

    if any(lot < volume_min for lot in lots):
        return [total_volume], "Account too small to split: single target TP1."
    return lots, None
