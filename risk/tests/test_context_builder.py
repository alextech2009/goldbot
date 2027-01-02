from datetime import timedelta

import pytest
from django.utils import timezone

from core.models import AccountRiskState, InstrumentSettings
from core.settings_store import set_setting
from journal.models import DailyStats, Trade
from marketdata.indicators import atr
from marketdata.models import CandleBar
from mt5.mock_client import MockMT5Client
from risk import engine
from risk.context_builder import build_context
from risk.engine import TradeRequest

pytestmark = pytest.mark.django_db


def connected_client():
    client = MockMT5Client()
    client.connect(login=1, password="x", server="demo")
    return client


class BiggerBalanceClient(MockMT5Client):
    """Mirrors execution.tests.test_pipeline's subclass of the same name —
    the production mock's ~$33 demo balance makes round-number risk
    budgets awkward to test against.
    """

    def account_info(self):
        info = super().account_info()
        delta = 1000.0 - info.balance
        info.balance += delta
        info.equity += delta
        info.margin_free += delta
        return info


def connected_bigger_balance_client():
    client = BiggerBalanceClient()
    client.connect(login=1, password="x", server="demo")
    return client


def seed_candles(symbol="XAUUSDm", timeframe="M15", count=20):
    base_time = 1_700_000_000
    rows = []
    for i in range(count):
        price = 2650.0 + i * 0.5
        rows.append(
            CandleBar(
                symbol=symbol, timeframe=timeframe, time=base_time + i * 900,
                open=price, high=price + 1.0, low=price - 1.0, close=price + 0.2, volume=50,
            )
        )
    CandleBar.objects.bulk_create(rows)
    return rows


def test_build_context_populates_account_and_symbol_fields():
    client = connected_client()
    seed_candles()
    ctx = build_context(client, "XAUUSDm", "buy", 0.1, 2650.0)
    account = client.account_info()
    assert ctx.balance == account.balance
    assert ctx.equity == account.equity
    assert ctx.margin_used == account.margin
    assert ctx.margin_free == account.margin_free
    assert ctx.point == 0.01
    assert ctx.tick_value == 1.0
    assert ctx.trade_stops_level_points == 50


def test_build_context_tags_the_daily_stats_row_as_mock():
    client = connected_client()
    seed_candles()
    build_context(client, "XAUUSDm", "buy", 0.1, 2650.0)
    assert DailyStats.objects.get().source == "mock"


def test_build_context_raises_for_unknown_symbol():
    client = connected_client()
    with pytest.raises(ValueError):
        build_context(client, "NOPE", "buy", 0.1, 1.0)


def test_build_context_flags_btc_as_24_7():
    client = connected_client()
    seed_candles(symbol="BTCUSDm")
    ctx = build_context(client, "BTCUSDm", "buy", 0.1, 45000.0)
    assert ctx.is_24_7 is True


def test_build_context_does_not_flag_forex_as_24_7():
    client = connected_client()
    seed_candles()
    ctx = build_context(client, "XAUUSDm", "buy", 0.1, 2650.0)
    assert ctx.is_24_7 is False


def test_build_context_computes_atr_from_candlebar_rows():
    client = connected_client()
    rows = seed_candles()
    ctx = build_context(client, "XAUUSDm", "buy", 0.1, 2650.0)
    expected = atr(rows, period=14)
    assert ctx.atr14 == pytest.approx(expected)


def test_build_context_atr_is_zero_with_no_candle_history():
    client = connected_client()
    ctx = build_context(client, "XAUUSDm", "buy", 0.1, 2650.0)
    assert ctx.atr14 == 0.0


def test_build_context_includes_open_positions():
    client = connected_client()
    client.open_position("XAUUSDm", "buy", 0.1, 2640.0, sl=2630.0, tp=2660.0)
    ctx = build_context(client, "XAUUSDm", "sell", 0.1, 2650.0)
    assert len(ctx.open_positions) == 1
    assert ctx.open_positions[0].symbol == "XAUUSDm"
    assert ctx.open_positions[0].direction == "buy"


def test_build_context_computes_each_open_positions_risk_usd():
    client = connected_client()
    client.open_position("XAUUSDm", "buy", 0.1, 2640.0, sl=2630.0, tp=2660.0)
    ctx = build_context(client, "EURUSDm", "buy", 0.1, 1.05)
    # XAUUSDm: point 0.01, tick_value 1.0 -> (2640-2630)/0.01 * 1.0 * 0.1 = $100
    assert ctx.open_positions[0].risk_usd == pytest.approx(100.0)


def test_build_context_computes_required_margin():
    client = connected_client()
    ctx = build_context(client, "XAUUSDm", "buy", 0.1, 2650.0)
    expected_margin = client.order_calc_margin("XAUUSDm", "buy", 0.1, 2650.0)
    assert ctx.required_margin == pytest.approx(expected_margin)


def test_build_context_uses_peak_equity_from_latest_snapshot():
    client = connected_client()
    AccountRiskState.objects.create(account_login=1, peak_equity=500.0)
    ctx = build_context(client, "XAUUSDm", "buy", 0.1, 2650.0)
    assert ctx.peak_equity == 500.0


def test_build_context_falls_back_to_current_equity_with_no_snapshot():
    client = connected_client()
    ctx = build_context(client, "XAUUSDm", "buy", 0.1, 2650.0)
    assert ctx.peak_equity == client.account_info().equity


def test_build_context_pulls_journal_stats():
    now = timezone.now()
    Trade.objects.create(
        symbol="XAUUSDm", direction="buy", volume=0.1, open_price=2600.0, close_price=2590.0,
        opened_at=now - timedelta(hours=2), closed_at=now - timedelta(hours=1), pnl=-10.0, is_demo=True,
        account_login=1,
    )
    client = connected_client()
    ctx = build_context(client, "XAUUSDm", "buy", 0.1, 2650.0)
    assert ctx.consecutive_losses == 1
    assert ctx.last_loss_at is not None
    assert ctx.last_loss_at_for_symbol is not None
    assert ctx.last_closed_trade_volume_for_symbol == 0.1
    assert ctx.last_closed_trade_was_loss_for_symbol is True
    assert ctx.demo_trades_completed == 1


def test_build_context_passes_through_news_blackout_flag():
    client = connected_client()
    ctx = build_context(client, "XAUUSDm", "buy", 0.1, 2650.0, news_blackout_active=True)
    assert ctx.news_blackout_active is True


def test_build_context_reads_live_trading_and_kill_switch_settings():
    client = connected_client()
    ctx = build_context(client, "XAUUSDm", "buy", 0.1, 2650.0)
    assert ctx.live_trading_enabled is False  # default off
    assert ctx.kill_switch_locked is False  # default clear


def test_build_context_settings_dict_has_every_expected_key():
    client = connected_client()
    ctx = build_context(client, "XAUUSDm", "buy", 0.1, 2650.0)
    for key in ("max_risk_pct", "reward_min", "daily_loss_pct", "spread_max_points", "sl_atr_max_mult"):
        assert key in ctx.settings


# --- InstrumentSettings overrides, applied via load_settings(symbol) -------

def test_build_context_without_an_override_keeps_the_global_max_risk_pct():
    set_setting("risk_max_risk_pct", 2.0)
    InstrumentSettings.for_symbol("XAUUSD")  # created with max_risk_pct=None
    client = connected_client()
    ctx = build_context(client, "XAUUSDm", "buy", 0.1, 2650.0)
    assert ctx.settings["max_risk_pct"] == 2.0


def test_build_context_narrows_max_risk_pct_with_an_instrument_override():
    set_setting("risk_max_risk_pct", 2.0)
    instrument = InstrumentSettings.for_symbol("XAUUSD")
    instrument.max_risk_pct = 1.0
    instrument.save()
    client = connected_client()

    ctx = build_context(client, "XAUUSDm", "buy", 0.1, 2650.0)

    assert ctx.settings["max_risk_pct"] == 1.0


def test_narrowed_max_risk_pct_actually_fails_fr_risk_03():
    """Proves the override changes real behaviour, not just the settings
    dict: a $15 risk passes the global 2%-of-$1000 ($20) budget but fails
    once an instrument override tightens it to 1% ($10).
    """
    set_setting("risk_max_risk_pct", 2.0)
    set_setting("risk_max_risk_abs_usd", 1000.0)
    client = connected_bigger_balance_client()
    # point 0.01, tick_value 1.0 -> 150 points * 1.0 * 0.1 lots = $15 risk;
    # passes the global 2%-of-$1000 ($20) budget, fails the 1% one ($10).
    request = TradeRequest(symbol="XAUUSDm", direction="buy", volume=0.1, entry_price=2650.0, sl_price=2648.5)

    ctx = build_context(client, "XAUUSDm", "buy", 0.1, 2650.0)
    assert engine.check_risk_03_max_risk_per_trade(request, ctx).passed is True

    instrument = InstrumentSettings.for_symbol("XAUUSD")
    instrument.max_risk_pct = 1.0
    instrument.save()
    narrowed_ctx = build_context(client, "XAUUSDm", "buy", 0.1, 2650.0)

    assert engine.check_risk_03_max_risk_per_trade(request, narrowed_ctx).passed is False


def test_build_context_without_an_override_keeps_the_global_spread_cap():
    InstrumentSettings.for_symbol("XAUUSD")  # created with max_spread_points=None
    client = connected_client()
    ctx = build_context(client, "XAUUSDm", "buy", 0.1, 2650.0)
    assert ctx.settings["spread_max_points"]["XAUUSDm"] == 50


def test_build_context_narrows_the_spread_cap_with_an_instrument_override():
    instrument = InstrumentSettings.for_symbol("XAUUSD")
    instrument.max_spread_points = 20
    instrument.save()
    client = connected_client()

    ctx = build_context(client, "XAUUSDm", "buy", 0.1, 2650.0)

    assert ctx.settings["spread_max_points"]["XAUUSDm"] == 20


def test_narrowed_spread_cap_actually_fails_fr_risk_14():
    """The mock XAUUSDm tick has a 30-point spread: passes the global
    50-point cap but fails once an instrument override tightens it below
    30, for the risk engine's own spread check (FR-RISK-14) — separate
    from, and previously not covered by, the strategy layer's own spread
    filter (which only gates automated signals, not manual trades).
    """
    client = connected_client()
    request = TradeRequest(symbol="XAUUSDm", direction="buy", volume=0.1, entry_price=2650.0, sl_price=2648.5)

    ctx = build_context(client, "XAUUSDm", "buy", 0.1, 2650.0)
    assert engine.check_risk_14_spread(request, ctx).passed is True

    instrument = InstrumentSettings.for_symbol("XAUUSD")
    instrument.max_spread_points = 20
    instrument.save()
    narrowed_ctx = build_context(client, "XAUUSDm", "buy", 0.1, 2650.0)

    assert engine.check_risk_14_spread(request, narrowed_ctx).passed is False


def test_build_context_instrument_override_never_loosens_max_risk_pct_or_spread_cap():
    set_setting("risk_max_risk_pct", 2.0)
    instrument = InstrumentSettings.for_symbol("XAUUSD")
    instrument.max_risk_pct = 10.0  # above the global cap
    instrument.max_spread_points = 80  # above the global 50
    instrument.save()
    client = connected_client()

    ctx = build_context(client, "XAUUSDm", "buy", 0.1, 2650.0)

    assert ctx.settings["max_risk_pct"] == 2.0
    assert ctx.settings["spread_max_points"]["XAUUSDm"] == 50
