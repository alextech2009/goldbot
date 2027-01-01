"""SIG-13/14/15: several signals at once. Duplicate/hedging prevention and
the cap on active/daily signals happen before sizing even runs (cheap,
no point pricing a signal that'll be blocked anyway); the combined-risk
check runs after, once the new signal's own $ risk is known, and can only
ever soften a verdict to AMBER — it never overrides an individual RED.
"""

from django.utils import timezone

from journal.stats import get_or_create_daily_stats
from risk import constants
from signals.models import Signal

COMBINED_RISK_AMBER_REASON = "Would exceed combined risk: take only if you skip another."


def active_signal_count() -> int:
    return Signal.objects.filter(status="active").count()


def signals_published_today_count(now=None) -> int:
    now = now or timezone.now()
    return Signal.objects.filter(created_at__date=timezone.localtime(now).date()).count()


def has_conflicting_active_signal(symbol: str, direction: str) -> str | None:
    """SIG-14: never two active signals for the same symbol+direction, and
    never an active signal in the opposite direction on the same symbol
    (no hedging). Returns a reason string if blocked, else None.
    """
    active = list(Signal.objects.filter(symbol=symbol, status="active"))
    if any(s.direction == direction for s in active):
        return f"An active {direction} signal already exists for {symbol}."
    if any(s.direction != direction for s in active):
        return f"An active opposite-direction signal already exists for {symbol} — no hedging."
    return None


def combined_active_risk_usd() -> float:
    return sum((s.money or {}).get("loss_at_sl_usd", 0.0) for s in Signal.objects.filter(status="active"))


def combined_risk_limit_usd(*, balance: float, equity: float, per_trade_budget_usd: float, settings: dict) -> float:
    """SIG-15: the smaller of a multiple of the per-trade budget and
    whatever's left before today's daily loss limit — mirrors
    risk.engine.check_risk_07_daily_loss_limit's own floor formula, so
    this never claims more room than the real risk engine would allow.
    """
    combined_mult = settings.get("sig_combined_risk_mult", 2.0)
    limit = per_trade_budget_usd * combined_mult

    pct = min(settings.get("daily_loss_pct", constants.HARD_CEILING_DAILY_LOSS_PCT), constants.HARD_CEILING_DAILY_LOSS_PCT)
    daily_stats = get_or_create_daily_stats(balance)
    floor = daily_stats.starting_balance * (1 - pct / 100)
    daily_room = max(equity - floor, 0.0)

    return min(limit, daily_room)


def apply_combined_risk_check(verdict: str, verdict_reason: str, new_risk_usd: float, *,
                               balance: float, equity: float, per_trade_budget_usd: float, settings: dict):
    """Never touches an already-RED verdict — the combined-risk rule is
    about softening an otherwise-clean signal to AMBER, not a second
    rejection path.
    """
    if verdict == "RED":
        return verdict, verdict_reason
    combined = combined_active_risk_usd() + new_risk_usd
    limit = combined_risk_limit_usd(
        balance=balance, equity=equity, per_trade_budget_usd=per_trade_budget_usd, settings=settings,
    )
    if combined > limit:
        return "AMBER", COMBINED_RISK_AMBER_REASON
    return verdict, verdict_reason
