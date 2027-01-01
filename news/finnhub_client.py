"""Finnhub news (FR-NEWS-01; crypto category added for the multi-instrument
addon's BTC/USD coverage — ETF flows, regulation, hacks, liquidations).

A thin wrapper so ingest.py never calls `requests` directly — easy to
mock in tests, and the one place that would change if Finnhub's API did.
"""

import requests

FINNHUB_NEWS_URL = "https://finnhub.io/api/v1/news"
REQUEST_TIMEOUT_SECONDS = 10


class NewsFetchError(Exception):
    pass


def _fetch_news(api_key: str, category: str) -> list[dict]:
    """Returns raw Finnhub news items (each with id/headline/summary/url/
    source/datetime) for one category. Raises NewsFetchError on any
    failure — callers are expected to catch it, warn, and continue
    (external services are optional at runtime).
    """
    if not api_key:
        raise NewsFetchError("No Finnhub API key configured.")
    try:
        response = requests.get(
            FINNHUB_NEWS_URL,
            params={"category": category, "token": api_key},
            timeout=REQUEST_TIMEOUT_SECONDS,
        )
    except requests.RequestException as exc:
        raise NewsFetchError(f"Finnhub request failed: {exc}") from exc

    if response.status_code != 200:
        raise NewsFetchError(f"Finnhub returned HTTP {response.status_code}: {response.text[:200]}")

    try:
        data = response.json()
    except ValueError as exc:
        raise NewsFetchError(f"Finnhub returned invalid JSON: {exc}") from exc

    if not isinstance(data, list):
        raise NewsFetchError(f"Finnhub returned unexpected shape: {type(data).__name__}")

    return data


def fetch_general_news(api_key: str) -> list[dict]:
    return _fetch_news(api_key, "general")


def fetch_crypto_news(api_key: str) -> list[dict]:
    return _fetch_news(api_key, "crypto")
