import pytest
from django.utils import timezone

from analysis.open_trade_risk import assess_open_trade
from core.models import AccountSnapshot, Tick
from journal.models import Trade
from marketdata.models import CandleBar, SymbolSpec


def _seed_cache(bid=2650.0, ask=2650.3):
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
    Tick.objects.create(symbol="XAUUSDm", bid=bid, ask=ask)
    now = timezone.now()
    for i in range(20):
        CandleBar.objects.create(
            symbol="XAUUSDm", timeframe="M15", time=int(now.timestamp()) - (20 - i) * 900,
            open=2640 + i, high=2641 + i, low=2639 + i, close=2640 + i,
        )


def _open_trade(**overrides):
    defaults = {
        "symbol": "XAUUSDm", "direction": "buy", "volume": 0.1, "open_price": 2650.3,
        "sl": 2640.0, "tp": 2670.0, "initial_sl_distance": 10.3, "opened_at": timezone.now(),
    }
    defaults.update(overrides)
    return Trade.objects.create(**defaults)


@pytest.mark.django_db
def test_unavailable_without_a_stop_loss():
    trade = _open_trade(sl=None)
    result = assess_open_trade(trade)
    assert result.available is False


@pytest.mark.django_db
def test_unavailable_without_cached_market_data():
    trade = _open_trade()
    result = assess_open_trade(trade)
    assert result.available is False


@pytest.mark.django_db
def test_available_once_cache_is_populated_and_level_is_one_of_three():
    _seed_cache()
    trade = _open_trade()
    result = assess_open_trade(trade)
    assert result.available is True
    assert result.level in ("normal", "fair", "risky")
    assert result.impact.available is True


@pytest.mark.django_db
def test_price_near_the_stop_is_escalated_to_risky():
    # Price has dropped to within a hair of the stop loss on a buy trade.
    _seed_cache(bid=2640.5, ask=2640.8)
    trade = _open_trade()
    result = assess_open_trade(trade)
    assert result.available is True
    assert result.level == "risky"
    assert result.r_now < -0.5


@pytest.mark.django_db
def test_price_well_in_profit_is_never_worse_than_fair():
    _seed_cache(bid=2665.0, ask=2665.3)
    trade = _open_trade()
    result = assess_open_trade(trade)
    assert result.available is True
    assert result.level in ("normal", "fair")
    assert result.r_now > 0.5
