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
    # Data-purge item 1: see core.models.Tick.is_mock.
    is_mock = models.BooleanField(default=False)

    class Meta:
        constraints = [
            models.UniqueConstraint(fields=["symbol", "timeframe", "time"], name="unique_candle_bar")
        ]
        ordering = ["time"]


class SymbolSpec(models.Model):
    """A symbol's static broker metadata (point, contract size, etc.),
    cached by run_bot so the web process can do money/distance/sizing math
    (FR-ANL) without an MT5 round trip — only run_bot calls `symbols_get()`.
    """

    symbol = models.CharField(max_length=20, unique=True)
    point = models.FloatField()
    contract_size = models.FloatField()
    tick_value = models.FloatField()
    trade_stops_level = models.IntegerField()
    volume_min = models.FloatField()
    volume_max = models.FloatField()
    volume_step = models.FloatField()
    updated_at = models.DateTimeField(auto_now=True)
    # Data-purge item 1: see core.models.Tick.is_mock.
    is_mock = models.BooleanField(default=False)
