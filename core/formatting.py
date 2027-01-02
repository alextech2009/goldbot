"""Small, shared display-formatting helpers with no model/DB dependency —
kept separate from marketdata/indicators.py (pure maths) since these are
purely about how a number looks once it's already computed.
"""

from decimal import ROUND_HALF_UP, Decimal


def ordinal(n: int) -> str:
    """1 -> "1st", 2 -> "2nd", 3 -> "3rd", 4 -> "4th", 11-13 -> "th" (the
    teens are the exception every naive `n % 10` mapping gets wrong).
    """
    n = int(n)
    if 11 <= abs(n) % 100 <= 13:
        suffix = "th"
    else:
        suffix = {1: "st", 2: "nd", 3: "rd"}.get(abs(n) % 10, "th")
    return f"{n}{suffix}"


def round_to_tick(price: float, point: float) -> float:
    """Rounds `price` to the nearest multiple of `point` (a symbol's own
    SymbolSpec.point/tick size) — screenshot-fixes round item 3. ATR-based
    SL/TP math otherwise carries raw float precision all the way to the
    card, the confirm box, the copy text and the order itself (e.g. BTC's
    47215.10294 instead of 47215.10). Decimal avoids the float-division
    rounding noise a plain `round(price / point) * point` would reintroduce.
    """
    if not point:
        return price
    point_d = Decimal(str(point))
    ticks = (Decimal(str(price)) / point_d).to_integral_value(rounding=ROUND_HALF_UP)
    return float(ticks * point_d)
