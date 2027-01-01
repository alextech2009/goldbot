from datetime import timedelta

import pytest
from django.utils import timezone

from journal.models import DailyStats
from signals.combined_risk import (
    COMBINED_RISK_AMBER_REASON,
    active_signal_count,
    apply_combined_risk_check,
    combined_active_risk_usd,
    combined_risk_limit_usd,
    has_conflicting_active_signal,
    signals_published_today_count,
)
from signals.models import Signal

pytestmark = pytest.mark.django_db


def make_signal(symbol="EURUSDm", direction="buy", status="active", money=None, **overrides):
    defaults = {
        "symbol": symbol, "direction": direction, "entry_price": 1.0, "sl_price": 0.99,
        "risk_status": "GREEN", "risk_reason": "", "status": status, "suggested_volume": 0.01,
        "expires_at": timezone.now() + timedelta(minutes=60), "mode": "signals_only",
        "money": money or {},
    }
    defaults.update(overrides)
    return Signal.objects.create(**defaults)


def test_active_signal_count_counts_only_active_status():
    make_signal(status="active")
    make_signal(status="active")
    make_signal(status="rejected")
    make_signal(status="expired")
    assert active_signal_count() == 2


def test_signals_published_today_count_excludes_other_days():
    now = timezone.now()
    make_signal()
    yesterday = make_signal()
    Signal.objects.filter(pk=yesterday.pk).update(created_at=now - timedelta(days=1))
    assert signals_published_today_count(now=now) == 1


def test_has_conflicting_active_signal_blocks_same_direction():
    make_signal(symbol="EURUSDm", direction="buy", status="active")
    assert has_conflicting_active_signal("EURUSDm", "buy") is not None


def test_has_conflicting_active_signal_blocks_opposite_direction_as_hedging():
    make_signal(symbol="EURUSDm", direction="buy", status="active")
    reason = has_conflicting_active_signal("EURUSDm", "sell")
    assert reason is not None
    assert "hedging" in reason.lower()


def test_has_conflicting_active_signal_ignores_non_active_status():
    make_signal(symbol="EURUSDm", direction="buy", status="rejected")
    assert has_conflicting_active_signal("EURUSDm", "buy") is None


def test_has_conflicting_active_signal_ignores_other_symbols():
    make_signal(symbol="EURUSDm", direction="buy", status="active")
    assert has_conflicting_active_signal("XAUUSDm", "sell") is None


def test_combined_active_risk_usd_sums_only_active_signals_money_field():
    make_signal(status="active", money={"loss_at_sl_usd": 10.0})
    make_signal(status="active", money={"loss_at_sl_usd": 5.0})
    make_signal(status="rejected", money={"loss_at_sl_usd": 100.0})
    make_signal(status="active", money={})  # missing key defaults to 0
    assert combined_active_risk_usd() == 15.0


def test_combined_risk_limit_is_the_smaller_of_multiple_and_daily_room():
    DailyStats.objects.create(date=timezone.localdate(), starting_balance=1000.0)
    settings = {"sig_combined_risk_mult": 2.0, "daily_loss_pct": 5.0}
    # per_trade_budget_usd=20 -> mult limit=40; daily_room = equity - floor
    # = 1000 - (1000 * 0.95) = 50. The smaller of the two wins.
    limit = combined_risk_limit_usd(balance=1000.0, equity=1000.0, per_trade_budget_usd=20.0, settings=settings)
    assert limit == 40.0


def test_combined_risk_limit_is_capped_by_daily_room_when_that_is_smaller():
    DailyStats.objects.create(date=timezone.localdate(), starting_balance=1000.0)
    settings = {"sig_combined_risk_mult": 2.0, "daily_loss_pct": 5.0}
    # Equity already down near the floor leaves very little daily room.
    limit = combined_risk_limit_usd(balance=1000.0, equity=955.0, per_trade_budget_usd=20.0, settings=settings)
    assert limit == 5.0


def test_apply_combined_risk_check_never_touches_an_existing_red_verdict():
    verdict, reason = apply_combined_risk_check(
        "RED", "Fails a risk rule.", 1_000_000.0,
        balance=1000.0, equity=1000.0, per_trade_budget_usd=20.0,
        settings={"sig_combined_risk_mult": 0.0, "daily_loss_pct": 5.0},
    )
    assert verdict == "RED"
    assert reason == "Fails a risk rule."


def test_apply_combined_risk_check_softens_a_clean_verdict_when_over_the_limit():
    verdict, reason = apply_combined_risk_check(
        "GREEN", "All clear.", 50.0,
        balance=1000.0, equity=1000.0, per_trade_budget_usd=20.0,
        settings={"sig_combined_risk_mult": 2.0, "daily_loss_pct": 5.0},
    )
    assert verdict == "AMBER"
    assert reason == COMBINED_RISK_AMBER_REASON


def test_apply_combined_risk_check_leaves_a_clean_verdict_alone_when_under_the_limit():
    verdict, reason = apply_combined_risk_check(
        "GREEN", "All clear.", 5.0,
        balance=1000.0, equity=1000.0, per_trade_budget_usd=20.0,
        settings={"sig_combined_risk_mult": 2.0, "daily_loss_pct": 5.0},
    )
    assert verdict == "GREEN"
    assert reason == "All clear."


def test_apply_combined_risk_check_counts_existing_active_signals():
    make_signal(status="active", money={"loss_at_sl_usd": 35.0})
    # Existing active risk (35) + this new signal's own risk (10) = 45,
    # which exceeds a 40 limit even though the new signal alone would not.
    verdict, reason = apply_combined_risk_check(
        "GREEN", "All clear.", 10.0,
        balance=1000.0, equity=1000.0, per_trade_budget_usd=20.0,
        settings={"sig_combined_risk_mult": 2.0, "daily_loss_pct": 5.0},
    )
    assert verdict == "AMBER"
    assert reason == COMBINED_RISK_AMBER_REASON

