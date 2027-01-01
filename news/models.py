from django.db import models

from news.symbols import CANONICAL_SYMBOLS


class Headline(models.Model):
    """A news item from Finnhub (FR-NEWS-01), with its AI analysis (FR-NEWS-03)
    once `analyzed` is True. Deduplicated by URL and by a hash of the
    headline text, since the same story often appears under more than one
    URL.

    Per-symbol affects/direction live on the related `HeadlineSymbolEffect`
    (one row per symbol a headline is relevant to) rather than as flat
    affects_xauusd/affects_eurusd-style fields — that pattern didn't scale
    past 2 symbols (every reader needed its own hardcoded two-way branch),
    and this addon adds 2 more.
    """

    DIRECTION_CHOICES = [("bullish", "Bullish"), ("bearish", "Bearish"), ("neutral", "Neutral")]
    HORIZON_CHOICES = [("minutes", "Minutes"), ("hours", "Hours"), ("days", "Days")]
    TRADE_EFFECT_CHOICES = [
        ("supports", "Supports your trade"),
        ("against", "Works against your trade"),
        ("not_relevant", "Not relevant"),
    ]

    source = models.CharField(max_length=100, blank=True)
    headline = models.CharField(max_length=500)
    summary = models.TextField(blank=True)
    url = models.URLField(max_length=500, unique=True)
    content_hash = models.CharField(max_length=64, unique=True, db_index=True)
    published_at = models.DateTimeField(null=True, blank=True)
    fetched_at = models.DateTimeField(auto_now_add=True, db_index=True)

    # --- FR-NEWS-03: filled in by the AI once analyzed.
    analyzed = models.BooleanField(default=False, db_index=True)
    why = models.CharField(max_length=300, blank=True)
    impact_score = models.FloatField(null=True, blank=True)  # 0-100
    confidence_pct = models.FloatField(null=True, blank=True)  # 0-100
    horizon = models.CharField(max_length=10, choices=HORIZON_CHOICES, blank=True)
    trade_effect = models.CharField(max_length=20, choices=TRADE_EFFECT_CHOICES, blank=True)
    trade_effect_why = models.CharField(max_length=300, blank=True)

    # CC-12/13: an optional web-search cross-check (Claude API only, off by
    # default), made only for high-impact headlines — empty for every other one.
    web_search_summary = models.TextField(blank=True)
    web_search_sources = models.JSONField(default=list)  # [{"title", "url"}]

    class Meta:
        ordering = ["-published_at", "-fetched_at"]

    def _effect_for(self, canonical_symbol: str):
        # `.all()` (not `.filter()`) so a `prefetch_related("symbol_effects")`
        # on the queryset this headline came from is actually used — a
        # caller in a loop over many headlines (news/scoring.py) would
        # otherwise issue one query per headline per symbol checked.
        return next((e for e in self.symbol_effects.all() if e.symbol == canonical_symbol), None)

    def affects(self, canonical_symbol: str) -> bool:
        effect = self._effect_for(canonical_symbol)
        return bool(effect and effect.affects)

    def direction_for(self, canonical_symbol: str) -> str:
        effect = self._effect_for(canonical_symbol)
        return effect.direction if effect else ""

    def affecting_symbols(self) -> list[str]:
        """Every canonical symbol this headline affects, in CANONICAL_SYMBOLS
        order — for the News page's filter/data attributes (FR-DASH-09).
        """
        return [symbol for symbol in CANONICAL_SYMBOLS if self.affects(symbol)]


class HeadlineSymbolEffect(models.Model):
    """One row per (headline, symbol) the AI judged relevant — see
    `Headline`'s docstring for why this replaced per-symbol flat fields.
    """

    headline = models.ForeignKey(Headline, on_delete=models.CASCADE, related_name="symbol_effects")
    symbol = models.CharField(max_length=10, choices=[(s, s) for s in CANONICAL_SYMBOLS])
    affects = models.BooleanField(default=False)
    direction = models.CharField(max_length=10, choices=Headline.DIRECTION_CHOICES, blank=True)

    class Meta:
        constraints = [models.UniqueConstraint(fields=["headline", "symbol"], name="unique_headline_symbol_effect")]


class CalendarEvent(models.Model):
    """One row of the Forexuro economic calendar (FR-NEWS-02).

    The real feed's columns (checked directly, not assumed, per FR-NEWS-02)
    are id/date/uk_time/datetime_uk/local_time/local_tz/country/currency/
    event/title/detail/impact/status/pairs/gold_relevant/source_url/
    forexuro_guide — there is no previous/forecast/actual data in it today.
    Those three fields are kept, blank, for forward compatibility if the
    feed ever adds them; FR-NEWS-05's "what a better/worse result usually
    means" is instead derived from currency + keyword rules in
    `news/calendar_meaning.py`, since it doesn't depend on having an actual
    outcome.
    """

    IMPACT_CHOICES = [("high", "High"), ("medium", "Medium"), ("low", "Low")]

    external_id = models.CharField(max_length=120, unique=True, db_index=True)
    event_time = models.DateTimeField(db_index=True)
    country = models.CharField(max_length=80, blank=True)
    currency = models.CharField(max_length=8, db_index=True)
    title = models.CharField(max_length=300)
    detail = models.CharField(max_length=500, blank=True)
    impact = models.CharField(max_length=10, choices=IMPACT_CHOICES)
    status = models.CharField(max_length=20, blank=True)
    pairs = models.CharField(max_length=200, blank=True)
    gold_relevant = models.BooleanField(default=False)
    source_url = models.URLField(max_length=500, blank=True)
    previous = models.CharField(max_length=50, blank=True)
    forecast = models.CharField(max_length=50, blank=True)
    actual = models.CharField(max_length=50, blank=True)
    fetched_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["event_time"]

    _PAIR_FOR_SYMBOL = {"XAUUSD": "XAU/USD", "EURUSD": "EUR/USD", "USDJPY": "USD/JPY"}

    def affects(self, canonical_symbol: str) -> bool:
        """FR-STRAT-02: 'USD events affect both symbols' (now every USD-
        group symbol, BTCUSD included — US macro events count as
        high-impact for BTC too per the addon's own news rules). JPY
        events (BoJ decisions, Japanese data) are high-impact for
        USDJPY specifically. Otherwise go by the feed's own `pairs`
        column — which BTCUSD never has an entry in, since Forexuro
        doesn't carry crypto pairs.
        """
        if self.currency == "USD":
            return True
        if canonical_symbol == "USDJPY" and self.currency == "JPY":
            return True
        pair = self._PAIR_FOR_SYMBOL.get(canonical_symbol)
        return bool(pair) and pair in self.pairs.split()


class NewsScoreSnapshot(models.Model):
    """A point-in-time news score per symbol (FR-NEWS-04), kept for charting."""

    symbol = models.CharField(max_length=20, db_index=True)  # canonical: "XAUUSD" / "EURUSD"
    score = models.FloatField()  # -100..+100
    computed_at = models.DateTimeField(auto_now_add=True, db_index=True)

    class Meta:
        ordering = ["-computed_at"]
