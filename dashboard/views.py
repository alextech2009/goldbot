from django.contrib import messages
from django.contrib.auth.mixins import LoginRequiredMixin
from django.shortcuts import redirect, render
from django.urls import reverse
from django.views import View
from django.views.generic import TemplateView

from core.models import Command
from core.settings_store import get_setting
from journal.models import Trade
from strategy.models import Signal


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
