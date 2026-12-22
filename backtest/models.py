from django.conf import settings
from django.db import models


class BacktestRun(models.Model):
    """FR-EXEC-07 + FR-DASH-14: a requested backtest, picked up and run by
    run_bot (only it can fetch deep historical MT5 data — architecture
    section 2), with its results stored here once finished.
    """

    STATUS_CHOICES = [
        ("pending", "Pending"), ("running", "Running"), ("done", "Done"), ("failed", "Failed"),
    ]

    symbol = models.CharField(max_length=20)
    months = models.IntegerField(default=3)
    requested_by = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=models.SET_NULL)
    requested_at = models.DateTimeField(auto_now_add=True)
    started_at = models.DateTimeField(null=True, blank=True)
    completed_at = models.DateTimeField(null=True, blank=True)
    status = models.CharField(max_length=10, choices=STATUS_CHOICES, default="pending")
    error = models.CharField(max_length=500, blank=True)
    results = models.JSONField(default=dict, blank=True)

    class Meta:
        ordering = ["-requested_at"]
