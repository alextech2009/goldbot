"""FR-EXEC-01/02: the pipeline from a strategy signal to an order on MT5.

Strategy decides direction and SL/TP; sizing turns that into a lot size;
the risk engine is the only thing that can approve the trade; MT5Client is
the only thing that can place it. Nothing here skips the risk engine, for
a bot trade or otherwise — core/management/commands/run_bot.py is the only
caller for bot trades, and the dashboard's manual Buy/Sell goes through
this same function (FR-EXEC-04).

Every outcome — a trade opened, a skip, a rejection, an order failure —
logs a Signal row, per FR-STRAT's "every decision is logged" requirement.
"""

from datetime import UTC, datetime, timedelta

from django.utils import timezone

from ai.models import TradePlan
from core.models import InstrumentSettings, OrderTestRun
from core.notifications import notify
from core.settings_store import get_setting
from execution.sizing import calculate_volume
from journal.models import Trade
from mt5.mock_client import MockMT5Client
from news.strategy_inputs import news_blackout_active
from news.symbols import canonical_symbol
from risk.audit import record_risk_check_result
from risk.context_builder import build_context as build_risk_context
from risk.context_builder import risk_budget_usd_for_symbol
from risk.engine import TradeRequest, evaluate_trade
from signals.pipeline import publish_signal_from_pipeline
from strategy.context_builder import build_context as build_strategy_context
from strategy.engine import SignalResult, evaluate_direction_verbose, evaluate_signal
from strategy.models import Signal
from strategy.pa_filters import build_pa_context
from strategy.sltp import resolve_sl_tp

_BIAS_TO_DIRECTION = {"bullish": "buy", "bearish": "sell", "neutral": None}


def _broker_now(mt5_client, symbol: str):
    """This PC's own clock can drift from real time by a lot (confirmed
    live — NFR-REL-05's BotHeartbeat.last_server_time has shown a
    multi-hour gap), so every trading decision anchors to the broker's
    own clock instead, from this symbol's live tick, never this PC's.
    Converted to Africa/Lagos wall time the same way session_start/
    session_end are documented to mean, so the downstream hour-of-day
    math still compares like with like. Raises the same way
    `symbol_info_tick` itself does if the symbol isn't available (e.g.
    not yet in Market Watch) — the caller's own `build_strategy_context`
    call right after this would hit the exact same error regardless.
    """
    tick = mt5_client.symbol_info_tick(symbol)
    return timezone.localtime(datetime.fromtimestamp(tick.time, tz=UTC))


def _news_ai_inputs(symbol: str, now):
    """Reads the news/ai apps' latest data for one MT5 symbol and maps it
    to what strategy.context_builder.build_context expects — kept here
    (the orchestration layer) rather than in strategy/ or news/, so neither
    of those needs to know about the other (FR-STRAT-02/05/10).

    `provider` (which AI, if any, produced `bias`/`confidence`) is used
    only by signals.pipeline (SIG-05) — kept alongside the rest here since
    it comes from the exact same freshness-checked TradePlan lookup.
    """
    canonical = canonical_symbol(symbol)
    if canonical is None:
        return False, None, None, None, None, ""

    blackout = news_blackout_active(canonical, now)

    plan = TradePlan.objects.filter(symbol=canonical).order_by("-created_at").first()
    bias, confidence, ai_sl, ai_tp, provider = None, None, None, None, ""
    if plan is not None:
        staleness_minutes = get_setting("ai_briefing_interval_minutes") * 2
        if (now - plan.created_at).total_seconds() <= staleness_minutes * 60:
            bias = _BIAS_TO_DIRECTION[plan.bias]
            confidence = plan.confidence_pct
            ai_sl = plan.suggested_sl_price
            ai_tp = plan.suggested_tp_price
            provider = plan.provider
    return blackout, bias, confidence, ai_sl, ai_tp, provider


def _log_signal(
    symbol, reason, direction=None, entry_price=None, sl_price=None, tp_price=None, took_trade=False,
    pa_context=None, explanation=None,
):
    return Signal.objects.create(
        symbol=symbol, reason=reason, direction=direction or "",
        entry_price=entry_price, sl_price=sl_price, tp_price=tp_price, took_trade=took_trade,
        pa_context=pa_context, explanation=explanation,
    )


def _opposite_side_outcome(mt5_client, ctx, direction, *, confidence, provider, now, news_blackout_active):
    """The opposite side's own outcome (message-1 item 1's "both sides"):
    a priced suggestion — published as a real `signals.Signal` with
    source="block_suggestion" so it's tracked like any other — when it
    passes every strategy check on its own, or a short WAIT reason
    otherwise. Never suggests the opposite side just because the
    original one failed: it has to pass its own checks, independently.
    """
    from strategy.explain import explain_direction, opposite_direction

    other_direction = opposite_direction(direction)
    other = explain_direction(ctx, other_direction)
    outcome = {"direction": other_direction, "all_passed": other["all_passed"]}
    if not other["all_passed"]:
        failing = next(c for c in other["checks"] if not c["passed"])
        outcome["one_line"] = None
        outcome["reason"] = f"WAIT: {failing['reason']}"
        return outcome

    entry_price = ctx.ask if other_direction == "buy" else ctx.bid
    sl, tp, note = resolve_sl_tp(ctx, other_direction, entry_price)
    if sl is None:
        outcome["one_line"] = None
        outcome["reason"] = "Passes every strategy check, but there's not enough ATR history to size a stop yet."
        return outcome

    suggestion = SignalResult(
        symbol=ctx.symbol, direction=other_direction,
        reason="Opposite side passes every strategy check on its own." + (f" {note}" if note else ""),
        entry_price=entry_price, sl_price=sl, tp_price=tp, pa_context=build_pa_context(ctx, None),
    )
    created = publish_signal_from_pipeline(
        mt5_client, suggestion, confidence, provider, mode="signals_only", ctx=ctx, now=now,
        news_blackout_active=news_blackout_active, source="block_suggestion",
    )
    if created is None:
        outcome["one_line"] = None
        outcome["reason"] = "Passes every strategy check, but couldn't be published as a suggestion right now."
        return outcome

    outcome["signal_id"] = created.id
    outcome["reason"] = suggestion.reason
    outcome["one_line"] = (
        f"{other_direction.upper()} {ctx.symbol} @ {entry_price:.5g} | SL {sl:.5g} | TP {tp:.5g} | {created.risk_status}"
    )
    return outcome


def _build_block_explanation(mt5_client, ctx, direction, *, confidence, provider, now, news_blackout_active):
    from strategy.explain import explain_direction

    return {
        "mine": explain_direction(ctx, direction),
        "opposite": _opposite_side_outcome(
            mt5_client, ctx, direction, confidence=confidence, provider=provider, now=now,
            news_blackout_active=news_blackout_active,
        ),
    }


def _log_momentum_filter_block(mt5_client, ctx, direction, *, confidence, provider, now, news_blackout_active):
    """Momentum-filter item: when the recent-momentum check (STRAT-MOM) is
    the *only* thing that blocked an otherwise-valid setup, publish it as
    a real `signals.Signal` with source="momentum_filter_block" — never a
    real trade, never shown as a suggestion anywhere — purely so
    `signals.outcome.resolve_signal_outcomes` can simulate, from the same
    cached candles every other signal is resolved against, whether this
    would have won or lost had the filter not blocked it. Mirrors
    `_opposite_side_outcome`'s own "only publish if every other check
    passes on its own" rule, so a setup that would have failed on other
    grounds too never gets counted as a momentum-filter casualty.
    """
    checks = evaluate_direction_verbose(ctx, direction)
    failed = [c for c in checks if not c.passed]
    if len(failed) != 1 or failed[0].rule_id != "STRAT-MOM":
        return

    entry_price = ctx.ask if direction == "buy" else ctx.bid
    sl, tp, note = resolve_sl_tp(ctx, direction, entry_price)
    if sl is None:
        return

    candidate = SignalResult(
        symbol=ctx.symbol, direction=direction,
        reason="Would have passed every other check — blocked only by the recent-momentum filter." + (f" {note}" if note else ""),
        entry_price=entry_price, sl_price=sl, tp_price=tp, pa_context=build_pa_context(ctx, None),
    )
    publish_signal_from_pipeline(
        mt5_client, candidate, confidence, provider, mode="signals_only", ctx=ctx, now=now,
        news_blackout_active=news_blackout_active, source="momentum_filter_block",
    )


def _execute_signal(
    mt5_client, signal: SignalResult, *, is_manual: bool, now=None, news_blackout_active=False, explain=None,
    source="",
):
    """Takes a signal that already has a direction and SL/TP and runs it
    through sizing, the risk engine, and (if approved) order_send. Shared
    by the automated pipeline and manual Buy/Sell (FR-EXEC-04) — a manual
    trade reaches here having skipped only the strategy layers, never the
    risk engine itself. Automatic trading is still blocked by every rule
    that fails; a manual trade (message-2 amendment) is only actually
    blocked by `risk.engine.HARD_BLOCK_FOR_MANUAL_RULES` (no valid stop
    loss, not enough margin, live trading not enabled) — every other
    failing rule, FR-RISK-15's news blackout included, is recorded as a
    warning and tags the resulting Trade "manual_override" instead.
    """
    symbol = signal.symbol
    symbol_info = next(s for s in mt5_client.symbols_get() if s.name == symbol)
    account = mt5_client.account_info()
    budget = risk_budget_usd_for_symbol(account.balance, symbol)
    sl_distance = abs(signal.entry_price - signal.sl_price)
    volume, size_message = calculate_volume(
        budget, sl_distance, symbol_info.tick_value,
        symbol_info.volume_min, symbol_info.volume_max, symbol_info.volume_step, symbol_info.point,
    )
    if volume is None:
        _log_signal(
            symbol, size_message, direction=signal.direction, pa_context=signal.pa_context,
            explanation=explain() if explain else None,
        )
        return None

    risk_ctx = build_risk_context(
        mt5_client, symbol, signal.direction, volume, signal.entry_price, now=now,
        news_blackout_active=news_blackout_active,
    )
    trade_request = TradeRequest(
        symbol=symbol, direction=signal.direction, volume=volume, entry_price=signal.entry_price,
        sl_price=signal.sl_price, tp_price=signal.tp_price, is_manual=is_manual,
        is_live_account=not account.is_demo,
    )
    risk_result = evaluate_trade(trade_request, risk_ctx)
    record_risk_check_result(symbol, risk_result)
    if not risk_result.passed:
        reasons = "; ".join(f"{r.rule_id}: {r.message}" for r in risk_result.blocking_rejections)
        _log_signal(
            symbol, f"REJECTED by risk engine — {reasons}", direction=signal.direction, pa_context=signal.pa_context,
            explanation=explain() if explain else None,
        )
        return None

    order_result = mt5_client.order_send(
        symbol, signal.direction, volume, signal.entry_price, signal.sl_price, signal.tp_price,
        magic=get_setting("exec_magic_number"), comment="goldbot" if not is_manual else "goldbot-manual",
    )
    if not order_result.success:
        _log_signal(symbol, f"Order failed: {order_result.message}", direction=signal.direction, pa_context=signal.pa_context)
        return None

    # message-2 amendment: a manual trade placed past a risk-rule warning
    # (not blocking, but real — daily loss limit, kill switch, per-trade
    # ceiling, etc.) is always tagged "manual_override" with the exact
    # warning(s) recorded, regardless of what `source` the caller passed
    # in — the dashboard's own card already required "I ACCEPT" before
    # this point was ever reached.
    overridden_warnings = risk_result.warnings if is_manual else []
    if overridden_warnings:
        source = "manual_override"
    override_reason = "; ".join(f"{w.rule_id}: {w.message}" for w in overridden_warnings)

    trade = Trade.objects.create(
        ticket=order_result.ticket, symbol=symbol, direction=signal.direction, volume=volume,
        open_price=signal.entry_price, sl=signal.sl_price, tp=signal.tp_price,
        initial_sl_distance=sl_distance, opened_at=now or timezone.now(), is_demo=account.is_demo,
        pa_context=signal.pa_context, override_reason=override_reason,
        # Data-purge item 1: the simulator is tagged even when a caller
        # already set a more specific source, so a mock-sourced override
        # is never mistaken for a real one — "mock" always wins here.
        source="mock" if type(mt5_client) is MockMT5Client else source,
    )
    _log_signal(
        symbol, "Trade opened." if not is_manual else "Manual trade opened.", direction=signal.direction,
        took_trade=True, entry_price=signal.entry_price, sl_price=signal.sl_price, tp_price=signal.tp_price,
        pa_context=signal.pa_context,
    )
    notify(
        "trade_opened", f"{signal.direction.upper()} {symbol} opened at {signal.entry_price:.5g}.", symbol=symbol,
    )
    return trade


def consider_new_trade(mt5_client, symbol: str, *, is_manual: bool = False, now=None):
    """Runs strategy -> sizing -> risk -> order for one symbol.

    Returns the Trade opened, or None if nothing was opened (every case
    still logs a Signal with the reason). SIG-01: for the bot's own
    automated decisions (never for a manual trade, which always places
    directly), `trading_mode` picks whether this places a real order
    ("auto"/"both"), only publishes a signals.Signal ("signals_only"/
    "both"), or both. Per-symbol InstrumentSettings can only narrow that
    further for the bot's own loop — "off" skips the symbol outright,
    "signals_only" forces that regardless of the global mode, "auto"
    just defers to `trading_mode` — never loosens it, and never applies
    to a manual trade.
    """
    if get_setting("bot_paused") and not is_manual:
        _log_signal(symbol, "Bot is paused — not considering new trades.")
        return None

    canonical = canonical_symbol(symbol)
    instrument = InstrumentSettings.for_symbol(canonical) if canonical else None
    if instrument is not None and not is_manual and (not instrument.enabled or instrument.mode == "off"):
        _log_signal(symbol, f"{canonical} is off in Instrument settings — not considering new trades.")
        return None

    # Always the broker's own clock (_broker_now), never this PC's —
    # NFR-REL-05's clock-drift check exists precisely because this PC's
    # clock can't be trusted. Also converted to Africa/Lagos wall time,
    # since session_start/session_end are documented and entered in that
    # zone — check_strat_01_session_filter's hour comparison has to mean
    # what the Settings page says it means.
    now = now or _broker_now(mt5_client, symbol)
    blackout, bias, confidence, ai_sl, ai_tp, provider = _news_ai_inputs(symbol, now)
    strategy_ctx = build_strategy_context(
        mt5_client, symbol, now=now, news_blackout_active=blackout, news_bias=bias,
        news_confidence_pct=confidence, ai_suggested_sl=ai_sl, ai_suggested_tp=ai_tp,
    )
    signal = evaluate_signal(strategy_ctx)
    if not signal.took_trade:
        explanation = None
        if not is_manual and signal.candidate_direction:
            # The automatic pipeline's own skip messages used to carry
            # only evaluate_signal's single, first-failing reason — the
            # same rich why/fix/near-miss/both-sides breakdown manual
            # trades already get, once a real direction was determined.
            explanation = _build_block_explanation(
                mt5_client, strategy_ctx, signal.candidate_direction, confidence=confidence, provider=provider,
                now=now, news_blackout_active=blackout,
            )
            _log_momentum_filter_block(
                mt5_client, strategy_ctx, signal.candidate_direction, confidence=confidence, provider=provider,
                now=now, news_blackout_active=blackout,
            )
        _log_signal(
            symbol, signal.reason, direction=signal.direction, pa_context=signal.pa_context,
            explanation=explanation,
        )
        return None

    mode = "auto" if is_manual else get_setting("trading_mode")
    if instrument is not None and not is_manual and instrument.mode == "signals_only":
        mode = "signals_only"
    trade = None
    if mode in ("auto", "both"):
        trade = _execute_signal(mt5_client, signal, is_manual=is_manual, now=now, news_blackout_active=blackout)
    if not is_manual and mode in ("signals_only", "both"):
        publish_signal_from_pipeline(
            mt5_client, signal, confidence, provider, mode=mode, ctx=strategy_ctx, trade=trade, now=now,
            news_blackout_active=blackout,
        )
    return trade


def execute_manual_trade(mt5_client, symbol: str, direction: str, *, now=None, source=""):
    """FR-EXEC-04: a manual Buy/Sell override skips the strategy layers
    (session, regime, trend, news, entry trigger, spread) but still prices
    its SL/TP the same way (FR-STRAT-09) and still goes through sizing and
    the full, unskippable risk engine — every rule still runs and is still
    recorded, but only `risk.engine.HARD_BLOCK_FOR_MANUAL_RULES` can
    actually stop it (message-2 amendment). `source` is overridden to
    "manual_override" automatically whenever a warning was live at
    placement time (see `_execute_signal`); passing it explicitly only
    matters for the AMBER "Place anyway" confirm's own EV/news reasons,
    which don't show up as a risk-engine warning at all.
    """
    now = now or _broker_now(mt5_client, symbol)
    blackout, bias, confidence, ai_sl, ai_tp, provider = _news_ai_inputs(symbol, now)
    strategy_ctx = build_strategy_context(
        mt5_client, symbol, now=now, news_blackout_active=blackout, news_bias=bias,
        news_confidence_pct=confidence, ai_suggested_sl=ai_sl, ai_suggested_tp=ai_tp,
    )
    entry_price = strategy_ctx.ask if direction == "buy" else strategy_ctx.bid
    sl, tp, note = resolve_sl_tp(strategy_ctx, direction, entry_price)
    pa_context = build_pa_context(strategy_ctx, None)
    if sl is None:
        _log_signal(symbol, "Not enough ATR history to size a stop loss.", direction=direction, pa_context=pa_context)
        return None

    signal = SignalResult(
        symbol=symbol, direction=direction, reason="Manual trade." + (f" {note}" if note else ""),
        entry_price=entry_price, sl_price=sl, tp_price=tp, pa_context=pa_context,
    )
    def explain():
        return _build_block_explanation(
            mt5_client, strategy_ctx, direction, confidence=confidence, provider=provider, now=now,
            news_blackout_active=blackout,
        )

    return _execute_signal(
        mt5_client, signal, is_manual=True, now=now, news_blackout_active=blackout, explain=explain, source=source,
    )


def generate_manual_signal(mt5_client, symbol: str, direction: str, *, now=None):
    """The Signals page's "Generate signal" button: like `execute_manual_trade`,
    this skips the strategy layers and lets the user pick the direction
    directly, but publishes a `signals.Signal` for review (via the same
    `publish_signal_from_pipeline` the automatic pipeline uses — so it
    still runs full sizing, the risk engine and `analyze_trade`'s
    GREEN/AMBER/RED verdict) instead of placing a real order. Always
    published with mode="signals_only": it's a row to review and
    optionally "Take this trade" on, never an immediate trade.
    """
    now = now or _broker_now(mt5_client, symbol)
    blackout, bias, confidence, ai_sl, ai_tp, provider = _news_ai_inputs(symbol, now)
    strategy_ctx = build_strategy_context(
        mt5_client, symbol, now=now, news_blackout_active=blackout, news_bias=bias,
        news_confidence_pct=confidence, ai_suggested_sl=ai_sl, ai_suggested_tp=ai_tp,
    )
    entry_price = strategy_ctx.ask if direction == "buy" else strategy_ctx.bid
    sl, tp, note = resolve_sl_tp(strategy_ctx, direction, entry_price)
    pa_context = build_pa_context(strategy_ctx, None)
    if sl is None:
        _log_signal(symbol, "Not enough ATR history to size a stop loss.", direction=direction, pa_context=pa_context)
        return None

    signal = SignalResult(
        symbol=symbol, direction=direction, reason="Manually generated signal." + (f" {note}" if note else ""),
        entry_price=entry_price, sl_price=sl, tp_price=tp, pa_context=pa_context,
    )
    created = publish_signal_from_pipeline(
        mt5_client, signal, confidence, provider, mode="signals_only", ctx=strategy_ctx, trade=None, now=now,
        news_blackout_active=blackout, source="manual_generate",
    )
    if created is None:
        explanation = _build_block_explanation(
            mt5_client, strategy_ctx, direction, confidence=confidence, provider=provider, now=now,
            news_blackout_active=blackout,
        )
        _log_signal(
            symbol, "No signal published — see the strategy breakdown below for what each side looks like.",
            direction=direction, pa_context=pa_context, explanation=explanation,
        )
    return created


TEST_ORDER_CLOSE_DELAY_SECONDS = 10


def _place_test_order(mt5_client, symbol: str, *, live_confirmed: bool = False) -> dict:
    """Message-1 item 10: places the smallest possible BUY with a real
    SL/TP through the exact strategy-SL/TP, risk-engine and order_send
    path a real trade uses, except sized to the broker's minimum lot
    instead of the usual risk-%% sizing — proving the mechanics work is
    the point, not producing a realistic position size. Message-2
    amendment: also runs on a live account, but only once `live_confirmed`
    is True — the dashboard's own typed "I ACCEPT" confirmation, already
    collected before this ever queued (dashboard.views.AccountsView.post),
    never here. Returns
    {"steps": [{"label", "ok", "detail"}, ...], "success": bool, "ticket": int | None}
    — stops at the first failing step, since nothing past it actually happened.
    """
    steps = []

    def step(label, ok, detail):
        steps.append({"label": label, "ok": ok, "detail": detail})

    account = mt5_client.account_info()
    if not account.is_demo and not live_confirmed:
        step(
            "Account", False,
            f"Refused — login {account.login} is a LIVE account and this wasn't confirmed. "
            "Type \"I ACCEPT\" on the Broker page to run a test order with real money.",
        )
        return {"steps": steps, "success": False, "ticket": None}
    if account.is_demo:
        step("Account", True, f"Demo account, login {account.login}, balance {account.balance:.2f} {account.currency}.")
    else:
        step(
            "Account", True,
            f"LIVE ACCOUNT — real money. Login {account.login}, balance {account.balance:.2f} "
            f"{account.currency}. Confirmed by the user.",
        )

    try:
        symbol_info = next(s for s in mt5_client.symbols_get() if s.name == symbol)
    except StopIteration:
        step("Symbol", False, f"{symbol} is not offered by this broker.")
        return {"steps": steps, "success": False, "ticket": None}
    step(
        "Symbol", True,
        f"{symbol}: point {symbol_info.point:g}, min lot {symbol_info.volume_min:g}, "
        f"stops level {symbol_info.trade_stops_level}.",
    )

    now = _broker_now(mt5_client, symbol)
    blackout, bias, confidence, ai_sl, ai_tp, _provider = _news_ai_inputs(symbol, now)
    strategy_ctx = build_strategy_context(
        mt5_client, symbol, now=now, news_blackout_active=blackout, news_bias=bias,
        news_confidence_pct=confidence, ai_suggested_sl=ai_sl, ai_suggested_tp=ai_tp,
    )
    direction = "buy"
    entry_price = strategy_ctx.ask
    sl, tp, note = resolve_sl_tp(strategy_ctx, direction, entry_price)
    if sl is None:
        step("Stop loss", False, "Not enough ATR history yet to size a stop loss for this symbol.")
        return {"steps": steps, "success": False, "ticket": None}
    step(
        "Stop loss / target", True,
        f"BUY @ {entry_price:.5g}, SL {sl:.5g}, TP {tp:.5g}." + (f" {note}" if note else ""),
    )

    volume = symbol_info.volume_min
    risk_ctx = build_risk_context(
        mt5_client, symbol, direction, volume, entry_price, now=now, news_blackout_active=blackout,
    )
    trade_request = TradeRequest(
        symbol=symbol, direction=direction, volume=volume, entry_price=entry_price,
        sl_price=sl, tp_price=tp, is_manual=True, is_live_account=not account.is_demo,
    )
    risk_result = evaluate_trade(trade_request, risk_ctx)
    record_risk_check_result(symbol, risk_result)
    if not risk_result.passed:
        reasons = "; ".join(f"{r.rule_id}: {r.message}" for r in risk_result.blocking_rejections)
        step("Risk engine", False, reasons)
        return {"steps": steps, "success": False, "ticket": None}
    step("Risk engine", True, "Every risk rule passed.")

    order_result = mt5_client.order_send(
        symbol, direction, volume, entry_price, sl, tp,
        magic=get_setting("exec_magic_number"), comment="goldbot-test-order",
    )
    detail = f"retcode {order_result.retcode} — {order_result.message}"
    if order_result.ticket:
        detail += f" Ticket #{order_result.ticket}."
    step("Order sent", order_result.success, detail)
    if not order_result.success:
        return {"steps": steps, "success": False, "ticket": None}

    position = next((p for p in mt5_client.positions_get() if p.ticket == order_result.ticket), None)
    if position is not None:
        step("SL/TP on broker", True, f"Broker shows SL {position.sl:.5g}, TP {position.tp:.5g} on ticket #{position.ticket}.")
    else:
        step("SL/TP on broker", False, "Order placed, but the position isn't showing yet to confirm its SL/TP.")

    return {"steps": steps, "success": True, "ticket": order_result.ticket}


def _close_test_order(mt5_client, ticket: int) -> dict:
    close_result = mt5_client.close_position(ticket)
    return {
        "label": "Closed", "ok": close_result.success,
        "detail": f"retcode {close_result.retcode} — {close_result.message}",
    }


def process_test_order_runs(mt5_client, *, now=None) -> None:
    """Called every run_bot loop tick (core/management/commands/run_bot.py
    is the only process allowed to touch MT5): places every pending
    OrderTestRun immediately, then closes every placed one once its
    TEST_ORDER_CLOSE_DELAY_SECONDS has elapsed — a tick apart, because
    nothing here can block on a synchronous sleep.
    """
    now = now or timezone.now()

    for run in OrderTestRun.objects.filter(status="pending"):
        report = _place_test_order(mt5_client, run.symbol, live_confirmed=run.live_confirmed)
        run.steps = report["steps"]
        if report["success"]:
            run.ticket = report["ticket"]
            run.status = "placed"
            run.close_at = now + timedelta(seconds=TEST_ORDER_CLOSE_DELAY_SECONDS)
        else:
            blocked = any(s["label"] == "Account" and not s["ok"] for s in report["steps"])
            run.status = "blocked" if blocked else "failed"
        run.save()

    due = OrderTestRun.objects.filter(status="placed", close_at__lte=now)
    for run in due:
        close_step = _close_test_order(mt5_client, run.ticket)
        run.steps = [*run.steps, close_step]
        run.status = "closed" if close_step["ok"] else "failed"
        run.closed_at = now
        run.save()
