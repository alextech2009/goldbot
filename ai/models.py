from django.db import models


class AiCallLog(models.Model):
    """One row per Gemini call, for rate limiting and cost control (FR-AI-06):
    "show today's call count and rate-limit status" reads this table.
    """

    PURPOSE_CHOICES = [
        ("headline_analysis", "Headline analysis"),
        ("trade_plan", "Trade plan"),
        ("briefing", "Market briefing"),
    ]

    created_at = models.DateTimeField(auto_now_add=True, db_index=True)
    purpose = models.CharField(max_length=20, choices=PURPOSE_CHOICES)
    success = models.BooleanField(default=True)
    error = models.CharField(max_length=300, blank=True)

    class Meta:
        ordering = ["-created_at"]


class TradePlan(models.Model):
    """The latest AI trade plan per symbol (FR-AI-03), feeding FR-STRAT-05's
    news-agreement check and FR-STRAT-10's AI SL/TP clamping.
    """

    BIAS_CHOICES = [("bullish", "Bullish"), ("bearish", "Bearish"), ("neutral", "Neutral")]

    symbol = models.CharField(max_length=20, db_index=True)  # canonical: "XAUUSD" / "EURUSD"
    created_at = models.DateTimeField(auto_now_add=True, db_index=True)
    bias = models.CharField(max_length=10, choices=BIAS_CHOICES)
    confidence_pct = models.FloatField()
    reason = models.CharField(max_length=500)
    scenario = models.TextField(blank=True)
    suggested_sl_price = models.FloatField(null=True, blank=True)
    suggested_tp_price = models.FloatField(null=True, blank=True)
    price_at_call = models.FloatField(null=True, blank=True)  # for later accuracy tracking (FR-AI-07, Phase 6)

    class Meta:
        ordering = ["-created_at"]


class Briefing(models.Model):
    """The latest AI market briefing per symbol (FR-AI-04)."""

    symbol = models.CharField(max_length=20, db_index=True)
    created_at = models.DateTimeField(auto_now_add=True, db_index=True)
    drivers = models.TextField()  # 3-5 sentences: what's driving the market
    big_players = models.TextField(blank=True)
    scenarios = models.JSONField(default=list)  # [{"label", "probability_pct", "trigger", "target_zone"}]
    key_levels = models.JSONField(default=list)  # [{"label", "price"}], from real swing data only
    stay_out_reason = models.TextField(blank=True)

    class Meta:
        ordering = ["-created_at"]
