"""Periodic news/calendar jobs, run from run_bot's loop (FR-NEWS-01/02/03/
04). Everything here is best-effort and optional at runtime: a missing API
key or a failed fetch is logged and skipped, never raised, so one dead
external service never stops the bot (see the README's "External services").
"""

import logging

from django.utils import timezone

from ai.router import analyze_headlines_routed
from core.secrets_store import get_secret
from core.settings_store import get_setting
from news.calendar_client import CalendarFetchError, fetch_calendar_rows
from news.finnhub_client import NewsFetchError, fetch_crypto_news, fetch_general_news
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
        # BTC/USD coverage (multi-instrument addon): a separate category
        # call so a general-news failure never blocks crypto news or vice
        # versa — both land as ordinary Headline rows either way, and the
        # AI step decides per-symbol effects same as any other headline.
        try:
            ingest_finnhub_items(fetch_crypto_news(api_key))
        except NewsFetchError as exc:
            logger.warning("Finnhub crypto fetch failed: %s", exc)

    pending = list(Headline.objects.filter(analyzed=False)[:HEADLINES_PER_BATCH])
    if pending:
        analyze_headlines_routed(pending)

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
