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
    # PA-13: prev_day_type, hour_structure, energy, patterns, python_only,
    # filter_blocked — see strategy.pa_filters.build_pa_context. None when
    # there was no fresh price-action summary at decision time.
    pa_context = models.JSONField(null=True, blank=True)
    # "Why wasn't this published" (message-1 item 1): every check's
    # pass/fail/reason/fix for the side that was tried, a near-miss flag,
    # and the opposite side's outcome — see strategy.explain.explain_direction.
    # None when this log row wasn't produced by a path that builds one yet
    # (e.g. a bare "bot is paused" skip, which has no direction to explain).
    explanation = models.JSONField(null=True, blank=True)

    class Meta:
        ordering = ["-created_at"]
