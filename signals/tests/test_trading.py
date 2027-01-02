from datetime import timedelta

import pytest
from django.utils import timezone

from core.models import NotificationEvent
from core.settings_store import set_setting
from journal.models import Trade
from marketdata.models import CandleBar
from signals.models import Signal, SignalEvent
from signals.pipeline import publish_signal_from_pipeline
from signals.tests.test_pipeline import _NOW, buy_signal, connected_client, seed_analysis_cache
from signals.trading import TakeSignalError, copy_signal_text, take_signal_trade

pytestmark = pytest.mark.django_db


def seed_wide_atr_candles(symbol="EURUSDm", count=20):
    """A wider ATR than signals.tests.test_pipeline's own helper, so a
    comfortably-sized SL/TP (well clear of FR-RISK-04/05's tight/wide
    bounds) leaves enough slack that take_signal_trade's live-price
    re-check isn't flipped by the mock client's own few-pip-of-a-pip
    tick jitter — the same margin a real few-second price move would
    leave, just made explicit here instead of left to chance.
    """
    base_time = 1_700_000_000
    rows = [
        CandleBar(
            symbol=symbol, timeframe="M15", time=base_time + i * 900,
            open=1.0500, high=1.0520, low=1.0480, close=1.0508, volume=10,
        )
        for i in range(count)
    ]
    CandleBar.objects.bulk_create(rows)


def published_signal(client, *, confidence=75.0, margin_free=1000.0, **overrides):
    # A smaller risk-per-trade % keeps the sized volume's margin usage
    # under FR-RISK-13's ceiling by default, so the only thing left to
    # vary is whatever the test itself sets up (AMBER via combined risk,
    # RED via `margin_free` below — message-2 amendment: FR-RISK-13 is
    # one of the few rules still a hard block, so it's what simulates a
    # RED verdict here now). sl/tp give 2R headroom on a 0.006 stop —
    # FR-RISK-05 allows up to 3xATR(0.004) = 0.012.
    set_setting("risk_max_risk_pct", 1.0)
    seed_analysis_cache(margin_free=margin_free)
    seed_wide_atr_candles()
    defaults = {"entry_price": 1.0500, "sl_price": 1.0440, "tp_price": 1.0620}
    defaults.update(overrides)
    created = publish_signal_from_pipeline(
        client, buy_signal(**defaults), confidence, "gemini", mode="signals_only", now=_NOW,
    )
    assert created is not None
    return created


def make_bare_signal(**overrides):
    defaults = {
        "symbol": "EURUSDm", "direction": "buy", "entry_price": 1.0500, "sl_price": 1.0490,
        "risk_status": "GREEN", "risk_reason": "", "status": "active", "suggested_volume": 0.01,
        "expires_at": timezone.now() + timedelta(minutes=60), "mode": "signals_only",
    }
    defaults.update(overrides)
    return Signal.objects.create(**defaults)


# --- take_signal_trade (SIG-25/27) ------------------------------------------

def test_takes_a_non_red_signal_and_links_the_trade():
    client = connected_client()
    sig = published_signal(client)
    assert sig.status == "active"
    assert sig.risk_status != "RED"

    # confirmed_amber=True is a no-op unless risk_status is actually AMBER,
    # so this covers whichever of GREEN/AMBER the EV calc happens to land
    # on in this environment without the test being tied to which one.
    trade = take_signal_trade(client, sig, confirmed_amber=True, now=_NOW)

    assert isinstance(trade, Trade)
    assert trade.volume == sig.suggested_volume
    sig.refresh_from_db()
    assert sig.trade_id == trade.id
    assert sig.status == "entry_triggered"
    assert sig.entry_triggered_at is not None
    assert SignalEvent.objects.filter(signal=sig, event_type="entry_triggered").exists()


def test_taking_a_signal_notifies_by_default():
    client = connected_client()
    sig = published_signal(client)

    take_signal_trade(client, sig, confirmed_amber=True, now=_NOW)

    assert NotificationEvent.objects.filter(kind="trade_opened", symbol=sig.symbol).exists()


def test_taking_a_signal_respects_the_entry_triggered_toggle():
    set_setting("sig_alert_entry_triggered", False)
    client = connected_client()
    sig = published_signal(client)

    take_signal_trade(client, sig, confirmed_amber=True, now=_NOW)

    assert not NotificationEvent.objects.filter(kind="trade_opened").exists()


def test_rejected_status_signal_cannot_be_taken():
    client = connected_client()
    sig = published_signal(client, margin_free=0.01)  # FR-RISK-13: still a hard block
    assert sig.status == "rejected"
    assert sig.risk_status == "RED"

    with pytest.raises(TakeSignalError, match="not active"):
        take_signal_trade(client, sig)
    assert Trade.objects.count() == 0


def test_red_risk_status_signal_cannot_be_taken_even_if_still_marked_active():
    # Defensive check for a RED signal that's somehow still "active" (the
    # normal publish pipeline never does this — status is always
    # "rejected" alongside a RED verdict), e.g. from direct DB edits.
    client = connected_client()
    sig = make_bare_signal(risk_status="RED", status="active")
    with pytest.raises(TakeSignalError, match="RED"):
        take_signal_trade(client, sig)
    assert Trade.objects.count() == 0


def test_amber_signal_needs_confirmation():
    client = connected_client()
    set_setting("sig_combined_risk_mult", 0.0)  # forces AMBER via the combined-risk override
    sig = published_signal(client)
    assert sig.risk_status == "AMBER"

    with pytest.raises(TakeSignalError, match="confirmation"):
        take_signal_trade(client, sig, confirmed_amber=False)
    assert Trade.objects.count() == 0

    trade = take_signal_trade(client, sig, confirmed_amber=True, now=_NOW)
    assert trade is not None


def test_non_active_signal_cannot_be_taken():
    client = connected_client()
    sig = published_signal(client)
    sig.status = "expired"
    sig.save(update_fields=["status"])

    with pytest.raises(TakeSignalError, match="not active"):
        take_signal_trade(client, sig)


def test_no_targets_cannot_be_taken():
    client = connected_client()
    sig = make_bare_signal()
    with pytest.raises(TakeSignalError, match="targets"):
        take_signal_trade(client, sig)


def test_rejected_by_risk_engine_at_current_price_raises_and_opens_nothing():
    from mt5.client import AccountInfo

    client = connected_client()
    sig = published_signal(client)
    assert sig.status == "active"
    # Degraded only after publish — simulates "no longer passes" at
    # take-time, without needing to fabricate a specific price move.
    # FR-RISK-13 (margin) is still a hard block for a manual trade
    # (message-2 amendment), unlike most other risk rules now.
    client.account_info = lambda: AccountInfo(
        login=1, balance=1000.0, equity=1000.0, currency="USD", leverage=100, is_demo=True,
        margin=0.0, margin_free=0.01, margin_level=0.0,
    )

    with pytest.raises(TakeSignalError):
        take_signal_trade(client, sig, confirmed_amber=True)
    assert Trade.objects.count() == 0
    sig.refresh_from_db()
    assert sig.status == "active"  # left untouched, free to retry


# --- copy_signal_text (SIG-26) ----------------------------------------------

def test_copy_signal_text_format():
    client = connected_client()
    sig = published_signal(client, confidence=72.0)
    text = copy_signal_text(sig)
    assert text.startswith("BUY EURUSDm @")
    assert "SL" in text
    assert "TP1" in text
    assert f"Risk {sig.risk_status}" in text
    assert "Conf 72%" in text


def test_copy_signal_text_handles_no_confidence():
    client = connected_client()
    sig = published_signal(client, confidence=None)
    text = copy_signal_text(sig)
    assert "Conf N/A" in text
