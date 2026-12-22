"""Forexuro economic calendar CSV (FR-NEWS-02).

Reads the feed's real column names rather than assuming them (checked
directly against the live CSV: id/date/uk_time/datetime_uk/local_time/
local_tz/country/currency/event/title/detail/impact/status/pairs/
gold_relevant/source_url/forexuro_guide — there is no previous/forecast/
actual data today). A column going missing or the whole fetch failing is
reported via CalendarFetchError so the caller can warn and continue,
per "External services" being optional at runtime.
"""

import csv
import io

import requests

CALENDAR_CSV_URL = "https://raw.githubusercontent.com/forexuro/economic-calendar/main/economic-calendar.csv"
REQUEST_TIMEOUT_SECONDS = 15


class CalendarFetchError(Exception):
    pass


def fetch_calendar_rows() -> list[dict]:
    try:
        response = requests.get(CALENDAR_CSV_URL, timeout=REQUEST_TIMEOUT_SECONDS)
    except requests.RequestException as exc:
        raise CalendarFetchError(f"Calendar request failed: {exc}") from exc

    if response.status_code != 200:
        raise CalendarFetchError(f"Calendar feed returned HTTP {response.status_code}")

    reader = csv.DictReader(io.StringIO(response.text))
    if reader.fieldnames is None:
        raise CalendarFetchError("Calendar feed returned an empty or unreadable CSV.")

    required = {"id", "datetime_uk", "currency", "title", "impact"}
    missing = required - set(reader.fieldnames)
    if missing:
        raise CalendarFetchError(f"Calendar feed is missing expected column(s): {sorted(missing)}")

    return list(reader)
