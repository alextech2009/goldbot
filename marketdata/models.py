from django.db import models


class CandleBar(models.Model):
    """OHLC history cached by run_bot (FR-DATA-02) so the web process never
    has to talk to MT5 itself — only the bot engine does (architecture
    section 2). Refreshed periodically; read-only from the web side.
    """

    symbol = models.CharField(max_length=20, db_index=True)
    timeframe = models.CharField(max_length=4, db_index=True)
    time = models.BigIntegerField()  # candle open time, unix seconds
    open = models.FloatField()
    high = models.FloatField()
    low = models.FloatField()
    close = models.FloatField()
    volume = models.IntegerField(default=0)

    class Meta:
        constraints = [
            models.UniqueConstraint(fields=["symbol", "timeframe", "time"], name="unique_candle_bar")
        ]
        ordering = ["time"]
