"""SIG-16/17/18/19: works out what happened to a published signal purely
from cached price data — never a live MT5 call, the same rule
analysis.trade_impact already follows. A signals_only signal never has a
real broker position, so there's nothing to "manage": SIG-08's SL moves
(breakeven+spread after TP1, TP1 after TP2) are simulated here against
`current_sl`, just to know what closed the signal and when.

M15 candles are the normal resolution granularity; M1 only comes in to
break a tie when the same M15 candle's range touches both the current SL
and the next pending target (SIG-17) — if M1 can't resolve it either
(data missing, or still ambiguous at that finer grain), the signal is
left as "ambiguous" and excluded from win-rate stats, rather than guessed.

Safe to call again after a restart (SIG-19): everything it needs is
already on the Signal/SignalTarget rows, and it only ever reads candles
with `time` at or after the signal's own progress so far.
"""

from datetime import UTC, datetime, timedelta

from django.db.models import Q
from django.utils import timezone

from core.models import Tick
from core.settings_store import get_setting
from marketdata.models import CandleBar
from signals.alerts import notify_signal_event
from signals.models import Signal, SignalEvent
from signals.resolution import compute_result_r_and_usd

LIVE_STATUSES = ["active", "entry_triggered", "tp1_hit", "tp2_hit"]
_SL_EXIT_STATUSES = {"sl_hit", "stopped_breakeven", "stopped_tp1"}
_M15_SECONDS = 900
# Never-overwrite-signals feature, point 1: a signal that's left the
# live lifecycle (Generate/Refresh's replace, or aged out unresolved)
# keeps being virtually tracked for `sig_post_lifecycle_tracking_hours`
# after `replaced_at`/`expired_at` — `status` itself is never touched
# again once it's one of these (that's the user's own record of what
# happened to the row); only `virtual_outcome` moves from here on.
_POST_LIFECYCLE_STATUSES = {"replaced", "replaced_stale", "expired"}


def _candle_dt(candle) -> "datetime":
    return datetime.fromtimestamp(candle.time, tz=UTC)


def _touches(candle, price: float, shift: float = 0.0) -> bool:
    """Point 3 of the never-overwrite-signals feature: candles are
    bid-based, but which side of the spread a level actually fills on
    depends on what it is and which direction it's for — `shift` (the
    live spread) is added to the candle's bid range before comparing,
    for exactly the checks that need the ask side: a buy's entry
    trigger, and a sell's TP/SL (closing a sell is a buy-back, which
    fills at ask). Everything else compares the bid range directly.
    """
    return candle.low + shift <= price <= candle.high + shift


def _m15_candles_from(symbol: str, since_ts: float):
    return list(
        CandleBar.objects.filter(symbol=symbol, timeframe="M15", time__gte=since_ts - _M15_SECONDS)
        .order_by("time"),
    )


def _m1_candles_within(symbol: str, start_ts: float, end_ts: float):
    return list(
        CandleBar.objects.filter(symbol=symbol, timeframe="M1", time__gte=start_ts, time__lt=end_ts)
        .order_by("time"),
    )


def _first_touch_m1(symbol: str, candle, sl_price: float, target_price: float, exit_shift: float = 0.0):
    """SIG-17: disambiguates a same-M15-candle SL/target touch using M1
    data inside that candle's window. Returns "sl", "target", or None
    (can't tell — caller marks the signal ambiguous).
    """
    m1_bars = _m1_candles_within(symbol, candle.time, candle.time + _M15_SECONDS)
    for bar in m1_bars:
        sl_touched = _touches(bar, sl_price, exit_shift)
        target_touched = _touches(bar, target_price, exit_shift)
        if sl_touched and target_touched:
            return None  # still ambiguous even at M1 resolution
        if sl_touched:
            return "sl"
        if target_touched:
            return "target"
    return None


def _grace_deadline(sig: Signal):
    lifecycle_at = sig.replaced_at or sig.expired_at
    if lifecycle_at is None:
        return None
    hours = get_setting("sig_post_lifecycle_tracking_hours")
    return lifecycle_at + timedelta(hours=hours)


def _finalize_grace_window_if_elapsed(sig: Signal, now) -> bool:
    """Point 1's "Entry never reached" / "Neither reached": once the
    post-lifecycle grace window passes with no TP/SL touch, the signal
    gets a definitive (if resultless) outcome instead of sitting blank
    forever. Never touches `status`.
    """
    deadline = _grace_deadline(sig)
    if deadline is None or now < deadline:
        return False
    sig.virtual_outcome = "entry_never_reached" if sig.entry_triggered_at is None else "neither_reached"
    sig.virtual_outcome_resolved_at = now
    sig.save(update_fields=["virtual_outcome", "virtual_outcome_resolved_at"])
    SignalEvent.objects.create(
        signal=sig, event_type=sig.virtual_outcome, detail="Post-lifecycle tracking window elapsed.",
    )
    return True


def _close_signal(sig: Signal, *, status: str, exit_candle, exit_price: float, reached_targets, now, post_lifecycle: bool):
    """Records the final outcome: result in R (against the original SL
    distance, SIG-18) and in $ for the suggested size, blending any
    already-closed target lots with the remaining lot closed at
    `exit_price`. `virtual_outcome` is set either way — it's the one
    field History reads for "what would have happened" regardless of
    whether the signal resolved while still live or during its
    post-lifecycle grace window; `status`/`resolved_at` are only ever
    touched for the still-live case — a lifecycle status
    (replaced/expired/...) is never overwritten once set.
    """
    sig.virtual_outcome = "would_hit_sl" if status in _SL_EXIT_STATUSES else "would_hit_tp"
    sig.virtual_outcome_resolved_at = _candle_dt(exit_candle) if exit_candle is not None else now
    sig.result_r, sig.result_usd = compute_result_r_and_usd(sig, reached_targets, exit_price)
    update_fields = ["virtual_outcome", "virtual_outcome_resolved_at", "result_usd", "result_r"]
    if not post_lifecycle:
        sig.status = status
        sig.resolved_at = sig.virtual_outcome_resolved_at
        update_fields += ["status", "resolved_at"]
    sig.save(update_fields=update_fields)
    SignalEvent.objects.create(
        signal=sig, event_type=status, detail=f"Resolved at {exit_price:.5g}.", price=exit_price,
    )
    kind = "sl_hit" if status in _SL_EXIT_STATUSES else "tp_hit"
    notify_signal_event(
        kind, f"{sig.symbol} signal {status} at {exit_price:.5g} ({sig.result_r:+.2f}R).", symbol=sig.symbol,
    )


def _resolve_one(sig: Signal, now) -> bool:
    post_lifecycle = sig.status in _POST_LIFECYCLE_STATUSES
    changed = False
    sign = 1 if sig.direction == "buy" else -1

    candles = _m15_candles_from(sig.symbol, sig.created_at.timestamp())
    if not candles:
        return post_lifecycle and _finalize_grace_window_if_elapsed(sig, now)

    # Point 3's spread sides, from the live tick (candles are bid-based):
    # a buy enters at ask and exits (TP/SL) at bid; a sell enters at bid
    # and exits at ask. Only the ask-side checks need the shift.
    tick = Tick.objects.filter(symbol=sig.symbol).order_by("-created_at").first()
    spread_price = (tick.ask - tick.bid) if tick else 0.0
    entry_shift = spread_price if sign == 1 else 0.0
    exit_shift = 0.0 if sign == 1 else spread_price

    if sig.entry_triggered_at is None:
        trigger_candle = next((c for c in candles if _touches(c, sig.entry_price, entry_shift)), None)
        if trigger_candle is None:
            return post_lifecycle and _finalize_grace_window_if_elapsed(sig, now)
        sig.entry_triggered_at = _candle_dt(trigger_candle)
        update_fields = ["entry_triggered_at"]
        if not post_lifecycle:
            sig.status = "entry_triggered"
            update_fields.append("status")
        sig.save(update_fields=update_fields)
        SignalEvent.objects.create(signal=sig, event_type="entry_triggered", price=sig.entry_price)
        notify_signal_event(
            "entry_triggered", f"{sig.symbol} signal entry triggered at {sig.entry_price:.5g}.", symbol=sig.symbol,
        )
        changed = True

    current_sl = sig.current_sl if sig.current_sl is not None else sig.sl_price
    targets = list(sig.targets.order_by("target_index"))
    reached_targets = [t for t in targets if t.reached]
    pending = [t for t in targets if not t.reached]
    last_target_index = targets[-1].target_index if targets else 0

    # Resume strictly after whichever candle most recently changed
    # something (a target hit moves the SL, so an earlier candle must
    # never be re-checked against the new level — it was already
    # resolved, correctly, against the level that applied at the time).
    if reached_targets:
        resume_ts = max(t.reached_at.timestamp() for t in reached_targets) + _M15_SECONDS
    else:
        resume_ts = sig.entry_triggered_at.timestamp()
    after_entry = [c for c in candles if c.time >= resume_ts]
    for candle in after_entry:
        if sig.max_favorable_price is None:
            sig.max_favorable_price = candle.high if sign == 1 else candle.low
            sig.max_adverse_price = candle.low if sign == 1 else candle.high
        else:
            favorable = candle.high if sign == 1 else candle.low
            adverse = candle.low if sign == 1 else candle.high
            sig.max_favorable_price = max(sig.max_favorable_price, favorable) if sign == 1 else min(sig.max_favorable_price, favorable)
            sig.max_adverse_price = min(sig.max_adverse_price, adverse) if sign == 1 else max(sig.max_adverse_price, adverse)
        changed = True

        if not pending:
            break
        next_target = pending[0]
        sl_touched = _touches(candle, current_sl, exit_shift)
        target_touched = _touches(candle, next_target.price, exit_shift)

        if sl_touched and target_touched:
            winner = _first_touch_m1(sig.symbol, candle, current_sl, next_target.price, exit_shift)
            if winner is None:
                sig.virtual_outcome = "ambiguous"
                sig.virtual_outcome_resolved_at = _candle_dt(candle)
                update_fields = ["virtual_outcome", "virtual_outcome_resolved_at", "max_favorable_price", "max_adverse_price"]
                if not post_lifecycle:
                    sig.status = "ambiguous"
                    sig.resolved_at = sig.virtual_outcome_resolved_at
                    update_fields += ["status", "resolved_at"]
                sig.save(update_fields=update_fields)
                SignalEvent.objects.create(signal=sig, event_type="ambiguous", detail="SL and a target fell in the same candle.")
                return True
            sl_touched, target_touched = (winner == "sl"), (winner == "target")

        if sl_touched:
            terminal = {0: "sl_hit", 1: "stopped_breakeven", 2: "stopped_tp1"}.get(len(reached_targets), "stopped_tp1")
            _close_signal(
                sig, status=terminal, exit_candle=candle, exit_price=current_sl, reached_targets=reached_targets,
                now=now, post_lifecycle=post_lifecycle,
            )
            return True

        if target_touched:
            next_target.reached = True
            next_target.reached_at = _candle_dt(candle)
            next_target.save(update_fields=["reached", "reached_at"])
            reached_targets.append(next_target)
            pending.pop(0)
            tp_status = f"tp{next_target.target_index}_hit"
            if not post_lifecycle:
                sig.status = tp_status
            SignalEvent.objects.create(
                signal=sig, event_type=tp_status, detail=f"Target {next_target.target_index} reached.", price=next_target.price,
            )
            notify_signal_event(
                "tp_hit", f"{sig.symbol} target {next_target.target_index} reached at {next_target.price:.5g}.",
                symbol=sig.symbol,
            )
            if next_target.target_index == 1:
                # SIG-08: breakeven + spread, so a return to exactly entry
                # doesn't itself trigger a (losing, after costs) exit.
                current_sl = sig.entry_price + (spread_price if sign == 1 else -spread_price)
            else:
                current_sl = targets[next_target.target_index - 2].price  # the previous target's price (SIG-08)
            sig.current_sl = current_sl

            if next_target.target_index == last_target_index:
                _close_signal(
                    sig, status=tp_status, exit_candle=candle, exit_price=next_target.price,
                    reached_targets=reached_targets, now=now, post_lifecycle=post_lifecycle,
                )
                return True
            update_fields = ["current_sl", "max_favorable_price", "max_adverse_price"]
            if not post_lifecycle:
                update_fields.append("status")
            sig.save(update_fields=update_fields)
            notify_signal_event("sl_moved", f"{sig.symbol} signal SL moved to {current_sl:.5g}.", symbol=sig.symbol)
            changed = True

    if post_lifecycle and _finalize_grace_window_if_elapsed(sig, now):
        changed = True
    if changed:
        sig.save(update_fields=["max_favorable_price", "max_adverse_price", "current_sl"])
    return changed


def resolve_signal_outcomes(now=None) -> int:
    """`trade__isnull=True`/`order_pending=False`: a signal backed by a
    real trade or a still-working limit order is never touched here —
    only signals.trade_management (a real fill) or
    execution.pipeline._resolve_pending_limit_orders (a real fill) may
    move those. Without this, the candle simulator used to race both,
    sometimes overwriting a real result with a simulated one.

    Never-overwrite-signals feature, point 1: also picks up a signal
    that's left the live lifecycle (replaced/replaced_stale/expired) but
    hasn't been given a `virtual_outcome` yet — kept tracking exactly
    like a live one (_resolve_one treats it identically except it never
    writes `status`/`resolved_at` again) until it resolves for real or
    its post-lifecycle grace window elapses.
    """
    now = now or timezone.now()
    resolved = 0
    query = Signal.objects.filter(
        Q(status__in=LIVE_STATUSES) | Q(status__in=_POST_LIFECYCLE_STATUSES, virtual_outcome=""),
        trade__isnull=True, order_pending=False,
    )
    for sig in query.prefetch_related("targets"):
        if _resolve_one(sig, now):
            resolved += 1
    return resolved
