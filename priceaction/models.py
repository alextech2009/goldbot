from django.db import models


class PriceActionSnapshot(models.Model):
    """The latest price-action summary per symbol (PA-07), computed by
    run_bot every 15 minutes (PA-06) and read by the web process and the AI
    prompt — neither of which touches MT5.
    """

    symbol = models.CharField(max_length=20, unique=True)
    computed_at = models.DateTimeField()
    summary = models.JSONField()
