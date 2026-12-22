"""FR-NEWS-05: "what a better- or worse-than-expected result usually means
for gold and EUR/USD" — a static rule library, not an AI call, since it's a
general trading-education fact about the event type rather than something
that depends on having an actual outcome (which this feed doesn't carry —
see news/models.py's CalendarEvent docstring).
"""

_USD_STRENGTH_KEYWORDS = {
    "nfp": "jobs/payrolls",
    "payroll": "jobs/payrolls",
    "unemployment": "jobs/payrolls",
    "cpi": "inflation",
    "inflation": "inflation",
    "ppi": "inflation",
    "pce": "inflation",
    "gdp": "growth",
    "retail sales": "growth",
    "pmi": "growth",
    "fomc": "rate decision",
    "rate decision": "rate decision",
    "fed": "rate decision",
}

_GENERIC_USD_MEANING = (
    "A better-than-expected reading tends to support the US dollar, which "
    "usually pressures gold and EUR/USD lower; a worse-than-expected "
    "reading tends to do the opposite."
)

_GENERIC_EUR_MEANING = (
    "A better-than-expected reading tends to support the euro, which "
    "usually pushes EUR/USD higher (little direct effect on gold); a "
    "worse-than-expected reading tends to do the opposite."
)

_GENERIC_OTHER_MEANING = (
    "This mainly affects its own currency and pairs — no strong, typical "
    "effect on gold or EUR/USD specifically."
)


def meaning_for_event(event) -> str:
    """`event` is a news.models.CalendarEvent (or anything with .currency
    and .title)."""
    currency = (event.currency or "").upper()
    title = (event.title or "").lower()

    if currency == "USD":
        for keyword, category in _USD_STRENGTH_KEYWORDS.items():
            if keyword in title:
                return f"A US {category} release. {_GENERIC_USD_MEANING}"
        return _GENERIC_USD_MEANING
    if currency == "EUR":
        return _GENERIC_EUR_MEANING
    return _GENERIC_OTHER_MEANING
