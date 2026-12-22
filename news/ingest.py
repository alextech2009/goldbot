"""Turns raw Finnhub/Forexuro rows into Headline/CalendarEvent rows
(FR-NEWS-01/02), deduplicating so a fetch that overlaps the last one never
creates doubles.
"""

import hashlib
from datetime import datetime, timezone as dt_timezone

from django.utils import timezone

from news.models import CalendarEvent, Headline


def _content_hash(headline_text: str) -> str:
    normalized = " ".join(headline_text.strip().lower().split())
    return hashlib.sha256(normalized.encode()).hexdigest()


def ingest_finnhub_items(raw_items: list[dict]) -> int:
    """FR-NEWS-01: creates a Headline for each new item, de-duplicated by
    URL and by a hash of the headline text. Returns how many were created.
    """
    created = 0
    for item in raw_items:
        headline_text = (item.get("headline") or "").strip()
        url = (item.get("url") or "").strip()
        if not headline_text or not url:
            continue

        content_hash = _content_hash(headline_text)
        if Headline.objects.filter(url=url).exists() or Headline.objects.filter(content_hash=content_hash).exists():
            continue

        published_at = None
        raw_datetime = item.get("datetime")
        if isinstance(raw_datetime, (int, float)) and raw_datetime > 0:
            published_at = datetime.fromtimestamp(raw_datetime, tz=dt_timezone.utc)

        Headline.objects.create(
            source=(item.get("source") or "")[:100],
            headline=headline_text[:500],
            summary=(item.get("summary") or ""),
            url=url[:500],
            content_hash=content_hash,
            published_at=published_at,
        )
        created += 1
    return created


def _parse_event_time(row: dict):
    raw = row.get("datetime_uk") or ""
    try:
        return datetime.fromisoformat(raw)
    except ValueError:
        return None


def _parse_bool(value: str) -> bool:
    return (value or "").strip().lower() == "yes"


def ingest_calendar_rows(rows: list[dict]) -> int:
    """FR-NEWS-02: upserts a CalendarEvent per CSV row, keyed by the feed's
    own `id` column, so a daily re-fetch updates rather than duplicates.
    Returns how many rows were created or updated.
    """
    affected = 0
    for row in rows:
        external_id = (row.get("id") or "").strip()
        event_time = _parse_event_time(row)
        if not external_id or event_time is None:
            continue

        CalendarEvent.objects.update_or_create(
            external_id=external_id,
            defaults={
                "event_time": event_time,
                "country": (row.get("country") or "")[:80],
                "currency": (row.get("currency") or "")[:8].upper(),
                "title": (row.get("title") or row.get("event") or "")[:300],
                "detail": (row.get("detail") or "")[:500],
                "impact": (row.get("impact") or "low")[:10],
                "status": (row.get("status") or "")[:20],
                "pairs": (row.get("pairs") or "")[:200],
                "gold_relevant": _parse_bool(row.get("gold_relevant")),
                "source_url": (row.get("source_url") or "")[:500],
            },
        )
        affected += 1
    return affected


def prune_old_calendar_events(older_than_days: int = 2):
    cutoff = timezone.now() - timezone.timedelta(days=older_than_days)
    CalendarEvent.objects.filter(event_time__lt=cutoff).delete()
