"""Builds a StrategyContext from real system state: cached candles, a live
tick, and settings. Like risk/context_builder.py, this is the only place in
the strategy app that touches MT5 or the database.
"""

import math

from django.utils import timezone

from core.models import InstrumentSettings
from core.settings_store import get_setting
from marketdata.indicators import atr
from marketdata.models import CandleBar, SymbolSpec
from news.symbols import canonical_symbol
from priceaction import rules as pa_rules
from priceaction.models import PriceActionSnapshot
from strategy.context import StrategyContext

_SETTING_KEYS = [
    "session_start", "session_end", "max_run_minutes", "ignore_session_window",
    "adx_min", "atr_percentile_min", "atr_percentile_max",
    "pullback_atr_mult", "rsi_overbought", "rsi_oversold",
    "sl_swing_buffer_atr_mult", "sl_min_atr_mult", "sl_max_atr_mult", "sl_fallback_atr_mult",
    "tp_reward_mult", "tp_min_r", "news_confidence_min_pct", "sltp_mode",
    "python_only", "pa_filter_strong_day", "pa_filter_reversal_day",
    "pa_filter_sluggish_day", "pa_filter_choppy_day", "pa_strong_day_min_conf",
    "allow_btc_weekend_trading",
    "jpy_intervention_atr_mult", "jpy_intervention_pause_hours",
    "recent_momentum_check_enabled", "recent_momentum_atr_mult",
]


def load_strategy_settings(symbol: str | None = None) -> dict:
    """`symbol` (a broker symbol, e.g. "XAUUSDm") applies that instrument's
    own InstrumentSettings overrides on top of the global settings below —
    omit it for a purely global view (the Overview page's session badge,
    the offline backtest). Only ever narrows: a per-symbol session window
    stays inside the global one, and a per-symbol spread cap can only be
    tighter than whatever risk_spread_max_points already says for this
    symbol, never looser.
    """
    settings = {key: get_setting(f"strategy_{key}") for key in _SETTING_KEYS}
    settings["spread_max_points"] = dict(get_setting("risk_spread_max_points"))  # FR-STRAT-07/FR-RISK-14 share one limit
    settings["reward_risk_min"] = get_setting("risk_reward_min")  # FR-STRAT-10 clamps against FR-RISK-06 too

    if symbol:
        canonical = canonical_symbol(symbol)
        if canonical:
            instrument = InstrumentSettings.for_symbol(canonical)
            settings["session_start"], settings["session_end"] = instrument.effective_session_window(
                settings["session_start"], settings["session_end"],
            )
            settings["spread_max_points"][symbol] = instrument.effective_max_spread_points(
                settings["spread_max_points"].get(symbol),
            )
    return settings


def _recent_candles(symbol: str, timeframe: str, count: int):
    rows = list(CandleBar.objects.filter(symbol=symbol, timeframe=timeframe).order_by("-time")[:count])
    rows.reverse()
    return rows


def momentum_threshold_preview(symbol: str) -> dict | None:
    """The current M5 ATR and this symbol's price-unit equivalent of the
    "Recent momentum threshold" setting, for display next to that setting
    on the Settings page (UI-only — no strategy decision reads this).
    Returns None if there's not yet enough cached M5 history.
    """
    candles = _recent_candles(symbol, "M5", 15)
    if len(candles) < 15:
        return None
    atr_m5 = atr(candles, period=14)
    if atr_m5 <= 0:
        return None
    mult = get_setting("strategy_recent_momentum_atr_mult")
    spec = SymbolSpec.objects.filter(symbol=symbol).first()
    digits = max(0, -math.floor(math.log10(spec.point))) if spec and spec.point > 0 else 2
    return {
        "symbol": symbol,
        "atr_m5": atr_m5,
        "threshold_price": mult * atr_m5,
        "mult": mult,
        "digits": digits,
    }


def load_pa_summary(symbol: str, now) -> dict | None:
    """The stored Phase-12 summary (PA-09..11), or None if there is none
    yet or it's gone stale — every PA rule then simply doesn't apply, and
    behaviour is exactly as before Phase 13.
    """
    canonical = canonical_symbol(symbol)
    if canonical is None:
        return None
    snap = PriceActionSnapshot.objects.filter(symbol=symbol).first()
    if snap is None:
        return None
    age = (now - snap.computed_at).total_seconds()
    if age > pa_rules.SNAPSHOT_MAX_AGE_SECONDS:
        return None
    return snap.summary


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
    settings = load_strategy_settings(symbol)
    python_only = bool(settings.get("python_only"))

    return StrategyContext(
        symbol=symbol,
        now=now,
        bid=tick.bid,
        ask=tick.ask,
        spread_points=spread_points,
        point=symbol_info.point,
        h1_candles=_recent_candles(symbol, "H1", 250),
        m15_candles=_recent_candles(symbol, "M15", 150),
        # Screenshot-fixes round item 7: 10 M5 candles can never satisfy
        # atr()'s own period+1=15 minimum — check_strat_recent_momentum
        # reported "Not enough ATR history" unconditionally regardless of
        # how much M5 history was actually backfilled. 20 leaves headroom.
        m5_candles=_recent_candles(symbol, "M5", 20),
        news_blackout_active=news_blackout_active,
        news_bias=None if python_only else news_bias,
        news_confidence_pct=None if python_only else news_confidence_pct,
        ai_suggested_sl=None if python_only else ai_suggested_sl,
        ai_suggested_tp=None if python_only else ai_suggested_tp,
        pa=load_pa_summary(symbol, now),
        python_only=python_only,
        settings=settings,
    )
