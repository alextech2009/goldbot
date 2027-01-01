"""SIG-18: the P&L math shared by every way a signal can reach a terminal
outcome — blends any already-reached targets' own exit prices with one
final exit price for whatever volume was still open at the end. Used
identically whether that final price came from a candle-based simulation
(signals.outcome, for a signal with no real position) or a real broker
close (signals.trade_management, for a taken one), so the same signal
produces the same R/$ figure regardless of how it was resolved.
"""

from marketdata.models import SymbolSpec


def compute_result_r_and_usd(sig, reached_targets, exit_price: float) -> tuple[float | None, float | None]:
    sign = 1 if sig.direction == "buy" else -1
    original_risk = abs(sig.entry_price - sig.sl_price)

    closed_lot = sum(t.lot for t in reached_targets)
    remaining_lot = max(sig.suggested_volume - closed_lot, 0.0)
    pnl_price_units = sum((t.price - sig.entry_price) * sign * t.lot for t in reached_targets)
    pnl_price_units += (exit_price - sig.entry_price) * sign * remaining_lot

    result_r = (pnl_price_units / sig.suggested_volume) / original_risk if sig.suggested_volume and original_risk else None

    spec = SymbolSpec.objects.filter(symbol=sig.symbol).first()
    result_usd = pnl_price_units * spec.contract_size if spec is not None else None

    return result_r, result_usd
