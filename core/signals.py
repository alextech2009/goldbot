"""Audits every login attempt (NFR-SEC-08) and feeds the lockout tracker."""

from django.contrib.auth.signals import user_logged_in, user_login_failed
from django.dispatch import receiver

from core.auth import record_login_attempt
from core.models import AuditLog


@receiver(user_logged_in)
def on_login_success(sender, request, user, **kwargs):
    record_login_attempt(user.get_username(), successful=True)
    AuditLog.objects.create(user=user, action="login_success")


@receiver(user_login_failed)
def on_login_failed(sender, credentials, request=None, **kwargs):
    username = credentials.get("username", "")
    record_login_attempt(username, successful=False)
    AuditLog.objects.create(user=None, action="login_failed", detail=f"username={username}")
