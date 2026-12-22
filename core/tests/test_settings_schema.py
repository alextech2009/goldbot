from config import DEFAULTS
from core.settings_schema import SETTINGS_SCHEMA, all_fields, find_field


def test_every_schema_key_has_a_registered_default():
    for field in all_fields():
        assert field.key in DEFAULTS, f"{field.key} has no entry in config.DEFAULTS"


def test_no_duplicate_keys_across_groups():
    keys = [f.key for f in all_fields()]
    assert len(keys) == len(set(keys))


def test_find_field_returns_none_for_unknown_key():
    assert find_field("not_a_real_setting") is None


def test_find_field_returns_the_matching_field():
    field = find_field("risk_max_risk_pct")
    assert field is not None
    assert field.is_risk is True


def test_every_group_has_at_least_one_field():
    for group in SETTINGS_SCHEMA:
        assert len(group.fields) > 0
