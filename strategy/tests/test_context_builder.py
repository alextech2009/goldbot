import pytest

from core.settings_store import set_setting
from marketdata.models import CandleBar
from mt5.mock_client import MockMT5Client
from strategy.context_builder import build_context, momentum_threshold_preview

pytestmark = pytest.mark.django_db


def connected_client():
    client = MockMT5Client()
    client.connect(login=1, password="x", server="demo")
    return client


def seed_candles(symbol, timeframe, count):
    base_time = 1_700_000_000
    seconds = {"M5": 300, "M15": 900, "H1": 3600}[timeframe]
    rows = [
        CandleBar(
            symbol=symbol, timeframe=timeframe, time=base_time + i * seconds,
            open=2650.0 + i, high=2651.0 + i, low=2649.0 + i, close=2650.5 + i, volume=10,
        )
        for i in range(count)
    ]
    CandleBar.objects.bulk_create(rows)


def test_build_context_populates_tick_and_spread():
    client = connected_client()
    ctx = build_context(client, "XAUUSDm")
    client.symbol_info_tick("XAUUSDm")
    assert ctx.bid <= ctx.ask
    assert ctx.point == 0.01
    assert ctx.spread_points == pytest.approx((ctx.ask - ctx.bid) / 0.01, abs=1)


def test_build_context_raises_for_unknown_symbol():
    client = connected_client()
    with pytest.raises(ValueError):
        build_context(client, "NOPE")


def test_build_context_loads_candles_per_timeframe():
    client = connected_client()
    seed_candles("XAUUSDm", "H1", 30)
    seed_candles("XAUUSDm", "M15", 40)
    seed_candles("XAUUSDm", "M5", 5)
    ctx = build_context(client, "XAUUSDm")
    assert len(ctx.h1_candles) == 30
    assert len(ctx.m15_candles) == 40
    assert len(ctx.m5_candles) == 5
    # oldest first
    assert ctx.h1_candles[0].time < ctx.h1_candles[-1].time


def test_build_context_defaults_news_fields_to_inactive():
    client = connected_client()
    ctx = build_context(client, "XAUUSDm")
    assert ctx.news_blackout_active is False
    assert ctx.news_bias is None
    assert ctx.news_confidence_pct is None


def test_build_context_passes_through_news_overrides():
    client = connected_client()
    ctx = build_context(client, "XAUUSDm", news_blackout_active=True, news_bias="buy", news_confidence_pct=80.0)
    assert ctx.news_blackout_active is True
    assert ctx.news_bias == "buy"
    assert ctx.news_confidence_pct == 80.0


def test_build_context_reuses_risk_spread_limits():
    client = connected_client()
    ctx = build_context(client, "XAUUSDm")
    assert ctx.settings["spread_max_points"] == {"XAUUSDm": 50, "EURUSDm": 20}


def test_build_context_settings_has_every_expected_key():
    client = connected_client()
    ctx = build_context(client, "XAUUSDm")
    for key in ("session_start", "adx_min", "pullback_atr_mult", "sl_min_atr_mult", "tp_reward_mult"):
        assert key in ctx.settings


# --- PA-09..11: the price-action summary and Python-only mode -------------

def test_build_context_has_no_pa_without_a_stored_snapshot():
    client = connected_client()
    ctx = build_context(client, "XAUUSDm")
    assert ctx.pa is None
    assert ctx.python_only is False


def test_build_context_loads_a_fresh_snapshot():
    from django.utils import timezone

    from priceaction.models import PriceActionSnapshot

    PriceActionSnapshot.objects.create(symbol="XAUUSDm", computed_at=timezone.now(), summary={"day": {"available": False}})
    client = connected_client()
    ctx = build_context(client, "XAUUSDm")
    assert ctx.pa == {"day": {"available": False}}


def test_build_context_ignores_a_stale_snapshot():
    from datetime import timedelta

    from django.utils import timezone

    from priceaction.models import PriceActionSnapshot

    stale = timezone.now() - timedelta(hours=1)
    PriceActionSnapshot.objects.create(symbol="XAUUSDm", computed_at=stale, summary={"day": {"available": True}})
    client = connected_client()
    ctx = build_context(client, "XAUUSDm")
    assert ctx.pa is None


def test_build_context_python_only_blanks_the_news_and_ai_inputs():
    from core.settings_store import set_setting

    set_setting("strategy_python_only", True)
    client = connected_client()
    ctx = build_context(
        client, "XAUUSDm", news_bias="buy", news_confidence_pct=90.0,
        ai_suggested_sl=2600.0, ai_suggested_tp=2700.0,
    )
    assert ctx.python_only is True
    assert ctx.news_bias is None
    assert ctx.news_confidence_pct is None
    assert ctx.ai_suggested_sl is None
    assert ctx.ai_suggested_tp is None


def test_momentum_threshold_preview_returns_atr_and_price_units():
    seed_candles("XAUUSDm", "M5", 20)
    set_setting("strategy_recent_momentum_atr_mult", 1.5)
    info = momentum_threshold_preview("XAUUSDm")
    assert info["symbol"] == "XAUUSDm"
    assert info["atr_m5"] > 0
    assert info["mult"] == 1.5
    assert info["threshold_price"] == pytest.approx(info["atr_m5"] * 1.5)


def test_momentum_threshold_preview_none_without_enough_m5_history():
    seed_candles("XAUUSDm", "M5", 5)
    assert momentum_threshold_preview("XAUUSDm") is None
