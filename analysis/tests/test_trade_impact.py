import pytest
from django.utils import timezone

from analysis.trade_impact import analyze_trade
from core.models import AccountSnapshot, Tick
from marketdata.models import CandleBar, SymbolSpec


def _seed_cache():
    AccountSnapshot.objects.update_or_create(
        pk=1, defaults={
            "balance": 1000.0, "equity": 1000.0, "currency": "USD", "peak_equity": 1000.0,
            "margin_used": 0.0, "margin_free": 1000.0, "margin_level_pct": 0.0, "leverage": 100,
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
def test_unavailable_without_cached_data():
    result = analyze_trade(
        symbol="XAUUSDm", direction="buy", entry_price=2650.3, sl_price=2640.0,
        tp_price=2670.0, volume=0.1,
    )
    assert result.available is False


@pytest.mark.django_db
def test_full_analysis_once_cache_is_populated():
    _seed_cache()
    result = analyze_trade(
        symbol="XAUUSDm", direction="buy", entry_price=2650.3, sl_price=2640.0,
        tp_price=2670.0, volume=0.1,
    )
    assert result.available is True
    assert result.money["loss_at_sl_usd"] == pytest.approx(103.0, rel=0.01)
    assert result.distance["sl_distance_price"] == pytest.approx(10.3, rel=0.01)
    assert result.verdict in ("GREEN", "AMBER", "RED")
    assert result.risk_checks  # cache was populated, so the real engine ran
    assert result.human["available"] is False  # no TradePlan seeded


@pytest.mark.django_db
def test_unknown_symbol_is_unavailable():
    _seed_cache()
    result = analyze_trade(
        symbol="NOTREAL", direction="buy", entry_price=100.0, sl_price=99.0,
        tp_price=102.0, volume=0.1,
    )
    assert result.available is False
