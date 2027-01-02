from datetime import UTC, datetime, timedelta

import pytest
from django.utils import timezone

# A fixed, ordinary Wednesday — never near FR-RISK-16's Friday-close/weekend
# edge, for the handful of tests below that need publish_signal_from_pipeline
# to resolve a deterministic risk verdict regardless of when this is run.
_NOW = datetime(2025, 6, 4, 14, 0, tzinfo=UTC)

from core.models import AccountSnapshot, NotificationEvent, Tick
from core.settings_store import set_setting
from journal.models import Trade
from marketdata.models import CandleBar, SymbolSpec
from mt5.mock_client import MockMT5Client
from priceaction.models import PriceActionSnapshot
from signals.models import Signal, SignalEvent, SignalTarget
from signals.pipeline import publish_signal_from_pipeline
from strategy.context import StrategyContext
from strategy.engine import SignalResult

pytestmark = pytest.mark.django_db

_CTX_SETTINGS = {
    "session_start": "00:00", "session_end": "23:59", "max_run_minutes": 1440,
    "adx_min": 20.0, "atr_percentile_min": 20.0, "atr_percentile_max": 90.0,
    "pullback_atr_mult": 0.3, "rsi_overbought": 75.0, "rsi_oversold": 25.0,
    "news_confidence_min_pct": 60.0, "spread_max_points": {},
    "tp_min_r": 1.5, "recent_momentum_check_enabled": False,
}


def _ctx(symbol="EURUSDm", now=None):
    now = now or timezone.now()
    return StrategyContext(
        symbol=symbol, now=now, bid=1.0500, ask=1.0501, spread_points=10.0, point=0.00001,
        h1_candles=[], m15_candles=[], m5_candles=[],
        news_blackout_active=False, news_bias=None, news_confidence_pct=None, settings=_CTX_SETTINGS,
    )


class BiggerBalanceClient(MockMT5Client):
    """Mirrors execution.tests.test_pipeline's subclass of the same name —
    the production mock's ~$33 demo balance is too small to size even a
    broker-minimum stop.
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


def seed_analysis_cache(symbol="EURUSDm", margin_free=1000.0):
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


def seed_small_atr_candles(symbol="EURUSDm", timeframe="M15", count=20):
    """Mirrors execution.tests.test_pipeline's helper — without any cached
    candles, FR-RISK-05 ("not enough price history to compute ATR") always
    fails closed, which would make every verdict RED regardless of the
    scenario under test.
    """
    base_time = 1_700_000_000
    rows = [
        CandleBar(
            symbol=symbol, timeframe=timeframe, time=base_time + i * 900,
            open=1.05, high=1.0505, low=1.0495, close=1.0502, volume=10,
        )
        for i in range(count)
    ]
    CandleBar.objects.bulk_create(rows)


def buy_signal(**overrides):
    base = {"symbol": "EURUSDm", "direction": "buy", "reason": "ok", "entry_price": 1.0500, "sl_price": 1.0490, "tp_price": 1.0515}
    base.update(overrides)
    return SignalResult(**base)


def test_publishes_a_signal_and_target_when_everything_is_available():
    client = connected_client()
    seed_analysis_cache()
    created = publish_signal_from_pipeline(client, buy_signal(), 75.0, "gemini", mode="signals_only")
    assert created is not None
    assert created.symbol == "EURUSDm"
    assert created.confidence_pct == 75.0
    assert created.provider == "gemini"
    assert created.mode == "signals_only"
    assert created.status in ("active", "rejected")
    assert SignalTarget.objects.filter(signal=created).count() == 1
    assert SignalEvent.objects.filter(signal=created, event_type="created").exists()


def test_confidence_below_minimum_is_skipped():
    client = connected_client()
    seed_analysis_cache()
    set_setting("sig_min_confidence_pct", 80.0)
    created = publish_signal_from_pipeline(client, buy_signal(), 50.0, "gemini", mode="signals_only")
    assert created is None
    assert Signal.objects.count() == 0


def test_no_ai_confidence_is_not_gated():
    client = connected_client()
    seed_analysis_cache()
    set_setting("sig_min_confidence_pct", 80.0)
    created = publish_signal_from_pipeline(client, buy_signal(), None, "", mode="signals_only")
    assert created is not None


def test_instrument_override_can_raise_the_confidence_floor_above_the_global_one():
    """Proves InstrumentSettings.min_confidence_pct actually changes
    publish behaviour: confidence 70% clears the 60% global floor but
    not a per-symbol override that demands 80%.
    """
    from core.models import InstrumentSettings

    client = connected_client()
    seed_analysis_cache()
    set_setting("sig_min_confidence_pct", 60.0)
    instrument = InstrumentSettings.for_symbol("EURUSD")
    instrument.min_confidence_pct = 80.0
    instrument.save()

    created = publish_signal_from_pipeline(client, buy_signal(), 70.0, "gemini", mode="signals_only")

    assert created is None
    assert Signal.objects.count() == 0


def test_instrument_override_can_never_lower_the_confidence_floor_below_the_global_one():
    from core.models import InstrumentSettings

    client = connected_client()
    seed_analysis_cache()
    set_setting("sig_min_confidence_pct", 60.0)
    instrument = InstrumentSettings.for_symbol("EURUSD")
    instrument.min_confidence_pct = 30.0  # below the global floor
    instrument.save()

    created = publish_signal_from_pipeline(client, buy_signal(), 50.0, "gemini", mode="signals_only")

    assert created is None
    assert Signal.objects.count() == 0


def test_duplicate_same_symbol_and_direction_within_window_is_skipped():
    client = connected_client()
    seed_analysis_cache()
    first = publish_signal_from_pipeline(client, buy_signal(), 75.0, "gemini", mode="signals_only")
    assert first is not None
    second = publish_signal_from_pipeline(client, buy_signal(), 75.0, "gemini", mode="signals_only")
    assert second is None
    assert Signal.objects.count() == 1


def test_different_direction_on_same_symbol_is_blocked_as_hedging():
    # SIG-14 superseded the old duplicate-only guard: while an active signal
    # exists for a symbol, an opposite-direction signal on that symbol is
    # now blocked as hedging, not just as a same-direction duplicate.
    client = connected_client()
    seed_analysis_cache()
    Signal.objects.create(
        symbol="EURUSDm", direction="buy", entry_price=1.0500, sl_price=1.0490,
        risk_status="GREEN", risk_reason="", status="active", suggested_volume=0.01,
        expires_at=timezone.now() + timedelta(minutes=60), mode="signals_only",
    )
    sell = buy_signal(direction="sell", entry_price=1.0500, sl_price=1.0510, tp_price=1.0485)
    second = publish_signal_from_pipeline(client, sell, 75.0, "gemini", mode="signals_only")
    assert second is None
    assert Signal.objects.count() == 1


def test_different_direction_on_a_different_symbol_is_not_blocked():
    client = connected_client()
    seed_analysis_cache("EURUSDm")
    seed_analysis_cache("XAUUSDm")
    publish_signal_from_pipeline(client, buy_signal(), 75.0, "gemini", mode="signals_only")
    sell = buy_signal(symbol="XAUUSDm", direction="sell", entry_price=2650.0, sl_price=2655.0, tp_price=2640.0)
    second = publish_signal_from_pipeline(client, sell, 75.0, "gemini", mode="signals_only")
    assert second is not None
    assert Signal.objects.count() == 2


def _make_active_signal(symbol, direction):
    Signal.objects.create(
        symbol=symbol, direction=direction, entry_price=1.0, sl_price=0.99,
        risk_status="GREEN", risk_reason="", status="active", suggested_volume=0.01,
        expires_at=timezone.now() + timedelta(minutes=60), mode="signals_only",
    )


# --- several-signals-at-once (SIG-13/14/15) ---------------------------------

def test_max_active_signals_cap_blocks_a_new_publish():
    client = connected_client()
    seed_analysis_cache()
    set_setting("sig_max_active", 1)
    _make_active_signal("XAUUSDm", "buy")
    created = publish_signal_from_pipeline(client, buy_signal(), 75.0, "gemini", mode="signals_only")
    assert created is None
    assert Signal.objects.count() == 1


def test_max_per_day_cap_blocks_a_new_publish():
    client = connected_client()
    seed_analysis_cache()
    set_setting("sig_max_per_day", 1)
    publish_signal_from_pipeline(client, buy_signal(), 75.0, "gemini", mode="signals_only")
    sell = buy_signal(symbol="XAUUSDm", direction="sell", entry_price=2650.0, sl_price=2655.0, tp_price=2640.0)
    second = publish_signal_from_pipeline(client, sell, 75.0, "gemini", mode="signals_only")
    assert second is None
    assert Signal.objects.count() == 1


def test_combined_risk_softens_a_clean_verdict_to_amber_without_blocking_creation():
    client = connected_client()
    seed_analysis_cache()
    seed_small_atr_candles()
    # A smaller risk-per-trade % keeps the sized volume's margin usage
    # comfortably under FR-RISK-13's ceiling, so the only thing standing
    # between this signal and a clean verdict is the combined-risk check.
    set_setting("risk_max_risk_pct", 1.0)
    # A tiny combined-risk multiplier makes even a single signal's own $
    # risk exceed the combined limit, forcing the AMBER override.
    set_setting("sig_combined_risk_mult", 0.0)
    created = publish_signal_from_pipeline(client, buy_signal(), 75.0, "gemini", mode="signals_only", now=_NOW)
    assert created is not None
    assert created.risk_status == "AMBER"
    assert "combined risk" in created.risk_reason.lower()
    assert created.status == "active"
    assert NotificationEvent.objects.filter(kind="new_signal", symbol=created.symbol).exists()


def test_combined_risk_never_overrides_an_existing_red_verdict():
    client = connected_client()
    seed_analysis_cache()
    set_setting("risk_kill_switch_locked", True)
    set_setting("sig_combined_risk_mult", 0.0)
    created = publish_signal_from_pipeline(client, buy_signal(), 75.0, "gemini", mode="signals_only")
    assert created is not None
    assert created.risk_status == "RED"
    assert created.status == "rejected"
    assert not NotificationEvent.objects.filter(kind="new_signal").exists()


def test_sizing_failure_skips_cleanly():
    client = connected_client()
    seed_analysis_cache()
    # A huge SL distance makes the $ risk far exceed any sane budget.
    oversized = buy_signal(entry_price=1.0500, sl_price=0.0001)
    created = publish_signal_from_pipeline(client, oversized, 75.0, "gemini", mode="signals_only")
    assert created is None
    assert Signal.objects.count() == 0


def test_analyze_trade_unavailable_skips_cleanly_without_cache():
    client = connected_client()
    # No seed_analysis_cache() call — analyze_trade.available will be False.
    created = publish_signal_from_pipeline(client, buy_signal(), 75.0, "gemini", mode="signals_only")
    assert created is None
    assert Signal.objects.count() == 0


def test_global_open_risk_cap_alone_downgrades_a_signal_to_amber_not_red():
    client = connected_client()
    seed_analysis_cache()
    seed_small_atr_candles()
    # A huge pre-existing open position, on a symbol with no USD-group
    # correlation to EUR/USD, pushes total open risk past the global cap
    # — and nothing else — so this is a clean test of the downgrade alone.
    SymbolSpec.objects.update_or_create(
        symbol="BTCUSDm", defaults={
            "point": 0.01, "contract_size": 1.0, "tick_value": 1.0, "trade_stops_level": 500,
            "volume_min": 0.01, "volume_max": 10.0, "volume_step": 0.01,
        },
    )
    set_setting("risk_margin_usage_max_pct", 99.0)  # isolate the global-risk-cap downgrade alone
    Trade.objects.create(
        ticket=999, symbol="BTCUSDm", direction="buy", volume=1.0,
        open_price=45000.0, sl=44000.0, tp=47000.0, initial_sl_distance=1000.0,
        opened_at=timezone.now(), is_demo=True,
    )
    created = publish_signal_from_pipeline(client, buy_signal(), 75.0, "gemini", mode="signals_only", now=_NOW)
    assert created is not None
    assert created.risk_status == "AMBER"
    assert "risk-multi-01" in created.risk_reason.lower()
    assert "global cap" in created.risk_reason.lower()
    assert created.status == "active"


def test_red_verdict_is_stored_as_rejected_status():
    client = connected_client()
    seed_analysis_cache()
    set_setting("risk_kill_switch_locked", True)
    created = publish_signal_from_pipeline(client, buy_signal(), 75.0, "gemini", mode="signals_only")
    assert created is not None
    assert created.risk_status == "RED"
    assert created.status == "rejected"


# --- multi-target (SIG-06/07) -----------------------------------------------

def test_real_key_levels_beyond_tp1_become_tp2_and_tp3():
    client = connected_client()
    seed_analysis_cache()
    PriceActionSnapshot.objects.create(
        symbol="EURUSDm", computed_at=timezone.now(),
        summary={"levels": {"week_high": 1.0520, "round_above": 1.0530}},
    )
    created = publish_signal_from_pipeline(client, buy_signal(), 75.0, "gemini", mode="signals_only")
    assert created is not None
    targets = list(SignalTarget.objects.filter(signal=created).order_by("target_index"))
    prices = [t.price for t in targets]
    assert prices == [1.0515, 1.0520, 1.0530]
    assert round(sum(t.lot for t in targets), 8) == created.suggested_volume
    assert all(t.r_multiple is not None for t in targets)


def test_too_small_to_split_collapses_to_single_target_and_says_so():
    client = connected_client()
    seed_analysis_cache()
    PriceActionSnapshot.objects.create(
        symbol="EURUSDm", computed_at=timezone.now(),
        summary={"levels": {"week_high": 1.0520, "round_above": 1.0530}},
    )
    # A balance tiny enough that sizing still succeeds at volume_min, but
    # splitting it three ways would round below volume_min.
    set_setting("risk_max_risk_pct", 0.15)
    created = publish_signal_from_pipeline(client, buy_signal(), 75.0, "gemini", mode="signals_only")
    assert created is not None
    assert SignalTarget.objects.filter(signal=created).count() == 1
    assert "single target" in created.reason


def test_source_defaults_to_pipeline_and_can_be_overridden():
    client = connected_client()
    seed_analysis_cache()
    created = publish_signal_from_pipeline(client, buy_signal(), 75.0, "gemini", mode="signals_only")
    assert created.source == "pipeline"

    seed_analysis_cache(symbol="XAUUSDm")
    second = buy_signal(symbol="XAUUSDm", entry_price=2650.0, sl_price=2640.0, tp_price=2670.0)
    created_override = publish_signal_from_pipeline(
        client, second, 75.0, "gemini", mode="signals_only", source="manual_generate",
    )
    assert created_override.source == "manual_generate"


def test_scores_are_unavailable_without_a_context():
    client = connected_client()
    seed_analysis_cache()
    created = publish_signal_from_pipeline(client, buy_signal(), 75.0, "gemini", mode="signals_only")
    assert created.checklist_score_pct is None
    assert created.adx_at_creation is None
    assert created.session_label != ""


def test_checklist_score_is_computed_when_a_context_is_given():
    client = connected_client()
    seed_analysis_cache()
    created = publish_signal_from_pipeline(
        client, buy_signal(), 75.0, "gemini", mode="signals_only", ctx=_ctx(),
    )
    assert created.checklist_score_pct is not None
    assert 0.0 <= created.checklist_score_pct <= 100.0
    assert created.adx_at_creation is not None
    assert created.overall_score_pct is not None
