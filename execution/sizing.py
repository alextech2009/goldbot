"""FR-EXEC-01: position sizing.

lot = risk budget ÷ (SL distance × value per point), rounded DOWN to the
symbol's volume_step and clamped to volume_min/volume_max. If even
volume_min would risk more than the budget allows, there's no valid size —
the caller skips the trade with "account too small for this stop" (common
on a small account trading gold; EUR/USD's smaller point value is the
spec's own suggested alternative).
"""

import math

ACCOUNT_TOO_SMALL_MESSAGE = "Account too small for this stop."


def calculate_volume(
    risk_budget_usd: float, sl_distance: float, tick_value: float,
    volume_min: float, volume_max: float, volume_step: float,
    point: float,
):
    """Returns (volume, message). volume is None, with
    ACCOUNT_TOO_SMALL_MESSAGE, when no valid lot size fits the budget.
    """
    if sl_distance <= 0 or point <= 0 or tick_value <= 0:
        return None, "Invalid stop distance."

    points = sl_distance / point
    raw_volume = risk_budget_usd / (points * tick_value)
    if raw_volume < volume_min:
        return None, ACCOUNT_TOO_SMALL_MESSAGE

    steps = math.floor(raw_volume / volume_step + 1e-9)
    volume = min(round(steps * volume_step, 8), volume_max)
    if volume < volume_min:
        return None, ACCOUNT_TOO_SMALL_MESSAGE

    return volume, "OK"
