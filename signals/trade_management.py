"""SIG-08: manages a signal's real position, once one exists (after
"Take this trade", signals.trading.take_signal_trade, or a
`trading_mode="both"` auto-trade) — the live-price counterpart to
signals.outcome's pure candle-based simulation, which only ever applies
to a signal with no real position.

Closes each target's slice at its own price, moves the SL to breakeven +
spread after TP1 and to TP1's price after TP2, and the SL only ever
tightens (the same rule execution.trade_management.manage_open_trades
applies to an ordinary auto-trade). execution.trade_management excludes
any Trade linked to a Signal precisely so the two management loops never
fight over the same position's SL.
"""

from django.utils import timezone

from signals.alerts import notify_signal_event
from signals.models import Signal, SignalEvent
from signals.resolution import compute_result_r_and_usd

LIVE_TAKEN_STATUSES = ["entry_triggered", "tp1_hit", "tp2_hit"]


def _is_tighter(direction: str, new_sl: float, existing_sl: float) -> bool:
    return new_sl >= existing_sl if direction == "buy" else new_sl <= existing_sl


def _target_reached(direction: str, current_price: float, target_price: float) -> bool:
    return current_price >= target_price if direction == "buy" else current_price <= target_price


def _manage_one(mt5_client, sig: Signal, position, current_price: float, now) -> None:
    targets = list(sig.targets.order_by("target_index"))
    pending = [t for t in targets if not t.reached]
    if not pending:
        return

    next_target = pending[0]
    if not _target_reached(sig.direction, current_price, next_target.price):
        return

    is_last = next_target.target_index == targets[-1].target_index
    close_volume = position.volume if is_last else min(next_target.lot, position.volume)
    if close_volume <= 0:
        return
    result = mt5_client.close_position(position.ticket, volume=close_volume)
    if not result.success:
        return

    next_target.reached = True
    next_target.reached_at = now
    next_target.save(update_fields=["reached", "reached_at"])

    sig.status = f"tp{next_target.target_index}_hit"
    SignalEvent.objects.create(
        signal=sig, event_type=sig.status, detail=f"Target {next_target.target_index} reached.", price=next_target.price,
    )
    notify_signal_event(
        "tp_hit", f"{sig.symbol} {sig.direction.upper()} hit target {next_target.target_index} at {next_target.price:.5g}.",
        symbol=sig.symbol,
    )

    if is_last:
        reached_targets = [t for t in targets if t.reached]
        sig.resolved_at = now
        sig.result_r, sig.result_usd = compute_result_r_and_usd(sig, reached_targets, next_target.price)
        sig.save(update_fields=["status", "resolved_at", "result_r", "result_usd"])
        SignalEvent.objects.create(signal=sig, event_type=sig.status, detail="Fully closed.", price=next_target.price)
        return

    sign = 1 if sig.direction == "buy" else -1
    if next_target.target_index == 1:
        tick = mt5_client.symbol_info_tick(sig.symbol)
        spread = tick.ask - tick.bid
        new_sl = sig.entry_price + (spread if sign == 1 else -spread)
    else:
        new_sl = targets[next_target.target_index - 2].price  # the previous target's price

    current_sl = sig.current_sl if sig.current_sl is not None else sig.sl_price
    if _is_tighter(sig.direction, new_sl, current_sl):
        modify_result = mt5_client.order_modify(position.ticket, sl=new_sl)
        if modify_result.success:
            sig.current_sl = new_sl
            notify_signal_event("sl_moved", f"{sig.symbol} stop loss moved to {new_sl:.5g} (signal).", symbol=sig.symbol)

    sig.save(update_fields=["status", "current_sl"])


def manage_taken_signals(mt5_client) -> None:
    now = timezone.now()
    open_positions = {p.ticket: p for p in mt5_client.positions_get()}

    taken = (
        Signal.objects.filter(trade__isnull=False, status__in=LIVE_TAKEN_STATUSES)
        .select_related("trade").prefetch_related("targets")
    )
    for sig in taken:
        position = open_positions.get(sig.trade.ticket)
        if position is None:
            continue  # closed on the broker side — reconcile_taken_signals finalizes it
        tick = mt5_client.symbol_info_tick(sig.symbol)
        current_price = tick.bid if sig.direction == "buy" else tick.ask
        _manage_one(mt5_client, sig, position, current_price, now)


def reconcile_taken_signals(mt5_client) -> None:
    """Mirrors execution.trade_management.reconcile_closed_trades: when a
    taken signal's position has disappeared (its native SL or TP was hit
    directly by the broker, faster than this polling loop could react),
    finalize the signal from its linked Trade's own close figures —
    already-reconciled by reconcile_closed_trades, which always runs
    first in run_bot's loop.
    """
    open_tickets = {p.ticket for p in mt5_client.positions_get()}
    taken = (
        Signal.objects.filter(trade__isnull=False, status__in=LIVE_TAKEN_STATUSES)
        .select_related("trade").prefetch_related("targets")
    )
    for sig in taken:
        trade = sig.trade
        if trade.ticket in open_tickets or trade.closed_at is None:
            continue

        reached_targets = list(sig.targets.filter(reached=True))
        terminal = {0: "sl_hit", 1: "stopped_breakeven", 2: "stopped_tp1"}.get(len(reached_targets), "stopped_tp1")
        sig.status = terminal
        sig.resolved_at = trade.closed_at
        # Blend any already-closed targets' own prices with the broker's
        # own close price for whatever volume was still open — more
        # accurate than trade.pnl/r_multiple alone, which only reflects
        # the last remaining slice, not the better prices already banked
        # at earlier targets.
        sig.result_r, sig.result_usd = compute_result_r_and_usd(sig, reached_targets, trade.close_price)
        sig.save(update_fields=["status", "resolved_at", "result_r", "result_usd"])
        SignalEvent.objects.create(
            signal=sig, event_type=terminal, detail=f"Resolved at {trade.close_price:.5g}.", price=trade.close_price,
        )
        notify_signal_event(
            "sl_hit", f"{sig.symbol} signal {terminal} at {trade.close_price:.5g} ({sig.result_r:+.2f}R).",
            symbol=sig.symbol,
        )
