"""Pushes live updates to the Trade and Signals pages — same polling-
over-WebSocket pattern as marketdata/consumers.py and news/consumers.py
(each connection polls the DB on its own timer; no Redis/channel layer
needed, since this is a single-user, local-only app), but sending
pre-rendered HTML fragments instead of raw JSON fields.

That's a deliberate difference from MarketConsumer/NewsConsumer: a
signal card alone already encodes GREEN/AMBER/RED badges, a checklist,
an AI risk view box, near-miss warnings, target prices and three
different POST forms — reimplementing all of that in JS would duplicate
a lot of real logic for no benefit. This instead renders the exact same
Django partials the page itself uses (dashboard/_signal_cards_section.html
and friends) and the client just swaps innerHTML.

Those partials contain CSRF-protected forms ("Place trade", "Take this
trade", "Cancel"...), so the render context needs a real csrf_token —
there's no live `request` here, but the standard (non-session) CSRF
scheme is a plain double-submit cookie, and AuthMiddlewareStack already
gives every consumer scope["cookies"], so reusing that cookie's value
is exactly what get_token(request) would hand back anyway.
"""

import asyncio
import logging

from channels.db import database_sync_to_async
from channels.generic.websocket import AsyncJsonWebsocketConsumer
from django.conf import settings
from django.template.loader import render_to_string

from core.models import AccountSnapshot, Command
from core.settings_store import get_setting
from dashboard.views import (
    _build_active_signals,
    _build_active_watches,
    _build_open_trades,
    _build_signal_cards,
)
from strategy.models import Signal

POLL_SECONDS = 5.0  # matches run_bot's own SIGNAL_REFRESH_SECONDS/MANAGE_TRADES_SECONDS order of magnitude

logger = logging.getLogger(__name__)


def build_realtime_snapshot(csrf_token: str = "") -> dict:
    """Every fragment either page might show — cheap enough (a handful of
    indexed queries, same ones the pages' own GET already runs) to build
    all of them every poll rather than branching per page; the client
    only looks at the containers that exist on whichever page it's on.
    """
    active_symbols = get_setting("active_symbols")
    # Message-2's "LIVE ACCOUNT: real money" banner on the signal card
    # partial (core.context_processors.dashboard_globals computes the
    # same flag for the page's own initial render) — without this, the
    # banner would show on page load and then silently vanish on the
    # very first real-time poll.
    snapshot = AccountSnapshot.objects.filter(pk=1).first()
    context = {
        "csrf_token": csrf_token or "NOTPROVIDED",
        "nav_live_account": bool(snapshot and not snapshot.is_demo),
    }

    def render(template_name, extra_context):
        return render_to_string(template_name, {**context, **extra_context})

    return {
        "signal_cards": render(
            "dashboard/_signal_cards_section.html", {"signal_cards": _build_signal_cards(active_symbols)},
        ),
        "open_trades": render("dashboard/_open_trades_section.html", {"open_trades": _build_open_trades()}),
        "recent_commands": render(
            "dashboard/_recent_commands_section.html", {"recent_commands": Command.objects.all()[:20]},
        ),
        "recent_signals": render(
            "dashboard/_recent_signals_section.html", {"recent_signals": Signal.objects.all()[:20]},
        ),
        "active_signals": render(
            "dashboard/_active_signals_section.html", {"active_signals": _build_active_signals()},
        ),
        "active_watches": render(
            "dashboard/_active_watches_section.html", {"active_watches": _build_active_watches()},
        ),
    }


class TradeSignalsConsumer(AsyncJsonWebsocketConsumer):
    async def connect(self):
        if not self.scope["user"].is_authenticated:
            await self.close(code=4001)
            return
        await self.accept()
        self._running = True
        self._poll_task = asyncio.ensure_future(self._poll_loop())

    async def disconnect(self, close_code):
        self._running = False
        task = getattr(self, "_poll_task", None)
        if task:
            task.cancel()

    async def _poll_loop(self):
        cookies = self.scope.get("cookies", {})
        csrf_token = cookies.get(settings.CSRF_COOKIE_NAME, "")
        while self._running:
            try:
                snapshot = await database_sync_to_async(build_realtime_snapshot)(csrf_token)
                await self.send_json(snapshot)
            except Exception:
                # Usually just the client disconnecting mid-send — debug
                # level, since this fires constantly on every page close,
                # but still logged rather than silently eaten (NFR-REL-01).
                logger.debug("Trade/Signals snapshot poll failed", exc_info=True)
            await asyncio.sleep(POLL_SECONDS)
