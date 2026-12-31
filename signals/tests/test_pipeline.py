import pytest
from django.utils import timezone

from core.models import AccountSnapshot, Tick
from core.settings_store import set_setting
from marketdata.models import SymbolSpec
from mt5.mock_client import MockMT5Client
from priceaction.models import PriceActionSnapshot
from signals.models import Signal, SignalEvent, SignalTarget
from signals.pipeline import publish_signal_from_pipeline
from strategy.engine import SignalResult

pytestmark = pytest.mark.django_db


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


def seed_analysis_cache(symbol="EURUSDm"):
    AccountSnapshot.objects.update_or_create(
        pk=1, defaults={
            "balance": 1000.0, "equity": 1000.0, "currency": "USD", "peak_equity": 1000.0,
            "margin_used": 0.0, "margin_free": 1000.0, "margin_level_pct": 0.0, "leverage": 100,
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


def test_duplicate_same_symbol_and_direction_within_window_is_skipped():
    client = connected_client()
    seed_analysis_cache()
    first = publish_signal_from_pipeline(client, buy_signal(), 75.0, "gemini", mode="signals_only")
    assert first is not None
    second = publish_signal_from_pipeline(client, buy_signal(), 75.0, "gemini", mode="signals_only")
    assert second is None
    assert Signal.objects.count() == 1


def test_different_direction_is_not_blocked_by_the_duplicate_guard():
    client = connected_client()
    seed_analysis_cache()
    publish_signal_from_pipeline(client, buy_signal(), 75.0, "gemini", mode="signals_only")
    sell = buy_signal(direction="sell", entry_price=1.0500, sl_price=1.0510, tp_price=1.0485)
    second = publish_signal_from_pipeline(client, sell, 75.0, "gemini", mode="signals_only")
    assert second is not None
    assert Signal.objects.count() == 2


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
