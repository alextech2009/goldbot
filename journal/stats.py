"""Query helpers over Trade/DailyStats, used by the risk engine's context
builder. Daily/weekly loss limits (FR-RISK-07/08) compare current equity
against a recorded starting balance rather than summing trade P/L, so a
losing open position counts against the limit too, not just closed ones.
"""

from datetime import timedelta

from django.utils import timezone

from journal.models import DailyStats, Trade


def get_or_create_daily_stats(current_balance, today=None, *, is_mock=False):
    today = today or timezone.localdate()
    stats, _ = DailyStats.objects.get_or_create(
        date=today, defaults={"starting_balance": current_balance, "source": "mock" if is_mock else ""},
    )
    return stats


def week_start_balance(current_balance, today=None):
    today = today or timezone.localdate()
    monday = today - timedelta(days=today.weekday())
    stats = DailyStats.objects.filter(date=monday).first()
    if stats:
        return stats.starting_balance
    # Monday hasn't been recorded yet (e.g. the bot's first run was
    # mid-week) — the earliest day we do have this week is the best
    # baseline available.
    earliest = DailyStats.objects.filter(date__gte=monday, date__lte=today).order_by("date").first()
    return earliest.starting_balance if earliest else current_balance


def trades_opened_today_count(today=None, account_login=None):
    today = today or timezone.localdate()
    qs = Trade.objects.filter(opened_at__date=today)
    if account_login is not None:
        qs = qs.filter(account_login=account_login)
    return qs.count()


def consecutive_losses(account_login=None):
    """Screenshot-fixes round item 1: scoped to one MT5 account when
    given one — a losing streak on an old account no longer pauses a
    freshly connected one that's never lost a trade. `account_login`
    stays optional (unscoped = every account) since older Trade rows,
    written before this field existed, have it as None.
    """
    qs = Trade.objects.filter(closed_at__isnull=False)
    if account_login is not None:
        qs = qs.filter(account_login=account_login)
    count = 0
    for trade in qs.order_by("-closed_at"):
        if trade.is_loss:
            count += 1
        else:
            break
    return count


def last_loss_at(symbol=None, account_login=None):
    qs = Trade.objects.filter(closed_at__isnull=False, pnl__lt=0)
    if account_login is not None:
        qs = qs.filter(account_login=account_login)
    if symbol:
        qs = qs.filter(symbol=symbol)
    trade = qs.order_by("-closed_at").first()
    return trade.closed_at if trade else None


def last_closed_trade(symbol):
    return Trade.objects.filter(symbol=symbol, closed_at__isnull=False).order_by("-closed_at").first()


def demo_trades_completed_count():
    return Trade.objects.filter(is_demo=True, closed_at__isnull=False).count()
