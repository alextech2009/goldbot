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
    opened_at = models.DateTimeField(db_index=True)
    closed_at = models.DateTimeField(null=True, blank=True, db_index=True)
    pnl = models.FloatField(null=True, blank=True)
    r_multiple = models.FloatField(null=True, blank=True)
    is_demo = models.BooleanField(default=True)
    # PA-13: the price-action context at the moment the trade was opened
    # (strategy.pa_filters.build_pa_context) — None for trades opened
    # before Phase 13 or with no fresh summary available.
    pa_context = models.JSONField(null=True, blank=True)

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
