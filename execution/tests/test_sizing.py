import pytest

from execution.sizing import ACCOUNT_TOO_SMALL_MESSAGE, calculate_volume


def test_calculates_lot_from_risk_budget_and_sl_distance():
    # $40 budget, SL 10 points away (points = 10 / 0.01 = 1000), $1/point/lot
    # -> raw volume = 40 / (1000 * 1) = 0.04 lots.
    volume, message = calculate_volume(
        risk_budget_usd=40.0, sl_distance=10.0, tick_value=1.0,
        volume_min=0.01, volume_max=50.0, volume_step=0.01, point=0.01,
    )
    assert volume == pytest.approx(0.04)
    assert message == "OK"


def test_rounds_down_to_the_volume_step():
    # raw volume = 50 / (1000 * 1) = 0.05 -> but step is 0.02, so it must
    # round down to 0.04, never up to 0.06.
    volume, _ = calculate_volume(
        risk_budget_usd=50.0, sl_distance=10.0, tick_value=1.0,
        volume_min=0.01, volume_max=50.0, volume_step=0.02, point=0.01,
    )
    assert volume == pytest.approx(0.04)


def test_clamps_to_volume_max():
    volume, _ = calculate_volume(
        risk_budget_usd=100_000.0, sl_distance=1.0, tick_value=1.0,
        volume_min=0.01, volume_max=5.0, volume_step=0.01, point=0.01,
    )
    assert volume == 5.0


def test_account_too_small_when_even_the_minimum_lot_exceeds_budget():
    volume, message = calculate_volume(
        risk_budget_usd=0.50, sl_distance=15.0, tick_value=1.0,
        volume_min=0.01, volume_max=50.0, volume_step=0.01, point=0.01,
    )
    assert volume is None
    assert message == ACCOUNT_TOO_SMALL_MESSAGE


def test_passes_exactly_at_the_minimum_volume_boundary():
    # raw volume lands exactly on volume_min.
    volume, message = calculate_volume(
        risk_budget_usd=15.0, sl_distance=15.0, tick_value=1.0,
        volume_min=0.01, volume_max=50.0, volume_step=0.01, point=0.01,
    )
    assert volume == pytest.approx(0.01)
    assert message == "OK"


def test_invalid_sl_distance_returns_none():
    volume, message = calculate_volume(
        risk_budget_usd=40.0, sl_distance=0.0, tick_value=1.0,
        volume_min=0.01, volume_max=50.0, volume_step=0.01, point=0.01,
    )
    assert volume is None
    assert "invalid" in message.lower()


def test_account_too_small_after_rounding_down_below_the_minimum():
    # raw volume (0.051) clears volume_min (0.05) before rounding, but the
    # 0.04 volume_step rounds it down to 0.04 lots, which is below the
    # minimum — still "account too small", just caught after rounding.
    volume, message = calculate_volume(
        risk_budget_usd=51.0, sl_distance=10.0, tick_value=1.0,
        volume_min=0.05, volume_max=50.0, volume_step=0.04, point=0.01,
    )
    assert volume is None
    assert message == ACCOUNT_TOO_SMALL_MESSAGE


def test_invalid_point_returns_none():
    volume, message = calculate_volume(
        risk_budget_usd=40.0, sl_distance=10.0, tick_value=1.0,
        volume_min=0.01, volume_max=50.0, volume_step=0.01, point=0.0,
    )
    assert volume is None
    assert "invalid" in message.lower()
