from django.db import models


class HistoricalProbabilityStat(models.Model):
    """FR-ANL-03: cached results of simulating many historical trades over
    M15 data, bucketed by direction, stop-loss distance (in ATR multiples)
    and hour of day. Refreshed periodically by `analysis/jobs.py`'s
    `refresh_historical_stats()`, called from `run_bot` — the dashboard
    process never touches MT5 itself, so this table is how it gets
    "historical probability" without a live MT5 round trip.
    """

    DIRECTION_CHOICES = [("buy", "Buy"), ("sell", "Sell")]

    symbol = models.CharField(max_length=20, db_index=True)
    direction = models.CharField(max_length=4, choices=DIRECTION_CHOICES)
    atr_multiple = models.FloatField()  # the SL distance, in ATR(14) multiples
    hour = models.IntegerField()  # 0-23, local hour of day of the simulated entry
    sample_size = models.IntegerField()
    tp_first_rate = models.FloatField()  # 0..1: how often TP was touched before SL
    avg_bars_to_resolve = models.FloatField()
    computed_at = models.DateTimeField()

    class Meta:
        constraints = [
            models.UniqueConstraint(
                fields=["symbol", "direction", "atr_multiple", "hour"], name="unique_historical_probability_stat"
            )
        ]
