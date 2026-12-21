"""Login lockout after repeated failures (NFR-SEC-03)."""

from datetime import timedelta

from django.utils import timezone

from core.models import LoginAttempt

MAX_FAILURES = 5
LOCKOUT_MINUTES = 15


def record_login_attempt(username: str, successful: bool) -> None:
    LoginAttempt.objects.create(username=username, successful=successful)


def is_locked_out(username: str) -> tuple[bool, int]:
    """Returns (locked_out, seconds_remaining)."""
    window_start = timezone.now() - timedelta(minutes=LOCKOUT_MINUTES)
    recent = LoginAttempt.objects.filter(username=username, created_at__gte=window_start).order_by(
        "-created_at"
    )
    failures = []
    for attempt in recent:
        if attempt.successful:
            break
        failures.append(attempt)
    if len(failures) < MAX_FAILURES:
        return False, 0
    oldest_relevant = failures[MAX_FAILURES - 1]
    unlock_at = oldest_relevant.created_at + timedelta(minutes=LOCKOUT_MINUTES)
    remaining = (unlock_at - timezone.now()).total_seconds()
    if remaining <= 0:
        return False, 0
    return True, int(remaining)
