from django.db import models


class Signal(models.Model):
    """Every strategy decision, including a skip — FR-STRAT's intro requires
    every decision, trade or no-trade, to be logged with its reason.
    """

    created_at = models.DateTimeField(auto_now_add=True, db_index=True)
    symbol = models.CharField(max_length=20, db_index=True)
    direction = models.CharField(max_length=4, blank=True)  # "buy"/"sell", "" when no trade
    reason = models.CharField(max_length=300)
    entry_price = models.FloatField(null=True, blank=True)
    sl_price = models.FloatField(null=True, blank=True)
    tp_price = models.FloatField(null=True, blank=True)
    took_trade = models.BooleanField(default=False)

    class Meta:
        ordering = ["-created_at"]
