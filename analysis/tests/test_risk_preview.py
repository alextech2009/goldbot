import pytest
from django.utils import timezone

from analysis.risk_preview import build_cached_risk_context, preview_risk_check
from core.models import AccountSnapshot, Tick
from marketdata.models import CandleBar, SymbolSpec


def _seed_cache(balance=1000.0, leverage=100):
    AccountSnapshot.objects.update_or_create(
        pk=1, defaults={
            "balance": balance, "equity": balance, "currency": "USD", "peak_equity": balance,
            "margin_used": 0.0, "margin_free": balance, "margin_level_pct": 0.0, "leverage": leverage,
        },
    )
    SymbolSpec.objects.update_or_create(
        symbol="XAUUSDm", defaults={
            "point": 0.01, "contract_size": 100.0, "tick_value": 1.0, "trade_stops_level": 50,
            "volume_min": 0.01, "volume_max": 100.0, "volume_step": 0.01,
        },
    )
    Tick.objects.create(symbol="XAUUSDm", bid=2650.0, ask=2650.3)
    now = timezone.now()
    for i in range(20):
        CandleBar.objects.create(
            symbol="XAUUSDm", timeframe="M15", time=int(now.timestamp()) - (20 - i) * 900,
            open=2640 + i, high=2641 + i, low=2639 + i, close=2640 + i,
        )


@pytest.mark.django_db
def test_returns_none_without_enough_cached_data():
    assert build_cached_risk_context("XAUUSDm", "buy", 0.1) is None


@pytest.mark.django_db
def test_builds_a_context_once_cache_is_populated():
    _seed_cache()
    ctx = build_cached_risk_context("XAUUSDm", "buy", 0.1)
    assert ctx is not None
    assert ctx.balance == 1000.0
    assert ctx.point == 0.01
    assert ctx.required_margin == pytest.approx((0.1 * 100.0 * 2650.3) / 100)


@pytest.mark.django_db
def test_preview_risk_check_runs_the_real_engine():
    _seed_cache()
    result = preview_risk_check(
        "XAUUSDm", "buy", 0.01, entry_price=2650.3, sl_price=2600.0, tp_price=2750.0,
    )
    assert result is not None
    assert any(check.rule_id == "FR-RISK-01" for check in result.checks)


@pytest.mark.django_db
def test_preview_risk_check_returns_none_without_cache():
    result = preview_risk_check("XAUUSDm", "buy", 0.01, entry_price=2650.3, sl_price=2600.0, tp_price=2750.0)
    assert result is None
