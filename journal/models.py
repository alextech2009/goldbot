from django.db import models


class Trade(models.Model):
    """A trade from open to close.

    Read by the risk engine's context builder for the losing-streak
    cooldown (FR-RISK-10), revenge-trading and no-lot-increase-after-a-loss
    checks (FR-RISK-11), the demo-trade count (FR-RISK-20) and the
    max-trades-per-day count (FR-RISK-21). Execution (a later phase) is
    what actually creates and closes these rows.
    """

    DIRECTION_CHOICES = [("buy", "Buy"), ("sell", "Sell")]

    ticket = models.IntegerField(null=True, blank=True, unique=True, db_index=True)  # the MT5 position ticket
    symbol = models.CharField(max_length=20, db_index=True)
    direction = models.CharField(max_length=4, choices=DIRECTION_CHOICES)
    volume = models.FloatField()
    open_price = models.FloatField()
    close_price = models.FloatField(null=True, blank=True)
    sl = models.FloatField(null=True, blank=True)  # the current working SL, updated as it's managed
    tp = models.FloatField(null=True, blank=True)
    # The SL distance at open, frozen for R-multiple math (FR-EXEC-03) —
    # kept separate from `sl` so trailing/breakeven moves never change
    # what "1R" means for this trade.
    initial_sl_distance = models.FloatField(null=True, blank=True)
    breakeven_done = models.BooleanField(default=False)
    partial_done = models.BooleanField(default=False)
    # NX-01/05: a news-exit action fires at most once per trade — once
    # set, execution.news_exit.check_news_exits skips this trade for
    # good, regardless of any later trigger.
    news_exit_triggered_at = models.DateTimeField(null=True, blank=True)
    # NX-03: a trigger that fired while the trade wasn't in profit yet
    # only ever alerts once, not every minute it keeps failing to qualify.
    news_exit_alert_sent = models.BooleanField(default=False)
    opened_at = models.DateTimeField(db_index=True)
    closed_at = models.DateTimeField(null=True, blank=True, db_index=True)
    pnl = models.FloatField(null=True, blank=True)
    r_multiple = models.FloatField(null=True, blank=True)
    is_demo = models.BooleanField(default=True)
    # PA-13: the price-action context at the moment the trade was opened
    # (strategy.pa_filters.build_pa_context) — None for trades opened
    # before Phase 13 or with no fresh summary available.
    pa_context = models.JSONField(null=True, blank=True)
    # message-2 item 6: carried over from the Command that opened this
    # trade — "manual_override" for an AMBER "Place anyway" confirm from
    # the always-show-signal card, blank otherwise (the bot's own trades
    # included). Used later for the win-rate-by-source breakdown.
    source = models.CharField(max_length=25, blank=True, default="")
    # message-2 amendment: which risk-rule/strategy-check warning(s), if
    # any, were live and accepted at the moment this manual trade was
    # placed — "FR-RISK-09: ..." style, one per line. Free text, so kept
    # on its own field rather than crammed into the 25-char `source`.
    # Blank whenever `source` isn't "manual_override".
    override_reason = models.TextField(blank=True, default="")
    # Screenshot-fixes round item 1: the MT5 login this trade was opened
    # on, so the losing-streak cooldown (FR-RISK-10) and today's-trade-
    # count (FR-RISK-21) can be scoped to one account — null for a trade
    # opened before this field existed, or recovered (execution.recovery)
    # without a fresh account_info() call.
    account_login = models.BigIntegerField(null=True, blank=True, db_index=True)

    class Meta:
        ordering = ["-opened_at"]

    @property
    def is_closed(self):
        return self.closed_at is not None

    @property
    def is_loss(self):
        return self.pnl is not None and self.pnl < 0


class DailyStats(models.Model):
    """One row per trading day: its starting balance (FR-RISK-07, FR-RISK-08)."""

    date = models.DateField(unique=True)
    starting_balance = models.FloatField()
    # Data-purge item 1: "mock" when the balance behind this row came from
    # the simulator, matching Trade.source's own convention — blank for
    # every row written from a real connection.
    source = models.CharField(max_length=25, blank=True, default="")


class NewsExitEvent(models.Model):
    """NX-05: one row per news-exit action actually taken (never per mere
    alert) — the trade card and signal history both read this, and
    NX-07's proof simulation starts from `original_sl`/`original_tp`,
    frozen here before the action touched them.
    """

    TRIGGER_CHOICES = [("scheduled", "Scheduled event"), ("breaking", "Breaking news"), ("sentiment", "Sentiment flip")]
    ACTION_CHOICES = [
        ("partial_protect", "Partial protect"), ("close_all", "Close all"),
        ("tighten", "Tighten"), ("alert_only", "Alert only"),
    ]

    trade = models.ForeignKey(Trade, on_delete=models.CASCADE, related_name="news_exits")
    created_at = models.DateTimeField(auto_now_add=True, db_index=True)
    trigger_type = models.CharField(max_length=10, choices=TRIGGER_CHOICES)
    detail = models.TextField()
    action = models.CharField(max_length=20, choices=ACTION_CHOICES)
    price = models.FloatField()
    original_sl = models.FloatField(null=True, blank=True)
    original_tp = models.FloatField(null=True, blank=True)
    # NX-07: filled in once the trade has closed, by simulating the
    # original SL/TP instead of what news_exit actually did.
    simulated_pnl = models.FloatField(null=True, blank=True)

    class Meta:
        ordering = ["-created_at"]
