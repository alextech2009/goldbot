"""FR-ANL-02: distance view — in price, points/pips and ATR multiples,
plus the share of the SL distance eaten by the spread.
"""


def distance_view(*, direction: str, entry_price: float, sl_price: float, tp_price: float,
                   point: float, atr14: float, spread_price: float) -> dict:
    sl_distance = abs(entry_price - sl_price)
    tp_distance = abs(tp_price - entry_price)

    return {
        "sl_distance_price": sl_distance,
        "tp_distance_price": tp_distance,
        "sl_distance_points": (sl_distance / point) if point else 0.0,
        "tp_distance_points": (tp_distance / point) if point else 0.0,
        "sl_distance_atr": (sl_distance / atr14) if atr14 else 0.0,
        "tp_distance_atr": (tp_distance / atr14) if atr14 else 0.0,
        "spread_share_of_sl_pct": (spread_price / sl_distance * 100) if sl_distance else 0.0,
    }
