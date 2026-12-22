"""FR-ANL-09: on an open trade, preview "what if I move my SL here" — only
in the tightening direction (mirrors FR-RISK-02, enforced again here since
this is a preview the risk engine never actually sees unless the user
submits the change).
"""

from analysis.distance_view import distance_view
from analysis.money_view import money_view


def is_tighter(direction: str, candidate_sl: float, existing_sl: float) -> bool:
    return candidate_sl >= existing_sl if direction == "buy" else candidate_sl <= existing_sl


def preview_sl_move(*, direction: str, entry_price: float, existing_sl: float, candidate_sl: float,
                     tp_price: float, volume: float, contract_size: float, balance: float,
                     usd_to_ngn: float, point: float, atr14: float, spread_price: float) -> dict:
    if not is_tighter(direction, candidate_sl, existing_sl):
        return {"allowed": False, "reason": "A stop loss can only ever tighten, never widen."}

    money = money_view(
        direction=direction, entry_price=entry_price, sl_price=candidate_sl, tp_price=tp_price,
        volume=volume, contract_size=contract_size, balance=balance, usd_to_ngn=usd_to_ngn,
    )
    distance = distance_view(
        direction=direction, entry_price=entry_price, sl_price=candidate_sl, tp_price=tp_price,
        point=point, atr14=atr14, spread_price=spread_price,
    )
    return {"allowed": True, "money": money, "distance": distance}
