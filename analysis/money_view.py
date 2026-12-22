"""FR-ANL-01: money view — loss at SL and gain at TP in $ and ₦, as % of
balance, and reward:risk.
"""


def money_view(*, direction: str, entry_price: float, sl_price: float, tp_price: float,
                volume: float, contract_size: float, balance: float, usd_to_ngn: float) -> dict:
    sl_distance = abs(entry_price - sl_price)
    tp_distance = abs(tp_price - entry_price)
    loss_usd = sl_distance * volume * contract_size
    gain_usd = tp_distance * volume * contract_size

    return {
        "loss_at_sl_usd": loss_usd,
        "gain_at_tp_usd": gain_usd,
        "loss_at_sl_ngn": loss_usd * usd_to_ngn,
        "gain_at_tp_ngn": gain_usd * usd_to_ngn,
        "loss_pct_of_balance": (loss_usd / balance * 100) if balance else 0.0,
        "gain_pct_of_balance": (gain_usd / balance * 100) if balance else 0.0,
        "reward_risk": (tp_distance / sl_distance) if sl_distance else 0.0,
    }
