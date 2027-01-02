import pytest
from django.utils import timezone

from analysis.risk_preview import build_cached_risk_context, preview_risk_check
from core.models import AccountSnapshot, InstrumentSettings, Tick
from core.settings_store import set_setting
from journal.models import DailyStats, Trade
from marketdata.models import CandleBar, SymbolSpec


def _seed_cache(balance=1000.0, leverage=100, is_mock=False):
    AccountSnapshot.objects.update_or_create(
        pk=1, defaults={
            "balance": balance, "equity": balance, "currency": "USD", "peak_equity": balance,
            "margin_used": 0.0, "margin_free": balance, "margin_level_pct": 0.0, "leverage": leverage,
            "is_mock": is_mock,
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
def test_daily_stats_row_is_tagged_mock_when_the_account_snapshot_is_mock():
    _seed_cache(is_mock=True)
    build_cached_risk_context("XAUUSDm", "buy", 0.1)
    assert DailyStats.objects.get().source == "mock"


@pytest.mark.django_db
def test_daily_stats_row_is_not_tagged_mock_for_a_real_account_snapshot():
    _seed_cache(is_mock=False)
    build_cached_risk_context("XAUUSDm", "buy", 0.1)
    assert DailyStats.objects.get().source == ""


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


@pytest.mark.django_db
def test_risk_context_narrows_max_risk_pct_with_an_instrument_override():
    _seed_cache(balance=1000.0)
    set_setting("risk_max_risk_pct", 2.0)
    instrument = InstrumentSettings.for_symbol("XAUUSD")
    instrument.max_risk_pct = 1.0
    instrument.save()

    ctx = build_cached_risk_context("XAUUSDm", "buy", 0.1)

    assert ctx.settings["max_risk_pct"] == 1.0


@pytest.mark.django_db
def test_preview_risk_check_reflects_the_narrower_instrument_risk_cap():
    """Proves the Trade page's own risk preview — not just a raw
    RiskContext — actually changes when an instrument override tightens
    max_risk_pct: a $15 risk passes the global 2%-of-$1000 budget but
    fails the preview once the per-symbol cap narrows it to 1%.
    """
    _seed_cache(balance=1000.0)
    set_setting("risk_max_risk_pct", 2.0)
    set_setting("risk_max_risk_abs_usd", 1000.0)
    # point 0.01, tick_value 1.0 -> 150 points * 1.0 * 0.1 lots = $15 risk
    result = preview_risk_check("XAUUSDm", "buy", 0.1, entry_price=2650.3, sl_price=2648.8, tp_price=2750.0)
    assert next(c for c in result.checks if c.rule_id == "FR-RISK-03").passed is True

    instrument = InstrumentSettings.for_symbol("XAUUSD")
    instrument.max_risk_pct = 1.0
    instrument.save()
    narrowed_result = preview_risk_check("XAUUSDm", "buy", 0.1, entry_price=2650.3, sl_price=2648.8, tp_price=2750.0)

    assert next(c for c in narrowed_result.checks if c.rule_id == "FR-RISK-03").passed is False


@pytest.mark.django_db
def test_risk_context_narrows_spread_cap_with_an_instrument_override():
    _seed_cache(balance=1000.0)
    instrument = InstrumentSettings.for_symbol("XAUUSD")
    instrument.max_spread_points = 20
    instrument.save()

    ctx = build_cached_risk_context("XAUUSDm", "buy", 0.1)

    assert ctx.settings["spread_max_points"]["XAUUSDm"] == 20


@pytest.mark.django_db
def test_build_cached_risk_context_computes_each_open_trades_risk_usd():
    _seed_cache()
    Trade.objects.create(
        ticket=1, symbol="XAUUSDm", direction="buy", volume=0.1,
        open_price=2640.0, sl=2630.0, tp=2660.0, initial_sl_distance=10.0,
        opened_at=timezone.now(), is_demo=True,
    )
    ctx = build_cached_risk_context("XAUUSDm", "buy", 0.1)
    assert ctx.open_positions[0].risk_usd == pytest.approx(100.0)  # (2640-2630)/0.01 * 1.0 * 0.1


@pytest.mark.django_db
def test_build_cached_risk_context_flags_btc_as_24_7():
    SymbolSpec.objects.update_or_create(
        symbol="BTCUSDm", defaults={
            "point": 0.01, "contract_size": 1.0, "tick_value": 1.0, "trade_stops_level": 500,
            "volume_min": 0.01, "volume_max": 10.0, "volume_step": 0.01,
        },
    )
    AccountSnapshot.objects.update_or_create(
        pk=1, defaults={
            "balance": 1000.0, "equity": 1000.0, "currency": "USD", "peak_equity": 1000.0,
            "margin_used": 0.0, "margin_free": 1000.0, "margin_level_pct": 0.0, "leverage": 100,
        },
    )
    Tick.objects.create(symbol="BTCUSDm", bid=45000.0, ask=45005.0)
    ctx = build_cached_risk_context("BTCUSDm", "buy", 0.1)
    assert ctx.is_24_7 is True
