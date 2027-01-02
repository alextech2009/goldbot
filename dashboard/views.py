import csv
import secrets
import sys
import tempfile
from datetime import timedelta
from pathlib import Path

from django.contrib import messages
from django.contrib.auth import get_user_model, login
from django.contrib.auth.decorators import login_required
from django.contrib.auth.hashers import make_password
from django.contrib.auth.mixins import LoginRequiredMixin
from django.contrib.auth.password_validation import validate_password
from django.core.exceptions import ValidationError
from django.http import HttpResponse, JsonResponse
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse
from django.utils import timezone
from django.utils.http import url_has_allowed_host_and_scheme
from django.views import View
from django.views.generic import TemplateView

from ai.claude_code_client import (
    ClaudeCodeUsageLimitedError,
    detection_status,
    get_configured_claude_code_client,
)
from ai.models import Briefing
from ai.report_card import (
    accuracy_by_direction,
    accuracy_by_provider,
    accuracy_by_symbol,
    calibration_buckets,
    call_budget_status,
    scenario_accuracy,
    usage_by_provider_and_task,
)
from ai.skill_manager import (
    is_default,
    read_skill,
    reset_to_default,
    test_skill,
    write_skill,
)
from analysis.open_trade_risk import assess_open_trade
from analysis.trade_impact import analyze_trade
from backtest.models import BacktestRun
from core import bot_process, mt5_detect, port_check
from core.backups import create_backup, list_backups, restore_backup
from core.build_flavor import is_customer_build
from core.data_purge import preview_mock_data, purge_mock_data
from core.diagnostics import export_diagnostics
from core.formatting import round_to_tick
from core.models import (
    AccountRiskState,
    AccountSnapshot,
    AuditLog,
    BrokerAccount,
    Command,
    InstrumentSettings,
    NotificationEvent,
    OrderTestRun,
    PendingOrder,
    RecoveryCode,
    Tick,
)
from core.paths import get_lan_access_flag_path, is_lan_access_allowed
from core.secrets_store import get_secret, set_secret
from core.settings_schema import SETTINGS_SCHEMA
from core.settings_store import get_setting, set_setting
from core.telegram import send_telegram_message
from core.update_check import check_for_updates
from dashboard.reauth import password_confirmed
from execution.accounts import get_active_account, set_account_password
from execution.news_exit import news_exit_savings_stats
from execution.sizing import calculate_volume
from journal.analytics import per_symbol_summary, today_pnl_by_symbol, trade_csv_rows, trade_summary
from journal.models import Trade
from journal.stats import demo_trades_completed_count
from marketdata.indicators import atr
from marketdata.models import CandleBar, SymbolSpec
from mt5.eabridge.ea_install import install_ea
from mt5.eabridge.terminal_launch import launch_mt5_terminal
from mt5.eabridge_client import get_or_create_bridge_token
from news.calendar_meaning import meaning_for_event
from news.models import CalendarEvent, Headline, NewsScoreSnapshot
from news.symbols import CANONICAL_SYMBOLS, canonical_symbol
from priceaction.models import PriceActionSnapshot
from priceaction.stats import stats_by_day_type, stats_by_mode, stats_by_pattern_presence
from risk.settings_gate import set_risk_setting
from signals.card import build_signal_card, check_both_sides, refresh_signal_card, reprice_preview
from signals.models import STATUS_CHOICES, SignalEvent, SignalTarget, Watch
from signals.models import Signal as SignalsSignal
from signals.stats import signal_csv_rows, signal_stats
from signals.trading import copy_signal_text
from strategy.context import StrategyContext
from strategy.context_builder import load_strategy_settings, momentum_threshold_preview
from strategy.engine import _session_window_for_today, check_strat_00_market_hours
from strategy.models import Signal
from strategy.sltp import compute_sl_tp

TRADING_MODE_LABELS = {"signals_only": "Signals only", "auto": "Auto trade", "both": "Both"}


class OverviewView(LoginRequiredMixin, TemplateView):
    template_name = "dashboard/overview.html"

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        active_symbols = get_setting("active_symbols")
        context["active_symbols"] = active_symbols
        trading_mode = get_setting("trading_mode")  # SIG-01
        context["trading_mode"] = trading_mode
        context["trading_mode_label"] = TRADING_MODE_LABELS.get(trading_mode, trading_mode)
        # PA-12 mini-card: yesterday's day type and today's energy per
        # symbol, straight from the stored summary (never computed here).
        context["pa_cards"] = [
            {"symbol": symbol, "summary": snap.summary}
            for symbol in active_symbols
            for snap in [PriceActionSnapshot.objects.filter(symbol=symbol).first()]
            if snap is not None
        ]

        strategy_settings = load_strategy_settings()
        context["session_window_override"] = bool(strategy_settings.get("ignore_session_window"))
        context["session_start"] = strategy_settings.get("session_start")
        context["session_end"] = strategy_settings.get("session_end")
        # Reuses check_strat_01_session_filter's own window math (via its
        # private helper) so this badge can never say "open" while the
        # real strategy pipeline still says "outside the window", or vice
        # versa — both read the exact same settings the exact same way.
        window_start, window_end, _max_run_until = _session_window_for_today(timezone.localtime(), strategy_settings)
        context["in_session_window"] = window_start <= timezone.localtime() < window_end

        context["port_conflict"] = None
        if not bot_process.heartbeat_is_fresh() and not bot_process.is_tracked_as_running():
            # Only worth the `lsof` shell-out when nothing we already
            # know about is running — and only here on the Overview
            # page's own view, never in a context processor that would
            # run it on every single page load.
            context["port_conflict"] = port_check.find_listener(get_setting("mt5_eabridge_port"))
        return context

    def post(self, request):
        action = request.POST.get("action")
        if action == "toggle_session_override":
            turning_on = not get_setting("strategy_ignore_session_window")
            set_setting("strategy_ignore_session_window", turning_on, user=request.user)
            if turning_on:
                messages.success(request, "Session window override is on — the bot will look for trades any time.")
            else:
                messages.success(request, "Session window override is off — the configured session times apply again.")
        elif action == "start_bot":
            started, message = bot_process.start(user=request.user)
            (messages.success if started else messages.error)(request, message)
        elif action == "stop_bot":
            stopped, message = bot_process.stop()
            (messages.success if stopped else messages.error)(request, message)
        elif action == "kill_port":
            port = get_setting("mt5_eabridge_port")
            if port_check.kill_listener(port):
                messages.success(request, f"Sent a stop signal to whatever was using port {port}.")
            else:
                messages.error(request, f"Nothing is using port {port} anymore.")

        next_url = request.POST.get("next", "")
        if next_url and url_has_allowed_host_and_scheme(next_url, allowed_hosts={request.get_host()}):
            return redirect(next_url)
        return redirect(reverse("dashboard:overview"))


def _day_mini_candles(days: list) -> list:
    """Turns the last N day_features dicts (priceaction.days.day_features)
    into percentage positions a fixed-height CSS strip can draw directly —
    a tiny daily candle chart (PA-12), scaled to the shown days' own range.
    """
    if not days:
        return []
    top = max(d["high"] for d in days)
    bottom = min(d["low"] for d in days)
    span = (top - bottom) or 1.0
    out = []
    for d in days:
        body_top = max(d["open"], d["close"])
        body_bottom = min(d["open"], d["close"])
        out.append({
            "label": d["label"],
            "wick_top_pct": round((top - d["high"]) / span * 100, 1),
            "wick_height_pct": round((d["high"] - d["low"]) / span * 100, 1),
            "body_top_pct": round((top - body_top) / span * 100, 1),
            "body_height_pct": max(round((body_top - body_bottom) / span * 100, 1), 2),
            "bullish": d["close"] >= d["open"],
        })
    return out


class YesterdayTodayView(LoginRequiredMixin, TemplateView):
    """PA-12: the stored Phase-12/13 price-action summary for one symbol —
    yesterday's recap, the last 10 days as day-type badges, the hour
    layer, the energy meter, key levels and recent patterns. Read-only:
    the summary itself is always computed by run_bot (priceaction.jobs).
    """

    template_name = "dashboard/yesterday_today.html"

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        active_symbols = get_setting("active_symbols")
        symbol = self.request.GET.get("symbol") or (active_symbols[0] if active_symbols else "")
        context["active_symbols"] = active_symbols
        context["selected_symbol"] = symbol
        snapshot = PriceActionSnapshot.objects.filter(symbol=symbol).first()
        context["snapshot"] = snapshot
        summary = snapshot.summary if snapshot else None
        context["summary"] = summary
        day = (summary or {}).get("day") or {}
        context["day_candles"] = _day_mini_candles(day.get("days", [])) if day.get("available") else []
        return context


class PlaceholderView(LoginRequiredMixin, TemplateView):
    template_name = "dashboard/placeholder.html"

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        context["page_title"] = kwargs.get("page_title", "")
        return context


def _bar_chart_data(values: dict) -> list:
    """Turns a {label: value} dict into a list the `.bar-chart` template
    partial can render directly, with each bar's height scaled against the
    largest magnitude present (never against the raw value, which breaks
    for negative numbers in plain CSS height percentages).
    """
    if not values:
        return []
    max_abs = max(abs(v) for v in values.values()) or 1
    return [
        {"label": label, "value": value, "height_pct": round(abs(value) / max_abs * 100, 1)}
        for label, value in values.items()
    ]


def _default_trade_candidate(symbol: str, direction: str):
    """FR-ANL's preview needs a proposed entry/SL/TP/volume before any
    order exists — this builds one the same way the live strategy engine
    would (ATR/structure defaults, FR-STRAT-09), entirely from cached data
    so the dashboard process never has to touch MT5 itself.
    """
    tick = Tick.objects.filter(symbol=symbol).order_by("-created_at").first()
    spec = SymbolSpec.objects.filter(symbol=symbol).first()
    snapshot = AccountSnapshot.objects.order_by("-updated_at").first()
    if tick is None or spec is None or snapshot is None:
        return None

    m15_candles = list(CandleBar.objects.filter(symbol=symbol, timeframe="M15").order_by("-time")[:40])
    m15_candles.reverse()
    ctx = StrategyContext(
        symbol=symbol, now=timezone.now(), bid=tick.bid, ask=tick.ask,
        spread_points=(tick.ask - tick.bid) / spec.point if spec.point else 0.0, point=spec.point,
        m15_candles=m15_candles, settings=load_strategy_settings(symbol),
    )
    entry_price = tick.ask if direction == "buy" else tick.bid
    sl, tp = compute_sl_tp(ctx, direction, entry_price)
    if sl is None:
        return None

    risk_budget = snapshot.balance * get_setting("risk_max_risk_pct") / 100
    volume, _message = calculate_volume(
        risk_budget, abs(entry_price - sl), spec.tick_value, spec.volume_min, spec.volume_max, spec.volume_step, spec.point,
    )
    if not volume:
        return None
    return entry_price, sl, tp, volume


def _build_signal_cards(symbols):
    """The always-show-signal card (message-2 item 2) for every active
    symbol — built from cached data only, never None just because
    nothing would publish; only skipped when there isn't even enough
    cached data yet (no tick/spec for that symbol).
    """
    return [card for card in (build_signal_card(symbol) for symbol in symbols) if card is not None]


def _build_open_trades():
    """Shared by TradeView.get and dashboard.consumers' realtime snapshot
    — an open trade's `risk` (its live R-multiple especially) is the one
    number on this page that's actually worth pushing over a socket.
    """
    open_trades = list(Trade.objects.filter(closed_at__isnull=True).order_by("-opened_at")[:20])
    now = timezone.now()
    for trade in open_trades:
        trade.risk = assess_open_trade(trade, now=now)
    return open_trades


def _build_active_watches():
    """Shared by TradeView.get and dashboard.consumers' realtime snapshot
    — "Watch and tell me" alerts still waiting to fire or expire.
    """
    return Watch.objects.filter(fired_at__isnull=True, cancelled_at__isnull=True)[:20]


def _create_watch_from_post(request) -> str | None:
    """Shared by TradeView.post and SignalsView.post's "watch" action.
    Returns the success message, or None if the form was incomplete.
    """
    symbol = request.POST.get("symbol", "").strip()
    direction = request.POST.get("direction", "").strip()
    if not symbol or direction not in ("buy", "sell"):
        return None
    hours = get_setting("sig_watch_hours")
    Watch.objects.create(
        symbol=symbol, direction=direction, created_by=request.user,
        expires_at=timezone.now() + timedelta(hours=hours),
    )
    return (
        f"Watching {symbol} {direction.upper()} — I'll tell you if it starts passing every "
        f"check, for up to {hours:g}h."
    )


def _cancel_watch_from_post(request) -> None:
    watch_id = request.POST.get("watch_id", "").strip()
    Watch.objects.filter(pk=watch_id, fired_at__isnull=True, cancelled_at__isnull=True).update(
        cancelled_at=timezone.now(),
    )


def _create_pending_order_from_post(request) -> tuple[bool, str]:
    """The signal card's "Place limit order" button (message-1 item 6).
    Keeps the card's own SL/TP *distance* from its market entry_price,
    re-anchored to the user's chosen limit_price, so the R:R shown on
    the card is exactly what the limit order carries. Same card_status/
    confirm_amber gating as "Place"/"Place anyway" — the authoritative
    risk-engine check happens when run_bot actually sends it to the
    broker (execution.pipeline._place_pending_limit_order), same as
    every other manual trade. Returns (queued, message) — queued is False
    for an incomplete form, or when price has already passed the chosen
    limit level (real-time-page amendment round 2: a limit order at a
    level price has already passed would fill immediately, so this warns
    and points at "Place trade" instead rather than silently failing).
    """
    symbol = request.POST.get("symbol", "").strip()
    direction = request.POST.get("direction", "").strip()
    if not symbol or direction not in ("buy", "sell"):
        return False, "Couldn't queue that limit order — check the price and try again."

    card_status = request.POST.get("card_status", "").strip()
    if card_status in ("RED", "WAIT"):
        return False, "Couldn't queue that limit order — check the price and try again."
    if card_status == "AMBER" and not request.POST.get("confirm_amber"):
        return False, "Couldn't queue that limit order — check the price and try again."

    try:
        entry_price = float(request.POST.get("entry_price", ""))
        sl_price = float(request.POST.get("sl_price", ""))
        tp_price = float(request.POST.get("tp_price", ""))
        volume = float(request.POST.get("volume", ""))
        limit_price = float(request.POST.get("limit_price", ""))
    except ValueError:
        return False, "Couldn't queue that limit order — check the price and try again."

    tick = Tick.objects.filter(symbol=symbol).order_by("-created_at").first()
    current_price = (tick.ask if direction == "buy" else tick.bid) if tick else None
    if current_price is not None:
        passed_level = (
            (direction == "buy" and limit_price >= current_price)
            or (direction == "sell" and limit_price <= current_price)
        )
        if passed_level:
            return False, (
                f"Price ({current_price:g}) has already passed your limit level ({limit_price:g}) — "
                "it would fill immediately. Use \"Place trade\" for a market order instead."
            )

    sl_distance = abs(entry_price - sl_price)
    tp_distance = abs(tp_price - entry_price)
    new_sl = limit_price - sl_distance if direction == "buy" else limit_price + sl_distance
    new_tp = limit_price + tp_distance if direction == "buy" else limit_price - tp_distance

    # Screenshot-fixes round item 3: the user's own typed limit_price, and
    # the distance-based re-anchoring above, both carry raw float
    # precision — round every price landing on the order to this
    # symbol's own tick size, same as strategy.sltp.resolve_sl_tp already
    # does for a market order.
    spec = SymbolSpec.objects.filter(symbol=symbol).first()
    if spec is not None and spec.point:
        limit_price = round_to_tick(limit_price, spec.point)
        new_sl = round_to_tick(new_sl, spec.point)
        new_tp = round_to_tick(new_tp, spec.point)

    expiry_minutes = get_setting("sig_expiry_minutes")
    expires_at = timezone.now() + timedelta(minutes=expiry_minutes)
    # Never-overwrite-signals feature, point 2: nothing linked a
    # PendingOrder to a Signal before this — without a Signal row for
    # the order, there'd be nothing for Generate/Refresh's cancel-or-keep
    # prompt to find. `order_pending=True` keeps the candle simulator
    # off it (point 3) until a real broker fill actually triggers it.
    signal = SignalsSignal.objects.create(
        symbol=symbol, direction=direction, entry_price=limit_price, sl_price=new_sl,
        reason="Limit order queued from the signal card.", risk_status=card_status or "AMBER",
        risk_reason="Limit order queued from the signal card.", suggested_volume=volume,
        status="active", order_pending=True, expires_at=expires_at, mode="auto", source="card_trade",
    )
    SignalTarget.objects.create(
        signal=signal, target_index=1, price=new_tp, close_pct=100.0, lot=volume,
        r_multiple=abs(new_tp - limit_price) / sl_distance if sl_distance else None,
    )
    PendingOrder.objects.create(
        created_by=request.user, symbol=symbol, direction=direction, volume=volume,
        limit_price=limit_price, sl=new_sl, tp=new_tp, expires_at=expires_at, signal=signal,
    )
    return True, (
        f"Queued a {direction.upper()} limit order on {symbol} at {limit_price:g} "
        f"(SL {new_sl:g}, TP {new_tp:g}), expiring in {expiry_minutes:g} min if unfilled."
    )


def _build_active_signals():
    """Shared by SignalsView.get (Active tab) and dashboard.consumers'
    realtime snapshot.
    """
    active_signals = list(
        SignalsSignal.objects.filter(status="active").order_by("-created_at").prefetch_related("targets"),
    )
    for sig in active_signals:
        sig.copy_text = copy_signal_text(sig)  # SIG-26
    return active_signals


def _price_moved_too_much(symbol: str, direction: str, submitted_entry_price: float):
    """message-2 item 6's "Place trade" re-check: the entry price the user
    saw on the signal card can be a little stale by the time they submit
    it, so this compares it to the current cached tick using the same
    sig_price_moved_atr_mult x ATR threshold signals.trading.take_signal_trade
    already re-checks "Take this trade" with. Cached data only — never an
    MT5 call — since this runs in the dashboard process.

    Returns (True, detail) if it moved too far to trust without a reload,
    else (False, "").
    """
    tick = Tick.objects.filter(symbol=symbol).order_by("-created_at").first()
    if tick is None:
        return False, ""
    current_price = tick.ask if direction == "buy" else tick.bid

    candles = list(CandleBar.objects.filter(symbol=symbol, timeframe="M15").order_by("-time")[:20])
    candles.reverse()
    atr_value = atr(candles, period=14)
    if not atr_value:
        return False, ""

    moved = abs(current_price - submitted_entry_price)
    if moved > get_setting("sig_price_moved_atr_mult") * atr_value:
        return True, (
            f"Price has moved since this card loaded (from {submitted_entry_price:g} to "
            f"{current_price:g}) — reload the page to see the current numbers before placing it."
        )
    return False, ""


def _handle_signal_card_action(request, action: str):
    """Shared by TradeView.post and SignalsView.post: the always-show
    signal card (_signal_card.html) is rendered on both the Trade page
    and the Signals page's Active tab, and its own Place/Place anyway/
    Refresh-signal forms have no form `action=` target, so they submit
    back to whichever page rendered the card — this one handler covers
    both instead of only TradeView knowing about them (that gap was a
    404 on the Signals page: its POST fell through to a signal_id lookup
    that a card form never sends). Returns None if `action` isn't one of
    these, else (ok, message) for the caller to flash and redirect.
    """
    symbol = request.POST.get("symbol", "").strip()

    if action in ("buy", "sell"):
        if not symbol:
            return False, "Choose a symbol before placing a manual trade."

        # The plain Buy/Sell dropdown doesn't send these — only a signal
        # card's own Place/Place anyway form does, so a card status of ""
        # (never "RED"/"AMBER") is indistinguishable from that older,
        # simpler form and skips these checks the same way it always has.
        card_status = request.POST.get("card_status", "").strip()
        if card_status == "RED":
            return False, "This signal fails a risk rule and can't be placed."
        if card_status == "WAIT":
            return False, "No sizeable trade is available for this symbol right now."
        if card_status == "AMBER" and not request.POST.get("confirm_amber"):
            return False, "Check the confirmation box before placing an AMBER signal."

        entry_price_raw = request.POST.get("entry_price", "").strip()
        if entry_price_raw:
            try:
                submitted_entry = float(entry_price_raw)
            except ValueError:
                submitted_entry = None
            if submitted_entry is not None:
                moved, detail = _price_moved_too_much(symbol, action, submitted_entry)
                if moved:
                    return False, detail

        source = "manual_override" if card_status == "AMBER" else ""
        Command.objects.create(created_by=request.user, action=action, symbol=symbol, source=source)
        return True, f"Queued a manual {action} on {symbol}."

    if action == "refresh_signal":
        # Real-time-page amendment round 2: replaces a stale frozen
        # setup with a fresh one, archiving the old one to Signals
        # History as "Replaced (stale)".
        if refresh_signal_card(symbol):
            return True, f"Replaced the stale {symbol} signal with a fresh one."
        return False, "There was no frozen signal to refresh for that symbol."

    return None


class TradeView(LoginRequiredMixin, View):
    """FR-EXEC-04/05's front end: manual Buy/Sell, Close all and Pause/Resume.

    The dashboard can't call MT5 itself (only run_bot does), so a submission
    here just queues a Command row; run_bot's loop picks it up and acts on
    it, which is why the result isn't known until the next page load.
    """

    template_name = "dashboard/trade.html"

    def get(self, request):
        active_symbols = get_setting("active_symbols")
        context = {
            "active_symbols": active_symbols,
            "bot_paused": get_setting("bot_paused"),
            "open_trades": _build_open_trades(),
            "recent_signals": Signal.objects.all()[:20],
            "recent_commands": Command.objects.all()[:20],
            "signal_cards": _build_signal_cards(active_symbols),
            "active_watches": _build_active_watches(),
            # message-2 item 7: a small aggregate, not the full
            # trade_summary breakdown — just enough for one running line
            # ("Your overrides: N trades, W% win rate").
            "override_summary": trade_summary(Trade.objects.filter(source="manual_override")),
            # message-1 item 6 — limit orders still open or just resolved.
            "pending_orders": PendingOrder.objects.exclude(status__in=("filled", "cancelled", "expired", "failed"))[:20],
        }

        preview_symbol = request.GET.get("preview_symbol", "").strip()
        preview_direction = request.GET.get("preview_direction", "").strip()
        if preview_symbol and preview_direction in ("buy", "sell"):
            context["preview_symbol"] = preview_symbol
            context["preview_direction"] = preview_direction
            candidate = _default_trade_candidate(preview_symbol, preview_direction)
            if candidate is None:
                context["impact"] = None
            else:
                entry_price, sl, tp, volume = candidate
                context["impact"] = analyze_trade(
                    symbol=preview_symbol, direction=preview_direction, entry_price=entry_price,
                    sl_price=sl, tp_price=tp, volume=volume,
                )

        check_both_sides_symbol = request.GET.get("check_both_sides", "").strip()
        if check_both_sides_symbol:
            context["check_both_sides_symbol"] = check_both_sides_symbol
            context["both_sides"] = check_both_sides(check_both_sides_symbol)

        # Real-time-page amendment round 2: a stale card's Place button
        # links here instead of submitting straight away, so the old vs.
        # new numbers can be shown before anything is queued.
        reprice_symbol = request.GET.get("reprice_symbol", "").strip()
        if reprice_symbol:
            context["reprice_symbol"] = reprice_symbol
            context["reprice"] = reprice_preview(reprice_symbol)

        return render(request, self.template_name, context)

    def post(self, request):
        action = request.POST.get("action")

        card_result = _handle_signal_card_action(request, action)
        if card_result is not None:
            ok, detail = card_result
            (messages.success if ok else messages.error)(request, detail)
            return redirect(reverse("dashboard:trade"))

        if action == "close_all":
            Command.objects.create(created_by=request.user, action="close_all")
            messages.success(request, "Queued Close all.")
        elif action in ("pause", "resume"):
            Command.objects.create(created_by=request.user, action=action)
            messages.success(request, f"Queued {action}.")
        elif action == "watch":
            message = _create_watch_from_post(request)
            if message is None:
                messages.error(request, "Choose a symbol and direction before watching it.")
            else:
                messages.success(request, message)
        elif action == "cancel_watch":
            _cancel_watch_from_post(request)
            messages.success(request, "Watch cancelled.")
        elif action == "place_limit_order":
            queued, message = _create_pending_order_from_post(request)
            if queued:
                messages.success(request, message)
            else:
                messages.error(request, message)
        elif action == "cancel_limit_order":
            pending_id = request.POST.get("pending_order_id", "").strip()
            updated = PendingOrder.objects.filter(
                id=pending_id, status__in=("pending", "cancel_requested"),
            ).update(status="cancel_requested")
            messages.success(request, "Cancel requested." if updated else "That limit order is no longer pending.")
        else:
            messages.error(request, "Unknown action.")

        return redirect(reverse("dashboard:trade"))


class SignalsView(LoginRequiredMixin, View):
    """SIG-20 to SIG-24's four tabs. signals.pipeline.publish_signal_from_pipeline
    and signals.outcome.resolve_signal_outcomes write the rows here; this
    only reads, plus a manual Cancel escape hatch on the Active tab (also
    doubles as a way out of the duplicate-guard window).
    """

    template_name = "dashboard/signals.html"

    def _filtered_history(self, request):
        signals = SignalsSignal.objects.exclude(status="rejected").prefetch_related("targets")
        symbol = request.GET.get("symbol", "").strip()
        if symbol:
            signals = signals.filter(symbol=symbol)
        direction = request.GET.get("direction", "").strip()
        if direction in ("buy", "sell"):
            signals = signals.filter(direction=direction)
        status = request.GET.get("status", "").strip()
        if status:
            signals = signals.filter(status=status)
        risk_status = request.GET.get("risk_status", "").strip()
        if risk_status:
            signals = signals.filter(risk_status=risk_status)
        date_from = request.GET.get("date_from", "").strip()
        if date_from:
            signals = signals.filter(created_at__date__gte=date_from)
        date_to = request.GET.get("date_to", "").strip()
        if date_to:
            signals = signals.filter(created_at__date__lte=date_to)
        return signals.order_by("-created_at")

    def get(self, request):
        tab = request.GET.get("tab", "active")

        if tab == "history" and request.GET.get("export") == "csv":
            response = HttpResponse(content_type="text/csv")
            response["Content-Disposition"] = 'attachment; filename="goldbot_signals.csv"'
            writer = csv.writer(response)
            for row in signal_csv_rows(self._filtered_history(request)):
                writer.writerow(row)
            return response

        context = {
            "tab": tab, "active_symbols": get_setting("active_symbols"),
            "trading_mode": get_setting("trading_mode"),
        }
        if tab == "history":
            context.update({
                "signals": self._filtered_history(request)[:200],
                "filter_symbol": request.GET.get("symbol", ""),
                "filter_direction": request.GET.get("direction", ""),
                "filter_status": request.GET.get("status", ""),
                "filter_risk_status": request.GET.get("risk_status", ""),
                "filter_date_from": request.GET.get("date_from", ""),
                "filter_date_to": request.GET.get("date_to", ""),
                "status_choices": STATUS_CHOICES,
            })
        elif tab == "rejected":
            context["signals"] = SignalsSignal.objects.filter(status="rejected").order_by("-created_at")[:200]
        elif tab == "stats":
            period_days = int(request.GET.get("days", 30))
            since = timezone.now() - timedelta(days=period_days)
            signals = SignalsSignal.objects.filter(created_at__gte=since).prefetch_related("targets")
            context.update({"stats": signal_stats(signals), "period_days": period_days})
        else:
            tab = "active"
            context["tab"] = "active"
            context["active_signals"] = _build_active_signals()
            context["signal_cards"] = _build_signal_cards(context["active_symbols"])
            context["active_watches"] = _build_active_watches()

        check_both_sides_symbol = request.GET.get("check_both_sides", "").strip()
        if check_both_sides_symbol:
            context["check_both_sides_symbol"] = check_both_sides_symbol
            context["both_sides"] = check_both_sides(check_both_sides_symbol)

        return render(request, self.template_name, context)

    def post(self, request):
        action = request.POST.get("action", "cancel")

        # The always-show signal card (_signal_card.html) is rendered on
        # this page's Active tab too, and its own Place/Place anyway/
        # Refresh-signal forms have no form `action=` target — they land
        # here, and used to 404 (fell through to the signal_id lookup
        # below, which a card form never sends).
        card_result = _handle_signal_card_action(request, action)
        if card_result is not None:
            ok, detail = card_result
            (messages.success if ok else messages.error)(request, detail)
            return redirect(reverse("dashboard:signals"))

        if action == "generate":
            symbol = request.POST.get("symbol", "").strip()
            direction = request.POST.get("direction", "").strip()
            if symbol not in get_setting("active_symbols"):
                messages.error(request, "Pick one of the active symbols.")
            elif direction not in ("buy", "sell", "both", "auto"):
                messages.error(request, "Pick Auto, Buy, Sell or Both.")
            else:
                # The dashboard process has no MT5 connection (only run_bot
                # does) — queue a Command the same way "Take this trade"
                # already does, and let run_bot's loop act on it. "Both"
                # queues one buy and one sell Command rather than teaching
                # generate_manual_signal a third direction — each is sized
                # and risk-checked independently, exactly as if generated
                # one at a time. "Auto" (screenshot-fixes round item 10)
                # passes straight through — generate_manual_signal resolves
                # the best side itself, once it has a live strategy context.
                directions = ("buy", "sell") if direction == "both" else (direction,)
                for one_direction in directions:
                    Command.objects.create(
                        created_by=request.user, action="generate_signal", symbol=symbol, direction=one_direction,
                    )
                label = {"both": "a buy and a sell signal", "auto": "the best-side signal"}.get(
                    direction, f"a {direction} signal",
                )
                messages.success(request, f"Queued generating {label} for {symbol}.")
            return redirect(reverse("dashboard:signals"))

        if action == "watch":
            message = _create_watch_from_post(request)
            if message is None:
                messages.error(request, "Choose a symbol and direction before watching it.")
            else:
                messages.success(request, message)
            return redirect(reverse("dashboard:signals"))

        if action == "cancel_watch":
            _cancel_watch_from_post(request)
            messages.success(request, "Watch cancelled.")
            return redirect(reverse("dashboard:signals"))

        signal_id = request.POST.get("signal_id")
        sig = get_object_or_404(SignalsSignal, id=signal_id, status="active")

        if action == "take":
            # SIG-25: the dashboard process has no MT5 connection (only
            # run_bot does) — queue a Command the same way manual Buy/Sell
            # already does, and let run_bot's loop act on it.
            Command.objects.create(
                created_by=request.user, action="take_signal", signal=sig,
                confirm_amber=request.POST.get("confirm_amber") == "1",
            )
            messages.success(request, f"Queued taking the {sig.get_direction_display()} {sig.symbol} signal.")
            return redirect(reverse("dashboard:signals"))

        sig.status = "cancelled"
        sig.save(update_fields=["status"])
        SignalEvent.objects.create(signal=sig, event_type="cancelled", detail="Cancelled from the Signals page.")
        messages.success(request, f"Cancelled the {sig.get_direction_display()} {sig.symbol} signal.")
        return redirect(reverse("dashboard:signals"))


class NewsView(LoginRequiredMixin, TemplateView):
    """FR-DASH-09: headline cards, news score gauge per symbol, and
    calendar cards (FR-NEWS-05). The headline feed itself updates live over
    a WebSocket (news/consumers.py); this just renders the first paint.
    """

    template_name = "dashboard/news.html"

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        context["active_symbols"] = get_setting("active_symbols")
        context["canonical_symbols"] = CANONICAL_SYMBOLS
        headlines = list(
            Headline.objects.filter(analyzed=True).order_by("-impact_score")[:50].prefetch_related("symbol_effects"),
        )
        for headline in headlines:
            headline.affects_csv = ",".join(headline.affecting_symbols())
        context["headlines"] = headlines
        context["scores"] = {
            symbol: NewsScoreSnapshot.objects.filter(symbol=symbol).order_by("-computed_at").first()
            for symbol in CANONICAL_SYMBOLS
        }
        upcoming = CalendarEvent.objects.filter(event_time__gte=timezone.now()).order_by("event_time")[:20]
        context["upcoming_events"] = [(event, meaning_for_event(event)) for event in upcoming]
        return context


class BriefingView(LoginRequiredMixin, View):
    """FR-DASH-10: the latest AI briefing per symbol, with a "Generate now"
    button (FR-AI-04's "on demand") that queues a Command for run_bot to
    act on, the same pattern as the Trade page's manual controls.

    Message-1 item 2: one tab per *enabled* symbol (active_symbols, which
    can change), not a hardcoded stack of every CANONICAL_SYMBOLS card —
    a symbol turned off in Instrument settings simply stops having a tab.
    """

    template_name = "dashboard/briefing.html"

    def get(self, request):
        active_symbols = get_setting("active_symbols")
        tab = request.GET.get("tab", "").strip()
        if tab not in active_symbols:
            tab = active_symbols[0] if active_symbols else ""
        canonical = canonical_symbol(tab) if tab else None
        context = {
            "active_symbols": active_symbols,
            "tab": tab,
            "tab_briefing": (
                Briefing.objects.filter(symbol=canonical).order_by("-created_at").first() if canonical else None
            ),
        }
        return render(request, self.template_name, context)

    def post(self, request):
        symbol = request.POST.get("symbol", "").strip()
        if not symbol:
            messages.error(request, "Choose a symbol first.")
        else:
            Command.objects.create(created_by=request.user, action="generate_briefing", symbol=symbol)
            messages.success(request, f"Queued a fresh briefing for {symbol}.")
        return redirect(f"{reverse('dashboard:briefing')}?tab={symbol}")


class HistoryView(LoginRequiredMixin, View):
    """FR-DASH-11: trades table (search/filter/export CSV), win rate,
    average win/loss, profit factor, expectancy, max drawdown, equity
    curve, P/L by symbol/hour/weekday, and the R-multiple distribution.
    """

    template_name = "dashboard/history.html"

    def _filtered_trades(self, request):
        trades = Trade.objects.all()
        symbol = request.GET.get("symbol", "").strip()
        if symbol:
            trades = trades.filter(symbol=symbol)
        direction = request.GET.get("direction", "").strip()
        if direction in ("buy", "sell"):
            trades = trades.filter(direction=direction)
        account_type = request.GET.get("account_type", "").strip()
        if account_type == "demo":
            trades = trades.filter(is_demo=True)
        elif account_type == "live":
            trades = trades.filter(is_demo=False)
        return trades

    def get(self, request):
        trades = self._filtered_trades(request)

        if request.GET.get("export") == "csv":
            response = HttpResponse(content_type="text/csv")
            response["Content-Disposition"] = 'attachment; filename="goldbot_trades.csv"'
            writer = csv.writer(response)
            for row in trade_csv_rows(trades.order_by("-opened_at")):
                writer.writerow(row)
            return response

        summary = trade_summary(trades)
        active_symbols = get_setting("active_symbols")
        context = {
            "active_symbols": active_symbols,
            "filter_symbol": request.GET.get("symbol", ""),
            "filter_direction": request.GET.get("direction", ""),
            "filter_account_type": request.GET.get("account_type", ""),
            "trades": trades.order_by("-opened_at")[:200],
            "summary": summary,
            "per_symbol_stats": per_symbol_summary(trades, active_symbols),
            "pnl_by_symbol_bars": _bar_chart_data(summary["pnl_by_symbol"]),
            "r_multiple_bars": _bar_chart_data(
                {f"{r}R": count for r, count in summary["r_multiple_histogram"].items()}
            ),
            # PA-13: win rate/expectancy by previous-day type, pattern
            # presence and AI-mode vs Python-only — proof the price-action
            # layer (or going without AI) is actually helping, not a guess.
            "pa_stats_by_day_type": stats_by_day_type(trades),
            "pa_stats_by_pattern": stats_by_pattern_presence(trades),
            "pa_stats_by_mode": stats_by_mode(trades),
            "news_exit_stats": news_exit_savings_stats(),  # NX-07
            # Message-2 item 7: a manual trade taken past a red warning is
            # tagged source="manual_override" at the moment it's placed
            # (execution.pipeline) — shown here separately from every
            # other trade, so overriding a warning is a visible, judged
            # choice rather than something that quietly blends into the
            # bot's own numbers.
            "override_summary": trade_summary(trades.filter(source="manual_override")),
            "non_override_summary": trade_summary(trades.exclude(source="manual_override")),
        }
        return render(request, self.template_name, context)


class AiReportCardView(LoginRequiredMixin, TemplateView):
    """FR-DASH-13 (FR-AI-07): accuracy by symbol and by predicted
    direction, confidence calibration, scenario-outcome accuracy, and
    today's AI call budget status. Every figure here is an estimate — the
    template labels it that way everywhere it appears.
    """

    template_name = "dashboard/ai_report_card.html"

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        context["accuracy_by_symbol"] = accuracy_by_symbol()
        context["accuracy_by_direction"] = accuracy_by_direction()
        context["calibration_buckets"] = calibration_buckets()
        context["scenario_accuracy"] = scenario_accuracy()
        context["call_budget"] = call_budget_status()
        # CC-09/CC-10: is a second AI brain actually worth it, and what
        # does it cost per task?
        context["accuracy_by_provider"] = accuracy_by_provider()
        context["usage_by_provider_and_task"] = usage_by_provider_and_task()
        # PA-11/PA-13: AI mode vs Python-only, so "is the AI actually
        # helping" has a real answer next to the AI-specific figures above.
        context["pa_stats_by_mode"] = stats_by_mode(Trade.objects.all())
        return context


class BacktestView(LoginRequiredMixin, View):
    """FR-DASH-14 (FR-EXEC-07): request a backtest (queued for run_bot,
    the only process that can fetch deep historical MT5 data) and view
    past results, including the walk-forward in-sample/out-of-sample
    split.
    """

    template_name = "dashboard/backtest.html"

    def get(self, request):
        context = {
            "active_symbols": get_setting("active_symbols"),
            "runs": BacktestRun.objects.all()[:20],
        }
        return render(request, self.template_name, context)

    def post(self, request):
        symbol = request.POST.get("symbol", "").strip()
        try:
            months = int(request.POST.get("months", 3))
        except ValueError:
            months = 3
        if not symbol:
            messages.error(request, "Choose a symbol first.")
        else:
            BacktestRun.objects.create(symbol=symbol, months=max(1, min(months, 6)), requested_by=request.user)
            messages.success(request, f"Queued a {months}-month backtest for {symbol}.")
        return redirect(reverse("dashboard:backtest"))


class AccountsView(LoginRequiredMixin, View):
    """FR-SET-03: add/edit/delete MT5 accounts, Test connection, Set as
    active. The dashboard can't call MT5 itself, so Test/Set active queue
    a Command for run_bot and the result shows up on the next page load.
    """

    template_name = "dashboard/accounts.html"

    def get(self, request):
        active_account = get_active_account()
        test_order_cost_estimates = {}
        for symbol in get_setting("active_symbols"):
            tick = Tick.objects.filter(symbol=symbol).order_by("-created_at").first()
            spec = SymbolSpec.objects.filter(symbol=symbol).first()
            if tick is not None and spec is not None:
                test_order_cost_estimates[symbol] = (tick.ask - tick.bid) * spec.volume_min * spec.contract_size

        context = {
            "accounts": BrokerAccount.objects.all(),
            "recent_commands": Command.objects.filter(action__in=["test_account", "switch_account"])[:10],
            "active_symbols": get_setting("active_symbols"),
            "test_order_runs": OrderTestRun.objects.all()[:10],
            # message-2 amendment: the test order now also runs on a live
            # account, behind a typed confirmation + this estimated cost
            # (spread only — the smallest lot is closed ~10s later).
            "active_account_is_live": active_account is not None and not active_account.is_demo,
            "test_order_cost_estimates": test_order_cost_estimates,
        }
        return render(request, self.template_name, context)

    def post(self, request):
        action = request.POST.get("action")

        if action == "add":
            account = BrokerAccount(
                nickname=request.POST.get("nickname", "").strip() or "MT5 account",
                login=request.POST.get("login", "0").strip() or 0,
                server=request.POST.get("server", "").strip(),
                terminal_path=request.POST.get("terminal_path", "").strip(),
                is_demo=request.POST.get("is_demo") == "on",
            )
            set_account_password(account, request.POST.get("password", ""))
            account.save()
            AuditLog.objects.create(user=request.user, action="account_added", detail=account.nickname)
            messages.success(request, f"Added {account.nickname}.")
        elif action == "edit":
            account = get_object_or_404(BrokerAccount, pk=request.POST.get("account_id"))
            account.nickname = request.POST.get("nickname", account.nickname).strip()
            account.login = request.POST.get("login", account.login).strip()
            account.server = request.POST.get("server", account.server).strip()
            account.terminal_path = request.POST.get("terminal_path", "").strip()
            account.is_demo = request.POST.get("is_demo") == "on"
            new_password = request.POST.get("password", "")
            if new_password:
                set_account_password(account, new_password)
            account.save()
            AuditLog.objects.create(user=request.user, action="account_edited", detail=account.nickname)
            messages.success(request, f"Updated {account.nickname}.")
        elif action == "delete":
            account = get_object_or_404(BrokerAccount, pk=request.POST.get("account_id"))
            if not password_confirmed(request):
                messages.error(request, "Enter your password to delete an account.")
                return redirect(reverse("dashboard:accounts"))
            nickname = account.nickname
            account.delete()
            AuditLog.objects.create(user=request.user, action="account_deleted", detail=nickname)
            messages.success(request, f"Deleted {nickname}.")
        elif action == "test":
            account = get_object_or_404(BrokerAccount, pk=request.POST.get("account_id"))
            Command.objects.create(created_by=request.user, action="test_account", account=account)
            messages.success(request, f"Queued a connection test for {account.nickname}.")
        elif action == "set_active":
            account = get_object_or_404(BrokerAccount, pk=request.POST.get("account_id"))
            Command.objects.create(created_by=request.user, action="switch_account", account=account)
            messages.success(request, f"Queued switching to {account.nickname}.")
        elif action == "test_order":
            symbol = request.POST.get("symbol", "").strip()
            if not symbol:
                messages.error(request, "Pick a symbol to test.")
            else:
                active_account = get_active_account()
                is_live = active_account is not None and not active_account.is_demo
                if is_live and request.POST.get("live_confirm", "").strip().upper() != "I ACCEPT":
                    messages.error(
                        request,
                        'This account is LIVE — type "I ACCEPT" to run a test order with real money.',
                    )
                    return redirect(reverse("dashboard:accounts"))
                OrderTestRun.objects.create(created_by=request.user, symbol=symbol, live_confirmed=is_live)
                messages.success(
                    request,
                    f"Queued a test order for {symbol} "
                    f"({'LIVE — real money' if is_live else 'demo only'}) — results below shortly.",
                )
        else:
            messages.error(request, "Unknown action.")

        return redirect(reverse("dashboard:accounts"))


class InstrumentsView(LoginRequiredMixin, View):
    """Multi-instrument addon: per-symbol trading controls — on/off, mode
    (Auto trade / Signals only / Off), and optional overrides of the
    spread, confidence, risk, session-window and news-category settings
    that would otherwise apply globally. One row per `news.symbols.
    CANONICAL_SYMBOLS` entry, always present (`InstrumentSettings.
    for_symbol` creates it on first read with the safe defaults).
    """

    template_name = "dashboard/instruments.html"

    def get(self, request):
        active_symbols = get_setting("active_symbols")
        now_local = timezone.localtime()

        today = now_local.date()
        today_trades = Trade.objects.filter(closed_at__date=today, symbol__in=active_symbols)
        pnl_today = today_pnl_by_symbol(today_trades, active_symbols, today=today)

        instruments = []
        for symbol in CANONICAL_SYMBOLS:
            broker_symbol = next((s for s in active_symbols if canonical_symbol(s) == symbol), None)
            spread_points = None
            if broker_symbol:
                tick = Tick.objects.filter(symbol=broker_symbol).order_by("-created_at").first()
                spec = SymbolSpec.objects.filter(symbol=broker_symbol).first()
                if tick is not None and spec is not None and spec.point:
                    spread_points = (tick.ask - tick.bid) / spec.point

            # Per-symbol settings (this instrument's own session-window
            # override narrows the global one — InstrumentSettings.
            # effective_session_window, applied inside load_strategy_settings
            # when given a symbol) so this badge can never say "open" while
            # the real strategy pipeline, which loads its settings the same
            # way, would say "outside the window", or vice versa.
            strategy_settings = load_strategy_settings(broker_symbol or symbol)
            window_start, window_end, _max_run_until = _session_window_for_today(now_local, strategy_settings)
            in_session_window = (
                bool(strategy_settings.get("ignore_session_window")) or (window_start <= now_local < window_end)
            )

            # BTC/USD's 24/7 weekend exception lives only in the
            # weekday/weekend half of this check — the time-of-day session
            # window below still applies to every symbol alike (matches
            # evaluate_signal's own check order: check_strat_00 then
            # check_strat_01, both unconditional).
            ctx = StrategyContext(
                symbol=broker_symbol or symbol, now=timezone.now(),
                bid=0.0, ask=0.0, spread_points=0.0, point=1.0, settings=strategy_settings,
            )
            market_open, _reason, _data = check_strat_00_market_hours(ctx)
            instruments.append({
                "settings": InstrumentSettings.for_symbol(symbol),
                "broker_symbol": broker_symbol,
                "spread_points": spread_points,
                "session_open": market_open and in_session_window,
                "today_pnl": pnl_today.get(broker_symbol, 0.0) if broker_symbol else 0.0,
            })

        context = {
            "instruments": instruments,
            "global_max_risk_pct": get_setting("risk_max_risk_pct"),
        }
        return render(request, self.template_name, context)

    @staticmethod
    def _float_or_none(request, field):
        raw = request.POST.get(field, "").strip()
        return float(raw) if raw else None

    def post(self, request):
        symbol = request.POST.get("symbol")
        instrument = get_object_or_404(InstrumentSettings, symbol=symbol)
        instrument.enabled = request.POST.get("enabled") == "on"
        instrument.mode = request.POST.get("mode", instrument.mode)
        instrument.max_spread_points = self._float_or_none(request, "max_spread_points")
        instrument.min_confidence_pct = self._float_or_none(request, "min_confidence_pct")
        instrument.max_risk_pct = self._float_or_none(request, "max_risk_pct")
        instrument.session_start = request.POST.get("session_start", "").strip()
        instrument.session_end = request.POST.get("session_end", "").strip()
        instrument.news_categories = request.POST.get("news_categories", "").strip()
        instrument.save()
        AuditLog.objects.create(
            user=request.user, action="instrument_settings_changed",
            detail=f"{symbol} -> mode={instrument.mode}, enabled={instrument.enabled}",
        )
        messages.success(request, f"Updated {symbol}.")
        return redirect(reverse("dashboard:instruments"))


class SettingsView(LoginRequiredMixin, View):
    """FR-SET-07: every tunable setting, grouped and described, with a
    Reset to defaults button. Risk settings are routed through
    risk/settings_gate.py's FR-RISK-19 tighten-now/loosen-next-day rule.
    Live trading and the kill-switch reset are sensitive actions
    (NFR-SEC-03) gated behind re-entering your password.
    """

    template_name = "dashboard/settings.html"

    # Which tab each schema group's fields render under — purely a
    # presentation grouping (one long page was hard to scan), not a
    # change to what's saved or how: every group still lives in one
    # <form>, just split into CSS-hidden/shown panels client-side
    # (settings-tabs.js), so Save/Reset still submit every field at once
    # regardless of which tab happens to be open.
    TABS = [
        ("general", "General"),
        ("broker", "Broker & Session"),
        ("strategy", "Strategy & Risk"),
        ("ai_news", "AI & News"),
        ("live", "Live Trading & Safety"),
        ("system", "System"),
    ]
    _GROUP_TAB = {
        "Display": "general", "Notifications": "general", "Active symbols": "general",
        "Analysis & backtesting": "general",
        "Broker connection": "broker", "Session & security": "broker",
        "Strategy": "strategy", "Execution": "strategy", "Risk": "strategy",
        "Signals": "strategy", "Signal scoring": "strategy", "News exit": "strategy", "Signal alerts": "strategy",
        "News & AI": "ai_news", "Claude Code (personal)": "ai_news",
        "AI routing, budget & web search": "ai_news",
        "Updates & diagnostics": "system",
    }

    @staticmethod
    def _visible_schema_groups():
        """CC-14: the Claude Code (personal) group is entirely absent from
        customer builds — not just visually hidden, so neither a rendered
        form field nor a reset/save loop can touch it there.
        """
        if not is_customer_build():
            return SETTINGS_SCHEMA
        return [g for g in SETTINGS_SCHEMA if not g.hide_in_customer_build]

    def _grouped_by_tab(self, groups):
        by_tab = {key: [] for key, _label in self.TABS}
        for group in groups:
            by_tab[self._GROUP_TAB.get(group.title, "general")].append(group)
        return by_tab

    def get(self, request):
        groups = self._visible_schema_groups()
        # Screenshot-fixes round item 1: the kill switch is per-account
        # now (AccountRiskState) — shown (and reset) for whichever
        # account is actually connected right now, not a global flag.
        current_snapshot = AccountSnapshot.objects.order_by("-updated_at").first()
        current_account_login = current_snapshot.account_login if current_snapshot else None
        current_account_risk_state = (
            AccountRiskState.objects.filter(account_login=current_account_login).first()
            if current_account_login is not None else None
        )
        context = {
            "groups": groups,
            "tabs": self.TABS,
            "grouped_by_tab": self._grouped_by_tab(groups),
            "values": {f.key: get_setting(f.key) for f in (field for group in groups for field in group.fields)},
            "live_trading_enabled": get_setting("live_trading_enabled"),
            # message-2 amendment: the "N demo trades completed" number no
            # longer blocks any trade — it's shown here, once, as a
            # warning on the one-time enable-live-trading dialog instead.
            "demo_trades_completed": demo_trades_completed_count(),
            "min_demo_trades_for_live": get_setting("risk_min_demo_trades_for_live"),
            "kill_switch_locked": bool(current_account_risk_state and current_account_risk_state.kill_switch_locked),
            "kill_switch_account_login": current_account_login,
            "has_finnhub_key": bool(get_secret("news_finnhub_api_key")),
            "has_gemini_key": bool(get_secret("ai_gemini_api_key")),
            "has_claude_api_key": bool(get_secret("ai_claude_api_key")),
            "has_telegram": bool(get_secret("telegram_bot_token")) and bool(get_secret("telegram_chat_id")),
            "telegram_test_result": request.session.pop("telegram_test_result", None),
            "update_check_result": request.session.pop("update_check_result", None),
            "lan_access_allowed": is_lan_access_allowed(),
            "momentum_thresholds": [
                info for info in (momentum_threshold_preview(s) for s in get_setting("active_symbols")) if info
            ],
        }
        if sys.platform == "darwin":
            data_folder = mt5_detect.find_macos_wine_data_folder()
            context["is_macos"] = True
            context["eabridge_bridge_token"] = get_or_create_bridge_token()
            context["eabridge_data_folder"] = str(data_folder) if data_folder else ""
            context["eabridge_ea_install_result"] = request.session.pop("eabridge_ea_install_result", None)
            context["eabridge_launch_result"] = request.session.pop("eabridge_launch_result", None)
        if not is_customer_build():
            context["claude_code_detection"] = detection_status()
            context["claude_code_skill_text"] = read_skill()
            context["claude_code_skill_is_default"] = is_default(read_skill())
            context["claude_code_test_result"] = request.session.pop("claude_code_test_result", None)
        return render(request, self.template_name, context)

    def post(self, request):
        action = request.POST.get("action", "save")

        if action == "reset_defaults":
            from config import DEFAULTS
            for field in (f for group in self._visible_schema_groups() for f in group.fields):
                if field.is_risk:
                    set_risk_setting(field.key, DEFAULTS[field.key], user=request.user)
                else:
                    set_setting(field.key, DEFAULTS[field.key], user=request.user)
            messages.success(request, "All settings reset to their defaults.")
            return redirect(reverse("dashboard:settings"))

        if action == "save_skill":
            if is_customer_build():
                return redirect(reverse("dashboard:settings"))
            write_skill(request.POST.get("skill_text", ""), user=request.user)
            messages.success(request, "Market-analyst skill saved.")
            return redirect(reverse("dashboard:settings"))

        if action == "reset_skill":
            if is_customer_build():
                return redirect(reverse("dashboard:settings"))
            reset_to_default(user=request.user)
            messages.success(request, "Market-analyst skill reset to the default template.")
            return redirect(reverse("dashboard:settings"))

        if action == "test_claude_code":
            if is_customer_build():
                return redirect(reverse("dashboard:settings"))
            client, error = get_configured_claude_code_client(
                get_setting("ai_claude_code_method"),
                model=get_setting("ai_claude_code_model"),
                timeout_seconds=get_setting("ai_claude_code_timeout_seconds"),
            )
            if client is None:
                messages.error(request, f"Couldn't test Claude Code: {error}")
                return redirect(reverse("dashboard:settings"))
            try:
                result = test_skill(client)
            except ClaudeCodeUsageLimitedError as exc:
                messages.error(request, f"Claude Code usage limit reached: {exc}")
                return redirect(reverse("dashboard:settings"))
            if result is None:
                messages.error(request, "Claude Code didn't return a usable answer — check Logs for details.")
            else:
                request.session["claude_code_test_result"] = result
                messages.success(request, "Claude Code test completed.")
            return redirect(reverse("dashboard:settings"))

        if action == "save_keys":
            if not password_confirmed(request):
                messages.error(request, "Enter your password to change API keys.")
                return redirect(reverse("dashboard:settings"))
            finnhub_key = request.POST.get("news_finnhub_api_key", "").strip()
            gemini_key = request.POST.get("ai_gemini_api_key", "").strip()
            claude_api_key = request.POST.get("ai_claude_api_key", "").strip()
            if finnhub_key:
                set_secret("news_finnhub_api_key", finnhub_key, user=request.user)
                AuditLog.objects.create(user=request.user, action="api_key_changed", detail="news_finnhub_api_key")
                messages.success(request, "Finnhub API key saved.")
            if gemini_key:
                set_secret("ai_gemini_api_key", gemini_key, user=request.user)
                AuditLog.objects.create(user=request.user, action="api_key_changed", detail="ai_gemini_api_key")
                messages.success(request, "Gemini API key saved.")
            if claude_api_key:
                set_secret("ai_claude_api_key", claude_api_key, user=request.user)
                AuditLog.objects.create(user=request.user, action="api_key_changed", detail="ai_claude_api_key")
                messages.success(request, "Claude API key saved.")
            telegram_bot_token = request.POST.get("telegram_bot_token", "").strip()
            telegram_chat_id = request.POST.get("telegram_chat_id", "").strip()
            if telegram_bot_token:
                set_secret("telegram_bot_token", telegram_bot_token, user=request.user)
                AuditLog.objects.create(user=request.user, action="api_key_changed", detail="telegram_bot_token")
                messages.success(request, "Telegram bot token saved.")
            if telegram_chat_id:
                set_secret("telegram_chat_id", telegram_chat_id, user=request.user)
                AuditLog.objects.create(user=request.user, action="api_key_changed", detail="telegram_chat_id")
                messages.success(request, "Telegram chat id saved.")
            return redirect(reverse("dashboard:settings"))

        if action == "test_telegram":
            if not password_confirmed(request):
                messages.error(request, "Enter your password to test Telegram.")
                return redirect(reverse("dashboard:settings"))
            success, detail = send_telegram_message("GoldBot test message — if you can read this, Telegram alerts are wired up correctly.")
            request.session["telegram_test_result"] = {"success": success, "detail": detail}
            if success:
                messages.success(request, "Test message sent.")
            else:
                messages.error(request, f"Telegram test failed: {detail}")
            return redirect(reverse("dashboard:settings"))

        if action == "install_eabridge_ea":
            if sys.platform != "darwin":
                return redirect(reverse("dashboard:settings"))
            data_folder = mt5_detect.find_macos_wine_data_folder()
            if data_folder is None:
                request.session["eabridge_ea_install_result"] = {
                    "success": False,
                    "detail": "No Mac MT5 install found. Install MetaTrader 5 first, then try again.",
                }
            else:
                try:
                    dest = install_ea(data_folder)
                    request.session["eabridge_ea_install_result"] = {
                        "success": True,
                        "detail": f"Copied to {dest}. Now open MetaEditor (from MT5's Tools menu), open the file and press F7 to compile it.",
                    }
                except OSError as exc:
                    request.session["eabridge_ea_install_result"] = {"success": False, "detail": str(exc)}
            return redirect(reverse("dashboard:settings"))

        if action == "launch_mt5_terminal":
            if sys.platform != "darwin":
                return redirect(reverse("dashboard:settings"))
            success, detail = launch_mt5_terminal()
            request.session["eabridge_launch_result"] = {"success": success, "detail": detail}
            return redirect(reverse("dashboard:settings"))

        if action == "toggle_live":
            if not password_confirmed(request):
                messages.error(request, "Enter your password to change live trading.")
                return redirect(reverse("dashboard:settings"))
            enable = request.POST.get("live_trading_enabled") == "on"
            # message-2 amendment: turning live trading ON is the one
            # deliberate, typed confirmation that replaces the old
            # per-trade "N demo trades completed" block — turning it off
            # needs no extra typing, there's nothing risky about that.
            if enable and request.POST.get("live_confirm", "").strip().upper() != "I ACCEPT":
                messages.error(request, 'Type "I ACCEPT" to turn on live trading — it trades real money.')
                return redirect(reverse("dashboard:settings"))
            set_setting("live_trading_enabled", enable, user=request.user)
            AuditLog.objects.create(user=request.user, action="live_trading_changed", detail=f"enabled={enable}")
            messages.success(request, "Live trading enabled." if enable else "Live trading disabled.")
            return redirect(reverse("dashboard:settings"))

        if action == "reset_kill_switch":
            if not password_confirmed(request):
                messages.error(request, "Enter your password to reset the kill switch.")
                return redirect(reverse("dashboard:settings"))
            if request.POST.get("kill_switch_confirm", "").strip().upper() != "RESET":
                messages.error(request, 'Type "RESET" to confirm resetting the kill switch.')
                return redirect(reverse("dashboard:settings"))
            # Screenshot-fixes round item 1: resets only the currently
            # connected account's own lock (AccountRiskState) — an old
            # account's lock, if any, is untouched.
            snapshot = AccountSnapshot.objects.order_by("-updated_at").first()
            account_login = snapshot.account_login if snapshot else None
            now = timezone.now()
            updated = (
                AccountRiskState.objects.filter(account_login=account_login).update(
                    kill_switch_locked=False, kill_switch_reset_at=now, kill_switch_reset_by=request.user,
                    updated_at=now,
                )
                if account_login is not None else 0
            )
            AuditLog.objects.create(
                user=request.user, action="kill_switch_reset", detail=f"account_login={account_login}",
            )
            if updated:
                messages.success(request, "Kill switch reset — the bot can trade again.")
            else:
                messages.error(request, "Couldn't find a risk state for the connected account to reset.")
            return redirect(reverse("dashboard:settings"))

        if action == "check_updates":
            request.session["update_check_result"] = check_for_updates()
            return redirect(reverse("dashboard:settings"))

        if action == "set_lan_access":
            if not password_confirmed(request):
                messages.error(request, "Enter your password to change network access.")
                return redirect(reverse("dashboard:settings"))
            enable = request.POST.get("lan_access_allowed") == "on"
            flag_path = get_lan_access_flag_path()
            if enable:
                flag_path.touch()
            else:
                flag_path.unlink(missing_ok=True)
            AuditLog.objects.create(user=request.user, action="lan_access_changed", detail=f"enabled={enable}")
            messages.success(
                request,
                ("Other devices on your network can now reach GoldBot." if enable
                 else "GoldBot is back to localhost-only access.")
                + " Restart GoldBot for this to take effect.",
            )
            return redirect(reverse("dashboard:settings"))

        # Plain save: one or more ordinary (non-risk) or risk settings from the form.
        for field in (f for group in self._visible_schema_groups() for f in group.fields):
            if field.key not in request.POST:
                continue
            raw = request.POST.get(field.key)
            if field.kind == "bool":
                value = raw == "on"
            elif field.kind == "int":
                value = int(raw)
            elif field.kind == "float":
                value = float(raw)
            elif field.kind == "symbol_list":
                value = [s.strip() for s in raw.split(",") if s.strip()]
            else:
                value = raw
            if field.is_risk:
                set_risk_setting(field.key, value, user=request.user)
            else:
                set_setting(field.key, value, user=request.user)
        messages.success(request, "Settings saved.")
        return redirect(reverse("dashboard:settings"))


class BackupsView(LoginRequiredMixin, View):
    """FR-SET-08: Backup now, Restore (password-gated — NFR-SEC-03),
    automatic daily backups (run by run_bot, see core/backups.py) keeping
    the last 7. A pure database-file operation, so unlike MT5 this is
    safe for the dashboard process to do directly. Also holds the
    data-purge item 1 tool: preview, then back up and delete, every row
    tagged as coming from the simulator rather than a real connection.
    """

    template_name = "dashboard/backups.html"

    def get(self, request):
        return render(
            request, self.template_name,
            {"backups": list_backups(), "mock_data_preview": preview_mock_data()},
        )

    def post(self, request):
        action = request.POST.get("action")
        if action == "backup_now":
            path = create_backup()
            AuditLog.objects.create(user=request.user, action="backup_created", detail=path.name)
            messages.success(request, f"Backup created: {path.name}")
        elif action == "restore":
            if not password_confirmed(request):
                messages.error(request, "Enter your password to restore a backup.")
                return redirect(reverse("dashboard:backups"))
            filename = request.POST.get("filename", "")
            backup_path = next((p for p in list_backups() if p.name == filename), None)
            if backup_path is None:
                messages.error(request, "That backup no longer exists.")
            else:
                restore_backup(backup_path)
                AuditLog.objects.create(user=request.user, action="backup_restored", detail=filename)
                messages.success(request, f"Restored {filename}. Restart GoldBot now for the change to take full effect.")
        elif action == "purge_mock_data":
            if not password_confirmed(request):
                messages.error(request, "Enter your password to purge mock data.")
                return redirect(reverse("dashboard:backups"))
            result = purge_mock_data()
            if result["total_deleted"] == 0:
                messages.success(request, "No mock-tagged rows found — nothing to delete.")
            else:
                detail = ", ".join(f"{table}: {count}" for table, count in result["deleted"].items() if count)
                AuditLog.objects.create(
                    user=request.user, action="mock_data_purged",
                    detail=f"Backup {Path(result['backup_path']).name}. Deleted — {detail}.",
                )
                messages.success(
                    request,
                    f"Deleted {result['total_deleted']} mock-tagged row(s) after backing up to "
                    f"{Path(result['backup_path']).name}. ({detail})",
                )
        else:
            messages.error(request, "Unknown action.")
        return redirect(reverse("dashboard:backups"))


class ExportDiagnosticsView(LoginRequiredMixin, View):
    """FR-PKG-08: streams back a ZIP of logs + settings with every secret
    stripped out (core/diagnostics.py), to attach to a bug report.
    """

    def get(self, request):
        with tempfile.TemporaryDirectory() as tmp:
            destination = Path(tmp) / "goldbot-diagnostics.zip"
            export_diagnostics(destination)
            data = destination.read_bytes()
        AuditLog.objects.create(user=request.user, action="diagnostics_exported", detail="")
        response = HttpResponse(data, content_type="application/zip")
        response["Content-Disposition"] = 'attachment; filename="goldbot-diagnostics.zip"'
        return response


class LogsView(LoginRequiredMixin, TemplateView):
    """FR-DASH-15: a filterable decision log (every skip and rejection, from
    strategy.models.Signal) plus the read-only security audit log
    (NFR-SEC-08).
    """

    template_name = "dashboard/logs.html"

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        signals = Signal.objects.all()
        symbol = self.request.GET.get("symbol", "").strip()
        outcome = self.request.GET.get("outcome", "").strip()
        if symbol:
            signals = signals.filter(symbol=symbol)
        if outcome == "took_trade":
            signals = signals.filter(took_trade=True)
        elif outcome == "skipped":
            signals = signals.filter(took_trade=False)

        context["active_symbols"] = get_setting("active_symbols")
        context["symbol_filter"] = symbol
        context["outcome_filter"] = outcome
        context["signals"] = signals[:200]
        context["audit_log"] = AuditLog.objects.all()[:100]
        return context


class HelpView(LoginRequiredMixin, TemplateView):
    """FR-DASH-22: step-by-step guides and a glossary of trading terms."""

    template_name = "dashboard/help.html"


@login_required
def notifications_poll(request):
    """FR-DASH-19: polled every few seconds by notifications.js on every
    page so a toast/sound/desktop notification can show up no matter where
    you're looking. Simple id-cursor pagination, same idea as
    marketdata.engine.build_snapshot's last-seen-id tick diffing.
    """
    since_id = int(request.GET.get("since", 0) or 0)
    events = list(NotificationEvent.objects.filter(pk__gt=since_id).order_by("id")[:20])
    return JsonResponse({
        "events": [
            {"id": e.id, "kind": e.kind, "symbol": e.symbol, "message": e.message, "created_at": e.created_at.isoformat()}
            for e in events
        ],
        "last_id": events[-1].id if events else since_id,
    })


_RECOVERY_CODE_ALPHABET = "ABCDEFGHJKLMNPQRSTUVWXYZ23456789"  # no 0/O/1/I — easy to transcribe


def _generate_recovery_code() -> str:
    return "-".join("".join(secrets.choice(_RECOVERY_CODE_ALPHABET) for _ in range(4)) for _ in range(3))


class SetupWizardView(View):
    """FR-SET-02's first-run wizard. Reachable any time, but only actually
    gates anything (via core.middleware.FirstRunRedirectMiddleware) when no
    dashboard user exists yet at all — see that middleware's docstring for
    why a hard redirect anywhere else would be unsafe. Built as one guided
    page with numbered sections rather than a session-backed multi-step
    flow: same information collected, far less state to get wrong, and
    NFR-USE-01 only cares about total time, not step mechanics.

    The one-time recovery code shown at account creation is real (a random
    code whose hash is kept, nothing else) but there is no "use this code
    to reset your password" flow yet — a reasonable follow-up, deferred
    here to keep this phase's scope contained.
    """

    template_name = "dashboard/setup_wizard.html"

    def get(self, request):
        if get_setting("setup_wizard_completed") and request.user.is_authenticated:
            return redirect(reverse("dashboard:overview"))
        detected_terminals = mt5_detect.find_installed_terminals()
        context = {
            "needs_login": not get_user_model().objects.exists(),
            "accounts": BrokerAccount.objects.all() if request.user.is_authenticated else [],
            "active_symbols": get_setting("active_symbols"),
            "display_currency": get_setting("display_currency"),
            "fx_usd_ngn_rate": get_setting("fx_usd_ngn_rate"),
            "recovery_code": request.session.pop("recovery_code_shown", None),
            # SETUP-03: best-effort MT5 detection, so the terminal path
            # field can start pre-filled instead of blank, and the page
            # can point at the official download when nothing is found.
            "detected_terminal": str(detected_terminals[0]) if detected_terminals else "",
            "mt5_download_url": mt5_detect.DOWNLOAD_URL,
        }
        return render(request, self.template_name, context)

    def post(self, request):
        step = request.POST.get("step")

        if step == "create_login":
            if get_user_model().objects.exists():
                messages.error(request, "A login already exists — sign in instead.")
                return redirect(reverse("login"))
            username = request.POST.get("username", "").strip()
            password1 = request.POST.get("password1", "")
            password2 = request.POST.get("password2", "")
            if not username or password1 != password2:
                messages.error(request, "Check your username and that both passwords match.")
                return redirect(reverse("dashboard:setup_wizard"))
            try:
                validate_password(password1)
            except ValidationError as exc:
                messages.error(request, " ".join(exc.messages))
                return redirect(reverse("dashboard:setup_wizard"))

            user = get_user_model().objects.create_user(
                username=username, password=password1, is_staff=True, is_superuser=True,
            )
            recovery_code = _generate_recovery_code()
            RecoveryCode.objects.create(user=user, code_hash=make_password(recovery_code))
            login(request, user)
            AuditLog.objects.create(user=user, action="account_created", detail=username)
            request.session["recovery_code_shown"] = recovery_code
            messages.success(request, "Account created. Save your recovery code below — it won't be shown again.")
            return redirect(reverse("dashboard:setup_wizard"))

        if not request.user.is_authenticated:
            messages.error(request, "Sign in to continue setup.")
            return redirect(reverse("login"))

        if step == "add_mt5_account":
            account = BrokerAccount(
                nickname=request.POST.get("nickname", "").strip() or "MT5 account",
                login=request.POST.get("login", "0").strip() or 0,
                server=request.POST.get("server", "").strip(),
                terminal_path=request.POST.get("terminal_path", "").strip(),
                is_demo=request.POST.get("is_demo", "on") == "on",
            )
            set_account_password(account, request.POST.get("password", ""))
            account.save()
            Command.objects.create(created_by=request.user, action="switch_account", account=account)
            messages.success(request, f"Added {account.nickname} and queued it as the active account.")
            return redirect(reverse("dashboard:setup_wizard"))

        if step == "api_keys":
            finnhub_key = request.POST.get("news_finnhub_api_key", "").strip()
            gemini_key = request.POST.get("ai_gemini_api_key", "").strip()
            if finnhub_key:
                set_secret("news_finnhub_api_key", finnhub_key, user=request.user)
            if gemini_key:
                set_secret("ai_gemini_api_key", gemini_key, user=request.user)
            messages.success(request, "API keys saved.")
            return redirect(reverse("dashboard:setup_wizard"))

        if step == "preferences":
            set_setting("display_currency", request.POST.get("display_currency", "both"), user=request.user)
            set_setting("fx_usd_ngn_rate", float(request.POST.get("fx_usd_ngn_rate", 1500.0)), user=request.user)
            symbols = [s.strip() for s in request.POST.get("active_symbols", "").split(",") if s.strip()]
            if symbols:
                set_setting("active_symbols", symbols, user=request.user)
            risk_profile = request.POST.get("risk_profile", "")
            if risk_profile == "conservative":
                set_risk_setting("max_risk_pct", 1.0, user=request.user)
                set_risk_setting("daily_loss_pct", 3.0, user=request.user)
                set_risk_setting("reward_min", 2.0, user=request.user)
            elif risk_profile == "standard":
                set_risk_setting("max_risk_pct", 2.0, user=request.user)
                set_risk_setting("daily_loss_pct", 5.0, user=request.user)
                set_risk_setting("reward_min", 1.5, user=request.user)
            messages.success(request, "Preferences saved.")
            return redirect(reverse("dashboard:setup_wizard"))

        if step == "finish":
            set_setting("setup_wizard_completed", True, user=request.user)
            AuditLog.objects.create(user=request.user, action="setup_wizard_completed", detail="")
            messages.success(request, "Setup complete — GoldBot is running in demo mode.")
            return redirect(reverse("dashboard:overview"))

        messages.error(request, "Unknown setup step.")
        return redirect(reverse("dashboard:setup_wizard"))
