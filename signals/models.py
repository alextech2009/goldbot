from django.conf import settings
from django.db import models

# Every status the lifecycle will eventually use (SIG-16), listed up front
# so a later phase can start producing one without a migration just to add
# a choice (Django doesn't enforce `choices` at the DB level). This phase
# only ever produces active -> expired/cancelled, or rejected directly —
# entry_triggered/tp*_hit/sl_hit/stopped_*/ambiguous need "Take this
# trade" (a later phase) and outcome tracking first.
STATUS_CHOICES = [
    ("active", "Active"),
    ("entry_triggered", "Entry triggered"),
    ("tp1_hit", "TP1 hit"),
    ("tp2_hit", "TP2 hit"),
    ("tp3_hit", "TP3 hit"),
    ("sl_hit", "SL hit"),
    ("stopped_breakeven", "Stopped at breakeven"),
    ("stopped_tp1", "Stopped at TP1"),
    ("expired", "Expired"),
    ("cancelled", "Cancelled"),
    ("rejected", "Rejected"),
    ("ambiguous", "Ambiguous"),
    # Real-time-page amendment round 2: the always-show card's own
    # "Refresh signal" button replaces a stale frozen setup with a fresh
    # one and archives the old one under this status, same spirit as
    # expired/cancelled.
    ("replaced_stale", "Replaced (stale)"),
    # Never-overwrite-signals feature, point 2/5: Generate/Refresh
    # archiving a conflicting signal of the user's own, to make way for
    # a fresh one — see signals.pipeline.publish_signal_from_pipeline.
    ("replaced", "Replaced"),
]

# Never-overwrite-signals feature, point 1: what the candle simulator
# (signals.outcome.resolve_signal_outcomes) eventually decides a
# not-taken signal's fate was, independent of `status` — which, once a
# signal leaves the live lifecycle (replaced/replaced_stale/expired),
# is never touched again. Blank means "not decided yet" (still live, or
# still within its post-lifecycle grace window).
VIRTUAL_OUTCOME_CHOICES = [
    ("would_hit_tp", "Would have hit TP"),
    ("would_hit_sl", "Would have hit SL"),
    ("entry_never_reached", "Entry never reached"),
    ("neither_reached", "Neither reached"),
    ("ambiguous", "Ambiguous"),
]

RISK_STATUS_CHOICES = [("GREEN", "Green"), ("AMBER", "Amber"), ("RED", "Red")]

MODE_CHOICES = [
    ("signals_only", "Signals only"),
    ("auto", "Auto trade"),
    ("both", "Both"),
]

# Where a Signal row came from, for separate tracking (the "suggestion"
# feature's win-rate-by-source breakdown). "pipeline" is the default —
# every row created before this field existed reads as "pipeline" too,
# preserving today's stats unchanged.
SOURCE_CHOICES = [
    ("pipeline", "Automatic pipeline"),
    ("manual_generate", "Manual Generate signal"),
    ("block_suggestion", "Block suggestion"),
    ("momentum_filter_block", "Momentum filter block"),
    ("manual_override", "Manual override (Place anyway)"),
    # Real-time-page amendment round 2: the always-show card itself never
    # publishes anything — this marks the one History row it creates when
    # one of its own frozen setups resolves (TP/SL hit, expires, or is
    # replaced for being stale), purely so it stays visible/auditable.
    ("card_preview", "Always-show card (not published)"),
    # Never-overwrite-signals feature: a real Signal row created at the
    # moment the always-show card's own Buy/Sell (or a card-placed limit
    # order, once it fills) actually places a trade — the levels that
    # were really sent, linked to the resulting journal.Trade. Counted
    # as "mine" for the replace-instead-of-block feature, same as
    # manual_generate/manual_override.
    ("card_trade", "Card trade (Buy/Sell or filled limit order)"),
]


class Signal(models.Model):
    """A published trading idea (SIG-03/04/05) — distinct from
    `strategy.models.Signal`, which logs every strategy decision or skip
    and is unrelated to this feature despite the name. Created from the
    same strategy pipeline that would otherwise place an order
    (`execution.pipeline.consider_new_trade`), after the same sizing and
    risk-engine preview the bot always runs (`signals.pipeline`).
    """

    DIRECTION_CHOICES = [("buy", "Buy"), ("sell", "Sell")]

    created_at = models.DateTimeField(auto_now_add=True, db_index=True)
    symbol = models.CharField(max_length=20, db_index=True)
    direction = models.CharField(max_length=4, choices=DIRECTION_CHOICES)
    entry_price = models.FloatField()
    sl_price = models.FloatField()
    # AI confidence/provider as of creation time (ai.models.TradePlan's
    # latest fresh row for this symbol) — null/blank when there was no AI
    # opinion yet, a pure price-action setup (FR-STRAT-05 already
    # auto-passes that case).
    confidence_pct = models.FloatField(null=True, blank=True)
    provider = models.CharField(max_length=30, blank=True)
    reason = models.TextField()
    news_score = models.FloatField(null=True, blank=True)  # news.scoring.compute_news_score, -100..100
    # PA-13's shape (strategy.pa_filters.build_pa_context), or None.
    pa_context = models.JSONField(null=True, blank=True)

    # SIG-10/11/12: analysis.trade_impact.analyze_trade()'s result, stored
    # as of creation time (a signal's risk status is a snapshot, not
    # re-evaluated live).
    risk_status = models.CharField(max_length=5, choices=RISK_STATUS_CHOICES)
    risk_reason = models.TextField()
    risk_checks = models.JSONField(default=list)  # [{rule_id, passed, message}]
    money = models.JSONField(default=dict)  # analysis.money_view.money_view's dict

    suggested_volume = models.FloatField()
    status = models.CharField(max_length=20, choices=STATUS_CHOICES, default="active", db_index=True)
    expires_at = models.DateTimeField(db_index=True)
    # The trading_mode setting at creation time, for later stats (not
    # necessarily today's setting) — "both" signals are also placed as a
    # real trade, linked below.
    mode = models.CharField(max_length=15, choices=MODE_CHOICES)
    trade = models.ForeignKey("journal.Trade", null=True, blank=True, on_delete=models.SET_NULL, related_name="signals")

    # SIG-16/17/18/19: outcome tracking, worked out from price data by
    # signals.outcome.resolve_signal_outcomes (never from a live MT5 call
    # — the same cached-data-only rule analysis.trade_impact follows).
    # `current_sl` starts out None (meaning sl_price) and only ever moves
    # in the signal's favour per SIG-08 (breakeven+spread after TP1, TP1
    # after TP2) — a virtual management level for outcome tracking, since
    # a signals_only signal has no real broker position to manage.
    entry_triggered_at = models.DateTimeField(null=True, blank=True)
    current_sl = models.FloatField(null=True, blank=True)
    resolved_at = models.DateTimeField(null=True, blank=True)
    result_r = models.FloatField(null=True, blank=True)
    result_usd = models.FloatField(null=True, blank=True)
    max_favorable_price = models.FloatField(null=True, blank=True)
    max_adverse_price = models.FloatField(null=True, blank=True)
    # Never-overwrite-signals feature, point 1: set the moment this
    # signal is archived (Generate/Refresh's replace, or aging out
    # unresolved) — kept separate from `resolved_at`, which a
    # replaced/expired signal never gets at that moment; tracking
    # continues for `sig_post_lifecycle_tracking_hours` after whichever
    # of these is set (see signals.outcome._grace_deadline).
    replaced_at = models.DateTimeField(null=True, blank=True)
    expired_at = models.DateTimeField(null=True, blank=True)
    virtual_outcome = models.CharField(max_length=20, choices=VIRTUAL_OUTCOME_CHOICES, blank=True, default="")
    virtual_outcome_resolved_at = models.DateTimeField(null=True, blank=True)
    # Never-overwrite-signals feature, point 3: True while this signal is
    # backed by a not-yet-filled limit order (see core.models.PendingOrder.
    # signal) — excludes it from signals.outcome.resolve_signal_outcomes
    # entirely, since only a real broker fill (never a candle touching the
    # limit price) may trigger it. Cleared the moment the order fills,
    # cancels, or expires.
    order_pending = models.BooleanField(default=False)

    # Suggestion feature (message-2 scoring): which mechanism created this
    # row, and a snapshot of the four 0-100% scores plus their overall
    # weighted average at creation time — never re-evaluated live, the
    # same "snapshot, not live" convention risk_status already follows.
    # `checklist_score_pct`/`news_score_pct` are always computable;
    # `maths_score_pct` is None until this feature's own history has at
    # least 30 matching past signals (see signals/history_score.py).
    source = models.CharField(max_length=25, choices=SOURCE_CHOICES, default="pipeline", db_index=True)
    checklist_score_pct = models.FloatField(null=True, blank=True)
    maths_score_pct = models.FloatField(null=True, blank=True)
    news_score_pct = models.FloatField(null=True, blank=True)
    overall_score_pct = models.FloatField(null=True, blank=True)
    # The maths-score bucket key (session/ADX band), captured at creation
    # time so later signals can be matched against it without recomputing
    # history from scratch each time.
    adx_at_creation = models.FloatField(null=True, blank=True)
    session_label = models.CharField(max_length=30, blank=True)

    class Meta:
        ordering = ["-created_at"]


class SignalTarget(models.Model):
    """One take-profit target (SIG-04). Exactly one row per Signal this
    phase (`target_index=1`, `close_pct=100`) — the multi-target split
    (SIG-06/07) is a later phase; the model's shape is introduced now so
    that phase doesn't need a schema change.
    """

    signal = models.ForeignKey(Signal, on_delete=models.CASCADE, related_name="targets")
    target_index = models.PositiveSmallIntegerField()
    price = models.FloatField()
    close_pct = models.FloatField()
    r_multiple = models.FloatField(null=True, blank=True)
    lot = models.FloatField()
    reached = models.BooleanField(default=False)
    reached_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        ordering = ["signal", "target_index"]


class SignalCardState(models.Model):
    """Freezes the always-show-signal card's (signals.card.build_signal_card)
    entry/SL/TP/lot the moment a real direction first gets a sizeable
    setup, one row per symbol — so the Trade and Signals pages show the
    *same* signal, with a real "generated at" time, across every
    real-time poll (dashboard.consumers' 5s websocket push already
    re-renders both pages from this), instead of silently re-pricing a
    "new" one against the live tick every single poll.

    Replaced, not edited, once the frozen setup's direction changes, or
    shown one last time as inactive (see SignalCard.active/lifecycle_note)
    and deleted once price actually reaches its SL/TP or it ages past
    `sig_expiry_minutes` — the next poll then freezes a fresh one if a
    direction still exists. Purely a display-identity cache: never read
    by the risk engine or any real order path.
    """

    symbol = models.CharField(max_length=20, unique=True, db_index=True)
    direction = models.CharField(max_length=4)
    entry_price = models.FloatField()
    sl_price = models.FloatField()
    tp_price = models.FloatField()
    volume = models.FloatField()
    forced_min_lot = models.BooleanField(default=False)
    created_at = models.DateTimeField()
    # Real-time-page amendment round 2: the latest GREEN/AMBER/RED status
    # and its reason, refreshed every build_signal_card call — kept only
    # so a resolution (TP/SL hit, expired, replaced-stale) can log an
    # accurate snapshot to Signal history; never read for gating.
    risk_status = models.CharField(max_length=5, blank=True, default="")
    status_reason = models.TextField(blank=True, default="")
    # Never-overwrite-signals feature: set the moment a real trade is
    # placed against this exact frozen setup (instant Buy/Sell, or a
    # card-placed limit order once it fills) — once set, this state's
    # own later resolution (signals.card._log_resolved_preview) is
    # skipped, since the linked Signal row created at trade time is
    # already this setup's real History entry; logging a second,
    # "not traded" one for something that was, in fact, traded would
    # double it up.
    taken_trade = models.ForeignKey(
        "journal.Trade", null=True, blank=True, on_delete=models.SET_NULL,
    )


class SignalEvent(models.Model):
    """A lifecycle status-change log (SIG-16's audit trail) — "created",
    "expired", "cancelled" this phase; "tp1_hit" etc. once outcome
    tracking and "Take this trade" exist.
    """

    signal = models.ForeignKey(Signal, on_delete=models.CASCADE, related_name="events")
    created_at = models.DateTimeField(auto_now_add=True)
    event_type = models.CharField(max_length=30)
    detail = models.TextField(blank=True)
    price = models.FloatField(null=True, blank=True)

    class Meta:
        ordering = ["created_at"]


class Watch(models.Model):
    """The "Watch and tell me" button: a user-initiated, one-shot alert —
    never a recurring one for the same thing, and never silent forever.
    `signals.watches.check_watches` fires it the moment `direction`'s own
    strategy checks on `symbol` all pass (the same evaluate_direction_verbose
    every other explanation feature here already uses), notifies once, and
    marks it fired; a watch nobody's check ever satisfies before
    `expires_at` is cancelled instead, silently.
    """

    symbol = models.CharField(max_length=20)  # broker symbol, e.g. "XAUUSDm"
    direction = models.CharField(max_length=4)  # "buy" or "sell"
    created_by = models.ForeignKey(
        settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=models.SET_NULL, related_name="signal_watches",
    )
    created_at = models.DateTimeField(auto_now_add=True)
    expires_at = models.DateTimeField()
    fired_at = models.DateTimeField(null=True, blank=True)
    cancelled_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        ordering = ["-created_at"]

    @property
    def is_active(self) -> bool:
        return self.fired_at is None and self.cancelled_at is None
