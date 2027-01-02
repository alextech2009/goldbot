"""The "Watch and tell me" button: a user-initiated, one-shot alert on a
symbol+direction that isn't tradeable right now. `check_watches` is meant
to be polled periodically (run_bot's main loop, same pattern as
`expire_stale_signals`/`resolve_signal_outcomes`) — it fires a watch the
moment that direction's own strategy checks all pass, notifies once, and
marks it fired so it can never fire twice for the same watch; a watch
nothing ever satisfies before its own `expires_at` is cancelled instead,
silently.
"""

from django.utils import timezone

from core.notifications import notify
from core.telegram import send_signal_alert
from signals.card import build_cached_context
from signals.models import Watch
from strategy.engine import evaluate_direction_verbose


def check_watches(*, now=None) -> int:
    """Returns how many watches fired this call."""
    now = now or timezone.now()
    fired = 0
    for watch in Watch.objects.filter(fired_at__isnull=True, cancelled_at__isnull=True):
        if watch.expires_at <= now:
            watch.cancelled_at = now
            watch.save(update_fields=["cancelled_at"])
            continue

        built = build_cached_context(watch.symbol, now)
        if built is None:
            continue
        ctx, _confidence, _provider = built
        checks = evaluate_direction_verbose(ctx, watch.direction)
        if not all(c.passed for c in checks):
            continue

        watch.fired_at = now
        watch.save(update_fields=["fired_at"])
        message = f"{watch.symbol} {watch.direction.upper()} now passes every strategy check — the setup you were watching for."
        notify("watch_fired", message, symbol=watch.symbol)
        send_signal_alert(message)
        fired += 1
    return fired
