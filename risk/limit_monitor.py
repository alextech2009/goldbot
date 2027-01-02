"""FR-RISK-09's missing event side, found while wiring up FR-DASH-19's
"limit hit" notification: risk/engine.py's checks only ever read the
drawdown/daily-loss/weekly-loss conditions live, against one proposed
trade — nothing turned "the floor was breached" into a persisted,
acted-on event. is_drawdown_kill_switch_triggered()'s own docstring says
as much ("so the Phase 4 execution loop can decide when to actually
engage the kill switch... this module only ever reads
ctx.kill_switch_locked, it never flips it"), but no caller ever did. This
module is that caller, run periodically by run_bot: it closes every
position and persists the lock the moment drawdown trips it, and notifies
once (not every cycle) when a daily or weekly loss limit is first hit.
"""

from datetime import timedelta

from django.utils import timezone

from core.models import AccountRiskState, NotificationEvent
from core.notifications import notify
from core.settings_store import get_setting
from execution.controls import close_all
from journal.stats import get_or_create_daily_stats
from mt5.mock_client import MockMT5Client
from risk.engine import (
    RiskContext,
    is_daily_loss_limit_triggered,
    is_drawdown_kill_switch_triggered,
    is_weekly_loss_limit_triggered,
)


def _build_minimal_context(mt5_client, *, now) -> RiskContext:
    """Only the account-level fields these three checks read are real;
    the rest are trade-specific and irrelevant here, so they're filled
    with harmless placeholders (same convention risk/tests/test_engine.py
    uses for a context built around one rule).
    """
    account = mt5_client.account_info()
    # Screenshot-fixes round item 1: same per-account risk state the
    # other two context builders use.
    risk_state = AccountRiskState.sync(account.login, balance=account.balance, equity=account.equity, now=now)
    # Kept purely for the data-purge mock/real record (FR-SET purge item
    # 1) — its own starting-balance value no longer feeds any risk check,
    # AccountRiskState above does that now, per-account.
    get_or_create_daily_stats(account.balance, is_mock=type(mt5_client) is MockMT5Client)

    return RiskContext(
        now=now, balance=account.balance, equity=account.equity, peak_equity=risk_state.peak_equity,
        margin_used=account.margin, margin_free=account.margin_free, required_margin=0.0,
        point=0.0, tick_value=0.0, trade_stops_level_points=0, spread_points=0.0, atr14=0.0,
        today_start_balance=risk_state.daily_start_balance,
        week_start_balance=risk_state.weekly_start_balance,
        kill_switch_locked=risk_state.kill_switch_locked,
        settings={
            "drawdown_pct": get_setting("risk_drawdown_pct"),
            "daily_loss_pct": get_setting("risk_daily_loss_pct"),
            "weekly_loss_pct": get_setting("risk_weekly_loss_pct"),
        },
    )


def _already_notified_since(kind: str, since) -> bool:
    return NotificationEvent.objects.filter(kind=kind, created_at__gte=since).exists()


def _start_of_today(now) -> timezone.datetime:
    return timezone.localtime(now).replace(hour=0, minute=0, second=0, microsecond=0)


def _start_of_this_week(now) -> timezone.datetime:
    today = _start_of_today(now)
    return today - timedelta(days=today.weekday())


def check_and_engage_limits(mt5_client, *, now=None) -> None:
    now = now or timezone.now()
    ctx = _build_minimal_context(mt5_client, now=now)

    if not ctx.kill_switch_locked and is_drawdown_kill_switch_triggered(ctx):
        close_all(mt5_client)
        account_login = mt5_client.account_info().login
        AccountRiskState.objects.filter(account_login=account_login).update(
            kill_switch_locked=True, kill_switch_locked_at=now, updated_at=now,
        )
        notify(
            "kill_switch",
            "Drawdown kill switch engaged — every position was closed. "
            "Reset it manually on the Settings page to resume trading.",
        )

    if is_daily_loss_limit_triggered(ctx) and not _already_notified_since("daily_limit", _start_of_today(now)):
        notify("daily_limit", "Today's loss limit has been reached — the bot won't open new trades until tomorrow.")

    if is_weekly_loss_limit_triggered(ctx) and not _already_notified_since("weekly_limit", _start_of_this_week(now)):
        notify("weekly_limit", "This week's loss limit has been reached — the bot won't open new trades until next week.")
