from django.conf import settings
from django.db import models
from django.utils import timezone


class Setting(models.Model):
    """A configuration value (FR-SET-01, FR-SET-07).

    Multiple rows may exist for the same key: the effective value is the
    most recent row whose effective_from is not in the future, which is
    what lets FR-RISK-19 apply a tightened limit immediately while a
    loosened one waits for the next trading day.
    """

    key = models.CharField(max_length=100, db_index=True)
    value = models.TextField()
    effective_from = models.DateTimeField(default=timezone.now)
    created_at = models.DateTimeField(auto_now_add=True)
    changed_by = models.ForeignKey(
        settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=models.SET_NULL
    )

    class Meta:
        ordering = ["-effective_from", "-created_at"]

    def __str__(self):
        return f"{self.key}={self.value!r} (from {self.effective_from:%Y-%m-%d})"


class AuditLog(models.Model):
    """Who/when/what record for every sensitive action (NFR-SEC-08)."""

    user = models.ForeignKey(
        settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=models.SET_NULL
    )
    action = models.CharField(max_length=100, db_index=True)
    detail = models.TextField(blank=True)
    ip_address = models.GenericIPAddressField(null=True, blank=True)
    created_at = models.DateTimeField(auto_now_add=True, db_index=True)

    class Meta:
        ordering = ["-created_at"]

    def __str__(self):
        who = self.user or "system"
        return f"[{self.created_at:%Y-%m-%d %H:%M:%S}] {who}: {self.action}"


class LoginAttempt(models.Model):
    """Tracks failed logins for the 5-in-15-minutes lockout (NFR-SEC-03)."""

    username = models.CharField(max_length=150, db_index=True)
    successful = models.BooleanField()
    created_at = models.DateTimeField(auto_now_add=True, db_index=True)

    class Meta:
        ordering = ["-created_at"]
