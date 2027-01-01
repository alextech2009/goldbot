import pytest

from core.models import InstrumentSettings
from core.settings_store import set_setting
from risk.context_builder import risk_budget_usd_for_symbol

pytestmark = pytest.mark.django_db


def test_uses_the_global_budget_when_no_instrument_override_is_set():
    set_setting("risk_max_risk_pct", 2.0)
    set_setting("risk_max_risk_abs_usd", 1000.0)
    InstrumentSettings.for_symbol("XAUUSD")  # created with max_risk_pct=None
    assert risk_budget_usd_for_symbol(1000.0, "XAUUSDm") == pytest.approx(20.0)


def test_caps_the_budget_to_btcs_default_one_percent():
    set_setting("risk_max_risk_pct", 2.0)
    set_setting("risk_max_risk_abs_usd", 1000.0)
    InstrumentSettings.for_symbol("BTCUSD")  # default max_risk_pct=1.0
    assert risk_budget_usd_for_symbol(1000.0, "BTCUSDm") == pytest.approx(10.0)


def test_instrument_override_never_raises_the_budget_above_the_global_cap():
    set_setting("risk_max_risk_pct", 2.0)
    set_setting("risk_max_risk_abs_usd", 1000.0)
    instrument = InstrumentSettings.for_symbol("EURUSD")
    instrument.max_risk_pct = 10.0  # way above the global 2% cap
    instrument.save()
    assert risk_budget_usd_for_symbol(1000.0, "EURUSDm") == pytest.approx(20.0)


def test_unrecognized_symbol_falls_back_to_the_plain_global_budget():
    set_setting("risk_max_risk_pct", 2.0)
    set_setting("risk_max_risk_abs_usd", 1000.0)
    assert risk_budget_usd_for_symbol(1000.0, "NOTASYMBOL") == pytest.approx(20.0)
