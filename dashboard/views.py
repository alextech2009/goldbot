import csv

from django.contrib import messages
from django.contrib.auth.mixins import LoginRequiredMixin
from django.http import HttpResponse
from django.shortcuts import redirect, render
from django.urls import reverse
from django.utils import timezone
from django.views import View
from django.views.generic import TemplateView

from ai.models import Briefing
from ai.report_card import accuracy_by_direction, accuracy_by_symbol, calibration_buckets, call_budget_status, scenario_accuracy
from analysis.trade_impact import analyze_trade
from backtest.models import BacktestRun
from core.models import AccountSnapshot, Command, Tick
from core.settings_store import get_setting
from execution.sizing import calculate_volume
from journal.analytics import trade_csv_rows, trade_summary
from journal.models import Trade
from marketdata.models import CandleBar, SymbolSpec
from news.calendar_meaning import meaning_for_event
from news.models import CalendarEvent, Headline, NewsScoreSnapshot
from news.symbols import CANONICAL_SYMBOLS
from strategy.context import StrategyContext
from strategy.context_builder import load_strategy_settings
from strategy.models import Signal
from strategy.sltp import compute_sl_tp


class OverviewView(LoginRequiredMixin, TemplateView):
    template_name = "dashboard/overview.html"

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        context["active_symbols"] = get_setting("active_symbols")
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
        m15_candles=m15_candles, settings=load_strategy_settings(),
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


class TradeView(LoginRequiredMixin, View):
    """FR-EXEC-04/05's front end: manual Buy/Sell, Close all and Pause/Resume.

    The dashboard can't call MT5 itself (only run_bot does), so a submission
    here just queues a Command row; run_bot's loop picks it up and acts on
    it, which is why the result isn't known until the next page load.
    """

    template_name = "dashboard/trade.html"

    def get(self, request):
        context = {
            "active_symbols": get_setting("active_symbols"),
            "bot_paused": get_setting("bot_paused"),
            "open_trades": Trade.objects.filter(closed_at__isnull=True).order_by("-opened_at")[:20],
            "recent_signals": Signal.objects.all()[:20],
            "recent_commands": Command.objects.all()[:20],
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

        return render(request, self.template_name, context)

    def post(self, request):
        action = request.POST.get("action")
        # Symbol case matters: MT5 broker suffixes (e.g. "XAUUSDm") are
        # case-sensitive, so this is taken as-is from the active-symbols
        # dropdown rather than normalized.
        symbol = request.POST.get("symbol", "").strip()

        if action in ("buy", "sell"):
            if not symbol:
                messages.error(request, "Choose a symbol before placing a manual trade.")
                return redirect(reverse("dashboard:trade"))
            Command.objects.create(created_by=request.user, action=action, symbol=symbol)
            messages.success(request, f"Queued a manual {action} on {symbol}.")
        elif action == "close_all":
            Command.objects.create(created_by=request.user, action="close_all")
            messages.success(request, "Queued Close all.")
        elif action in ("pause", "resume"):
            Command.objects.create(created_by=request.user, action=action)
            messages.success(request, f"Queued {action}.")
        else:
            messages.error(request, "Unknown action.")

        return redirect(reverse("dashboard:trade"))


class NewsView(LoginRequiredMixin, TemplateView):
    """FR-DASH-09: headline cards, news score gauge per symbol, and
    calendar cards (FR-NEWS-05). The headline feed itself updates live over
    a WebSocket (news/consumers.py); this just renders the first paint.
    """

    template_name = "dashboard/news.html"

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        context["active_symbols"] = get_setting("active_symbols")
        context["headlines"] = Headline.objects.filter(analyzed=True).order_by("-impact_score")[:50]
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
    """

    template_name = "dashboard/briefing.html"

    def get(self, request):
        context = {
            "active_symbols": get_setting("active_symbols"),
            "briefings": {
                symbol: Briefing.objects.filter(symbol=symbol).order_by("-created_at").first()
                for symbol in CANONICAL_SYMBOLS
            },
        }
        return render(request, self.template_name, context)

    def post(self, request):
        symbol = request.POST.get("symbol", "").strip()
        if not symbol:
            messages.error(request, "Choose a symbol first.")
        else:
            Command.objects.create(created_by=request.user, action="generate_briefing", symbol=symbol)
            messages.success(request, f"Queued a fresh briefing for {symbol}.")
        return redirect(reverse("dashboard:briefing"))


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
        context = {
            "active_symbols": get_setting("active_symbols"),
            "filter_symbol": request.GET.get("symbol", ""),
            "filter_direction": request.GET.get("direction", ""),
            "filter_account_type": request.GET.get("account_type", ""),
            "trades": trades.order_by("-opened_at")[:200],
            "summary": summary,
            "pnl_by_symbol_bars": _bar_chart_data(summary["pnl_by_symbol"]),
            "r_multiple_bars": _bar_chart_data(
                {f"{r}R": count for r, count in summary["r_multiple_histogram"].items()}
            ),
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
