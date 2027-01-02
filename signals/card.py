"""The always-show-signal card (message-2 item 2): a full trade preview
for a symbol — direction, entry/SL/TP, lot, R:R, the four 0-100% scores,
EV, and its own GREEN/AMBER/RED/WAIT status — built from cached data
alone and shown even when nothing would actually publish or place.

This status is deliberately a *separate* field from `analysis.verdict`'s
(already live, used by the Signals feature's own Stats/Rejected tabs) —
since the message-2 amendment, the two now agree on what RED means
(only risk.engine.HARD_BLOCK_FOR_MANUAL_RULES can cause it), but this
one also folds in the strategy checklist, which `analysis.verdict`
knows nothing about. Here:
  GREEN  — nothing blocks it and no strategy check or risk rule warns.
  AMBER  — nothing blocks it, but a strategy check fails and/or a risk
           rule (other than the hard-block ones) warns — needs "I
           ACCEPT" before Place actually sends the order.
  RED    — fails a rule in HARD_BLOCK_FOR_MANUAL_RULES: no valid stop
           loss, not enough margin, or live trading isn't enabled.
  WAIT   — no setup can be built at all: no side has a real direction yet
           (no trend, no AI opinion), or there isn't enough ATR history to
           size a stop loss. A budget too small for the desired lot is no
           longer WAIT — it's built at the broker's minimum lot instead and
           shown as AMBER (or RED if even that has no margin), same as any
           other per-trade-risk-ceiling warning.

Building this never touches MT5 (same cached-data-only pattern as
`analysis.trade_impact.analyze_trade`) and never feeds back into any
real gating path — it only describes what's there.
"""

from dataclasses import dataclass, field
from datetime import datetime, timedelta

from django.utils import timezone

from ai.models import RiskView
from analysis.trade_impact import analyze_trade
from core.models import AccountSnapshot, Tick
from core.settings_store import get_setting
from execution.pipeline import _news_ai_inputs
from execution.sizing import calculate_volume
from marketdata.models import CandleBar, SymbolSpec
from news.scoring import compute_news_score
from news.symbols import canonical_symbol
from priceaction.models import PriceActionSnapshot
from risk.engine import HARD_BLOCK_FOR_MANUAL_RULES
from signals.history_score import adx_band, maths_score, session_label
from signals.models import SignalCardState
from signals.scoring import overall_score
from signals.stats import _confidence_band_label
from signals.targets import pick_target_prices, split_volume
from strategy.context import StrategyContext
from strategy.context_builder import load_strategy_settings
from strategy.engine import check_strat_04_trend_agreement, evaluate_direction_verbose
from strategy.pa_filters import build_pa_context
from strategy.remediation import near_miss_summary
from strategy.sltp import resolve_sl_tp

_SCORE_WEIGHT_KEYS = (
    "sig_score_ai_weight", "sig_score_maths_weight", "sig_score_checklist_weight", "sig_score_news_weight",
)
_TARGET_SETTINGS_KEYS = (
    "sig_max_targets", "sig_target2_min_r", "sig_target3_min_r", "sig_min_net_r_after_spread",
    "sig_split_pct_1", "sig_split_pct_2", "sig_split_pct_3",
)


@dataclass
class SignalCard:
    symbol: str
    direction: str | None
    status: str
    status_reason: str
    entry_price: float | None = None
    sl_price: float | None = None
    tp_price: float | None = None
    volume: float | None = None
    r_multiple: float | None = None
    checklist: list = field(default_factory=list)
    near_miss: str | None = None
    ev_usd: float | None = None
    # message-2 amendment: "what it costs if the stop hits and what it
    # gains at each target, in $, ₦ and % of balance" — analysis.money_view
    # already computes every one of these fields; analyze_trade's
    # .money dict is passed through unchanged (empty dict when impact
    # isn't available, e.g. WAIT).
    money: dict = field(default_factory=dict)
    risk_rejections: list = field(default_factory=list)
    # message-2 amendment: every non-blocking concern (a risk-rule warning
    # or a failed strategy check) — shown in red, needing "I ACCEPT"
    # before an AMBER card's Place button actually places the trade.
    warnings: list = field(default_factory=list)
    ai_score_pct: float | None = None
    maths_score_pct: float | None = None
    checklist_score_pct: float | None = None
    news_score_pct: float | None = None
    overall_score_pct: float | None = None
    ai_risk_view_text: str | None = None
    ai_risk_view_age_minutes: float | None = None
    # message-2 item 6: informational only — TP1 is always the real order's
    # one and only take-profit (matching signals.trading.take_signal_trade's
    # own TP1-only execution); TP2/TP3 and the lot split just preview what
    # signals.targets.pick_target_prices/split_volume would plan, same as
    # the Signals feature already shows for a published signal.
    target_prices: list = field(default_factory=list)
    target_lots: list = field(default_factory=list)
    copy_text: str | None = None
    # Real-time-page amendment: when this entry/SL/TP was first frozen
    # (signals.models.SignalCardState) — the same setup keeps this same
    # created_at across every 5s poll, it isn't "now" on every render.
    created_at: datetime | None = None
    # False only for the one last render of a setup that just resolved
    # (price reached its SL/TP) or aged out (sig_expiry_minutes) — Place
    # is disabled the same as RED/WAIT, and lifecycle_note says why.
    active: bool = True
    lifecycle_note: str = ""


def _recent_candles(symbol: str, timeframe: str, count: int):
    rows = list(CandleBar.objects.filter(symbol=symbol, timeframe=timeframe).order_by("-time")[:count])
    rows.reverse()
    return rows


def build_cached_context(symbol: str, now) -> tuple[StrategyContext, float | None, str] | None:
    tick = Tick.objects.filter(symbol=symbol).order_by("-created_at").first()
    spec = SymbolSpec.objects.filter(symbol=symbol).first()
    if tick is None or spec is None:
        return None
    blackout, bias, confidence, ai_sl, ai_tp, provider = _news_ai_inputs(symbol, now)
    ctx = StrategyContext(
        symbol=symbol, now=now, bid=tick.bid, ask=tick.ask,
        spread_points=(tick.ask - tick.bid) / spec.point if spec.point else 0.0, point=spec.point,
        h1_candles=_recent_candles(symbol, "H1", 250),
        m15_candles=_recent_candles(symbol, "M15", 150),
        m5_candles=_recent_candles(symbol, "M5", 10),
        news_blackout_active=blackout, news_bias=bias, news_confidence_pct=confidence,
        ai_suggested_sl=ai_sl, ai_suggested_tp=ai_tp, settings=load_strategy_settings(symbol),
    )
    return ctx, confidence, provider


def check_both_sides(symbol: str, *, now=None) -> dict | None:
    """The always-show-signal card's own "Check both sides" button: the
    full strategy-layer breakdown for *both* directions, side by side —
    unlike execution.pipeline._opposite_side_outcome, which only ever
    runs automatically after a trade or signal was actually blocked,
    this lets the user look at either side on demand even when the
    card's own side is already fine. Cached data only, same as the rest
    of this module — never an MT5 call. None if there isn't enough
    cached data yet for this symbol.
    """
    from strategy.explain import explain_direction

    now = now or timezone.now()
    built = build_cached_context(symbol, now)
    if built is None:
        return None
    ctx, _confidence, _provider = built
    return {"symbol": symbol, "buy": explain_direction(ctx, "buy"), "sell": explain_direction(ctx, "sell")}


def _pick_direction(ctx: StrategyContext) -> str | None:
    """A side is only ever picked when something real backs it — AI's own
    freshness-checked bias first, else H1/M15 trend agreement, else None
    (WAIT). Never a coin flip, and never "whichever side looks better,"
    same spirit as "never suggest a side just because the other failed."
    """
    if ctx.news_bias in ("buy", "sell"):
        return ctx.news_bias
    passed, _reason, data = check_strat_04_trend_agreement(ctx)
    return data["direction"] if passed else None


def _cached_levels(symbol: str) -> dict:
    snapshot = PriceActionSnapshot.objects.filter(symbol=symbol).first()
    if snapshot is None:
        return {}
    return (snapshot.summary or {}).get("levels") or {}


def _target_settings() -> dict:
    return {key: get_setting(key) for key in _TARGET_SETTINGS_KEYS}


def _build_targets_and_copy_text(
    *, symbol: str, direction: str, entry_price: float, sl_price: float, tp_price: float, volume: float,
    status: str, overall_pct: float | None,
) -> tuple[list, list, str]:
    tick = Tick.objects.filter(symbol=symbol).order_by("-created_at").first()
    spread_price = (tick.ask - tick.bid) if tick else 0.0
    target_prices = pick_target_prices(
        direction=direction, entry_price=entry_price, sl_price=sl_price, tp1_price=tp_price,
        levels=_cached_levels(symbol), spread_price=spread_price, settings=_target_settings(),
    )
    spec = SymbolSpec.objects.filter(symbol=symbol).first()
    lots, collapse_note = split_volume(
        target_prices, volume, volume_min=spec.volume_min if spec else 0.01,
        volume_step=spec.volume_step if spec else 0.01, settings=_target_settings(),
    )
    if collapse_note:
        target_prices = target_prices[:1]
    targets_part = " | ".join(f"TP{i} {price:g}" for i, price in enumerate(target_prices, start=1))
    score_part = f"Score {overall_pct:.0f}%" if overall_pct is not None else "Score N/A"
    copy_text = (
        f"{direction.upper()} {symbol} @ {entry_price:g} | SL {sl_price:g}"
        f"{' | ' + targets_part if targets_part else ''} | {status} | {score_part}"
    )
    return target_prices, lots, copy_text


def build_signal_card(symbol: str, *, now=None) -> SignalCard | None:
    """Returns None only when there isn't even enough cached data (no
    tick/spec yet) to build anything — a real, empty-state difference
    from WAIT, which means "there is data, but no side has support."
    """
    now = now or timezone.now()
    built = build_cached_context(symbol, now)
    if built is None:
        return None
    ctx, confidence, _provider = built

    direction = _pick_direction(ctx)
    if direction is None:
        # Nothing to freeze — any previously frozen setup for this symbol
        # no longer has a direction backing it at all.
        SignalCardState.objects.filter(symbol=symbol).delete()
        return SignalCard(
            symbol=symbol, direction=None, status="WAIT",
            status_reason="No trend (H1/M15 disagree) and no AI opinion yet.",
        )

    checklist = evaluate_direction_verbose(ctx, direction)
    checklist_pct = sum(1 for c in checklist if c.passed) / len(checklist) * 100.0
    near_miss = near_miss_summary(checklist)
    checklist_dicts = [
        {"rule_id": c.rule_id, "label": c.label, "passed": c.passed, "reason": c.reason} for c in checklist
    ]

    snapshot = AccountSnapshot.objects.order_by("-updated_at").first()
    spec = SymbolSpec.objects.filter(symbol=symbol).first()
    if snapshot is None or spec is None:
        return None

    # Real-time-page amendment: freeze this symbol's entry/SL/TP/lot the
    # moment a real direction first gets a sizeable setup, and keep
    # reusing that exact frozen setup (same numbers, same "generated at"
    # time) on every subsequent call — including every 5s real-time poll
    # (dashboard.consumers) — for as long as it's still the same
    # direction and hasn't resolved (price reaching its own SL/TP) or
    # aged past sig_expiry_minutes. Without this, the Trade/Signals pages
    # would silently show a "new" signal, re-priced against the live
    # tick, on every single poll.
    current_price = ctx.ask if direction == "buy" else ctx.bid
    state = SignalCardState.objects.filter(symbol=symbol, direction=direction).first()
    active = True
    lifecycle_note = ""
    if state is not None:
        entry_price, sl, tp, volume, forced_min_lot, created_at = (
            state.entry_price, state.sl_price, state.tp_price, state.volume, state.forced_min_lot,
            state.created_at,
        )
        hit_tp = current_price >= tp if direction == "buy" else current_price <= tp
        hit_sl = current_price <= sl if direction == "buy" else current_price >= sl
        expired = now - created_at >= timedelta(minutes=get_setting("sig_expiry_minutes"))
        if hit_tp or hit_sl or expired:
            # Shown exactly as it was, one last time, marked inactive —
            # then cleared so the next poll can freeze a fresh setup.
            active = False
            lifecycle_note = "Hit take-profit" if hit_tp else "Hit stop loss" if hit_sl else "Expired"
            state.delete()
    else:
        entry_price = current_price
        sl, tp, _note = resolve_sl_tp(ctx, direction, entry_price)
        if sl is None:
            SignalCardState.objects.filter(symbol=symbol).delete()
            return SignalCard(
                symbol=symbol, direction=direction, status="WAIT",
                status_reason="Not enough ATR history to size a stop loss yet.",
                checklist=checklist_dicts, near_miss=near_miss, checklist_score_pct=checklist_pct,
            )

        risk_budget = snapshot.balance * get_setting("risk_max_risk_pct") / 100
        volume, _message = calculate_volume(
            risk_budget, abs(entry_price - sl), spec.tick_value, spec.volume_min, spec.volume_max,
            spec.volume_step, spec.point,
        )
        # message-3 amendment: the per-trade risk ceiling (FR-RISK-03) is
        # a warning for manual trades, not a block — so a budget too
        # small for the *desired* size no longer means WAIT. Fall back to
        # the broker's minimum lot and let the risk engine surface the
        # oversized risk as an AMBER warning (below) instead; only a
        # genuinely missing stop loss or insufficient margin for even
        # this minimum lot (both hard blocks) still stop the order.
        forced_min_lot = not volume
        if forced_min_lot:
            volume = spec.volume_min
        created_at = now
        SignalCardState.objects.update_or_create(
            symbol=symbol, defaults={
                "direction": direction, "entry_price": entry_price, "sl_price": sl, "tp_price": tp,
                "volume": volume, "forced_min_lot": forced_min_lot, "created_at": created_at,
            },
        )

    impact = analyze_trade(
        symbol=symbol, direction=direction, entry_price=entry_price, sl_price=sl, tp_price=tp, volume=volume,
        news_blackout_active=ctx.news_blackout_active, now=now,
    )
    # message-2 amendment: for a manual trade (what this card always
    # previews — analyze_trade/preview_risk_check always evaluate with
    # is_manual=True) only HARD_BLOCK_FOR_MANUAL_RULES can actually block
    # placing it; everything else here — a non-hard risk-rule failure or
    # a failed strategy check — is a warning shown with its exact
    # numbers, needing "I ACCEPT" (trade.html) rather than hiding the
    # trade outright.
    risk_rejections = (
        [{"rule_id": c.rule_id, "message": c.message} for c in impact.risk_checks if not c.passed]
        if impact.available else []
    )
    hard_rejections = [r for r in risk_rejections if r["rule_id"] in HARD_BLOCK_FOR_MANUAL_RULES]
    risk_warnings = [r for r in risk_rejections if r["rule_id"] not in HARD_BLOCK_FOR_MANUAL_RULES]
    strategy_warnings = [{"rule_id": c.rule_id, "message": f"{c.label}: {c.reason}"} for c in checklist if not c.passed]

    # message-3 amendment: replace the generic FR-RISK-03 wording with the
    # specific "smallest possible trade" warning the user asked for —
    # FR-RISK-03 is guaranteed to have failed here (calculate_volume only
    # falls back to volume_min when volume_min's own risk exceeds the
    # budget), so this is strictly more specific, not an extra warning.
    if forced_min_lot:
        risk_warnings = [r for r in risk_warnings if r["rule_id"] != "FR-RISK-03"]
        min_lot_risk_usd = abs(entry_price - sl) / spec.point * spec.tick_value * volume
        pct_of_balance = (min_lot_risk_usd / snapshot.balance * 100) if snapshot.balance else 0.0
        configured_pct = get_setting("risk_max_risk_pct")
        risk_warnings = [{
            "rule_id": "FR-RISK-03",
            "message": (
                f"Smallest possible trade ({volume:g} lot) risks ${min_lot_risk_usd:.2f} = "
                f"{pct_of_balance:.1f}% of your ${snapshot.balance:.2f} balance "
                f"(your setting is {configured_pct:.1f}%)."
            ),
        }] + risk_warnings

    warnings = risk_warnings + strategy_warnings

    if hard_rejections:
        status = "RED"
        status_reason = f"{hard_rejections[0]['rule_id']}: {hard_rejections[0]['message']}"
    elif warnings:
        status = "AMBER"
        status_reason = f"{warnings[0]['rule_id']}: {warnings[0]['message']}"
    else:
        status = "GREEN"
        status_reason = "Passes every strategy check and the risk engine."

    canonical = canonical_symbol(symbol)
    news_raw = (
        compute_news_score(canonical, now=now, half_life_hours=get_setting("news_score_half_life_hours"))
        if canonical else None
    )
    news_pct = (news_raw + 100) / 2 if news_raw is not None else None

    adx_value = next((c.data.get("adx") for c in checklist if c.rule_id == "STRAT-03"), None)
    prev_day_type = (build_pa_context(ctx, None) or {}).get("prev_day_type")
    maths_pct = maths_score(
        symbol, direction, session=session_label(now), adx_band_label=adx_band(adx_value),
        confidence_band_label=_confidence_band_label(confidence), prev_day_type=prev_day_type, now=now,
    )
    weights = {key: get_setting(key) for key in _SCORE_WEIGHT_KEYS}
    overall_pct = overall_score(
        ai_pct=confidence, maths_pct=maths_pct, checklist_pct=checklist_pct, news_pct=news_pct, weights=weights,
    )

    risk = abs(entry_price - sl)
    r_multiple = abs(tp - entry_price) / risk if risk > 0 else None

    ai_risk_view_text = None
    ai_risk_view_age_minutes = None
    if canonical:
        # Never a fresh AI call from here (this runs in the dashboard
        # process too) — the same cached-read pattern as
        # analysis.human_view, refreshed on its own interval by
        # ai.jobs.refresh_risk_views from run_bot's loop instead.
        latest_view = RiskView.objects.filter(symbol=canonical, direction=direction).order_by("-created_at").first()
        if latest_view is not None:
            ai_risk_view_text = latest_view.text
            ai_risk_view_age_minutes = (now - latest_view.created_at).total_seconds() / 60

    target_prices, target_lots, copy_text = _build_targets_and_copy_text(
        symbol=symbol, direction=direction, entry_price=entry_price, sl_price=sl, tp_price=tp, volume=volume,
        status=status, overall_pct=overall_pct,
    )

    return SignalCard(
        symbol=symbol, direction=direction, status=status, status_reason=status_reason,
        entry_price=entry_price, sl_price=sl, tp_price=tp, volume=volume, r_multiple=r_multiple,
        checklist=checklist_dicts, near_miss=near_miss,
        ev_usd=impact.ev.get("ev_per_trade_usd") if impact.available else None,
        money=impact.money if impact.available else {}, risk_rejections=hard_rejections,
        warnings=warnings,
        ai_score_pct=confidence, maths_score_pct=maths_pct, checklist_score_pct=checklist_pct,
        news_score_pct=news_pct, overall_score_pct=overall_pct,
        ai_risk_view_text=ai_risk_view_text, ai_risk_view_age_minutes=ai_risk_view_age_minutes,
        target_prices=target_prices, target_lots=target_lots, copy_text=copy_text,
        created_at=created_at, active=active, lifecycle_note=lifecycle_note,
    )
