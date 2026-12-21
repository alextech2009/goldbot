"""FR-RISK-19: tightening a risk setting applies immediately, loosening one
waits for the next trading day.
"""

from datetime import datetime, timezone as dt_timezone

import pytest

from risk.settings_gate import set_risk_setting

pytestmark = pytest.mark.django_db

WEDNESDAY_NOON = datetime(2026, 1, 7, 12, 0, tzinfo=dt_timezone.utc)
FRIDAY_NOON = datetime(2026, 1, 9, 12, 0, tzinfo=dt_timezone.utc)


def test_tightening_a_lower_is_tighter_setting_applies_immediately():
    # risk_max_risk_pct defaults to 2.0; lowering it is tighter.
    row = set_risk_setting("max_risk_pct", 1.0, now=WEDNESDAY_NOON)
    assert row.effective_from == WEDNESDAY_NOON


def test_loosening_a_lower_is_tighter_setting_waits_for_next_trading_day():
    set_risk_setting("max_risk_pct", 2.0, now=WEDNESDAY_NOON)
    row = set_risk_setting("max_risk_pct", 3.0, now=WEDNESDAY_NOON)
    assert row.effective_from > WEDNESDAY_NOON
    assert row.effective_from.weekday() < 5


def test_tightening_a_higher_is_tighter_setting_applies_immediately():
    # risk_reward_min defaults to 1.5; raising it is tighter.
    row = set_risk_setting("reward_min", 2.0, now=WEDNESDAY_NOON)
    assert row.effective_from == WEDNESDAY_NOON


def test_loosening_a_higher_is_tighter_setting_waits():
    set_risk_setting("reward_min", 2.0, now=WEDNESDAY_NOON)
    row = set_risk_setting("reward_min", 1.0, now=WEDNESDAY_NOON)
    assert row.effective_from > WEDNESDAY_NOON


def test_loosening_over_a_weekend_skips_to_monday():
    row = set_risk_setting("max_risk_pct", 100.0, now=FRIDAY_NOON)
    assert row.effective_from.weekday() == 0  # Monday
    assert row.effective_from.date() > FRIDAY_NOON.date()


def test_key_accepts_the_risk_prefix_too():
    row = set_risk_setting("risk_max_risk_pct", 1.0, now=WEDNESDAY_NOON)
    assert row.effective_from == WEDNESDAY_NOON


def test_tightening_a_dict_setting_applies_immediately():
    row = set_risk_setting(
        "spread_max_points", {"XAUUSDm": 30, "EURUSDm": 20}, now=WEDNESDAY_NOON,
    )
    assert row.effective_from == WEDNESDAY_NOON


def test_loosening_a_dict_setting_waits():
    row = set_risk_setting(
        "spread_max_points", {"XAUUSDm": 100, "EURUSDm": 20}, now=WEDNESDAY_NOON,
    )
    assert row.effective_from > WEDNESDAY_NOON


def test_unchanged_value_applies_immediately():
    set_risk_setting("max_risk_pct", 2.0, now=WEDNESDAY_NOON)
    row = set_risk_setting("max_risk_pct", 2.0, now=WEDNESDAY_NOON)
    assert row.effective_from == WEDNESDAY_NOON


def test_brand_new_key_with_no_default_applies_immediately():
    # No config.DEFAULTS entry at all yet -> get_setting() raises, current
    # is treated as None, and the first write always applies immediately.
    row = set_risk_setting("totally_unknown_key", 5, now=WEDNESDAY_NOON)
    assert row.effective_from == WEDNESDAY_NOON


def test_setting_with_no_registered_direction_raises_on_change():
    # risk_kill_switch_locked has a default in config.DEFAULTS (so a
    # "current" value exists from the first call already), but isn't
    # registered in either tighten/loosen direction map or the dict-setting
    # set — changing it must raise rather than silently guess a direction.
    with pytest.raises(KeyError):
        set_risk_setting("kill_switch_locked", True, now=WEDNESDAY_NOON)
