"""Builds a RiskContext from the real system state: MT5 account/symbol/tick
data, cached candles, journal stats and settings. This is the only place in
the risk app that touches the database or an MT5Client — risk/engine.py
itself stays a pure function of (TradeRequest, RiskContext).
"""

from django.utils import timezone

from core.models import AccountRiskState, InstrumentSettings
from core.settings_store import get_setting
from journal.stats import (
    consecutive_losses,
    demo_trades_completed_count,
    get_or_create_daily_stats,
    last_closed_trade,
    last_loss_at,
    trades_opened_today_count,
)
from marketdata.indicators import atr
from marketdata.models import CandleBar
from mt5.mock_client import MockMT5Client
from news.symbols import canonical_symbol
from risk.engine import OpenPosition, RiskContext, risk_budget_usd

_SETTING_KEYS = [
    "max_risk_pct", "max_risk_abs_usd", "reward_min", "daily_loss_pct",
    "weekly_loss_pct", "drawdown_pct", "losing_streak_count",
    "losing_streak_cooldown_minutes", "revenge_cooldown_minutes",
    "max_positions_per_symbol", "max_positions_total", "margin_level_min_pct",
    "margin_usage_max_pct", "spread_max_points", "balance_floor_usd",
    "ai_confidence_min_pct", "min_demo_trades_for_live", "max_trades_per_day",
    "sl_atr_min_mult", "sl_atr_max_mult", "global_open_risk_pct",
]


def load_settings(symbol: str | None = None) -> dict:
    """`symbol` (a broker symbol, e.g. "XAUUSDm") applies that instrument's
    own InstrumentSettings overrides — max_risk_pct and spread_max_points —
    on top of the global settings below, so the risk engine's own checks
    (FR-RISK-03's per-trade cap, FR-RISK-14's spread limit) see the same
    tighter-of-the-two numbers that the strategy layer's
    load_strategy_settings(symbol) and sizing's risk_budget_usd_for_symbol
    already use. Omit it for a purely global view. Only ever narrows: both
    overrides are already clamped to their own global ceiling/floor by
    InstrumentSettings' own effective_* methods.
    """
    settings = {key: get_setting(f"risk_{key}") for key in _SETTING_KEYS}
    if symbol:
        canonical = canonical_symbol(symbol)
        if canonical:
            instrument = InstrumentSettings.for_symbol(canonical)
            settings["max_risk_pct"] = instrument.effective_max_risk_pct()
            settings["spread_max_points"] = dict(settings["spread_max_points"])
            settings["spread_max_points"][symbol] = instrument.effective_max_spread_points(
                settings["spread_max_points"].get(symbol),
            )
    return settings


def risk_budget_usd_for_symbol(balance: float, symbol: str) -> float:
    """risk_budget_usd(), additionally capped by this symbol's own
    InstrumentSettings.max_risk_pct override when one is set (e.g.
    BTC/USD's default 1% — multi-instrument addon) — this can only lower
    the budget, never raise it above the global cap.
    """
    return risk_budget_usd(balance, load_settings(symbol))


def _position_risk_usd(position, spec) -> float:
    """$ that would be lost if `position`'s own SL is hit (multi-instrument
    addon's global open-risk cap) — 0.0 for a position with no SL or
    whose symbol's spec isn't available, same as "no stop to compute risk
    from" elsewhere in this module.
    """
    if spec is None or not spec.point or not position.sl:
        return 0.0
    sl_points = abs(position.open_price - position.sl) / spec.point
    return sl_points * spec.tick_value * position.volume


def _recent_candles(symbol: str, timeframe: str, period: int):
    rows = list(CandleBar.objects.filter(symbol=symbol, timeframe=timeframe).order_by("-time")[: period * 2])
    rows.reverse()
    return rows


def build_context(
    mt5_client,
    symbol: str,
    direction: str,
    volume: float,
    entry_price: float,
    *,
    is_live_account: bool = False,
    news_blackout_active: bool = False,
    atr_timeframe: str = "M15",
    now=None,
) -> RiskContext:
    now = now or timezone.now()

    account = mt5_client.account_info()
    all_symbols = mt5_client.symbols_get()
    symbol_specs = {s.name: s for s in all_symbols}
    symbol_info = symbol_specs.get(symbol)
    if symbol_info is None:
        raise ValueError(f"Unknown symbol {symbol!r}")
    tick = mt5_client.symbol_info_tick(symbol)
    spread_points = (tick.ask - tick.bid) / symbol_info.point if symbol_info.point else 0.0

    candles = _recent_candles(symbol, atr_timeframe, period=14)
    atr14 = atr(candles, period=14)

    required_margin = mt5_client.order_calc_margin(symbol, direction, volume, entry_price)
    open_positions = [
        OpenPosition(
            symbol=p.symbol, direction=p.direction, volume=p.volume,
            risk_usd=_position_risk_usd(p, symbol_specs.get(p.symbol)),
        )
        for p in mt5_client.positions_get()
    ]

    # Screenshot-fixes round item 1: peak equity, the daily/weekly
    # starting balance and the kill-switch lock are all per-login now
    # (AccountRiskState) — never carried over from a different MT5
    # account that happened to connect before this one.
    risk_state = AccountRiskState.sync(account.login, balance=account.balance, equity=account.equity, now=now)
    # Kept purely for the data-purge mock/real record (FR-SET purge item
    # 1) — see risk/limit_monitor.py's identical call for why.
    get_or_create_daily_stats(account.balance, is_mock=type(mt5_client) is MockMT5Client)
    last_closed = last_closed_trade(symbol)

    return RiskContext(
        now=now,
        balance=account.balance,
        equity=account.equity,
        peak_equity=risk_state.peak_equity,
        margin_used=account.margin,
        margin_free=account.margin_free,
        required_margin=required_margin,
        point=symbol_info.point,
        tick_value=symbol_info.tick_value,
        trade_stops_level_points=symbol_info.trade_stops_level,
        spread_points=spread_points,
        atr14=atr14,
        open_positions=open_positions,
        today_start_balance=risk_state.daily_start_balance,
        week_start_balance=risk_state.weekly_start_balance,
        consecutive_losses=consecutive_losses(account.login),
        last_loss_at=last_loss_at(account_login=account.login),
        last_loss_at_for_symbol=last_loss_at(symbol, account_login=account.login),
        last_closed_trade_volume_for_symbol=last_closed.volume if last_closed else None,
        last_closed_trade_was_loss_for_symbol=last_closed.is_loss if last_closed else False,
        demo_trades_completed=demo_trades_completed_count(),
        trades_opened_today=trades_opened_today_count(account_login=account.login),
        live_trading_enabled=get_setting("live_trading_enabled"),
        news_blackout_active=news_blackout_active,
        kill_switch_locked=risk_state.kill_switch_locked,
        is_24_7=canonical_symbol(symbol) == "BTCUSD",
        settings=load_settings(symbol),
    )
