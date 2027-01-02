"""FR-RISK-23 + FR-ANL-08's risk-rule half: runs the real risk engine
(risk/engine.py) against a candidate trade, from data already cached in
the database by run_bot — never a live MT5 call. This is what lets the
Trade page preview every rule's pass/fail before a trade is submitted,
while still honouring "only run_bot touches MT5" (architecture section 2).

This is necessarily an approximation of risk/context_builder.py's live
RiskContext:
- `open_positions` comes from journal.Trade (closed_at__isnull=True)
  rather than a live positions_get() call — run_bot keeps these in sync
  via execution/trade_management.py, so they should match in practice.
- `required_margin` is computed with the standard
  volume * contract_size * price / leverage formula (the same one
  mt5/mock_client.py's order_calc_margin() uses), from the leverage cached
  on AccountSnapshot, rather than a live order_calc_margin() call.
"""

from django.utils import timezone

from core.models import AccountRiskState, AccountSnapshot, Tick
from core.settings_store import get_setting
from journal.models import Trade
from journal.stats import (
    consecutive_losses,
    demo_trades_completed_count,
    get_or_create_daily_stats,
    last_closed_trade,
    last_loss_at,
    trades_opened_today_count,
)
from marketdata.indicators import atr
from marketdata.models import CandleBar, SymbolSpec
from news.symbols import canonical_symbol
from risk.context_builder import load_settings
from risk.engine import OpenPosition, RiskContext, TradeRequest, evaluate_trade


def _recent_candles(symbol: str, timeframe: str, period: int):
    rows = list(CandleBar.objects.filter(symbol=symbol, timeframe=timeframe).order_by("-time")[: period * 2])
    rows.reverse()
    return rows


def _trade_risk_usd(trade, spec) -> float:
    """Mirrors risk.context_builder._position_risk_usd, from a cached
    journal.Trade + SymbolSpec instead of a live MT5 position.
    """
    if spec is None or not spec.point or not trade.sl:
        return 0.0
    sl_points = abs(trade.open_price - trade.sl) / spec.point
    return sl_points * spec.tick_value * trade.volume


def build_cached_risk_context(symbol: str, direction: str, volume: float, *,
                               news_blackout_active: bool = False, now=None) -> RiskContext | None:
    """Returns None if there isn't enough cached data yet (e.g. run_bot
    hasn't written a SymbolSpec/AccountSnapshot/Tick row for this symbol).
    """
    now = now or timezone.now()

    snapshot = AccountSnapshot.objects.order_by("-updated_at").first()
    spec = SymbolSpec.objects.filter(symbol=symbol).first()
    tick = Tick.objects.filter(symbol=symbol).order_by("-created_at").first()
    if snapshot is None or spec is None or tick is None:
        return None

    spread_points = (tick.ask - tick.bid) / spec.point if spec.point else 0.0
    candles = _recent_candles(symbol, "M15", period=14)
    atr14 = atr(candles, period=14)
    price = tick.ask if direction == "buy" else tick.bid
    required_margin = (volume * spec.contract_size * price) / snapshot.leverage if snapshot.leverage else 0.0

    open_trades = list(Trade.objects.filter(closed_at__isnull=True))
    open_trade_specs = {s.symbol: s for s in SymbolSpec.objects.filter(symbol__in=[t.symbol for t in open_trades])}
    open_positions = [
        OpenPosition(
            symbol=t.symbol, direction=t.direction, volume=t.volume,
            risk_usd=_trade_risk_usd(t, open_trade_specs.get(t.symbol)),
        )
        for t in open_trades
    ]

    # Screenshot-fixes round item 1: same per-account risk state the live
    # path (risk/context_builder.py) now uses, read here from the cached
    # snapshot's own account_login instead of a fresh MT5 call.
    risk_state = (
        AccountRiskState.objects.filter(account_login=snapshot.account_login).first()
        if snapshot.account_login is not None else None
    )
    # Kept purely for the data-purge mock/real record (FR-SET purge item
    # 1) — see risk/limit_monitor.py's identical call for why.
    get_or_create_daily_stats(snapshot.balance, is_mock=snapshot.is_mock)
    last_closed = last_closed_trade(symbol)

    return RiskContext(
        now=now,
        balance=snapshot.balance,
        equity=snapshot.equity,
        peak_equity=risk_state.peak_equity if risk_state else snapshot.peak_equity,
        margin_used=snapshot.margin_used,
        margin_free=snapshot.margin_free,
        required_margin=required_margin,
        point=spec.point,
        tick_value=spec.tick_value,
        trade_stops_level_points=spec.trade_stops_level,
        spread_points=spread_points,
        atr14=atr14,
        open_positions=open_positions,
        today_start_balance=risk_state.daily_start_balance if risk_state else snapshot.balance,
        week_start_balance=risk_state.weekly_start_balance if risk_state else snapshot.balance,
        consecutive_losses=consecutive_losses(snapshot.account_login),
        last_loss_at=last_loss_at(account_login=snapshot.account_login),
        last_loss_at_for_symbol=last_loss_at(symbol, account_login=snapshot.account_login),
        last_closed_trade_volume_for_symbol=last_closed.volume if last_closed else None,
        last_closed_trade_was_loss_for_symbol=last_closed.is_loss if last_closed else False,
        demo_trades_completed=demo_trades_completed_count(),
        trades_opened_today=trades_opened_today_count(account_login=snapshot.account_login),
        live_trading_enabled=get_setting("live_trading_enabled"),
        news_blackout_active=news_blackout_active,
        kill_switch_locked=bool(risk_state and risk_state.kill_switch_locked),
        is_24_7=canonical_symbol(symbol) == "BTCUSD",
        settings=load_settings(symbol),
    )


def preview_risk_check(symbol: str, direction: str, volume: float, entry_price: float,
                        sl_price: float, tp_price: float, *,
                        news_blackout_active: bool = False, now=None):
    """Returns a RiskCheckResult, or None if not enough cached data exists
    yet to build a preview (shown as "not available yet" in the UI).
    """
    ctx = build_cached_risk_context(symbol, direction, volume, news_blackout_active=news_blackout_active, now=now)
    if ctx is None:
        return None

    request = TradeRequest(
        symbol=symbol, direction=direction, volume=volume, entry_price=entry_price,
        sl_price=sl_price, tp_price=tp_price, is_manual=True,
    )
    return evaluate_trade(request, ctx)
