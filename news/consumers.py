"""Pushes live headline/score updates to the News page (FR-DASH-09).

Same pattern as marketdata/consumers.py: each connection polls the DB on
its own timer rather than needing a cross-process channel layer, since
there's no Redis here (architecture section 2) and this is a single-user,
local-only app.
"""

import asyncio
import logging

from channels.db import database_sync_to_async
from channels.generic.websocket import AsyncJsonWebsocketConsumer
from django.utils import timezone

from news.models import Headline, NewsScoreSnapshot
from news.symbols import CANONICAL_SYMBOLS

POLL_SECONDS = 3.0
HEADLINE_LIMIT = 50
SCORE_HISTORY_LIMIT = 50

logger = logging.getLogger(__name__)


def build_news_snapshot() -> dict:
    headlines = Headline.objects.filter(analyzed=True).order_by("-impact_score")[:HEADLINE_LIMIT]
    scores = {}
    for symbol in CANONICAL_SYMBOLS:
        history = list(
            NewsScoreSnapshot.objects.filter(symbol=symbol).order_by("-computed_at")[:SCORE_HISTORY_LIMIT]
        )
        history.reverse()
        scores[symbol] = {
            "current": history[-1].score if history else 0.0,
            "history": [s.score for s in history],
        }

    return {
        "headlines": [
            {
                "id": h.id,
                "source": h.source,
                "headline": h.headline,
                "impact_score": h.impact_score,
                "confidence_pct": h.confidence_pct,
                "horizon": h.horizon,
                "trade_effect": h.trade_effect,
                "affects_xauusd": h.affects_xauusd,
                "affects_eurusd": h.affects_eurusd,
                "published_at": h.published_at.timestamp() if h.published_at else None,
                "web_search_summary": h.web_search_summary,
                "web_search_sources": h.web_search_sources,
            }
            for h in headlines
        ],
        "scores": scores,
        "server_time": timezone.now().timestamp(),
    }


class NewsConsumer(AsyncJsonWebsocketConsumer):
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
        while self._running:
            try:
                snapshot = await database_sync_to_async(build_news_snapshot)()
                await self.send_json(snapshot)
            except Exception:
                # Usually just the client disconnecting mid-send — debug
                # level, since this fires constantly on every page close,
                # but still logged rather than silently eaten (NFR-REL-01).
                logger.debug("News snapshot poll failed", exc_info=True)
            await asyncio.sleep(POLL_SECONDS)
