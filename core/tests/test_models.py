import pytest
from django.utils import timezone

from core.models import BotHeartbeat, InstrumentSettings
from core.settings_store import set_setting

pytestmark = pytest.mark.django_db


def test_beat_records_the_server_time_when_given():
    now = timezone.now()
    heartbeat = BotHeartbeat.beat(mt5_connected=True, server_time=now)
    assert heartbeat.last_server_time == now


def test_beat_without_a_server_time_preserves_the_last_known_one():
    now = timezone.now()
    BotHeartbeat.beat(mt5_connected=True, server_time=now)

    heartbeat = BotHeartbeat.beat(mt5_connected=True)  # e.g. a loop iteration with no fresh tick

    assert heartbeat.last_server_time == now


# --- InstrumentSettings -----------------------------------------------------

def test_for_symbol_creates_auto_trade_defaults_for_the_original_symbols():
    xau = InstrumentSettings.for_symbol("XAUUSD")
    eur = InstrumentSettings.for_symbol("EURUSD")
    assert xau.mode == "auto"
    assert eur.mode == "auto"
    assert xau.enabled is True


def test_for_symbol_creates_signals_only_defaults_for_the_new_symbols():
    jpy = InstrumentSettings.for_symbol("USDJPY")
    btc = InstrumentSettings.for_symbol("BTCUSD")
    assert jpy.mode == "signals_only"
    assert btc.mode == "signals_only"
    assert btc.max_risk_pct == 1.0


def test_for_symbol_is_idempotent_and_does_not_reset_a_saved_change():
    instrument = InstrumentSettings.for_symbol("USDJPY")
    instrument.mode = "auto"
    instrument.save()

    again = InstrumentSettings.for_symbol("USDJPY")

    assert again.mode == "auto"
    assert InstrumentSettings.objects.filter(symbol="USDJPY").count() == 1


def test_effective_max_risk_pct_falls_back_to_the_global_setting():
    set_setting("risk_max_risk_pct", 2.0)
    instrument = InstrumentSettings.for_symbol("XAUUSD")

    assert instrument.effective_max_risk_pct() == 2.0


def test_effective_max_risk_pct_is_never_above_the_global_cap():
    set_setting("risk_max_risk_pct", 2.0)
    instrument = InstrumentSettings.for_symbol("BTCUSD")
    instrument.max_risk_pct = 5.0
    instrument.save()

    assert instrument.effective_max_risk_pct() == 2.0


def test_effective_max_risk_pct_uses_a_lower_override():
    set_setting("risk_max_risk_pct", 2.0)
    instrument = InstrumentSettings.for_symbol("BTCUSD")

    assert instrument.effective_max_risk_pct() == 1.0
