"""PA-06 session activity: today's range so far against the ADR, turned into
a 0-100 "energy" meter (0 sluggish, 50 normal for the time of day, 100 very
active).
"""

from priceaction import rules
from priceaction.util import candle_range


def analyse_energy(today, adr20: float | None, now_ts: float) -> dict:
    if today is None or not adr20:
        return {"available": False, "reason": "no daily candle or ADR yet"}

    elapsed = (now_ts - today.time) / rules.DAY_SECONDS
    todays_range = candle_range(today)
    result = {
        "available": True,
        "today_range": todays_range,
        "today_range_adr": round(todays_range / adr20, 2),
    }
    if elapsed < rules.ENERGY_MIN_DAY_FRACTION:
        return {**result, "energy": None, "label": "too early in the day to say"}

    pace = todays_range / (adr20 * min(elapsed, 1.0))
    energy = max(0, min(100, round(50 * pace)))
    label = (
        "below normal" if energy < rules.ENERGY_BELOW_NORMAL
        else "above normal" if energy > rules.ENERGY_ABOVE_NORMAL else "normal"
    )
    return {**result, "energy": energy, "label": f"{label} for this hour"}
