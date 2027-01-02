from datetime import timedelta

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


class BotHeartbeat(models.Model):
    """One row, updated by `run_bot` so the dashboard can show it offline (NFR-REL-04).

    If the row is older than a few seconds the bot engine process has
    stopped or hung, even though the web app itself is fine.
    """

    last_seen = models.DateTimeField()
    mt5_connected = models.BooleanField(default=False)
    detail = models.CharField(max_length=200, blank=True)
    # The broker's own clock, from the last tick's timestamp — lets the
    # nav bar show it next to this PC's clock so a drift (NFR-REL-05) is
    # visible, not just logged. Left untouched (not reset to None) on a
    # beat that has no fresh tick, so the nav bar keeps showing the last
    # known value instead of blanking out every other loop.
    last_server_time = models.DateTimeField(null=True, blank=True)
    # Set once, by record_startup() below, never touched again by beat()
    # (its own defaults dict never includes these two keys) — a long-lived
    # run_bot process re-beats every loop tick but only ever starts up
    # once. This is what let a stale, already-running run_bot keep
    # serving an old, since-rewritten message for hours: nothing told
    # anyone it was still running yesterday's code.
    started_at = models.DateTimeField(null=True, blank=True)
    git_commit = models.CharField(max_length=40, blank=True)

    @classmethod
    def beat(cls, mt5_connected: bool, detail: str = "", server_time=None):
        defaults = {"last_seen": timezone.now(), "mt5_connected": mt5_connected, "detail": detail}
        if server_time is not None:
            defaults["last_server_time"] = server_time
        obj, _ = cls.objects.update_or_create(pk=1, defaults=defaults)
        return obj

    @classmethod
    def record_startup(cls, git_commit: str = ""):
        """Called once, right before run_bot's main loop starts — separate
        from beat() so every later beat() in the loop leaves this alone.
        Sets last_seen too (last_seen has no column default of its own),
        in case this is the very first row this process ever writes; the
        first real beat() a moment later overwrites it as usual.
        """
        now = timezone.now()
        obj, _ = cls.objects.update_or_create(
            pk=1, defaults={"started_at": now, "git_commit": git_commit, "last_seen": now},
        )
        return obj


class BotProcess(models.Model):
    """One row (pk=1): the PID of a `run_bot` process the dashboard itself
    launched via the Overview page's Start/Stop button (core/bot_process.py).

    This is stored rather than kept in memory so Start/Stop survives a
    dashboard restart without losing track of the process it started —
    a second `run_bot` sharing one MT5 login would double every trade.
    `pid` is cleared back to None on a clean Stop or once the process is
    found to have died; it is never itself evidence the bot is running —
    BotHeartbeat.bot_online (written by run_bot, not by this row) is.
    """

    pid = models.IntegerField(null=True, blank=True)
    started_at = models.DateTimeField(null=True, blank=True)
    started_by = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=models.SET_NULL)

    @classmethod
    def current(cls):
        obj, _ = cls.objects.get_or_create(pk=1)
        return obj


class Tick(models.Model):
    """Recent prices (FR-DATA-01), written by run_bot and read by the dashboard.

    Short retention only (run_bot prunes rows older than an hour): this
    table is the cross-process handoff from the bot engine — the only
    thing allowed to talk to MT5 (architecture section 2) — to the web
    process, over SQLite in WAL mode (NFR-REL-03), with no Redis needed.
    """

    symbol = models.CharField(max_length=20, db_index=True)
    bid = models.FloatField()
    ask = models.FloatField()
    created_at = models.DateTimeField(default=timezone.now, db_index=True)
    # Data-purge item 1: stamped True when written while the simulator
    # (not a real terminal) was the active MT5 client — lets the purge
    # tool tell real ticks from simulator ones without guessing.
    is_mock = models.BooleanField(default=False)

    class Meta:
        ordering = ["-created_at"]


class AccountSnapshot(models.Model):
    """Latest known balance/equity, written by run_bot (FR-DASH-02).

    peak_equity only ever grows: it feeds the FR-RISK-09 drawdown kill
    switch (equity 15% below its peak), so it must survive every snapshot,
    not just the most recent one.
    """

    balance = models.FloatField()
    equity = models.FloatField()
    currency = models.CharField(max_length=8)
    peak_equity = models.FloatField(default=0.0)
    margin_used = models.FloatField(default=0.0)
    margin_free = models.FloatField(default=0.0)
    margin_level_pct = models.FloatField(default=0.0)
    leverage = models.IntegerField(default=100)
    updated_at = models.DateTimeField(default=timezone.now)
    # Data-purge item 1: see Tick.is_mock.
    is_mock = models.BooleanField(default=False)
    # Message-2 amendment: the "LIVE ACCOUNT: real money" banner needs to
    # know whether the account run_bot is actually connected to right now
    # is demo or live — read straight from the broker via MT5Client.
    # account_info() every tick, the same call update_account_snapshot
    # already makes for balance/equity. Defaults to True (demo) so a
    # brand-new install with no snapshot yet never shows the live banner
    # by mistake.
    is_demo = models.BooleanField(default=True)
    # Screenshot-fixes round: the MT5 login number of the account this
    # snapshot is actually for — so the dashboard can show "risk limits
    # for account {account_login}" and so AccountRiskState (below) can be
    # looked up for the right account. Null only for a snapshot written
    # before this field existed.
    account_login = models.BigIntegerField(null=True, blank=True, db_index=True)


class AccountRiskState(models.Model):
    """Per-MT5-account risk state (FR-RISK-07/08/09/10) — screenshot-fixes
    round item 1. Before this, peak equity (AccountSnapshot.peak_equity),
    the weekly/daily starting balance (journal.DailyStats, date-keyed
    only) and the kill-switch lock (the global "risk_kill_switch_locked"
    setting) were all shared across every MT5 account a user ever
    connected: switching from a ~$100 demo account to a fresh $10 one
    carried the $100 account's peak equity and weekly floor straight
    over, instantly tripping FR-RISK-08/09 against a brand-new account
    that had never actually lost anything.

    One row per MT5 login number, fresh the first time this login is
    seen (peak_equity = that account's own current equity, kill switch
    unlocked, daily/weekly baselines = its own current balance) — an old
    login's row is kept, never deleted, so switching back to it later
    resumes its own history instead of starting over again.
    """

    account_login = models.BigIntegerField(unique=True, db_index=True)
    peak_equity = models.FloatField(default=0.0)
    daily_start_balance = models.FloatField(default=0.0)
    daily_start_date = models.DateField(null=True, blank=True)
    # The Monday of the week this balance was recorded for — re-seeded
    # to the current balance whenever "today" has moved past that week.
    weekly_start_balance = models.FloatField(default=0.0)
    weekly_start_date = models.DateField(null=True, blank=True)
    kill_switch_locked = models.BooleanField(default=False)
    kill_switch_locked_at = models.DateTimeField(null=True, blank=True)
    kill_switch_reset_at = models.DateTimeField(null=True, blank=True)
    kill_switch_reset_by = models.ForeignKey(
        settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=models.SET_NULL, related_name="+",
    )
    updated_at = models.DateTimeField(default=timezone.now)

    @classmethod
    def sync(cls, account_login: int, *, balance: float, equity: float, now=None) -> "AccountRiskState":
        """Called every update_account_snapshot tick (and from the cached
        preview path indirectly, via the row this writes): creates this
        login's row fresh the first time it's seen, raises peak_equity
        same as before but scoped to this login, and re-seeds the daily/
        weekly starting balance once the calendar has actually moved on
        — never on every call, or a losing day would keep resetting its
        own floor upward.
        """
        now = now or timezone.now()
        today = timezone.localdate(now)
        monday = today - timedelta(days=today.weekday())

        state, created = cls.objects.get_or_create(
            account_login=account_login,
            defaults={
                "peak_equity": equity, "daily_start_balance": balance, "daily_start_date": today,
                "weekly_start_balance": balance, "weekly_start_date": monday,
            },
        )
        if created:
            return state

        updates = {}
        if equity > state.peak_equity:
            updates["peak_equity"] = equity
        if state.daily_start_date != today:
            updates["daily_start_balance"] = balance
            updates["daily_start_date"] = today
        if state.weekly_start_date != monday:
            updates["weekly_start_balance"] = balance
            updates["weekly_start_date"] = monday
        if updates:
            updates["updated_at"] = now
            cls.objects.filter(pk=state.pk).update(**updates)
            for field, value in updates.items():
                setattr(state, field, value)
        return state


class RecoveryCode(models.Model):
    """FR-SET-02's one-time recovery code, shown once when the dashboard
    login is created during the setup wizard. Only its hash is kept —
    exactly like a password, since showing it again is never possible and
    nothing should need to.
    """

    user = models.OneToOneField(settings.AUTH_USER_MODEL, on_delete=models.CASCADE)
    code_hash = models.CharField(max_length=200)
    created_at = models.DateTimeField(auto_now_add=True)


class BrokerAccount(models.Model):
    """A saved MT5 account (FR-SET-03): nickname, number, server, terminal
    path, demo/live. Only one row may have is_active=True — that's the
    account run_bot connects to on start (FR-SET-04). The password is
    encrypted with the same Fernet key as every other secret
    (core/crypto.py, NFR-SEC-01), never stored or shown in plain text.
    """

    nickname = models.CharField(max_length=100)
    login = models.BigIntegerField()
    password_encrypted = models.TextField()
    server = models.CharField(max_length=100)
    terminal_path = models.CharField(max_length=300, blank=True)
    is_demo = models.BooleanField(default=True)
    is_active = models.BooleanField(default=False)
    created_at = models.DateTimeField(auto_now_add=True)

    # Written by run_bot after a Test connection / Set as active attempt
    # (FR-SET-03) — the dashboard can't call MT5 itself, so these are the
    # only way it learns the outcome.
    last_test_at = models.DateTimeField(null=True, blank=True)
    last_test_ok = models.BooleanField(null=True, blank=True)
    last_test_detail = models.CharField(max_length=300, blank=True)
    last_balance = models.FloatField(null=True, blank=True)
    last_currency = models.CharField(max_length=8, blank=True)
    last_leverage = models.IntegerField(null=True, blank=True)

    class Meta:
        ordering = ["nickname"]

    def __str__(self):
        return f"{self.nickname} ({self.login}@{self.server})"


class InstrumentSettings(models.Model):
    """Per-symbol trading controls for the multi-instrument addon: whether
    the bot's own automated loop considers a symbol at all, how far it's
    allowed to go (auto trade / signals only / off), and a few per-symbol
    overrides of otherwise-global settings. One row per `news.symbols.
    CANONICAL_SYMBOLS` entry — always go through `for_symbol()` rather
    than the manager directly, since it also supplies the new-symbol-safe
    defaults (USDJPY/BTCUSD start in "signals_only": never a real order,
    until someone switches them on the Instruments page).

    `mode` only restricts further than the global `trading_mode` setting,
    never loosens it: "off" skips the symbol outright, "signals_only"
    forces that regardless of the global mode, "auto" just defers to
    whatever `trading_mode` already says. This mirrors how `trading_mode`
    itself only governs `execution.pipeline.consider_new_trade`'s
    automated loop — manual Buy/Sell and "Generate signal" are untouched.
    """

    MODE_CHOICES = [
        ("auto", "Auto trade"),
        ("signals_only", "Signals only"),
        ("off", "Off"),
    ]

    # Safe defaults for a symbol that has no row yet, mirroring config.
    # DEFAULTS' own "new thing stays conservative until opted in" rule.
    _DEFAULT_MODE = {"XAUUSD": "auto", "EURUSD": "auto", "USDJPY": "signals_only", "BTCUSD": "signals_only"}
    _DEFAULT_MAX_RISK_PCT = {"BTCUSD": 1.0}

    symbol = models.CharField(max_length=10, unique=True)  # a CANONICAL_SYMBOLS entry
    enabled = models.BooleanField(default=True)
    mode = models.CharField(max_length=20, choices=MODE_CHOICES, default="auto")
    max_spread_points = models.FloatField(null=True, blank=True)  # blank = fall back to the global per-symbol default
    min_confidence_pct = models.FloatField(null=True, blank=True)  # blank = fall back to the global setting
    max_risk_pct = models.FloatField(null=True, blank=True)  # blank = use risk_max_risk_pct; never raised above it
    session_start = models.CharField(max_length=5, blank=True)  # "HH:MM" Africa/Lagos; blank = global window
    session_end = models.CharField(max_length=5, blank=True)
    news_categories = models.CharField(max_length=200, blank=True)  # CSV; blank = every category applies
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ["symbol"]

    def __str__(self):
        return f"{self.symbol} ({self.get_mode_display()})"

    @classmethod
    def for_symbol(cls, symbol: str) -> "InstrumentSettings":
        settings_row, _created = cls.objects.get_or_create(
            symbol=symbol,
            defaults={
                "mode": cls._DEFAULT_MODE.get(symbol, "signals_only"),
                "max_risk_pct": cls._DEFAULT_MAX_RISK_PCT.get(symbol),
            },
        )
        return settings_row

    def effective_max_risk_pct(self) -> float:
        from core.settings_store import get_setting

        global_cap = get_setting("risk_max_risk_pct")
        if self.max_risk_pct is None:
            return global_cap
        return min(self.max_risk_pct, global_cap)

    def effective_min_confidence_pct(self) -> float:
        """SIG-11's publish-confidence floor, per symbol — the mirror image
        of effective_max_risk_pct: a per-symbol override can only raise
        this floor (demand more confidence before publishing), never lower
        it below the global minimum.
        """
        from core.settings_store import get_setting

        global_floor = get_setting("sig_min_confidence_pct")
        if self.min_confidence_pct is None:
            return global_floor
        return max(self.min_confidence_pct, global_floor)

    def effective_max_spread_points(self, global_max_points: float | None) -> float | None:
        """FR-STRAT-07/FR-RISK-14's per-symbol spread ceiling (`global_max_points`
        is this symbol's own entry from the risk_spread_max_points setting,
        looked up by the caller since that dict is keyed by broker symbol,
        not the canonical symbol this row is keyed by). None means no cap
        at all; a per-symbol override can only tighten an existing cap,
        never loosen or invent one where the global setting has none.
        """
        if self.max_spread_points is None:
            return global_max_points
        if global_max_points is None:
            return self.max_spread_points
        return min(self.max_spread_points, global_max_points)

    def effective_session_window(self, global_start: str, global_end: str) -> tuple[str, str]:
        """FR-STRAT-01's session window, per symbol — an override can only
        narrow the global window (start no earlier, end no later), never
        widen it. Both "HH:MM" strings, same format/timezone (Africa/Lagos)
        as the global strategy_session_start/end settings.
        """
        start = max(self.session_start, global_start) if self.session_start else global_start
        end = min(self.session_end, global_end) if self.session_end else global_end
        return start, end


class NotificationEvent(models.Model):
    """FR-DASH-19: trade opened/closed, SL moved, a loss limit or the kill
    switch hit, and MT5 disconnects — written by run_bot the moment each
    happens, polled by the dashboard so it can toast/sound/desktop-notify.
    """

    KIND_CHOICES = [
        ("trade_opened", "Trade opened"), ("trade_closed", "Trade closed"),
        ("sl_moved", "Stop loss moved"), ("kill_switch", "Kill switch engaged"),
        ("daily_limit", "Daily loss limit hit"), ("weekly_limit", "Weekly loss limit hit"),
        ("disconnected", "MT5 disconnected"), ("reconnected", "MT5 reconnected"),
        ("clock_drift", "PC clock drift"),
        ("new_signal", "New signal"), ("entry_triggered", "Signal entry triggered"),
        ("tp_hit", "Signal target hit"), ("sl_hit", "Signal SL hit"),
        ("expired", "Signal expired"), ("news_exit", "News exit"),
        ("news_exit_alert", "News exit alert"),
        ("watch_fired", "Watch alert"),
    ]

    created_at = models.DateTimeField(auto_now_add=True, db_index=True)
    kind = models.CharField(max_length=20, choices=KIND_CHOICES, db_index=True)
    symbol = models.CharField(max_length=20, blank=True)
    message = models.CharField(max_length=300)

    class Meta:
        ordering = ["-created_at"]


class Command(models.Model):
    """A request from the web process for the bot engine to act on —
    manual Buy/Sell (FR-EXEC-04), Close all and Pause/Resume (FR-EXEC-05),
    testing or switching a broker account (FR-SET-03).
    Only run_bot talks to MT5 (architecture section 2), so the dashboard
    can't call it directly; it queues a Command here instead, and run_bot's
    loop picks it up, acts, and records the outcome.
    """

    ACTION_CHOICES = [
        ("buy", "Buy"), ("sell", "Sell"), ("close_all", "Close all"),
        ("pause", "Pause"), ("resume", "Resume"), ("generate_briefing", "Generate briefing"),
        ("test_account", "Test account connection"), ("switch_account", "Switch active account"),
        ("take_signal", "Take signal"), ("generate_signal", "Generate signal"),
    ]
    # "auto" (screenshot-fixes round item 10): "Generate signal" with no
    # side picked — resolved to the best side (or refused with no signal)
    # at execution time, via strategy.engine.pick_best_direction.
    DIRECTION_CHOICES = [("buy", "Buy"), ("sell", "Sell"), ("auto", "Auto (best side)")]
    STATUS_CHOICES = [("pending", "Pending"), ("done", "Done"), ("failed", "Failed")]

    created_at = models.DateTimeField(auto_now_add=True, db_index=True)
    created_by = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=models.SET_NULL)
    action = models.CharField(max_length=20, choices=ACTION_CHOICES)
    symbol = models.CharField(max_length=20, blank=True)
    # "Generate signal" (SIG Signals-page manual trigger): which way to
    # analyze, since that action has no buy/sell encoded in `action` itself.
    direction = models.CharField(max_length=4, choices=DIRECTION_CHOICES, blank=True)
    account = models.ForeignKey(BrokerAccount, null=True, blank=True, on_delete=models.CASCADE)
    # SIG-25: "Take this trade" — which signal, and whether the user already
    # clicked through the AMBER extra-confirmation step.
    signal = models.ForeignKey("signals.Signal", null=True, blank=True, on_delete=models.CASCADE)
    confirm_amber = models.BooleanField(default=False)
    # message-2 item 6: "manual_override" when a buy/sell came from the
    # always-show-signal card's AMBER "Place anyway" confirm, for the
    # win-rate-by-source tracking that's layered on top later — blank
    # (the default) for every other command, including today's plain
    # Buy/Sell dropdown.
    source = models.CharField(max_length=25, blank=True, default="")
    status = models.CharField(max_length=10, choices=STATUS_CHOICES, default="pending", db_index=True)
    result_detail = models.CharField(max_length=300, blank=True)
    processed_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        ordering = ["-created_at"]


class OrderTestRun(models.Model):
    """Message-1 item 10 ("Test order (demo only)"), message-2 amendment
    (now allowed on live too, with a serious warning): on the Broker
    page — proves the real order path (strategy SL/TP, the full risk
    engine, order_send) actually places and closes a position, rather
    than only asserting it from a test against a mocked client. Has two
    phases run_bot's loop handles a tick apart — "placed" then, ~10s
    later, "closed" — so (unlike Command) this can't be finished in one
    pass through process_pending_commands; `steps` is the full sent/
    retcode/ticket/SL-TP-seen/closed report, so a failure points
    straight at its real cause.
    """

    STATUS_CHOICES = [
        ("pending", "Pending"), ("placed", "Placed — closing soon"),
        ("closed", "Closed"), ("failed", "Failed"), ("blocked", "Blocked"),
    ]

    created_at = models.DateTimeField(auto_now_add=True, db_index=True)
    created_by = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=models.SET_NULL)
    symbol = models.CharField(max_length=20)
    status = models.CharField(max_length=10, choices=STATUS_CHOICES, default="pending", db_index=True)
    # Typed "I ACCEPT" already collected on the dashboard's own form
    # (dashboard.views.AccountsView.post) before this row was even
    # created — True only when the active account is live and the user
    # has already confirmed it's a real trade with real money.
    live_confirmed = models.BooleanField(default=False)
    steps = models.JSONField(default=list)
    ticket = models.IntegerField(null=True, blank=True)
    close_at = models.DateTimeField(null=True, blank=True)
    closed_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        ordering = ["-created_at"]


class PendingOrder(models.Model):
    """Message-1 item 6 ("limit orders"): a BUY_LIMIT/SELL_LIMIT placed
    at a chosen price instead of a market order, from the signal card's
    own "Place limit order" button — queued here the same way every
    other MT5-touching action is (the dashboard can't talk to MT5
    directly), since the broker doesn't fill it right away.

    Goes through the exact same manual-trade sizing/risk/warning path
    as "Place trade" (execution.pipeline.place_limit_order, called from
    run_bot's loop, not the dashboard) before it's sent to the broker —
    only HARD_BLOCK_FOR_MANUAL_RULES can stop it; everything else is a
    warning, recorded in `override_reason` and carried onto the
    resulting journal.Trade once it fills.

    Amendment: expires with its signal by default (`core.settings_store`'s
    "limit_order_expiry_minutes", 60 by default) — `expires_at` is sent
    to the broker too (ORDER_TIME_SPECIFIED) so MT5 cancels it even if
    run_bot is offline; run_bot's own loop
    (execution.pipeline.process_pending_orders) also cancels it past
    `expires_at` as a backup for a broker/bridge that ignores that.

    A fill is detected, not assumed from ticket continuity (MT5 doesn't
    guarantee the filled position keeps the order's own ticket) — by
    matching an untracked position (our own magic number, no existing
    Trade row yet) against this row's symbol/direction/volume/sl/tp
    once the order is no longer on the broker's pending list.
    """

    STATUS_CHOICES = [
        ("pending", "Pending"), ("cancel_requested", "Cancel requested"), ("filled", "Filled"),
        ("cancelled", "Cancelled"), ("expired", "Expired"), ("failed", "Failed"),
    ]
    DIRECTION_CHOICES = [("buy", "Buy"), ("sell", "Sell")]

    created_at = models.DateTimeField(auto_now_add=True, db_index=True)
    created_by = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=models.SET_NULL)
    symbol = models.CharField(max_length=20)
    direction = models.CharField(max_length=4, choices=DIRECTION_CHOICES)
    volume = models.FloatField()
    limit_price = models.FloatField()
    sl = models.FloatField()
    tp = models.FloatField()
    status = models.CharField(max_length=20, choices=STATUS_CHOICES, default="pending", db_index=True)
    expires_at = models.DateTimeField(db_index=True)
    # Same meaning as journal.Trade's own fields of the same name — set
    # once this fills (see process_pending_orders), before this row's
    # values are copied onto the real Trade row.
    source = models.CharField(max_length=25, blank=True, default="")
    override_reason = models.TextField(blank=True, default="")
    # The broker's pending-order ticket, set once run_bot actually sends
    # it — None while still only queued here. The ticket the resulting
    # *position* gets on a fill is not assumed to be the same number
    # (see the class docstring) and isn't stored on this row at all;
    # it lives on the journal.Trade created for it.
    ticket = models.IntegerField(null=True, blank=True)
    result_detail = models.CharField(max_length=300, blank=True)
    processed_at = models.DateTimeField(null=True, blank=True)
    # Never-overwrite-signals feature, point 2: the signals.Signal row
    # created for this order at queue time (dashboard.views._create_
    # pending_order_from_post) — lets Generate/Refresh's cancel-or-keep
    # prompt find it, and lets a real fill (execution.pipeline.
    # _resolve_pending_limit_orders) link the resulting Trade onto it.
    # Null for an order queued before this feature existed.
    signal = models.ForeignKey(
        "signals.Signal", null=True, blank=True, on_delete=models.SET_NULL, related_name="pending_orders",
    )

    class Meta:
        ordering = ["-created_at"]
