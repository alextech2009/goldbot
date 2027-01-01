from strategy import remediation
from strategy.engine import CheckResult


def _check(rule_id, label, passed, data):
    return CheckResult(rule_id=rule_id, label=label, passed=passed, reason="", data=data)


# --- is_near_miss -----------------------------------------------------------

def test_is_near_miss_true_when_within_ten_percent_of_the_limit():
    check = _check("STRAT-03", "Market regime (ADX/ATR)", False, {"adx": 18.9, "adx_min": 20.0})
    assert remediation.is_near_miss(check)


def test_is_near_miss_false_when_far_from_the_limit():
    check = _check("STRAT-03", "Market regime (ADX/ATR)", False, {"adx": 10.0, "adx_min": 20.0})
    assert not remediation.is_near_miss(check)


def test_is_near_miss_false_for_a_passed_check():
    check = _check("STRAT-03", "Market regime (ADX/ATR)", True, {"adx": 25.0, "adx_min": 20.0})
    assert not remediation.is_near_miss(check)


def test_is_near_miss_false_for_a_rule_with_no_known_value_limit_pair():
    check = _check("STRAT-00", "Market hours", False, {})
    assert not remediation.is_near_miss(check)


# --- near_miss_summary -------------------------------------------------------

def test_near_miss_summary_reports_the_single_near_miss():
    checks = [
        _check("STRAT-00", "Market hours", True, {}),
        _check("STRAT-03", "Market regime (ADX/ATR)", False, {"adx": 18.9, "adx_min": 20.0}),
        _check("STRAT-07", "Spread", True, {}),
    ]
    summary = remediation.near_miss_summary(checks)
    assert summary == "Almost: only Market regime (ADX/ATR) is short (18.9 / 20.0)."


def test_near_miss_summary_none_when_more_than_one_check_failed():
    checks = [
        _check("STRAT-03", "Market regime (ADX/ATR)", False, {"adx": 18.9, "adx_min": 20.0}),
        _check("STRAT-07", "Spread", False, {"spread_points": 60, "max_points": 50}),
    ]
    assert remediation.near_miss_summary(checks) is None


def test_near_miss_summary_none_when_nothing_failed():
    checks = [_check("STRAT-00", "Market hours", True, {})]
    assert remediation.near_miss_summary(checks) is None


def test_near_miss_summary_none_when_the_single_failure_is_not_a_near_miss():
    checks = [_check("STRAT-03", "Market regime (ADX/ATR)", False, {"adx": 5.0, "adx_min": 20.0})]
    assert remediation.near_miss_summary(checks) is None


# --- suggest_fix --------------------------------------------------------------

def test_suggest_fix_returns_empty_string_for_a_passed_check():
    check = _check("STRAT-03", "Market regime (ADX/ATR)", True, {"adx": 25.0, "adx_min": 20.0})
    assert remediation.suggest_fix(check, {}) == ""


def test_suggest_fix_adx_mentions_the_minimum():
    check = _check("STRAT-03", "Market regime (ADX/ATR)", False, {"adx": 16.5, "adx_min": 20.0})
    assert "20" in remediation.suggest_fix(check, {})


def test_suggest_fix_session_mentions_the_window():
    check = _check("STRAT-01", "Trading session", False, {})
    fix = remediation.suggest_fix(check, {"session_start": "14:00", "session_end": "18:00"})
    assert "14:00" in fix and "18:00" in fix


def test_suggest_fix_spread_mentions_the_limit():
    check = _check("STRAT-07", "Spread", False, {"spread_points": 60, "max_points": 50})
    assert "50" in remediation.suggest_fix(check, {})


def test_suggest_fix_reward_risk_mentions_the_minimum():
    check = _check("STRAT-RR", "Reward:risk", False, {"r_multiple": 1.1, "min_r": 1.5})
    assert "1.5" in remediation.suggest_fix(check, {})


def test_suggest_fix_never_raises_for_an_unknown_rule_id():
    check = _check("STRAT-MYSTERY", "Unknown", False, {})
    assert remediation.suggest_fix(check, {}) == ""
