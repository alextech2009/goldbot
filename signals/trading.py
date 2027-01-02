"""SIG-25/26/27: acting on a published signal.

"Take this trade" (SIG-25) re-checks the signal's levels against the
current price through the full risk engine and order path — the same
`risk.engine.evaluate_trade` + `MT5Client.order_send` sequence
`execution.pipeline._execute_signal` uses for a real auto-trade or a
manual one — then links the resulting `journal.Trade` back onto the
signal (SIG-27). Nothing here places an order the risk engine hasn't
approved at today's price, not just at publish time.

SIG-09 describes opening one broker position per target on a hedging
account (each with its own TP, the SL kept in sync across all of them),
falling back to a single position with partial closes on a netting
account. `MT5Client` (mt5/client.py) exposes no position-mode field in
any of its three implementations (real, mock, EA-bridge), and this
project's `journal.Trade` is already one row per position throughout —
adding hedging-mode, multi-position-per-signal management is a separate,
larger change that needs verification against a real hedging MT5
account, which isn't available here. Until that exists, every signal is
taken the netting way: one position sized to the signal's own
`suggested_volume` (not resized — the target lots were already split
against that exact number), with its TP set to the first pending
target's price. `signals.trade_management.manage_taken_signals` then
applies the rest of SIG-08 (partial closes and SL moves at each further
target) against that single real position, via `close_position`'s
partial-close support — the spec's own netting fallback, just without
the hedging-account alternative.
"""

from django.utils import timezone

from analysis.trade_impact import analyze_trade
from core.notifications import notify
from core.settings_store import get_setting
from journal.models import Trade
from marketdata.indicators import atr
from marketdata.models import CandleBar
from news.strategy_inputs import news_blackout_active
from news.symbols import canonical_symbol
from risk.audit import record_risk_check_result
from risk.context_builder import build_context as build_risk_context
from risk.engine import TradeRequest, evaluate_trade
from signals.models import Signal, SignalEvent


class TakeSignalError(Exception):
    """Carries a plain-English reason a signal couldn't be taken — shown
    to the user as-is (Command.result_detail), never swallowed.
    """


def copy_signal_text(signal: Signal) -> str:
    """SIG-26: the signal as one line of plain text, e.g.
    "BUY XAUUSD @ 3600.0 | SL 3590.0 | TP1 3605.0 | TP2 3610.0 | TP3 3620.0
    | Risk GREEN 1.5% | Conf 72%".
    """
    targets = " | ".join(
        f"TP{t.target_index} {t.price:g}" for t in signal.targets.order_by("target_index")
    )
    loss_pct = (signal.money or {}).get("loss_pct_of_balance")
    risk_part = f"Risk {signal.risk_status} {loss_pct:.1f}%" if loss_pct is not None else f"Risk {signal.risk_status}"
    conf_part = f"Conf {signal.confidence_pct:.0f}%" if signal.confidence_pct is not None else "Conf N/A"
    return (
        f"{signal.direction.upper()} {signal.symbol} @ {signal.entry_price:g} | SL {signal.sl_price:g}"
        f"{' | ' + targets if targets else ''} | {risk_part} | {conf_part}"
    )


def _recent_m15_candles(symbol: str, count: int = 20):
    rows = list(CandleBar.objects.filter(symbol=symbol, timeframe="M15").order_by("-time")[:count])
    rows.reverse()
    return rows


def take_signal_trade(mt5_client, signal: Signal, *, confirmed_amber: bool = False, now=None) -> Trade:
    """Raises TakeSignalError with a user-facing reason, or returns the
    opened Trade. Links it back onto `signal` and moves it to
    "entry_triggered" on success (SIG-27).
    """
    now = now or timezone.now()

    if signal.status != "active":
        raise TakeSignalError(f"This signal is {signal.get_status_display()}, not active.")
    if signal.risk_status == "RED":
        raise TakeSignalError("RED signals can't be taken.")
    if signal.risk_status == "AMBER" and not confirmed_amber:
        raise TakeSignalError("AMBER needs an extra confirmation.")

    targets = list(signal.targets.order_by("target_index"))
    if not targets:
        raise TakeSignalError("This signal has no targets.")

    tick = mt5_client.symbol_info_tick(signal.symbol)
    current_entry = tick.ask if signal.direction == "buy" else tick.bid

    atr_value = atr(_recent_m15_candles(signal.symbol), period=14)
    moved = abs(current_entry - signal.entry_price)
    price_moved = atr_value > 0 and moved > get_setting("sig_price_moved_atr_mult") * atr_value

    canonical = canonical_symbol(signal.symbol)
    blackout = news_blackout_active(canonical, now) if canonical else False

    # Re-check the levels still pass at today's price — always, not only
    # when price moved a lot: cheap insurance, and exactly what SIG-25
    # asks for when it has.
    result = analyze_trade(
        symbol=signal.symbol, direction=signal.direction, entry_price=current_entry,
        sl_price=signal.sl_price, tp_price=targets[0].price, volume=signal.suggested_volume,
        news_blackout_active=blackout, now=now,
    )
    if not result.available:
        raise TakeSignalError("Not enough cached account/market data to re-check this signal right now.")
    if result.verdict == "RED":
        raise TakeSignalError(f"No longer passes the risk engine: {result.verdict_reason}")

    volume = signal.suggested_volume
    account = mt5_client.account_info()
    risk_ctx = build_risk_context(
        mt5_client, signal.symbol, signal.direction, volume, current_entry, now=now,
        news_blackout_active=blackout,
    )
    trade_request = TradeRequest(
        symbol=signal.symbol, direction=signal.direction, volume=volume, entry_price=current_entry,
        sl_price=signal.sl_price, tp_price=targets[0].price, is_manual=True,
        is_live_account=not account.is_demo,
    )
    risk_result = evaluate_trade(trade_request, risk_ctx)
    record_risk_check_result(signal.symbol, risk_result)
    if not risk_result.passed:
        reasons = "; ".join(f"{r.rule_id}: {r.message}" for r in risk_result.rejections)
        raise TakeSignalError(f"Rejected by the risk engine — {reasons}")

    order_result = mt5_client.order_send(
        signal.symbol, signal.direction, volume, current_entry, signal.sl_price, targets[0].price,
        magic=get_setting("exec_magic_number"), comment="goldbot-signal",
    )
    if not order_result.success:
        raise TakeSignalError(f"Order failed: {order_result.message}")

    trade = Trade.objects.create(
        ticket=order_result.ticket, symbol=signal.symbol, direction=signal.direction, volume=volume,
        open_price=current_entry, sl=signal.sl_price, tp=targets[0].price,
        initial_sl_distance=abs(current_entry - signal.sl_price), opened_at=now, is_demo=account.is_demo,
        pa_context=signal.pa_context, account_login=account.login,
    )
    signal.trade = trade
    signal.status = "entry_triggered"
    signal.entry_triggered_at = now
    signal.current_sl = signal.sl_price
    signal.save(update_fields=["trade", "status", "entry_triggered_at", "current_sl"])
    SignalEvent.objects.create(
        signal=signal, event_type="entry_triggered",
        detail="Taken manually." + (" Price had moved since publish; re-checked." if price_moved else ""),
        price=current_entry,
    )
    if get_setting("sig_alert_entry_triggered"):
        notify(
            "trade_opened",
            f"{signal.direction.upper()} {signal.symbol} opened at {current_entry:.5g} (signal #{signal.pk}).",
            symbol=signal.symbol,
        )
    return trade
