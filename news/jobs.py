"""Periodic news/calendar jobs, run from run_bot's loop (FR-NEWS-01/02/03/
04). Everything here is best-effort and optional at runtime: a missing API
key or a failed fetch is logged and skipped, never raised, so one dead
external service never stops the bot (see the README's "External services").
"""

import logging

from django.utils import timezone

from ai.gemini_client import AiClientError, get_configured_client
from ai.headline_analysis import analyze_headlines
from core.secrets_store import get_secret
from core.settings_store import get_setting
from news.calendar_client import CalendarFetchError, fetch_calendar_rows
from news.finnhub_client import NewsFetchError, fetch_general_news
from news.ingest import ingest_calendar_rows, ingest_finnhub_items, prune_old_calendar_events
from news.models import Headline
from news.scoring import record_news_score_snapshot
from news.symbols import CANONICAL_SYMBOLS

logger = logging.getLogger(__name__)

HEADLINES_PER_BATCH = 50  # FR-AI-06: one batched call, not unbounded


def refresh_headlines_and_scores(*, now=None):
    """FR-NEWS-01 (fetch + dedupe), FR-NEWS-03 (AI analysis, via FR-AI-06's
    one-batched-call rule) and FR-NEWS-04 (score snapshot per symbol).
    """
    now = now or timezone.now()

    api_key = get_secret("news_finnhub_api_key")
    if api_key:
        try:
            ingest_finnhub_items(fetch_general_news(api_key))
        except NewsFetchError as exc:
            logger.warning("Finnhub fetch failed: %s", exc)

    client = get_configured_client()
    if client is not None:
        pending = list(Headline.objects.filter(analyzed=False)[:HEADLINES_PER_BATCH])
        if pending:
            try:
                analyze_headlines(client, pending)
            except AiClientError as exc:
                logger.warning("Headline analysis failed: %s", exc)

    half_life = get_setting("news_score_half_life_hours")
    for symbol in CANONICAL_SYMBOLS:
        record_news_score_snapshot(symbol, now=now, half_life_hours=half_life)


def refresh_calendar():
    """FR-NEWS-02: once a day (the caller gates the cadence)."""
    try:
        ingest_calendar_rows(fetch_calendar_rows())
        prune_old_calendar_events()
    except CalendarFetchError as exc:
        logger.warning("Calendar fetch failed: %s", exc)
