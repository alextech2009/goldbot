"""The strategy layer (FR-STRAT): decides whether a new trade should be
considered at all, and in which direction, before the risk engine (a
completely separate, stricter gate) ever sees it.

Unlike the risk engine, these layers are sequential, not independent: the
entry trigger only makes sense once a trend direction has been agreed on,
so evaluate_signal() stops at the first failing layer rather than running
every check regardless. FR-STRAT's intro still requires every decision —
trade or no-trade — to carry its reason, which is what SignalResult.reason
is for.

FR-STRAT-02 (news blackout) and FR-STRAT-05 (news/AI agreement) are fed real
data as of Phase 5, via execution/pipeline.py (see news.strategy_inputs and
ai.models.TradePlan) — this module itself stays decoupled from news/ai and
just reads whatever StrategyContext was given (news_blackout_active/
news_bias default to False/None, which still auto-passes for a symbol with
no AI opinion yet).

FR-STRAT-07 (spread) and FR-STRAT-08 (correlation guard) are also enforced
by the risk engine (FR-RISK-14, FR-RISK-12) — the spread filter is repeated
here too since it's cheap and failing fast saves bothering the risk engine,
but the correlation guard isn't duplicated: FR-RISK-12 already blocks it as
the final, authoritative gate.
"""

from dataclasses import dataclass
from datetime import UTC, timedelta

from core.formatting import ordinal
from marketdata.indicators import adx, atr, atr_series, ema, percentile_rank, rsi
from news.symbols import canonical_symbol
from strategy.pa_filters import apply_sluggish_cap, build_pa_context, check_direction_filters
from strategy.sltp import resolve_sl_tp


@dataclass
class SignalResult:
    symbol: str
    direction: str | None  # "buy", "sell", or None for no trade
    reason: str
    entry_price: float | None = None
    sl_price: float | None = None
    tp_price: float | None = None
    pa_context: dict | None = None  # PA-13: day type/hour/energy/patterns/python-only at decision time
    candidate_direction: str | None = None  # trend-agreed direction, even when a later check blocked the trade

    @property
    def took_trade(self) -> bool:
        return self.direction is not None and self.sl_price is not None


def _session_window_for_today(now, settings):
    start_h, start_m = (int(p) for p in settings.get("session_start", "14:00").split(":"))
    end_h, end_m = (int(p) for p in settings.get("session_end", "18:00").split(":"))
    max_run_minutes = settings.get("max_run_minutes", 60)

    window_start = now.replace(hour=start_h, minute=start_m, second=0, microsecond=0)
    window_end = now.replace(hour=end_h, minute=end_m, second=0, microsecond=0)
    max_run_until = window_start + timedelta(minutes=max_run_minutes) if max_run_minutes else window_end
    return window_start, window_end, min(max_run_until, window_end)


def _market_closed_for_the_weekend(utc_now) -> bool:
    """Real forex/gold weekend hours, evaluated in UTC — the standard
    reference for forex sessions (matches risk.engine.check_risk_16's own
    convention): closed all day Saturday, closed from Friday 21:00 UTC,
    and still closed until Sunday 21:00 UTC.
    """
    weekday = utc_now.weekday()  # Monday=0 ... Sunday=6
    if weekday == 5:
        return True
    if weekday == 4 and utc_now.hour >= 21:
        return True
    return weekday == 6 and utc_now.hour < 21


def check_strat_00_market_hours(ctx):
    """Real market-open detection, ahead of the session-window's
    time-of-day filter, which has no day-of-week awareness at all on its
    own. BTC/USD trades 24/7 (with an optional weekend toggle, since it's
    one of the few symbols that genuinely never closes); every other
    symbol is treated as closed for the weekend the same way real
    forex/gold markets are, regardless of the configured session window.
    """
    if ctx.settings.get("ignore_session_window"):
        return True, "Session window override is on — trading at any time.", {}

    if canonical_symbol(ctx.symbol) == "BTCUSD" and ctx.settings.get("allow_btc_weekend_trading", True):
        return True, "BTC/USD trades 24/7.", {}

    utc_now = ctx.now.astimezone(UTC)
    if _market_closed_for_the_weekend(utc_now):
        return False, "The market is closed for the weekend.", {}
    return True, "Market is open.", {}


def _h1_trend_direction(h1_candles):
    """The H1-only half of check_strat_04_trend_agreement's EMA50/EMA200
    trend read (that check also requires M15 agreement; this one doesn't
    need it), factored out so the JPY intervention check below — and
    execution's news-exit logic — can reuse it without its own copy.
    """
    h1_ema50 = ema(h1_candles, 50)
    h1_ema200 = ema(h1_candles, 200)
    if h1_ema50 is None or h1_ema200 is None:
        return None
    h1_close = h1_candles[-1].close
    if h1_ema50 > h1_ema200 and h1_close > h1_ema50:
        return "buy"
    if h1_ema50 < h1_ema200 and h1_close < h1_ema50:
        return "sell"
    return None


def detect_jpy_intervention_move(h1_candles, m15_candles, settings):
    """STRAT-JPY-01 (a new, narrowly-scoped rule — not in the canonical
    FR-STRAT list, the same reasoning as risk.engine's RISK-MULTI-01):
    USD/JPY snapping more than `jpy_intervention_atr_mult` x ATR(H1)
    against the prevailing H1 trend inside a single M15 bar (15 minutes)
    is the BoJ-style intervention-risk signal this addon asked for.

    Scans the last `jpy_intervention_pause_hours` worth of M15 bars
    rather than storing a "paused until" timestamp anywhere — once the
    spike bar rolls out of that rolling window, the pause lifts on its
    own, with no separate expiry job needed. Returns the triggering
    candle, or None.
    """
    trend = _h1_trend_direction(h1_candles)
    if trend is None:
        return None
    atr_h1 = atr(h1_candles, period=14)
    if atr_h1 <= 0:
        return None
    atr_mult = settings.get("jpy_intervention_atr_mult", 2.0)
    pause_hours = settings.get("jpy_intervention_pause_hours", 2.0)
    bars_in_window = max(1, int(pause_hours * 4))  # 4 M15 bars per hour
    for candle in m15_candles[-bars_in_window:]:
        move = candle.close - candle.open
        against_trend = (trend == "buy" and move < 0) or (trend == "sell" and move > 0)
        if against_trend and abs(move) > atr_mult * atr_h1:
            return candle
    return None


def check_strat_jpy_intervention_pause(ctx):
    """STRAT-JPY-01: pause new USD/JPY trades for a while after a
    BoJ-style intervention spike (see detect_jpy_intervention_move).
    Every other symbol auto-passes.
    """
    if canonical_symbol(ctx.symbol) != "USDJPY":
        return True, "Not USD/JPY — the intervention pause doesn't apply.", {}
    if detect_jpy_intervention_move(ctx.h1_candles, ctx.m15_candles, ctx.settings) is not None:
        return False, "USD/JPY moved sharply against the trend — pausing new trades for intervention risk.", {}
    return True, "No intervention-risk spike detected.", {}


def check_strat_01_session_filter(ctx):
    """FR-STRAT-01: only consider new trades inside the session window, and
    only within its first `max_run_minutes` — unless the Overview page's
    session-window override is on, for testing/demoing outside normal
    hours without having to change the configured start/end times.
    """
    if ctx.settings.get("ignore_session_window"):
        return True, "Session window override is on — trading at any time.", {}
    window_start, window_end, max_run_until = _session_window_for_today(ctx.now, ctx.settings)
    if not (window_start <= ctx.now < window_end):
        return False, "Outside the configured trading session window.", {}
    if ctx.now >= max_run_until:
        return False, "Past the session's max run time — managing open trades only.", {}
    return True, "Within the session window.", {}


def check_strat_02_news_blackout(ctx):
    """FR-STRAT-02: no new trades near a high-impact news event. Always
    passes until the news feed lands in Phase 5.
    """
    if ctx.news_blackout_active:
        return False, "High-impact news blackout window is active.", {}
    return True, "No news blackout in effect.", {}


def check_strat_03_regime_filter(ctx):
    """FR-STRAT-03: skip choppy markets — require trend strength (ADX) and
    a non-extreme ATR relative to its own recent history.
    """
    adx_value = adx(ctx.m15_candles, period=14)
    adx_min = ctx.settings.get("adx_min", 20.0)
    if adx_value < adx_min:
        return (
            False, f"ADX {adx_value:.1f} is below the {adx_min:.0f} trend-strength minimum.",
            {"adx": adx_value, "adx_min": adx_min},
        )

    series = atr_series(ctx.m15_candles, period=14)
    if not series:
        return False, "Not enough M15 history to assess the ATR regime.", {}
    recent = series[-100:]
    current_atr = recent[-1]
    pct = percentile_rank(recent, current_atr)
    lo = ctx.settings.get("atr_percentile_min", 20.0)
    hi = ctx.settings.get("atr_percentile_max", 90.0)
    if not (lo <= pct <= hi):
        reason = (
            f"ATR is at the {ordinal(round(pct))} percentile of its last 100 bars, "
            f"outside {lo:.0f}-{hi:.0f}%."
        )
        return (
            False, reason,
            {"adx": adx_value, "atr_percentile": pct, "atr_percentile_min": lo, "atr_percentile_max": hi},
        )

    return True, "Market regime OK.", {"adx": adx_value, "atr_percentile": pct}


def check_strat_04_trend_agreement(ctx):
    """FR-STRAT-04: H1 and M15 trend must agree."""
    h1_ema50 = ema(ctx.h1_candles, 50)
    h1_ema200 = ema(ctx.h1_candles, 200)
    m15_ema20 = ema(ctx.m15_candles, 20)
    m15_ema50 = ema(ctx.m15_candles, 50)
    if None in (h1_ema50, h1_ema200, m15_ema20, m15_ema50):
        return False, "Not enough candle history to determine trend.", {}

    h1_close = ctx.h1_candles[-1].close
    if h1_ema50 > h1_ema200 and h1_close > h1_ema50:
        h1_direction = "buy"
    elif h1_ema50 < h1_ema200 and h1_close < h1_ema50:
        h1_direction = "sell"
    else:
        h1_direction = None

    if m15_ema20 > m15_ema50:
        m15_direction = "buy"
    elif m15_ema20 < m15_ema50:
        m15_direction = "sell"
    else:
        m15_direction = None

    if h1_direction is None or h1_direction != m15_direction:
        return False, "H1 and M15 trend don't agree.", {}
    return True, f"H1 and M15 trend agree: {h1_direction}.", {"direction": h1_direction}


def pick_best_direction(ctx) -> str | None:
    """Screenshot-fixes round item 10 ("Best side right now"): a side is
    only ever picked when something real backs it — AI's own
    freshness-checked bias first, else H1/M15 trend agreement, else None
    (no clear side). Never a coin flip. The same logic signals.card's
    always-show card already used privately; factored out here so
    execution.pipeline.generate_manual_signal (a live-MT5-data
    StrategyContext, not the card's cached one) can reuse it too.
    """
    if ctx.news_bias in ("buy", "sell"):
        return ctx.news_bias
    passed, _reason, data = check_strat_04_trend_agreement(ctx)
    return data["direction"] if passed else None


def _trend_agreement_for_direction(ctx, direction: str):
    """The same H1/M15 EMA read as check_strat_04_trend_agreement, but
    checked against an explicit `direction` rather than letting the trend
    pick one — needed to preview/explain a *specific* side (the opposite
    side, or whichever side a manual trade tried) without touching that
    function's own return shape, which the real automated path still
    relies on untouched.
    """
    h1_ema50 = ema(ctx.h1_candles, 50)
    h1_ema200 = ema(ctx.h1_candles, 200)
    m15_ema20 = ema(ctx.m15_candles, 20)
    m15_ema50 = ema(ctx.m15_candles, 50)
    if None in (h1_ema50, h1_ema200, m15_ema20, m15_ema50):
        return False, "Not enough candle history to determine trend.", {}

    h1_close = ctx.h1_candles[-1].close
    if h1_ema50 > h1_ema200 and h1_close > h1_ema50:
        h1_direction = "buy"
    elif h1_ema50 < h1_ema200 and h1_close < h1_ema50:
        h1_direction = "sell"
    else:
        h1_direction = None

    if m15_ema20 > m15_ema50:
        m15_direction = "buy"
    elif m15_ema20 < m15_ema50:
        m15_direction = "sell"
    else:
        m15_direction = None

    data = {"h1_direction": h1_direction, "m15_direction": m15_direction}
    if h1_direction is None or h1_direction != m15_direction:
        return False, "H1 and M15 trend don't agree.", data
    if h1_direction != direction:
        return False, f"H1 and M15 trend agree on {h1_direction}, not {direction}.", data
    return True, f"H1 and M15 trend agree: {h1_direction}.", data


def check_strat_recent_momentum(ctx, direction):
    """Optional, off by default (`recent_momentum_check_enabled`): catches a
    sharp move in the last 10 minutes (the last two M5 candles) against the
    direction H1/M15 trend agreement just picked, which that slower check
    can't see yet — a sudden reversal mid-candle won't show up in H1/M15
    until their own candles close. Never loosens anything H1/M15 already
    decided; it can only add a reason to skip, never to take, a trade.
    """
    if not ctx.settings.get("recent_momentum_check_enabled", False):
        return True, "Recent momentum check is off.", {}

    if len(ctx.m5_candles) < 3:
        return False, "Not enough M5 history for the recent momentum check.", {}

    atr_m5 = atr(ctx.m5_candles, period=14)
    if atr_m5 <= 0:
        return True, "Not enough ATR history for the recent momentum check — skipped.", {}

    recent_move = ctx.m5_candles[-1].close - ctx.m5_candles[-3].close
    threshold = ctx.settings.get("recent_momentum_atr_mult", 0.5) * atr_m5
    data = {"recent_move": recent_move, "threshold": threshold, "atr_m5": atr_m5}

    if direction == "buy" and recent_move < -threshold:
        return False, "The last 10 minutes moved sharply against this buy.", data
    if direction == "sell" and recent_move > threshold:
        return False, "The last 10 minutes moved sharply against this sell.", data
    return True, "Recent 10-minute momentum doesn't contradict the trend.", data


def check_strat_05_news_agreement(ctx, direction):
    """FR-STRAT-05: news/AI bias must agree with the trend, with enough
    confidence. Auto-passes if there's no AI trade plan yet for this symbol.
    """
    if ctx.news_bias is None:
        return True, "No AI opinion yet for this symbol — skipped.", {}
    if ctx.news_bias != direction:
        return False, "News/AI bias disagrees with the trend.", {}
    min_confidence = ctx.settings.get("news_confidence_min_pct", 60.0)
    confidence = ctx.news_confidence_pct or 0.0
    if confidence < min_confidence:
        return (
            False, f"News/AI confidence {confidence:.0f}% is below the {min_confidence:.0f}% minimum.",
            {"confidence_pct": confidence, "min_confidence_pct": min_confidence},
        )
    return True, "News/AI agrees with the trend.", {"confidence_pct": confidence, "min_confidence_pct": min_confidence}


def check_strat_06_entry_trigger(ctx, direction):
    """FR-STRAT-06: enter on a pullback to the M15 EMA20 confirmed by the
    next M5 candle closing back in the trend direction, with RSI not at an
    extreme. Evaluated against the latest M15/M5 candles rather than a full
    multi-candle pullback state machine — a reasonable, documented
    simplification for this phase.
    """
    m15_ema20 = ema(ctx.m15_candles, 20)
    atr_m15 = atr(ctx.m15_candles, period=14)
    if m15_ema20 is None or atr_m15 <= 0:
        return False, "Not enough M15 history for the entry trigger.", {}

    # screenshot-fixes round item 4: the pullback level itself, so a
    # caller (the signal card's "Limit price" pre-fill) always has it
    # regardless of which branch below this check actually returns from.
    data = {"m15_ema20": m15_ema20}

    rsi_m15 = rsi(ctx.m15_candles, period=14)
    overbought = ctx.settings.get("rsi_overbought", 75.0)
    oversold = ctx.settings.get("rsi_oversold", 25.0)
    if direction == "buy" and rsi_m15 > overbought:
        return False, f"RSI {rsi_m15:.0f} is overbought.", {**data, "rsi": rsi_m15, "rsi_limit": overbought}
    if direction == "sell" and rsi_m15 < oversold:
        return False, f"RSI {rsi_m15:.0f} is oversold.", {**data, "rsi": rsi_m15, "rsi_limit": oversold}

    last_m15 = ctx.m15_candles[-1]
    touch_distance = ctx.settings.get("pullback_atr_mult", 0.3) * atr_m15
    distance = abs(last_m15.close - m15_ema20)
    if distance > touch_distance:
        return (
            False, "Price hasn't pulled back to the M15 EMA20 yet.",
            {**data, "distance": distance, "touch_distance": touch_distance},
        )

    if not ctx.m5_candles:
        return False, "Not enough M5 history to confirm the entry candle.", data
    last_m5 = ctx.m5_candles[-1]
    closed_back_in_direction = (last_m5.close > last_m5.open) if direction == "buy" else (last_m5.close < last_m5.open)
    if not closed_back_in_direction:
        return False, "The latest M5 candle hasn't closed back in the trend direction yet.", data

    return True, "Pullback entry trigger confirmed.", data


def check_strat_07_spread_filter(ctx):
    """FR-STRAT-07: no entry if the spread is above the per-symbol maximum."""
    max_points = ctx.settings.get("spread_max_points", {}).get(ctx.symbol)
    if max_points is not None and ctx.spread_points > max_points:
        return (
            False, f"Spread {ctx.spread_points:.0f} points exceeds the {max_points}-point limit.",
            {"spread_points": ctx.spread_points, "max_points": max_points},
        )
    return True, "Spread within limit.", {"spread_points": ctx.spread_points, "max_points": max_points}


@dataclass
class CheckResult:
    """One line of "why," for explanation/scoring use only — never part of
    the real gating path, which keeps short-circuiting exactly as before.
    """

    rule_id: str
    label: str
    passed: bool
    reason: str
    data: dict


def evaluate_direction_verbose(ctx, direction: str) -> list[CheckResult]:
    """Runs every strategy check for an explicit `direction`, without
    stopping at the first failure — for "why wasn't this published,"
    "check both sides," the Trader-checklist score, and near-miss
    detection. Never used to decide whether to actually place a trade;
    `evaluate_signal` (the real, short-circuiting gate) is untouched.
    """
    # Screenshot-fixes round item 5: only show checks relevant to this
    # symbol. STRAT-JPY always auto-passes for every symbol but USD/JPY —
    # showing that "not applicable" row for every other symbol was just
    # noise, so it's left out entirely here rather than shown passing.
    is_247_symbol = canonical_symbol(ctx.symbol) == "BTCUSD"
    market_hours_label = "24/7 market" if is_247_symbol else "Market hours"
    market_hours_passed, market_hours_reason, market_hours_data = check_strat_00_market_hours(ctx)
    session_passed, session_reason, session_data = check_strat_01_session_filter(ctx)

    results = [
        CheckResult("STRAT-00", market_hours_label, market_hours_passed, market_hours_reason, market_hours_data),
    ]
    if canonical_symbol(ctx.symbol) == "USDJPY":
        results.append(CheckResult("STRAT-JPY", "Intervention-risk pause", *check_strat_jpy_intervention_pause(ctx)))
    # Same "session window override is on" sentence from both checks —
    # show it once, under "Trading session," not twice.
    if not (market_hours_reason == session_reason and market_hours_passed and session_passed):
        results.append(CheckResult("STRAT-01", "Trading session", session_passed, session_reason, session_data))
    results += [
        CheckResult("STRAT-02", "News blackout", *check_strat_02_news_blackout(ctx)),
        CheckResult("STRAT-03", "Market regime (ADX/ATR)", *check_strat_03_regime_filter(ctx)),
        CheckResult("STRAT-04", "H1/M15 trend agreement", *_trend_agreement_for_direction(ctx, direction)),
        CheckResult("STRAT-MOM", "Recent momentum", *check_strat_recent_momentum(ctx, direction)),
        CheckResult("STRAT-05", "News/AI agreement", *check_strat_05_news_agreement(ctx, direction)),
        CheckResult("STRAT-06", "Entry trigger (pullback)", *check_strat_06_entry_trigger(ctx, direction)),
        CheckResult("STRAT-07", "Spread", *check_strat_07_spread_filter(ctx)),
    ]
    pa_passed, pa_reason, pa_blocked_by = check_direction_filters(ctx, direction)
    results.append(CheckResult("STRAT-PA", "Price-action day filter", pa_passed, pa_reason, {"blocked_by": pa_blocked_by}))

    entry_price = ctx.ask if direction == "buy" else ctx.bid
    sl, tp, _note = resolve_sl_tp(ctx, direction, entry_price)
    if sl is None:
        results.append(CheckResult("STRAT-RR", "Reward:risk", False, "Not enough ATR history to size a stop loss.", {}))
    else:
        risk = abs(entry_price - sl)
        reward = abs(tp - entry_price)
        r_multiple = reward / risk if risk > 0 else 0.0
        min_r = ctx.settings.get("tp_min_r", 1.5)
        passed = r_multiple >= min_r
        reason = f"Reward:risk {r_multiple:.2f} {'meets' if passed else 'is below'} the {min_r:.1f} minimum."
        results.append(CheckResult("STRAT-RR", "Reward:risk", passed, reason, {"r_multiple": r_multiple, "min_r": min_r}))

    return results


def evaluate_signal(ctx) -> SignalResult:
    checks = (
        check_strat_00_market_hours, check_strat_jpy_intervention_pause,
        check_strat_01_session_filter, check_strat_02_news_blackout,
        check_strat_03_regime_filter,
    )
    for check in checks:
        passed, reason, _ = check(ctx)
        if not passed:
            return SignalResult(symbol=ctx.symbol, direction=None, reason=reason)

    passed, reason, data = check_strat_04_trend_agreement(ctx)
    if not passed:
        return SignalResult(symbol=ctx.symbol, direction=None, reason=reason)
    direction = data["direction"]

    passed, reason, _ = check_strat_recent_momentum(ctx, direction)
    if not passed:
        return SignalResult(symbol=ctx.symbol, direction=None, reason=reason, candidate_direction=direction)

    passed, reason, blocked_by = check_direction_filters(ctx, direction)
    if not passed:
        return SignalResult(
            symbol=ctx.symbol, direction=None, reason=reason, pa_context=build_pa_context(ctx, blocked_by),
            candidate_direction=direction,
        )

    passed, reason, _ = check_strat_05_news_agreement(ctx, direction)
    if not passed:
        return SignalResult(symbol=ctx.symbol, direction=None, reason=reason, candidate_direction=direction)

    passed, reason, _ = check_strat_06_entry_trigger(ctx, direction)
    if not passed:
        return SignalResult(symbol=ctx.symbol, direction=None, reason=reason, candidate_direction=direction)

    passed, reason, _ = check_strat_07_spread_filter(ctx)
    if not passed:
        return SignalResult(symbol=ctx.symbol, direction=None, reason=reason, candidate_direction=direction)

    entry_price = ctx.ask if direction == "buy" else ctx.bid
    sl, tp, note = resolve_sl_tp(ctx, direction, entry_price)
    if sl is None:
        return SignalResult(
            symbol=ctx.symbol, direction=None, reason="Not enough ATR history to size a stop loss.",
            pa_context=build_pa_context(ctx, None), candidate_direction=direction,
        )

    tp, skip_reason = apply_sluggish_cap(ctx, direction, entry_price, sl, tp)
    if skip_reason:
        return SignalResult(
            symbol=ctx.symbol, direction=None, reason=skip_reason, pa_context=build_pa_context(ctx, "sluggish_day"),
            candidate_direction=direction,
        )

    reason = "All strategy layers agree." + (f" {note}" if note else "")
    return SignalResult(
        symbol=ctx.symbol, direction=direction, reason=reason,
        entry_price=entry_price, sl_price=sl, tp_price=tp, pa_context=build_pa_context(ctx, None),
    )
