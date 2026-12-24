"""Pushes live market snapshots to the dashboard (FR-DATA-01, FR-DASH-06).

Authenticated WebSockets only (NFR-SEC-05): the connection is rejected
before accept() if the session isn't logged in. Each connection polls the
DB (written by the separate bot-engine process) on its own timer rather
than relying on a cross-process channel layer, since no Redis is available
(architecture section 2) and this is a single-user, local-only app.
"""

import asyncio
import logging

from channels.db import database_sync_to_async
from channels.generic.websocket import AsyncJsonWebsocketConsumer

from marketdata.engine import build_snapshot

POLL_SECONDS = 0.4

logger = logging.getLogger(__name__)


class MarketConsumer(AsyncJsonWebsocketConsumer):
    async def connect(self):
        if not self.scope["user"].is_authenticated:
            await self.close(code=4001)
            return
        await self.accept()
        self._last_tick_ids = {}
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
                snapshot = await database_sync_to_async(build_snapshot)(self._last_tick_ids)
                await self.send_json(snapshot)
            except Exception:
                # Usually just the client disconnecting mid-send — debug
                # level, since this fires constantly on every page close,
                # but still logged rather than silently eaten (NFR-REL-01).
                logger.debug("Market snapshot poll failed", exc_info=True)
            await asyncio.sleep(POLL_SECONDS)
