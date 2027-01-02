"""TEST-02-style scenarios for the execution pipeline: normal trade, a skip
for each reason, a risk-engine rejection, and an MT5-side order failure.
"""

from contextlib import ExitStack
from datetime import UTC, datetime
from unittest.mock import patch

import pytest
from django.utils import timezone

from ai.models import TradePlan
from core.models import (
    AccountRiskState,
    AccountSnapshot,
    InstrumentSettings,
    NotificationEvent,
    OrderTestRun,
    PendingOrder,
    Tick,
)
from core.settings_store import set_setting
from execution.pipeline import (
    _broker_now,
    _log_momentum_filter_block,
    _news_ai_inputs,
    consider_new_trade,
    execute_manual_trade,
    generate_manual_signal,
    process_pending_orders,
    process_test_order_runs,
)
from journal.models import Trade
from marketdata.models import CandleBar, SymbolSpec
from mt5.client import RETCODE_NO_MONEY
from mt5.client import AccountInfo as MT5AccountInfo
from mt5.client import Tick as MT5Tick
from mt5.mock_client import MockMT5Client
from news.models import CalendarEvent
from signals.models import Signal as SignalsSignal
from strategy.context import StrategyContext
from strategy.engine import SignalResult
from strategy.models import Signal

pytestmark = pytest.mark.django_db

# A fixed, ordinary Wednesday — never near FR-RISK-16's Friday-close/weekend
# edge, so these don't flip to a risk rejection depending on what day or
# time it's actually run.
_NOW = datetime(2025, 6, 4, 14, 0, tzinfo=UTC)


class BiggerBalanceClient(MockMT5Client):
    """The production mock hardcodes a ~$33 demo balance, which makes even
    a broker-minimum EUR/USD stop too large to fit the default risk budget
    — realistic, but unworkable for testing the pipeline's happy path. This
    test-only subclass gives it a size that can actually trade.
    """

    def account_info(self):
        info = super().account_info()
        delta = 1000.0 - info.balance
        info.balance += delta
        info.equity += delta
        info.margin_free += delta
        return info


def connected_client():
    client = BiggerBalanceClient()
    client.connect(login=1, password="x", server="demo")
    return client


class HighBalanceClient(MockMT5Client):
    """A much bigger balance, for lot-math tests where the default $1000
    demo balance (BiggerBalanceClient) would leave too little budget once
    a symbol's own InstrumentSettings risk cap (e.g. BTC/USD's 1%) applies
    on top of the global one.
    """

    def account_info(self):
        info = super().account_info()
        delta = 50_000.0 - info.balance
        info.balance += delta
        info.equity += delta
        info.margin_free += delta
        return info


def connected_high_balance_client():
    client = HighBalanceClient()
    client.connect(login=1, password="x", server="demo")
    return client


def seed_small_atr_candles(symbol="EURUSDm", timeframe="M15", count=20):
    base_time = 1_700_000_000
    rows = [
        CandleBar(
            symbol=symbol, timeframe=timeframe, time=base_time + i * 900,
            open=1.05, high=1.0505, low=1.0495, close=1.0502, volume=10,
        )
        for i in range(count)
    ]
    CandleBar.objects.bulk_create(rows)


def seed_scaled_atr_candles(symbol, price, candle_range, timeframe="M15", count=20):
    """Like seed_small_atr_candles, but at a given symbol's own realistic
    price/range scale instead of always-forex-sized numbers — needed for
    USDJPY/BTCUSD lot-math tests, where a forex-scale ATR would make any
    realistic stop distance fail FR-RISK-05 ("stop too wide") regardless
    of what's actually being tested.
    """
    base_time = 1_700_000_000
    rows = [
        CandleBar(
            symbol=symbol, timeframe=timeframe, time=base_time + i * 900,
            open=price, high=price + candle_range / 2, low=price - candle_range / 2,
            close=price + candle_range * 0.05, volume=10,
        )
        for i in range(count)
    ]
    CandleBar.objects.bulk_create(rows)


def seed_analysis_cache(symbol="EURUSDm", margin_free=1000.0):
    """SIG-10/11/12's risk-status preview (analysis.trade_impact.analyze_trade,
    called from signals.pipeline) needs this cached data to be available at
    all — without it, publish_signal_from_pipeline skips cleanly rather
    than publishing a Signal, which these trading_mode tests don't want.
    """
    AccountSnapshot.objects.update_or_create(
        pk=1, defaults={
            "balance": 1000.0, "equity": 1000.0, "currency": "USD", "peak_equity": 1000.0,
            "margin_used": 0.0, "margin_free": margin_free, "margin_level_pct": 0.0, "leverage": 100,
        },
    )
    SymbolSpec.objects.update_or_create(
        symbol=symbol, defaults={
            "point": 0.00001, "contract_size": 100000.0, "tick_value": 1.0, "trade_stops_level": 50,
            "volume_min": 0.01, "volume_max": 100.0, "volume_step": 0.01,
        },
    )
    Tick.objects.create(symbol=symbol, bid=1.0500, ask=1.0501)


def buy_signal(**overrides):
    base = {"symbol": "EURUSDm", "direction": "buy", "reason": "ok", "entry_price": 1.0500, "sl_price": 1.0490, "tp_price": 1.0515}
    base.update(overrides)
    return SignalResult(**base)


def test_bot_paused_skips_without_evaluating_a_signal():
    set_setting("bot_paused", True)
    client = connected_client()
    with patch("execution.pipeline.evaluate_signal") as mock_evaluate:
        trade = consider_new_trade(client, "EURUSDm", now=_NOW)
    assert trade is None
    assert not mock_evaluate.called
    assert Signal.objects.filter(reason__icontains="paused").exists()


def test_manual_trade_bypasses_the_pause_flag():
    set_setting("bot_paused", True)
    client = connected_client()
    seed_small_atr_candles()
    with patch("execution.pipeline.evaluate_signal", return_value=buy_signal()):
        trade = consider_new_trade(client, "EURUSDm", is_manual=True, now=_NOW)
    assert trade is not None


def test_no_trade_signal_logs_reason_and_opens_nothing():
    client = connected_client()
    no_trade = SignalResult(symbol="EURUSDm", direction=None, reason="Outside the session window.")
    with patch("execution.pipeline.evaluate_signal", return_value=no_trade):
        trade = consider_new_trade(client, "EURUSDm", now=_NOW)
    assert trade is None
    assert Trade.objects.count() == 0
    assert Signal.objects.filter(reason="Outside the session window.").exists()


def test_no_candidate_direction_logs_no_explanation():
    """Before trend agreement ever settles on a side (e.g. blocked by the
    session window), there's no real direction to build a both-sides
    breakdown for — matches signal.card's own WAIT definition.
    """
    client = connected_client()
    no_trade = SignalResult(symbol="EURUSDm", direction=None, reason="Outside the session window.")
    with patch("execution.pipeline.evaluate_signal", return_value=no_trade):
        consider_new_trade(client, "EURUSDm", now=_NOW)
    logged = Signal.objects.get(reason="Outside the session window.")
    assert logged.explanation is None


def test_automatic_pipeline_logs_a_rich_explanation_once_a_direction_was_agreed():
    """The automatic bot loop's own skip messages used to carry only
    evaluate_signal's single, first-failing reason. Once a real direction
    is agreed but a later check blocks it, the same why/fix/near-miss/
    both-sides breakdown manual trades already get should be attached too.
    """
    client = connected_client()
    blocked = SignalResult(
        symbol="EURUSDm", direction=None, reason="Spread too wide.", candidate_direction="buy",
    )
    with patch("execution.pipeline.evaluate_signal", return_value=blocked):
        consider_new_trade(client, "EURUSDm", now=_NOW)
    logged = Signal.objects.get(reason="Spread too wide.")
    assert logged.explanation is not None
    assert logged.explanation["mine"]["direction"] == "buy"
    assert logged.explanation["mine"]["checks"]  # every check ran, not just the first failure
    assert logged.explanation["opposite"]["direction"] == "sell"


def test_is_manual_never_logs_an_explanation_or_a_momentum_filter_block_signal():
    """The rich explanation and momentum-filter tracking are both gated
    on `not is_manual` — a real manual trade goes through execute_manual_
    trade instead, never consider_new_trade(is_manual=True), but this
    keeps the gate itself honest regardless of caller.
    """
    client = connected_client()
    blocked = SignalResult(
        symbol="EURUSDm", direction=None, reason="Spread too wide.", candidate_direction="buy",
    )
    with patch("execution.pipeline.evaluate_signal", return_value=blocked):
        consider_new_trade(client, "EURUSDm", is_manual=True, now=_NOW)
    logged = Signal.objects.get(reason="Spread too wide.")
    assert logged.explanation is None
    assert not SignalsSignal.objects.filter(source="momentum_filter_block").exists()


def test_account_too_small_for_the_stop_skips_without_a_trade():
    client = connected_client()
    # A huge SL distance makes the $ risk far exceed any sane budget.
    oversized = buy_signal(entry_price=1.0500, sl_price=0.5000)
    with patch("execution.pipeline.evaluate_signal", return_value=oversized):
        trade = consider_new_trade(client, "EURUSDm", now=_NOW)
    assert trade is None
    assert Trade.objects.count() == 0
    assert Signal.objects.filter(reason__icontains="too small").exists()


def test_risk_engine_rejection_skips_without_a_trade():
    client = connected_client()
    seed_small_atr_candles()
    set_setting("trading_mode", "auto")
    AccountRiskState.objects.create(account_login=1, kill_switch_locked=True)
    with patch("execution.pipeline.evaluate_signal", return_value=buy_signal()):
        trade = consider_new_trade(client, "EURUSDm", now=_NOW)
    assert trade is None
    assert Trade.objects.count() == 0
    assert Signal.objects.filter(reason__icontains="REJECTED").exists()


def test_order_rejected_by_mt5_skips_without_a_trade():
    client = connected_client()
    seed_small_atr_candles()
    set_setting("trading_mode", "auto")
    client.force_next_order_result(RETCODE_NO_MONEY)
    with patch("execution.pipeline.evaluate_signal", return_value=buy_signal()):
        trade = consider_new_trade(client, "EURUSDm", now=_NOW)
    assert trade is None
    assert Trade.objects.count() == 0
    assert Signal.objects.filter(reason__icontains="Order failed").exists()


def test_successful_trade_is_opened_and_logged():
    client = connected_client()
    seed_small_atr_candles()
    set_setting("trading_mode", "auto")
    with patch("execution.pipeline.evaluate_signal", return_value=buy_signal()):
        trade = consider_new_trade(client, "EURUSDm", now=_NOW)

    assert trade is not None
    assert trade.symbol == "EURUSDm"
    assert trade.direction == "buy"
    assert trade.sl == 1.0490
    assert trade.tp == 1.0515
    assert Trade.objects.count() == 1

    signal = Signal.objects.filter(took_trade=True).first()
    assert signal is not None
    assert signal.symbol == "EURUSDm"

    positions = client.positions_get()
    assert len(positions) == 1
    assert positions[0].sl == 1.0490

    assert NotificationEvent.objects.filter(kind="trade_opened", symbol="EURUSDm").exists()


# --- trading_mode (SIG-01) — critical: signals_only must never place an order ---

def test_auto_mode_places_a_trade_and_publishes_no_signal():
    client = connected_client()
    seed_small_atr_candles()
    seed_analysis_cache()
    set_setting("trading_mode", "auto")
    with patch("execution.pipeline.evaluate_signal", return_value=buy_signal()):
        trade = consider_new_trade(client, "EURUSDm", now=_NOW)
    assert trade is not None
    assert Trade.objects.count() == 1
    assert SignalsSignal.objects.count() == 0


def test_signals_only_mode_publishes_a_signal_and_places_no_trade():
    client = connected_client()
    seed_small_atr_candles()
    seed_analysis_cache()
    set_setting("trading_mode", "signals_only")
    with patch("execution.pipeline.evaluate_signal", return_value=buy_signal()):
        trade = consider_new_trade(client, "EURUSDm", now=_NOW)
    assert trade is None
    assert Trade.objects.count() == 0
    assert SignalsSignal.objects.count() == 1
    sig = SignalsSignal.objects.first()
    assert sig.symbol == "EURUSDm"
    assert sig.mode == "signals_only"
    assert sig.trade is None


def test_both_mode_places_a_trade_and_publishes_a_signal():
    client = connected_client()
    seed_small_atr_candles()
    seed_analysis_cache()
    set_setting("trading_mode", "both")
    with patch("execution.pipeline.evaluate_signal", return_value=buy_signal()):
        trade = consider_new_trade(client, "EURUSDm", now=_NOW)
    assert trade is not None
    assert Trade.objects.count() == 1
    assert SignalsSignal.objects.count() == 1
    sig = SignalsSignal.objects.first()
    assert sig.mode == "both"
    assert sig.trade == trade


# --- per-symbol InstrumentSettings (multi-instrument addon) ---------------

def test_instrument_off_skips_the_symbol_even_in_auto_mode():
    client = connected_client()
    seed_small_atr_candles()
    set_setting("trading_mode", "auto")
    instrument = InstrumentSettings.for_symbol("EURUSD")
    instrument.mode = "off"
    instrument.save()
    with patch("execution.pipeline.evaluate_signal") as mock_evaluate:
        trade = consider_new_trade(client, "EURUSDm", now=_NOW)
    assert trade is None
    assert not mock_evaluate.called
    assert Signal.objects.filter(reason__icontains="off in Instrument settings").exists()


def test_instrument_disabled_skips_the_symbol():
    client = connected_client()
    seed_small_atr_candles()
    set_setting("trading_mode", "auto")
    instrument = InstrumentSettings.for_symbol("EURUSD")
    instrument.enabled = False
    instrument.save()
    with patch("execution.pipeline.evaluate_signal") as mock_evaluate:
        trade = consider_new_trade(client, "EURUSDm", now=_NOW)
    assert trade is None
    assert not mock_evaluate.called


def test_instrument_signals_only_forces_signals_only_even_in_global_auto_mode():
    client = connected_client()
    seed_small_atr_candles()
    seed_analysis_cache()
    set_setting("trading_mode", "auto")
    instrument = InstrumentSettings.for_symbol("EURUSD")
    instrument.mode = "signals_only"
    instrument.save()
    with patch("execution.pipeline.evaluate_signal", return_value=buy_signal()):
        trade = consider_new_trade(client, "EURUSDm", now=_NOW)
    assert trade is None
    assert Trade.objects.count() == 0
    assert SignalsSignal.objects.count() == 1


def test_instrument_auto_mode_defers_to_the_global_trading_mode():
    client = connected_client()
    seed_small_atr_candles()
    seed_analysis_cache()
    set_setting("trading_mode", "signals_only")
    instrument = InstrumentSettings.for_symbol("EURUSD")
    instrument.mode = "auto"
    instrument.save()
    with patch("execution.pipeline.evaluate_signal", return_value=buy_signal()):
        trade = consider_new_trade(client, "EURUSDm", now=_NOW)
    assert trade is None  # global trading_mode still says signals_only
    assert SignalsSignal.objects.count() == 1


def test_instrument_settings_never_restrict_a_manual_trade():
    client = connected_client()
    seed_small_atr_candles()
    instrument = InstrumentSettings.for_symbol("EURUSD")
    instrument.mode = "off"
    instrument.enabled = False
    instrument.save()
    with patch("execution.pipeline.evaluate_signal", return_value=buy_signal()):
        trade = consider_new_trade(client, "EURUSDm", is_manual=True, now=_NOW)
    assert trade is not None


# --- USDJPY/BTCUSD lot math: real per-symbol contract specs, no hardcoded pips ---

def test_usdjpy_lot_math_uses_its_own_point_and_contract_size():
    # USDJPY's contract_size (100000) and price (~150) make the mock's
    # margin formula (volume * contract_size * price / leverage) far
    # heavier per lot than EUR/USD's — a tight, forex-typical stop here
    # would blow the margin-usage cap before lot math is even the limit.
    # A bigger account and a wider (but still ATR-appropriate) stop keep
    # the margin check out of the way so this test isolates the thing it's
    # actually checking: USDJPY's own point/contract-size maths.
    client = connected_high_balance_client()
    set_setting("risk_max_risk_abs_usd", 10_000.0)  # remove the flat $ ceiling so % scales through
    seed_scaled_atr_candles("USDJPYm", price=150.000, candle_range=3.0)
    set_setting("trading_mode", "auto")
    instrument = InstrumentSettings.for_symbol("USDJPY")
    instrument.mode = "auto"  # off by default (signals_only) until switched on
    instrument.save()
    signal = buy_signal(symbol="USDJPYm", entry_price=150.000, sl_price=147.000, tp_price=156.000)
    with patch("execution.pipeline.evaluate_signal", return_value=signal):
        trade = consider_new_trade(client, "USDJPYm", now=_NOW)

    assert trade is not None
    assert trade.symbol == "USDJPYm"
    # budget $1000 (2% of $50,000) / (3000 points * $1 tick value) = 0.3333 -> 0.33 lots
    assert trade.volume == pytest.approx(0.33)


def test_btc_small_account_is_skipped_as_too_small_for_the_stop():
    client = connected_client()
    seed_scaled_atr_candles("BTCUSDm", price=45000.0, candle_range=150.0)
    set_setting("trading_mode", "auto")
    instrument = InstrumentSettings.for_symbol("BTCUSD")
    instrument.mode = "auto"
    instrument.save()  # still capped at BTC's own default 1% max risk
    signal = buy_signal(symbol="BTCUSDm", entry_price=45000.0, sl_price=44800.0, tp_price=45400.0)
    with patch("execution.pipeline.evaluate_signal", return_value=signal):
        trade = consider_new_trade(client, "BTCUSDm", now=_NOW)

    assert trade is None
    assert Signal.objects.filter(reason__icontains="too small").exists()


def test_btc_lot_math_uses_its_own_point_and_contract_size_with_a_bigger_account():
    client = connected_high_balance_client()
    set_setting("risk_max_risk_abs_usd", 10_000.0)  # remove the flat $ ceiling so % scales through
    seed_scaled_atr_candles("BTCUSDm", price=45000.0, candle_range=150.0)
    set_setting("trading_mode", "auto")
    instrument = InstrumentSettings.for_symbol("BTCUSD")
    instrument.mode = "auto"
    instrument.save()
    signal = buy_signal(symbol="BTCUSDm", entry_price=45000.0, sl_price=44800.0, tp_price=45350.0)
    with patch("execution.pipeline.evaluate_signal", return_value=signal):
        trade = consider_new_trade(client, "BTCUSDm", now=_NOW)

    assert trade is not None
    assert trade.symbol == "BTCUSDm"
    # budget $500 (1% of $50,000, BTC's own cap) / (20000 points * $1 tick value) = 0.025 -> 0.02 lots
    assert trade.volume == pytest.approx(0.02)


def test_manual_trade_ignores_trading_mode_and_always_places_directly():
    client = connected_client()
    seed_small_atr_candles()
    seed_analysis_cache()
    set_setting("trading_mode", "signals_only")
    with patch("execution.pipeline.evaluate_signal", return_value=buy_signal()):
        trade = consider_new_trade(client, "EURUSDm", is_manual=True, now=_NOW)
    assert trade is not None
    # Never-overwrite-signals feature, point 1: a manual trade now always
    # gets its own linked Signal row (source="card_trade") regardless of
    # `trading_mode` — `publish_signal_from_pipeline` (the "signals_only"
    # path this test is really guarding against) is still never reached
    # for a manual trade, so there's still exactly one, not a second.
    assert SignalsSignal.objects.count() == 1
    assert SignalsSignal.objects.get().source == "card_trade"


# --- execute_manual_trade() — FR-EXEC-04 ------------------------------------

def test_manual_trade_skips_strategy_layers_but_still_opens_a_trade():
    client = connected_client()
    seed_small_atr_candles()
    # No patching of evaluate_signal at all: if the strategy gate ran, this
    # would almost certainly be rejected (outside session, no trend, etc).
    trade = execute_manual_trade(client, "EURUSDm", "buy", now=_NOW)
    assert trade is not None
    assert trade.direction == "buy"
    assert trade.source == ""
    assert Signal.objects.filter(reason="Manual trade opened.").exists()


def test_manual_trade_tags_the_trade_with_the_given_source():
    client = connected_client()
    seed_small_atr_candles()
    trade = execute_manual_trade(client, "EURUSDm", "buy", now=_NOW, source="manual_override")
    assert trade is not None
    assert trade.source == "manual_override"


def test_manual_trade_creates_a_linked_signal_with_the_real_levels_sent():
    # Never-overwrite-signals feature, point 1: a card Buy/Sell places a
    # real Trade but, before this, never created a signals.Signal row at
    # all — "Traded vs Not traded" would silently miss it.
    client = connected_client()
    seed_small_atr_candles()
    trade = execute_manual_trade(client, "EURUSDm", "buy", now=_NOW)
    assert trade is not None
    sig = SignalsSignal.objects.get(trade=trade)
    assert sig.status == "entry_triggered"
    assert sig.source == "card_trade"
    assert sig.entry_price == trade.open_price
    assert sig.sl_price == trade.sl
    assert sig.entry_triggered_at == trade.opened_at
    assert sig.targets.get(target_index=1).price == trade.tp


def test_manual_trade_past_a_risk_warning_links_the_signal_as_manual_override():
    client = connected_client()
    seed_small_atr_candles()
    AccountRiskState.objects.create(account_login=1, kill_switch_locked=True)
    trade = execute_manual_trade(client, "EURUSDm", "buy", now=_NOW)
    assert trade is not None
    sig = SignalsSignal.objects.get(trade=trade)
    assert sig.source == "manual_override"
    assert sig.risk_status == "AMBER"


def test_manual_trade_marks_the_frozen_card_as_taken_so_it_isnt_logged_twice():
    from signals.models import SignalCardState

    client = connected_client()
    seed_small_atr_candles()
    state = SignalCardState.objects.create(
        symbol="EURUSDm", direction="buy", entry_price=1.1000, sl_price=1.0950, tp_price=1.1100,
        volume=0.01, created_at=_NOW,
    )
    trade = execute_manual_trade(client, "EURUSDm", "buy", now=_NOW)
    assert trade is not None
    state.refresh_from_db()
    assert state.taken_trade_id == trade.id


def test_manual_trade_tags_the_trade_as_mock_when_the_real_simulator_is_used():
    # A plain MockMT5Client (data-purge item 1's actual production
    # simulator), not the BiggerBalanceClient test double used everywhere
    # else above — its own hardcoded ~$33 balance is overridden on the
    # instance, not by subclassing, so `type(client) is MockMT5Client`
    # still holds and the tagging actually fires.
    client = MockMT5Client()
    client.connect(login=1, password="x", server="demo")
    client.account_info = lambda: MT5AccountInfo(
        login=1, balance=100000.0, equity=100000.0, currency="USD", leverage=100, is_demo=True,
        margin=0.0, margin_free=100000.0, margin_level=0.0,
    )
    seed_small_atr_candles()
    trade = execute_manual_trade(client, "EURUSDm", "buy", now=_NOW)
    assert trade is not None
    assert trade.source == "mock"


def test_manual_trade_still_goes_through_the_risk_engine():
    # FR-RISK-13 (margin) is one of the few rules still a hard block for
    # a manual trade (message-2 amendment) — most others (e.g. the kill
    # switch) are warnings now, see test_manual_trade_places_past_a_risk_
    # warning_and_tags_it_as_an_override below.
    client = connected_client()
    seed_small_atr_candles()
    client.account_info = lambda: MT5AccountInfo(
        login=1, balance=1000.0, equity=1000.0, currency="USD", leverage=100, is_demo=True,
        margin=0.0, margin_free=0.01, margin_level=0.0,
    )
    trade = execute_manual_trade(client, "EURUSDm", "buy", now=_NOW)
    assert trade is None
    assert Signal.objects.filter(reason__icontains="REJECTED").exists()


def test_manual_trade_places_past_a_risk_warning_and_tags_it_as_an_override():
    # message-2 amendment: a non-hard-blocking risk-rule failure (the
    # kill switch here) doesn't stop a manual trade — it places, tagged
    # "manual_override" with the warning recorded for the report card.
    client = connected_client()
    seed_small_atr_candles()
    AccountRiskState.objects.create(account_login=1, kill_switch_locked=True)
    trade = execute_manual_trade(client, "EURUSDm", "buy", now=_NOW)
    assert trade is not None
    assert trade.source == "manual_override"
    assert "FR-RISK-09" in trade.override_reason


def test_manual_trade_with_no_atr_history_logs_and_skips():
    client = connected_client()  # no candles seeded at all
    trade = execute_manual_trade(client, "EURUSDm", "buy", now=_NOW)
    assert trade is None
    assert Signal.objects.filter(reason__icontains="ATR history").exists()


def test_manual_trade_rejection_logs_a_strategy_breakdown_for_both_sides():
    client = connected_client()
    seed_small_atr_candles()
    client.account_info = lambda: MT5AccountInfo(
        login=1, balance=1000.0, equity=1000.0, currency="USD", leverage=100, is_demo=True,
        margin=0.0, margin_free=0.01, margin_level=0.0,
    )
    trade = execute_manual_trade(client, "EURUSDm", "buy", now=_NOW)
    assert trade is None
    logged = Signal.objects.get(reason__icontains="REJECTED")
    assert logged.explanation is not None
    assert logged.explanation["mine"]["direction"] == "buy"
    assert logged.explanation["mine"]["checks"]  # every check ran, not just the first failure
    assert logged.explanation["opposite"]["direction"] == "sell"
    assert "reason" in logged.explanation["opposite"] or "one_line" in logged.explanation["opposite"]


# --- _log_momentum_filter_block: tracked "would it have won" rows ---------

_ALWAYS_PASS_CHECKS = (
    "check_strat_00_market_hours", "check_strat_jpy_intervention_pause",
    "check_strat_01_session_filter", "check_strat_02_news_blackout",
    "check_strat_03_regime_filter", "check_strat_05_news_agreement",
    "check_strat_06_entry_trigger", "check_strat_07_spread_filter",
)


def _momentum_block_ctx():
    return StrategyContext(
        symbol="EURUSDm", now=_NOW, bid=1.0500, ask=1.0501, spread_points=10.0, point=0.00001,
        h1_candles=[], m15_candles=[], m5_candles=[],
        news_blackout_active=False, news_bias=None, news_confidence_pct=None,
        settings={"spread_max_points": {}},
    )


def test_logs_a_tracked_signal_when_momentum_is_the_only_thing_that_blocked_it():
    client = connected_client()
    seed_analysis_cache()
    ctx = _momentum_block_ctx()

    with ExitStack() as stack:
        for name in _ALWAYS_PASS_CHECKS:
            stack.enter_context(patch(f"strategy.engine.{name}", return_value=(True, "ok", {})))
        stack.enter_context(
            patch("strategy.engine._trend_agreement_for_direction", return_value=(True, "ok", {"direction": "buy"})),
        )
        stack.enter_context(patch("strategy.engine.check_direction_filters", return_value=(True, "ok", None)))
        stack.enter_context(
            patch("strategy.engine.check_strat_recent_momentum", return_value=(False, "sharp reversal", {})),
        )
        stack.enter_context(patch("strategy.engine.resolve_sl_tp", return_value=(1.0490, 1.0520, None)))
        stack.enter_context(patch("execution.pipeline.resolve_sl_tp", return_value=(1.0490, 1.0520, None)))

        _log_momentum_filter_block(
            client, ctx, "buy", confidence=75.0, provider="gemini", now=_NOW, news_blackout_active=False,
        )

    created = SignalsSignal.objects.get(source="momentum_filter_block")
    assert created.symbol == "EURUSDm"
    assert created.direction == "buy"
    assert created.mode == "signals_only"
    assert created.trade is None


def test_does_not_log_a_tracked_signal_when_something_else_also_blocked_it():
    """Mirrors _opposite_side_outcome's own rule: only count this as a
    momentum-filter casualty when nothing else would have stopped it.
    """
    client = connected_client()
    seed_analysis_cache()
    ctx = _momentum_block_ctx()

    with ExitStack() as stack:
        for name in _ALWAYS_PASS_CHECKS[:-1]:  # leave spread filter failing too
            stack.enter_context(patch(f"strategy.engine.{name}", return_value=(True, "ok", {})))
        stack.enter_context(patch("strategy.engine.check_strat_07_spread_filter", return_value=(False, "too wide", {})))
        stack.enter_context(
            patch("strategy.engine._trend_agreement_for_direction", return_value=(True, "ok", {"direction": "buy"})),
        )
        stack.enter_context(patch("strategy.engine.check_direction_filters", return_value=(True, "ok", None)))
        stack.enter_context(
            patch("strategy.engine.check_strat_recent_momentum", return_value=(False, "sharp reversal", {})),
        )
        stack.enter_context(patch("strategy.engine.resolve_sl_tp", return_value=(1.0490, 1.0520, None)))

        _log_momentum_filter_block(
            client, ctx, "buy", confidence=75.0, provider="gemini", now=_NOW, news_blackout_active=False,
        )

    assert not SignalsSignal.objects.filter(source="momentum_filter_block").exists()


# --- _broker_now() — always the broker's clock, never this PC's -----------

def test_broker_now_uses_the_symbols_tick_not_this_pcs_clock():
    client = connected_client()
    # A broker instant nowhere near the real PC clock — if this PC's own
    # clock leaked in anywhere, the result wouldn't land on this date.
    broker_instant = 1_700_000_000  # 2023-11-14 22:13:20 UTC
    with patch.object(client, "symbol_info_tick", return_value=MT5Tick(symbol="EURUSDm", bid=1.05, ask=1.0501, time=broker_instant)):
        now = _broker_now(client, "EURUSDm")
    assert now.year == 2023
    assert now.month == 11
    # Africa/Lagos is UTC+1 with no DST: 22:13:20 UTC -> 23:13:20 local.
    assert now.hour == 23
    assert now.minute == 13


def test_broker_now_raises_for_a_symbol_mt5_does_not_know_about():
    client = connected_client()
    with pytest.raises(Exception):  # noqa: B017 — same as symbol_info_tick's own contract
        _broker_now(client, "NOT_A_REAL_SYMBOL")


# --- generate_manual_signal() — Signals page "Generate signal" button ------

def test_generate_manual_signal_publishes_a_signal_without_opening_a_trade():
    client = connected_client()
    seed_small_atr_candles()
    seed_analysis_cache()

    created = generate_manual_signal(client, "EURUSDm", "buy", now=_NOW)

    assert created is not None
    assert created.direction == "buy"
    assert created.mode == "signals_only"
    assert created.trade is None
    assert Trade.objects.count() == 0


def test_generate_manual_signal_with_no_atr_history_logs_and_skips():
    client = connected_client()  # no candles seeded at all
    created = generate_manual_signal(client, "EURUSDm", "buy", now=_NOW)
    assert created is None
    assert Signal.objects.filter(reason__icontains="ATR history").exists()


def test_generate_manual_signal_still_goes_through_the_risk_status():
    client = connected_client()
    seed_small_atr_candles()
    seed_analysis_cache(margin_free=0.01)  # FR-RISK-13: still a hard block

    created = generate_manual_signal(client, "EURUSDm", "buy", now=_NOW)

    assert created is not None
    assert created.risk_status == "RED"
    assert created.status == "rejected"


def test_generate_manual_signal_blocked_by_the_duplicate_guard_logs_a_strategy_breakdown():
    client = connected_client()
    seed_small_atr_candles()
    seed_analysis_cache()
    # publish_signal_from_pipeline's own spam/duplicate guard
    # (_already_published_recently) blocks a second signal on the same
    # symbol+direction within the expiry window — a real, reachable "no
    # signal published" path that isn't a risk-engine rejection, to
    # exercise the explanation branch.
    created_first = generate_manual_signal(client, "EURUSDm", "buy", now=_NOW)
    assert created_first is not None

    created_second = generate_manual_signal(client, "EURUSDm", "buy", now=_NOW)

    assert created_second is None
    logged = Signal.objects.filter(reason__icontains="strategy breakdown").first()
    assert logged is not None
    assert logged.explanation["mine"]["direction"] == "buy"
    assert logged.explanation["opposite"]["direction"] == "sell"


# --- screenshot-fixes round item 10: direction-mismatch / "best side" ------

def test_generate_manual_signal_leads_with_the_mismatch_when_the_click_disagrees_with_the_trend():
    client = connected_client()
    seed_small_atr_candles()
    seed_analysis_cache()
    with patch("execution.pipeline.pick_best_direction", return_value="sell"):
        created = generate_manual_signal(client, "EURUSDm", "buy", now=_NOW)
    assert created is not None
    assert created.direction == "buy"
    assert created.reason.startswith("You clicked BUY, but the trend is SELL.")


def test_generate_manual_signal_has_no_mismatch_lead_in_when_the_click_agrees_with_the_trend():
    client = connected_client()
    seed_small_atr_candles()
    seed_analysis_cache()
    with patch("execution.pipeline.pick_best_direction", return_value="buy"):
        created = generate_manual_signal(client, "EURUSDm", "buy", now=_NOW)
    assert created is not None
    assert not created.reason.startswith("You clicked")


def test_generate_manual_signal_auto_resolves_to_the_best_side():
    client = connected_client()
    seed_small_atr_candles()
    seed_analysis_cache()
    with patch("execution.pipeline.pick_best_direction", return_value="sell"):
        created = generate_manual_signal(client, "EURUSDm", "auto", now=_NOW)
    assert created is not None
    assert created.direction == "sell"
    assert created.reason.startswith("Best side right now: SELL.")


def test_generate_manual_signal_auto_with_no_clear_side_logs_and_skips():
    client = connected_client()
    seed_small_atr_candles()
    seed_analysis_cache()
    with patch("execution.pipeline.pick_best_direction", return_value=None):
        created = generate_manual_signal(client, "EURUSDm", "auto", now=_NOW)
    assert created is None
    assert Signal.objects.filter(reason__icontains="No clear best side").exists()


def test_generate_manual_signal_mismatch_explanation_flags_the_suggested_side():
    client = connected_client()
    seed_small_atr_candles()
    seed_analysis_cache()
    generate_manual_signal(client, "EURUSDm", "buy", now=_NOW)  # first, to trigger the duplicate guard
    with patch("execution.pipeline.pick_best_direction", return_value="sell"):
        created_second = generate_manual_signal(client, "EURUSDm", "buy", now=_NOW)
    assert created_second is None
    logged = Signal.objects.filter(reason__icontains="strategy breakdown").first()
    assert logged is not None
    assert logged.explanation["suggested_side_first"] is True


# --- _news_ai_inputs() — feeds FR-STRAT-02/05/10 and FR-RISK-15 -------------

def test_news_ai_inputs_for_unrecognized_symbol():
    blackout, bias, confidence, ai_sl, ai_tp, provider = _news_ai_inputs("GBPJPYm", timezone.now())
    assert (blackout, bias, confidence, ai_sl, ai_tp, provider) == (False, None, None, None, None, "")


def test_news_ai_inputs_with_no_calendar_or_trade_plan():
    blackout, bias, confidence, ai_sl, ai_tp, provider = _news_ai_inputs("EURUSDm", timezone.now())
    assert blackout is False
    assert (bias, confidence, ai_sl, ai_tp, provider) == (None, None, None, None, "")


def test_news_ai_inputs_detects_blackout_from_calendar():
    now = timezone.now()
    CalendarEvent.objects.create(
        external_id="fomc-test", event_time=now + timezone.timedelta(minutes=10),
        currency="USD", title="FOMC rate decision", impact="high",
    )
    blackout, *_ = _news_ai_inputs("EURUSDm", now)
    assert blackout is True


def test_news_ai_inputs_maps_fresh_trade_plan():
    TradePlan.objects.create(symbol="EURUSD", bias="bullish", confidence_pct=75.0, reason="r", scenario="s", provider="gemini")
    _blackout, bias, confidence, _ai_sl, _ai_tp, provider = _news_ai_inputs("EURUSDm", timezone.now())
    assert bias == "buy"
    assert confidence == 75.0
    assert provider == "gemini"


def test_news_ai_inputs_ignores_a_stale_trade_plan():
    TradePlan.objects.create(symbol="EURUSD", bias="bullish", confidence_pct=75.0, reason="r", scenario="s")
    stale_future = timezone.now() + timezone.timedelta(hours=10)  # well past the staleness window
    _blackout, bias, confidence, _ai_sl, _ai_tp, provider = _news_ai_inputs("EURUSDm", stale_future)
    assert (bias, confidence, provider) == (None, None, "")


def test_news_blackout_only_warns_a_manual_trade_via_fr_risk_15():
    # message-2 amendment: FR-RISK-15 isn't a hard block for a manual
    # trade any more — it's a warning, and the trade still places,
    # tagged as an override with the warning recorded.
    client = connected_client()
    seed_small_atr_candles()
    CalendarEvent.objects.create(
        external_id="fomc-manual-test", event_time=_NOW,
        currency="USD", title="FOMC rate decision", impact="high",
    )
    trade = execute_manual_trade(client, "EURUSDm", "buy", now=_NOW)
    assert trade is not None
    assert trade.source == "manual_override"
    assert "FR-RISK-15" in trade.override_reason


# --- process_test_order_runs() — message-1 item 10 --------------------------

def test_test_order_places_then_closes_through_the_real_path():
    client = connected_client()
    seed_small_atr_candles()
    run = OrderTestRun.objects.create(symbol="EURUSDm")

    process_test_order_runs(client, now=timezone.now())
    run.refresh_from_db()
    assert run.status == "placed"
    assert run.ticket is not None
    assert run.close_at is not None
    labels = {step["label"]: step["ok"] for step in run.steps}
    assert labels == {
        "Account": True, "Symbol": True, "Stop loss / target": True,
        "Risk engine": True, "Order sent": True, "SL/TP on broker": True,
    }
    assert any(p.ticket == run.ticket for p in client.positions_get())

    process_test_order_runs(client, now=run.close_at + timezone.timedelta(seconds=1))
    run.refresh_from_db()
    assert run.status == "closed"
    assert run.closed_at is not None
    assert run.steps[-1]["label"] == "Closed"
    assert run.steps[-1]["ok"] is True
    assert not any(p.ticket == run.ticket for p in client.positions_get())


def test_test_order_is_not_closed_before_its_delay_elapses():
    client = connected_client()
    seed_small_atr_candles()
    run = OrderTestRun.objects.create(symbol="EURUSDm")
    process_test_order_runs(client, now=timezone.now())
    run.refresh_from_db()

    process_test_order_runs(client, now=run.close_at - timezone.timedelta(seconds=1))
    run.refresh_from_db()
    assert run.status == "placed"
    assert run.closed_at is None


def test_test_order_refuses_an_unconfirmed_live_account():
    client = MockMT5Client()
    client.connect(login=1, password="x", server="demo")
    client.account_info = lambda: MT5AccountInfo(
        login=1, balance=1000.0, equity=1000.0, currency="USD", leverage=100, is_demo=False,
    )
    run = OrderTestRun.objects.create(symbol="EURUSDm")  # live_confirmed defaults to False

    process_test_order_runs(client, now=timezone.now())
    run.refresh_from_db()
    assert run.status == "blocked"
    assert run.ticket is None
    assert len(run.steps) == 1
    assert run.steps[0]["ok"] is False
    assert "wasn't confirmed" in run.steps[0]["detail"]


def test_test_order_runs_on_a_confirmed_live_account():
    # message-2 amendment: a live account is now allowed too, once the
    # dashboard's own typed "I ACCEPT" has already set live_confirmed.
    client = connected_client()
    seed_small_atr_candles()
    set_setting("live_trading_enabled", True)  # FR-RISK-20 still gates a live trade on this
    client.account_info = lambda: MT5AccountInfo(
        login=1, balance=1000.0, equity=1000.0, currency="USD", leverage=100, is_demo=False,
        margin=0.0, margin_free=1000.0, margin_level=0.0,
    )
    run = OrderTestRun.objects.create(symbol="EURUSDm", live_confirmed=True)

    process_test_order_runs(client, now=timezone.now())
    run.refresh_from_db()
    assert run.status == "placed"
    assert run.ticket is not None
    assert any(s["label"] == "Account" and "LIVE ACCOUNT" in s["detail"] for s in run.steps)


def test_test_order_fails_cleanly_for_an_unknown_symbol():
    client = connected_client()
    run = OrderTestRun.objects.create(symbol="NOTASYMBOL")

    process_test_order_runs(client, now=timezone.now())
    run.refresh_from_db()
    assert run.status == "failed"
    assert run.steps[-1] == {"label": "Symbol", "ok": False, "detail": "NOTASYMBOL is not offered by this broker."}


def test_test_order_with_no_atr_history_fails_on_the_stop_loss_step():
    client = connected_client()  # no candles seeded
    run = OrderTestRun.objects.create(symbol="EURUSDm")

    process_test_order_runs(client, now=timezone.now())
    run.refresh_from_db()
    assert run.status == "failed"
    assert run.steps[-1]["label"] == "Stop loss"
    assert run.steps[-1]["ok"] is False


def test_test_order_reports_a_risk_engine_rejection():
    # FR-RISK-13 (margin) is one of the few rules still a hard block for
    # a manual trade — the test order is manual too, so a non-hard
    # warning (e.g. the kill switch) would no longer fail it.
    client = connected_client()
    seed_small_atr_candles()
    client.account_info = lambda: MT5AccountInfo(
        login=1, balance=1000.0, equity=1000.0, currency="USD", leverage=100, is_demo=True,
        margin=0.0, margin_free=0.01, margin_level=0.0,
    )
    run = OrderTestRun.objects.create(symbol="EURUSDm")

    process_test_order_runs(client, now=timezone.now())
    run.refresh_from_db()
    assert run.status == "failed"
    assert run.steps[-1]["label"] == "Risk engine"
    assert run.steps[-1]["ok"] is False
    assert "FR-RISK-13" in run.steps[-1]["detail"]
    assert run.ticket is None


def test_test_order_is_not_blocked_by_a_mere_risk_warning():
    # message-2 amendment: the kill switch is a warning, not a block,
    # for a manual trade — the test order still places.
    client = connected_client()
    seed_small_atr_candles()
    set_setting("risk_kill_switch_locked", True)
    run = OrderTestRun.objects.create(symbol="EURUSDm")

    process_test_order_runs(client, now=timezone.now())
    run.refresh_from_db()
    assert run.status == "placed"
    assert run.ticket is not None


# --- process_pending_orders() — message-1 item 6, "limit orders" ----------

def test_pending_limit_order_is_placed_on_the_broker():
    client = connected_client()
    order = PendingOrder.objects.create(
        symbol="EURUSDm", direction="buy", volume=0.1, limit_price=1.0400,
        sl=1.0390, tp=1.0420, expires_at=timezone.now() + timezone.timedelta(minutes=60),
    )

    process_pending_orders(client, now=timezone.now())
    order.refresh_from_db()
    assert order.status == "pending"
    assert order.ticket is not None
    assert any(o.ticket == order.ticket for o in client.orders_get_pending())


def test_pending_limit_order_blocked_by_a_hard_risk_rule_fails():
    # FR-RISK-13 (margin) is one of the few rules still a hard block for
    # a manual trade — a limit order is manual too.
    client = connected_client()
    client.account_info = lambda: MT5AccountInfo(
        login=1, balance=1000.0, equity=1000.0, currency="USD", leverage=100, is_demo=True,
        margin=0.0, margin_free=0.01, margin_level=0.0,
    )
    order = PendingOrder.objects.create(
        symbol="EURUSDm", direction="buy", volume=0.1, limit_price=1.0400,
        sl=1.0390, tp=1.0420, expires_at=timezone.now() + timezone.timedelta(minutes=60),
    )

    process_pending_orders(client, now=timezone.now())
    order.refresh_from_db()
    assert order.status == "failed"
    assert order.ticket is None
    assert "FR-RISK-13" in order.result_detail


def test_pending_limit_order_is_not_blocked_by_a_mere_risk_warning():
    # message-2 amendment: the kill switch is a warning, not a block,
    # for a manual trade — a limit order still gets placed, tagged.
    client = connected_client()
    AccountRiskState.objects.create(account_login=1, kill_switch_locked=True)
    order = PendingOrder.objects.create(
        symbol="EURUSDm", direction="buy", volume=0.1, limit_price=1.0400,
        sl=1.0390, tp=1.0420, expires_at=timezone.now() + timezone.timedelta(minutes=60),
    )

    process_pending_orders(client, now=timezone.now())
    order.refresh_from_db()
    assert order.status == "pending"
    assert order.ticket is not None
    assert order.source == "manual_override"
    assert "FR-RISK-09" in order.override_reason


def test_cancel_requested_before_reaching_the_broker_never_sends_it():
    client = connected_client()
    order = PendingOrder.objects.create(
        symbol="EURUSDm", direction="buy", volume=0.1, limit_price=1.0400,
        sl=1.0390, tp=1.0420, expires_at=timezone.now() + timezone.timedelta(minutes=60),
        status="cancel_requested",
    )

    process_pending_orders(client, now=timezone.now())
    order.refresh_from_db()
    assert order.status == "cancelled"
    assert order.ticket is None
    assert client.orders_get_pending() == []


def test_cancel_requested_after_placement_cancels_it_on_the_broker():
    client = connected_client()
    order = PendingOrder.objects.create(
        symbol="EURUSDm", direction="buy", volume=0.1, limit_price=1.0400,
        sl=1.0390, tp=1.0420, expires_at=timezone.now() + timezone.timedelta(minutes=60),
    )
    process_pending_orders(client, now=timezone.now())
    order.refresh_from_db()
    assert order.status == "pending"

    order.status = "cancel_requested"
    order.save(update_fields=["status"])
    process_pending_orders(client, now=timezone.now())
    order.refresh_from_db()
    assert order.status == "cancelled"
    assert client.orders_get_pending() == []


def test_pending_limit_order_past_expiry_is_cancelled_as_a_backup():
    client = connected_client()
    order = PendingOrder.objects.create(
        symbol="EURUSDm", direction="buy", volume=0.1, limit_price=1.0400,
        sl=1.0390, tp=1.0420, expires_at=timezone.now() + timezone.timedelta(minutes=60),
    )
    process_pending_orders(client, now=timezone.now())
    order.refresh_from_db()

    process_pending_orders(client, now=order.expires_at + timezone.timedelta(seconds=1))
    order.refresh_from_db()
    assert order.status == "expired"
    assert client.orders_get_pending() == []


def test_pending_limit_order_still_on_the_broker_before_expiry_stays_pending():
    client = connected_client()
    order = PendingOrder.objects.create(
        symbol="EURUSDm", direction="buy", volume=0.1, limit_price=1.0400,
        sl=1.0390, tp=1.0420, expires_at=timezone.now() + timezone.timedelta(minutes=60),
    )
    process_pending_orders(client, now=timezone.now())
    order.refresh_from_db()

    process_pending_orders(client, now=order.expires_at - timezone.timedelta(seconds=1))
    order.refresh_from_db()
    assert order.status == "pending"


def test_pending_limit_order_fill_creates_a_trade_and_marks_it_filled():
    client = connected_client()
    order = PendingOrder.objects.create(
        symbol="EURUSDm", direction="buy", volume=0.1, limit_price=1.0400,
        sl=1.0390, tp=1.0420, expires_at=timezone.now() + timezone.timedelta(minutes=60),
    )
    process_pending_orders(client, now=timezone.now())
    order.refresh_from_db()
    assert order.status == "pending"

    client.simulate_pending_order_fill(order.ticket)
    process_pending_orders(client, now=timezone.now())
    order.refresh_from_db()
    assert order.status == "filled"

    trade = Trade.objects.get(symbol="EURUSDm")
    assert trade.direction == "buy"
    assert trade.open_price == 1.0400
    assert trade.sl == 1.0390
    assert trade.tp == 1.0420


def test_pending_limit_order_fill_carries_its_override_tag_onto_the_trade():
    client = connected_client()
    AccountRiskState.objects.create(account_login=1, kill_switch_locked=True)
    order = PendingOrder.objects.create(
        symbol="EURUSDm", direction="buy", volume=0.1, limit_price=1.0400,
        sl=1.0390, tp=1.0420, expires_at=timezone.now() + timezone.timedelta(minutes=60),
    )
    process_pending_orders(client, now=timezone.now())
    order.refresh_from_db()
    assert order.source == "manual_override"

    client.simulate_pending_order_fill(order.ticket)
    process_pending_orders(client, now=timezone.now())

    trade = Trade.objects.get(symbol="EURUSDm")
    assert trade.source == "manual_override"
    assert "FR-RISK-09" in trade.override_reason


def test_pending_limit_order_fill_links_its_signal():
    # Never-overwrite-signals feature, points 2/3: a real fill is the
    # only thing allowed to move a signal backed by a limit order.
    client = connected_client()
    sig = SignalsSignal.objects.create(
        symbol="EURUSDm", direction="buy", entry_price=1.0400, sl_price=1.0390,
        reason="x", risk_status="GREEN", risk_reason="x", suggested_volume=0.1,
        status="active", order_pending=True, expires_at=timezone.now() + timezone.timedelta(minutes=60),
        mode="auto", source="card_trade",
    )
    order = PendingOrder.objects.create(
        symbol="EURUSDm", direction="buy", volume=0.1, limit_price=1.0400,
        sl=1.0390, tp=1.0420, expires_at=timezone.now() + timezone.timedelta(minutes=60), signal=sig,
    )
    process_pending_orders(client, now=timezone.now())
    order.refresh_from_db()

    client.simulate_pending_order_fill(order.ticket)
    process_pending_orders(client, now=timezone.now())

    sig.refresh_from_db()
    trade = Trade.objects.get(symbol="EURUSDm")
    assert sig.trade_id == trade.id
    assert sig.status == "entry_triggered"
    assert sig.order_pending is False


def test_pending_limit_order_expiring_unfilled_clears_its_signals_order_pending_flag():
    client = connected_client()
    sig = SignalsSignal.objects.create(
        symbol="EURUSDm", direction="buy", entry_price=1.0400, sl_price=1.0390,
        reason="x", risk_status="GREEN", risk_reason="x", suggested_volume=0.1,
        status="active", order_pending=True, expires_at=timezone.now() + timezone.timedelta(minutes=60),
        mode="auto", source="card_trade",
    )
    order = PendingOrder.objects.create(
        symbol="EURUSDm", direction="buy", volume=0.1, limit_price=1.0400,
        sl=1.0390, tp=1.0420, expires_at=timezone.now() + timezone.timedelta(minutes=60), signal=sig,
    )
    process_pending_orders(client, now=timezone.now())
    order.refresh_from_db()

    client.order_cancel(order.ticket)  # simulates the broker dropping it on its own
    process_pending_orders(client, now=timezone.now())

    sig.refresh_from_db()
    assert sig.status == "active"
    assert sig.trade_id is None
    assert sig.order_pending is False


def test_pending_limit_order_dropped_by_the_broker_with_no_fill_is_marked_expired():
    # No simulate_pending_order_fill call here — the broker's own
    # ORDER_TIME_SPECIFIED cancelled it and nothing opened.
    client = connected_client()
    order = PendingOrder.objects.create(
        symbol="EURUSDm", direction="buy", volume=0.1, limit_price=1.0400,
        sl=1.0390, tp=1.0420, expires_at=timezone.now() + timezone.timedelta(minutes=60),
    )
    process_pending_orders(client, now=timezone.now())
    order.refresh_from_db()

    client.order_cancel(order.ticket)  # simulates the broker dropping it on its own
    process_pending_orders(client, now=timezone.now())
    order.refresh_from_db()
    assert order.status == "expired"
    assert not Trade.objects.filter(symbol="EURUSDm").exists()
