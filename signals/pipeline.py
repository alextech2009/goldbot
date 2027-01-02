"""SIG-03/04/05/10/11/12: publishes a `signals.Signal` from a trade-worthy
strategy decision, called from `execution.pipeline.consider_new_trade`
when `trading_mode` is "signals_only" or "both" (never for a manual
trade — SIG-01 governs only the bot's own automated decisions).

Reuses the exact same sizing (`execution.sizing.calculate_volume`) and
risk-engine preview (`analysis.trade_impact.analyze_trade`, which already
implements SIG-11's GREEN/AMBER/RED verdict logic verbatim) the bot
always runs before a real order — nothing here is a second, looser gate.
"""

from datetime import timedelta

from django.utils import timezone

from analysis.trade_impact import analyze_trade
from core.models import InstrumentSettings, Tick
from core.settings_store import get_setting
from execution.sizing import calculate_volume
from news.scoring import compute_news_score
from news.symbols import canonical_symbol
from priceaction.models import PriceActionSnapshot
from risk.context_builder import risk_budget_usd_for_symbol
from signals.alerts import notify_signal_event
from signals.combined_risk import (
    active_signal_count,
    apply_combined_risk_check,
    has_conflicting_active_signal,
    signals_published_today_count,
)
from signals.history_score import adx_band, maths_score, session_label
from signals.models import Signal, SignalEvent, SignalTarget
from signals.scoring import overall_score
from signals.stats import _confidence_band_label
from signals.targets import pick_target_prices, split_volume
from strategy.engine import evaluate_direction_verbose
from strategy.models import Signal as StrategyDecisionLog

_SCORE_WEIGHT_KEYS = (
    "sig_score_ai_weight", "sig_score_maths_weight", "sig_score_checklist_weight", "sig_score_news_weight",
)

_TARGET_SETTINGS_KEYS = (
    "sig_max_targets", "sig_target2_min_r", "sig_target3_min_r", "sig_min_net_r_after_spread",
    "sig_split_pct_1", "sig_split_pct_2", "sig_split_pct_3",
)


def _target_settings() -> dict:
    return {key: get_setting(key) for key in _TARGET_SETTINGS_KEYS}


def _cached_levels(symbol: str) -> dict:
    snapshot = PriceActionSnapshot.objects.filter(symbol=symbol).first()
    if snapshot is None:
        return {}
    return (snapshot.summary or {}).get("levels") or {}


def _log_skip(symbol, reason, *, direction, pa_context):
    """Mirrors execution.pipeline._log_signal's decision-log entry without
    importing that module back (it already imports this one).
    """
    StrategyDecisionLog.objects.create(symbol=symbol, reason=reason, direction=direction or "", pa_context=pa_context)


def _already_published_recently(symbol: str, direction: str, *, now, window_minutes: int) -> bool:
    """A minimal duplicate/spam guard (not SIG-13/14's full "genuinely
    different setups" logic, a later phase) — without even this floor,
    run_bot's ~15-second loop would publish a fresh row every cycle for
    as long as the same setup holds.
    """
    window_start = now - timedelta(minutes=window_minutes)
    return Signal.objects.filter(symbol=symbol, direction=direction, created_at__gte=window_start).exists()


def _compute_scores(ctx, signal, *, confidence, news_score, now):
    """The four 0-100% scores (message-2 item 3) plus the weighted
    overall, snapshotted at publish time. Never gates publishing —
    scoring runs after every real pass/fail decision above, purely to
    describe what was found. `ctx` is optional: without it (a caller that
    doesn't have a StrategyContext handy) the checklist/maths scores are
    left unavailable rather than guessed, and the overall score is still
    computed from whichever of the four are available.
    """
    checklist_pct = None
    adx_value = None
    if ctx is not None:
        checklist_results = evaluate_direction_verbose(ctx, signal.direction)
        checklist_pct = sum(1 for c in checklist_results if c.passed) / len(checklist_results) * 100.0
        adx_value = next((c.data.get("adx") for c in checklist_results if c.rule_id == "STRAT-03"), None)

    session = session_label(now)
    confidence_band = _confidence_band_label(confidence)
    prev_day_type = (signal.pa_context or {}).get("prev_day_type")
    maths_pct = maths_score(
        signal.symbol, signal.direction, session=session, adx_band_label=adx_band(adx_value),
        confidence_band_label=confidence_band, prev_day_type=prev_day_type, now=now,
    )
    news_pct = (news_score + 100) / 2 if news_score is not None else None

    weights = {key: get_setting(key) for key in _SCORE_WEIGHT_KEYS}
    overall_pct = overall_score(
        ai_pct=confidence, maths_pct=maths_pct, checklist_pct=checklist_pct, news_pct=news_pct, weights=weights,
    )
    return {
        "checklist_score_pct": checklist_pct, "maths_score_pct": maths_pct, "news_score_pct": news_pct,
        "overall_score_pct": overall_pct, "adx_at_creation": adx_value, "session_label": session,
    }


def publish_signal_from_pipeline(
    mt5_client, signal, confidence, provider, *, mode: str, ctx=None, trade=None, now=None,
    news_blackout_active=False, source: str = "pipeline",
):
    """`signal` is a strategy.engine.SignalResult that already took a
    trade (`signal.took_trade` is True). `ctx` is the StrategyContext it
    was built from — reused (never rebuilt) to score the checklist
    without a second cache/MT5 lookup. Returns the created Signal, or
    None if nothing was published (every skip reason is still logged to
    the existing strategy decision log, same as a real order's skip
    reasons are).
    """
    now = now or timezone.now()
    window_minutes = get_setting("sig_expiry_minutes")

    canonical = canonical_symbol(signal.symbol)
    min_confidence = (
        InstrumentSettings.for_symbol(canonical).effective_min_confidence_pct()
        if canonical else get_setting("sig_min_confidence_pct")
    )
    if confidence is not None and confidence < min_confidence:
        _log_skip(
            signal.symbol, f"AI confidence {confidence:.0f}% is below the {min_confidence:.0f}% publish minimum.",
            direction=signal.direction, pa_context=signal.pa_context,
        )
        return None

    if _already_published_recently(signal.symbol, signal.direction, now=now, window_minutes=window_minutes):
        return None

    # SIG-13/14: caps and hedging guard, checked before sizing even runs —
    # cheap, and no point pricing a signal that'll be blocked anyway.
    max_active = get_setting("sig_max_active")
    if active_signal_count() >= max_active:
        _log_skip(
            signal.symbol, f"Already at the max of {max_active} active signals.",
            direction=signal.direction, pa_context=signal.pa_context,
        )
        return None

    max_per_day = get_setting("sig_max_per_day")
    if signals_published_today_count(now=now) >= max_per_day:
        _log_skip(
            signal.symbol, f"Already published the max of {max_per_day} signals today.",
            direction=signal.direction, pa_context=signal.pa_context,
        )
        return None

    conflict_reason = has_conflicting_active_signal(signal.symbol, signal.direction)
    if conflict_reason:
        _log_skip(signal.symbol, conflict_reason, direction=signal.direction, pa_context=signal.pa_context)
        return None

    symbol_info = next((s for s in mt5_client.symbols_get() if s.name == signal.symbol), None)
    account = mt5_client.account_info()
    if symbol_info is None:
        return None
    budget = risk_budget_usd_for_symbol(account.balance, signal.symbol)
    sl_distance = abs(signal.entry_price - signal.sl_price)
    volume, size_message = calculate_volume(
        budget, sl_distance, symbol_info.tick_value,
        symbol_info.volume_min, symbol_info.volume_max, symbol_info.volume_step, symbol_info.point,
    )
    if volume is None:
        _log_skip(signal.symbol, size_message, direction=signal.direction, pa_context=signal.pa_context)
        return None

    result = analyze_trade(
        symbol=signal.symbol, direction=signal.direction, entry_price=signal.entry_price,
        sl_price=signal.sl_price, tp_price=signal.tp_price, volume=volume,
        news_blackout_active=news_blackout_active, now=now,
    )
    if not result.available:
        _log_skip(
            signal.symbol, "Not enough cached account/market data yet to assess a signal's risk status.",
            direction=signal.direction, pa_context=signal.pa_context,
        )
        return None

    canonical = canonical_symbol(signal.symbol)
    news_score = (
        compute_news_score(canonical, now=now, half_life_hours=get_setting("news_score_half_life_hours"))
        if canonical else None
    )

    # Multi-instrument addon: a real trade that would push total open risk
    # past the global cap (RISK-MULTI-01) is hard-rejected — but a Signal
    # is only ever a suggestion, not a placed order, so when that's the
    # *only* failing rule it's softened to AMBER instead of RED, same as
    # every other "passes every rule but still needs a second look" case.
    verdict_base, verdict_reason_base = result.verdict, result.verdict_reason
    failing_rules = [c.rule_id for c in result.risk_checks if not c.passed]
    if verdict_base == "RED" and failing_rules == ["RISK-MULTI-01"]:
        verdict_base = "AMBER"
        verdict_reason_base = (
            "Passes every risk rule except the global open-risk cap across all "
            "symbols — needs an extra confirmation before it can be taken as a real trade."
        )

    # SIG-15: combined risk across all active signals can soften a clean
    # verdict to AMBER, but never overrides an individual RED.
    verdict, verdict_reason = apply_combined_risk_check(
        verdict_base, verdict_reason_base, (result.money or {}).get("loss_at_sl_usd", 0.0),
        balance=account.balance, equity=account.equity, per_trade_budget_usd=budget,
        settings={"sig_combined_risk_mult": get_setting("sig_combined_risk_mult"),
                  "daily_loss_pct": get_setting("risk_daily_loss_pct")},
    )
    status = "active" if verdict != "RED" else "rejected"

    # SIG-06/07: TP1 stays signal.tp_price (the already-resolved,
    # risk-clamped level) unchanged; TP2/TP3 are additional real key
    # levels from the cached price-action summary, never invented.
    tick = Tick.objects.filter(symbol=signal.symbol).order_by("-created_at").first()
    spread_price = (tick.ask - tick.bid) if tick else 0.0
    target_prices = pick_target_prices(
        direction=signal.direction, entry_price=signal.entry_price, sl_price=signal.sl_price,
        tp1_price=signal.tp_price, levels=_cached_levels(signal.symbol), spread_price=spread_price,
        settings=_target_settings(),
    )
    lots, collapse_note = split_volume(
        target_prices, volume, volume_min=symbol_info.volume_min, volume_step=symbol_info.volume_step,
        settings=_target_settings(),
    )
    if collapse_note:
        target_prices = target_prices[:1]
    reason = signal.reason + (f" {collapse_note}" if collapse_note else "")
    scores = _compute_scores(ctx, signal, confidence=confidence, news_score=news_score, now=now)

    created = Signal.objects.create(
        symbol=signal.symbol, direction=signal.direction, entry_price=signal.entry_price, sl_price=signal.sl_price,
        confidence_pct=confidence, provider=provider, reason=reason, news_score=news_score,
        pa_context=signal.pa_context, risk_status=verdict, risk_reason=verdict_reason,
        risk_checks=[{"rule_id": c.rule_id, "passed": c.passed, "message": c.message} for c in result.risk_checks],
        money=result.money, suggested_volume=volume, status=status,
        expires_at=now + timedelta(minutes=window_minutes), mode=mode, trade=trade, source=source, **scores,
    )
    for index, (price, lot) in enumerate(zip(target_prices, lots, strict=True), start=1):
        close_pct = (lot / volume * 100.0) if volume else 0.0
        r_multiple = abs(price - signal.entry_price) / sl_distance if sl_distance else None
        SignalTarget.objects.create(
            signal=created, target_index=index, price=price, close_pct=close_pct, r_multiple=r_multiple, lot=lot,
        )
    SignalEvent.objects.create(
        signal=created, event_type="created", detail=f"Published with risk status {verdict}.",
    )
    if status == "active":
        notify_signal_event(
            "new_signal",
            f"New {created.get_direction_display()} signal on {created.symbol} ({verdict}).",
            symbol=created.symbol,
        )
    return created
