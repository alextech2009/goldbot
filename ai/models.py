from django.db import models


class AiCallLog(models.Model):
    """One row per AI call, for rate limiting and cost control (FR-AI-06):
    "show today's call count and rate-limit status" reads this table.
    `provider` defaults to "gemini" so every row logged before Phase 14
    (CC-01) still reads correctly — Gemini was the only provider then.
    """

    PURPOSE_CHOICES = [
        ("headline_analysis", "Headline analysis"),
        ("trade_plan", "Trade plan"),
        ("briefing", "Market briefing"),
        ("risk_view", "AI risk view"),
        ("claude_code_test", "Claude Code skill test"),
        ("headline_web_search", "Headline web-search cross-check"),
        ("briefing_web_search", "Briefing web-search cross-check"),
    ]

    PROVIDER_CHOICES = [
        ("gemini", "Gemini"),
        ("claude_code", "Claude Code (personal)"),
        ("claude_api", "Claude API"),
    ]

    created_at = models.DateTimeField(auto_now_add=True, db_index=True)
    purpose = models.CharField(max_length=20, choices=PURPOSE_CHOICES)
    provider = models.CharField(max_length=20, choices=PROVIDER_CHOICES, default="gemini")
    success = models.BooleanField(default=True)
    error = models.CharField(max_length=300, blank=True)
    # CC-08: real cost/token figures from Claude Code's own JSON output,
    # for the Test button and (Phase 15) the per-task average-tokens view.
    # Null for Gemini rows and for any failure before a usage figure exists.
    cost_usd = models.FloatField(null=True, blank=True)
    tokens_input = models.IntegerField(null=True, blank=True)
    tokens_output = models.IntegerField(null=True, blank=True)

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
    # CC-09: which provider+model actually answered (e.g. "claude_code:sonnet"),
    # for the Report Card's provider comparison. Defaults to "gemini" since
    # every row before Phase 15 came from Gemini, the only provider that existed.
    provider = models.CharField(max_length=30, default="gemini")

    class Meta:
        ordering = ["-created_at"]


class PredictionOutcome(models.Model):
    """FR-AI-07: did price move in TradePlan's predicted direction, 1h and
    4h after the call? Written by ai/accuracy.py once each horizon has
    passed — never retroactively changed, so this is a real out-of-sample
    accuracy record, not a backfit one.
    """

    trade_plan = models.OneToOneField(TradePlan, on_delete=models.CASCADE, related_name="outcome")
    price_after_1h = models.FloatField(null=True, blank=True)
    correct_1h = models.BooleanField(null=True, blank=True)
    evaluated_1h = models.BooleanField(default=False)
    price_after_4h = models.FloatField(null=True, blank=True)
    correct_4h = models.BooleanField(null=True, blank=True)
    evaluated_4h = models.BooleanField(default=False)


class Briefing(models.Model):
    """The latest AI market briefing per symbol (FR-AI-04)."""

    symbol = models.CharField(max_length=20, db_index=True)
    created_at = models.DateTimeField(auto_now_add=True, db_index=True)
    drivers = models.TextField()  # 3-5 sentences: what's driving the market
    big_players = models.TextField(blank=True)
    scenarios = models.JSONField(default=list)  # [{"label", "probability_pct", "trigger", "target_zone"}]
    key_levels = models.JSONField(default=list)  # [{"label", "price"}], from real swing data only
    stay_out_reason = models.TextField(blank=True)
    price_at_call = models.FloatField(null=True, blank=True)  # for scenario-outcome tracking (FR-AI-07)
    provider = models.CharField(max_length=30, default="gemini")  # CC-09, see TradePlan.provider
    web_search_sources = models.JSONField(default=list)  # CC-12/13: [{"title", "url"}], empty unless searched

    class Meta:
        ordering = ["-created_at"]


class RiskView(models.Model):
    """The latest AI risk view per symbol+direction (message-2 item 4):
    2-4 plain-English sentences explaining a signals.card.SignalCard's
    scores/failed checks/news, the way a senior trader would brief a
    junior one. Advisory text only — never a source of any risk number,
    level or rule; the card's own fields are computed in code before
    this ever runs, and nothing here is read back into risk/strategy
    logic. `status` is snapshotted (not looked up live) so a stale view
    can visibly disagree with a card that's since changed.
    """

    symbol = models.CharField(max_length=20, db_index=True)  # canonical: "XAUUSD" / "EURUSD"
    direction = models.CharField(max_length=4, blank=True)  # "buy" / "sell" / "" (WAIT had none)
    created_at = models.DateTimeField(auto_now_add=True, db_index=True)
    status = models.CharField(max_length=10, blank=True)  # GREEN/AMBER/RED/WAIT at call time
    text = models.TextField()
    provider = models.CharField(max_length=30, default="gemini")  # CC-09, see TradePlan.provider

    class Meta:
        ordering = ["-created_at"]


class BriefingOutcome(models.Model):
    """FR-AI-07's scenario-outcome tracking: which of a Briefing's three
    scenarios (bullish/base/bearish) actually best matched what happened,
    evaluated a fixed window after the briefing was written.
    """

    briefing = models.OneToOneField(Briefing, on_delete=models.CASCADE, related_name="outcome")
    predicted_scenario = models.CharField(max_length=10)  # the scenario with the highest stated probability
    actual_scenario = models.CharField(max_length=10)  # "bullish", "bearish" or "base", from the real price move
    price_change_pct = models.FloatField()
    evaluated_at = models.DateTimeField(auto_now_add=True)
