"""FR-EXEC-03: manage open trades after they're placed — breakeven move,
optional partial profit, ATR trailing stop. The SL only ever tightens
(FR-RISK-02's rule applied here directly, not just at order time).

Also covers the journal side of FR-EXEC-06: when a position disappears
from MT5 (hit its SL/TP, or was closed by close_all/a partial), the Trade
row is finalized so the risk engine's daily/weekly/streak stats stay
accurate. The exit price used is the current tick, not the exact MT5 fill
— there's no deal-history lookup yet, so this is an approximation, refined
when the analytics phase needs more precision.
"""

from django.utils import timezone

from core.notifications import notify
from core.settings_store import get_setting
from journal.models import Trade
from marketdata.indicators import atr
from marketdata.models import CandleBar
from signals.models import Signal as SignalsSignal


def _management_settings() -> dict:
    return {
        "breakeven_r": get_setting("exec_breakeven_r"),
        "partial_enabled": get_setting("exec_partial_enabled"),
        "partial_r": get_setting("exec_partial_r"),
        "partial_close_pct": get_setting("exec_partial_close_pct"),
        "trail_start_r": get_setting("exec_trail_start_r"),
        "trail_atr_mult": get_setting("exec_trail_atr_mult"),
    }


def _r_multiple(trade: Trade, current_price: float) -> float:
    if not trade.initial_sl_distance:
        return 0.0
    moved = (current_price - trade.open_price) if trade.direction == "buy" else (trade.open_price - current_price)
    return moved / trade.initial_sl_distance


def _recent_m15_candles(symbol: str, count: int = 20):
    rows = list(CandleBar.objects.filter(symbol=symbol, timeframe="M15").order_by("-time")[:count])
    rows.reverse()
    return rows


def _is_tighter(direction: str, new_sl: float, existing_sl: float) -> bool:
    return new_sl >= existing_sl if direction == "buy" else new_sl <= existing_sl


def _move_sl(mt5_client, trade: Trade, position, new_sl: float) -> bool:
    if not _is_tighter(trade.direction, new_sl, position.sl):
        return False
    result = mt5_client.order_modify(position.ticket, sl=new_sl)
    if result.success:
        trade.sl = new_sl
        trade.save(update_fields=["sl"])
        position.sl = new_sl
        notify("sl_moved", f"{trade.symbol} stop loss moved to {new_sl:.5g}.", symbol=trade.symbol)
    return result.success


def _manage_one_trade(mt5_client, trade: Trade, position, current_price: float, settings: dict) -> None:
    r = _r_multiple(trade, current_price)

    if not trade.breakeven_done and r >= settings["breakeven_r"]:
        tick = mt5_client.symbol_info_tick(trade.symbol)
        spread = tick.ask - tick.bid
        breakeven_sl = trade.open_price + spread if trade.direction == "buy" else trade.open_price - spread
        if _move_sl(mt5_client, trade, position, breakeven_sl):
            trade.breakeven_done = True
            trade.save(update_fields=["breakeven_done"])

    if settings["partial_enabled"] and not trade.partial_done and r >= settings["partial_r"]:
        close_volume = round(trade.volume * settings["partial_close_pct"] / 100, 2)
        if 0 < close_volume < position.volume:
            result = mt5_client.close_position(position.ticket, volume=close_volume)
            if result.success:
                trade.partial_done = True
                trade.save(update_fields=["partial_done"])

    if r >= settings["trail_start_r"]:
        atr_value = atr(_recent_m15_candles(trade.symbol), period=14)
        if atr_value > 0:
            trail_distance = settings["trail_atr_mult"] * atr_value
            trail_sl = current_price - trail_distance if trade.direction == "buy" else current_price + trail_distance
            _move_sl(mt5_client, trade, position, trail_sl)


def manage_open_trades(mt5_client) -> None:
    """Never touches a trade linked to a `signals.Signal` (SIG-08) — those
    are managed by their own target prices in
    `signals.trade_management.manage_taken_signals` instead, so the two
    loops never fight over the same position's SL.
    """
    settings = _management_settings()
    open_positions = {p.ticket: p for p in mt5_client.positions_get()}
    signal_trade_ids = set(SignalsSignal.objects.filter(trade__isnull=False).values_list("trade_id", flat=True))

    for trade in Trade.objects.filter(closed_at__isnull=True, ticket__isnull=False).exclude(id__in=signal_trade_ids):
        position = open_positions.get(trade.ticket)
        if position is None:
            continue  # closed externally — reconcile_closed_trades() handles this
        tick = mt5_client.symbol_info_tick(trade.symbol)
        current_price = tick.bid if trade.direction == "buy" else tick.ask
        _manage_one_trade(mt5_client, trade, position, current_price, settings)


def reconcile_closed_trades(mt5_client) -> None:
    open_tickets = {p.ticket for p in mt5_client.positions_get()}
    symbol_info_by_name = {s.name: s for s in mt5_client.symbols_get()}

    for trade in Trade.objects.filter(closed_at__isnull=True, ticket__isnull=False):
        if trade.ticket in open_tickets:
            continue
        symbol_info = symbol_info_by_name.get(trade.symbol)
        if symbol_info is None:
            continue

        tick = mt5_client.symbol_info_tick(trade.symbol)
        close_price = tick.bid if trade.direction == "buy" else tick.ask
        price_move = (close_price - trade.open_price) if trade.direction == "buy" else (trade.open_price - close_price)

        trade.closed_at = timezone.now()
        trade.close_price = close_price
        trade.pnl = price_move * trade.volume * symbol_info.contract_size
        trade.r_multiple = (price_move / trade.initial_sl_distance) if trade.initial_sl_distance else None
        trade.save(update_fields=["closed_at", "close_price", "pnl", "r_multiple"])
        outcome = "profit" if trade.pnl > 0 else "loss"
        notify(
            "trade_closed", f"{trade.symbol} closed for a {outcome} of {trade.pnl:.2f}.", symbol=trade.symbol,
        )
