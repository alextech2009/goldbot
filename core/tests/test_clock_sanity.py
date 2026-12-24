from core.clock_sanity import check_clock_drift


def test_matching_clocks_are_not_off():
    result = check_clock_drift(server_time=1000.0, now=1000.5)
    assert result["is_off"] is False


def test_a_large_gap_is_flagged():
    result = check_clock_drift(server_time=1000.0, now=1120.0)
    assert result["is_off"] is True
    assert result["drift_seconds"] == 120.0


def test_a_negative_drift_is_also_flagged():
    result = check_clock_drift(server_time=1200.0, now=1000.0)
    assert result["is_off"] is True
    assert result["drift_seconds"] == -200.0


def test_exactly_at_the_threshold_is_not_off():
    result = check_clock_drift(server_time=1000.0, now=1060.0)
    assert result["is_off"] is False
