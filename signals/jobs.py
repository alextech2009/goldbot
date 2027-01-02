"""SIG-05's signal expiry: a periodic job (wired into run_bot's main loop)
that marks `active` signals past their `expires_at` as `expired`, so stale
setups don't sit on the Signals page looking current forever.
"""

from django.utils import timezone

from signals.alerts import notify_signal_event
from signals.models import Signal, SignalEvent


def expire_stale_signals(now=None):
    now = now or timezone.now()
    stale = Signal.objects.filter(status="active", expires_at__lte=now)
    count = 0
    for sig in stale:
        sig.status = "expired"
        # Never-overwrite-signals feature, point 1: `expired_at`, never
        # `resolved_at` — this row keeps being virtually tracked for
        # signals.outcome's post-lifecycle grace window; `resolved_at`
        # means "a real outcome is known," which isn't true yet.
        sig.expired_at = now
        sig.save(update_fields=["status", "expired_at"])
        SignalEvent.objects.create(signal=sig, event_type="expired", detail="Expired without being acted on.")
        notify_signal_event("expired", f"{sig.symbol} signal expired without being acted on.", symbol=sig.symbol)
        count += 1
    return count
