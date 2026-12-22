"""Builds a StrategyContext from real system state: cached candles, a live
tick, and settings. Like risk/context_builder.py, this is the only place in
the strategy app that touches MT5 or the database.
"""

from django.utils import timezone

from core.settings_store import get_setting
from marketdata.models import CandleBar
from strategy.context import StrategyContext

_SETTING_KEYS = [
    "session_start", "session_end", "max_run_minutes",
    "adx_min", "atr_percentile_min", "atr_percentile_max",
    "pullback_atr_mult", "rsi_overbought", "rsi_oversold",
    "sl_swing_buffer_atr_mult", "sl_min_atr_mult", "sl_max_atr_mult", "sl_fallback_atr_mult",
    "tp_reward_mult", "tp_min_r", "news_confidence_min_pct", "sltp_mode",
]


def _load_strategy_settings() -> dict:
    settings = {key: get_setting(f"strategy_{key}") for key in _SETTING_KEYS}
    settings["spread_max_points"] = get_setting("risk_spread_max_points")  # FR-STRAT-07/FR-RISK-14 share one limit
    settings["reward_risk_min"] = get_setting("risk_reward_min")  # FR-STRAT-10 clamps against FR-RISK-06 too
    return settings


def _recent_candles(symbol: str, timeframe: str, count: int):
    rows = list(CandleBar.objects.filter(symbol=symbol, timeframe=timeframe).order_by("-time")[:count])
    rows.reverse()
    return rows


def build_context(
    mt5_client, symbol: str, *,
    news_blackout_active: bool = False,
    news_bias: str | None = None,
    news_confidence_pct: float | None = None,
    ai_suggested_sl: float | None = None,
    ai_suggested_tp: float | None = None,
    now=None,
) -> StrategyContext:
    now = now or timezone.localtime()

    symbol_info = next((s for s in mt5_client.symbols_get() if s.name == symbol), None)
    if symbol_info is None:
        raise ValueError(f"Unknown symbol {symbol!r}")
    tick = mt5_client.symbol_info_tick(symbol)
    spread_points = (tick.ask - tick.bid) / symbol_info.point if symbol_info.point else 0.0

    return StrategyContext(
        symbol=symbol,
        now=now,
        bid=tick.bid,
        ask=tick.ask,
        spread_points=spread_points,
        point=symbol_info.point,
        h1_candles=_recent_candles(symbol, "H1", 250),
        m15_candles=_recent_candles(symbol, "M15", 150),
        m5_candles=_recent_candles(symbol, "M5", 10),
        news_blackout_active=news_blackout_active,
        news_bias=news_bias,
        news_confidence_pct=news_confidence_pct,
        ai_suggested_sl=ai_suggested_sl,
        ai_suggested_tp=ai_suggested_tp,
        settings=_load_strategy_settings(),
    )
