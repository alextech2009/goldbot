"""Manual JSON-shape validators for every AI response (FR-AI-02).

Plain functions rather than a schema library, consistent with this
project's "no dependency where a few lines of pure Python will do" policy
(the same choice made for marketdata/indicators.py).
"""

from news.symbols import CANONICAL_SYMBOLS

DIRECTIONS = {"bullish", "bearish", "neutral"}
HORIZONS = {"minutes", "hours", "days"}
TRADE_EFFECTS = {"supports", "against", "not_relevant"}


def _is_number(value) -> bool:
    return isinstance(value, (int, float)) and not isinstance(value, bool)


def _valid_effects(effects) -> bool:
    if not isinstance(effects, dict) or set(effects) != set(CANONICAL_SYMBOLS):
        return False
    return all(
        isinstance(effect, dict) and isinstance(effect.get("affects"), bool) and effect.get("direction") in DIRECTIONS
        for effect in effects.values()
    )


def validate_headline_analysis_item(item: dict) -> bool:
    if not isinstance(item, dict):
        return False
    if not isinstance(item.get("index"), int):
        return False
    if not _valid_effects(item.get("effects")):
        return False
    if not isinstance(item.get("why"), str):
        return False
    if not _is_number(item.get("impact_score")) or not (0 <= item["impact_score"] <= 100):
        return False
    if not _is_number(item.get("confidence_pct")) or not (0 <= item["confidence_pct"] <= 100):
        return False
    if item.get("horizon") not in HORIZONS:
        return False
    if item.get("trade_effect") not in TRADE_EFFECTS:
        return False
    return isinstance(item.get("trade_effect_why"), str)


def validate_headline_batch(data, expected_indices: set[int]) -> bool:
    if not isinstance(data, dict) or not isinstance(data.get("analyses"), list):
        return False
    items = data["analyses"]
    if not all(validate_headline_analysis_item(item) for item in items):
        return False
    return {item["index"] for item in items} == expected_indices


def validate_trade_plan(data) -> bool:
    if not isinstance(data, dict):
        return False
    if data.get("bias") not in DIRECTIONS:
        return False
    if not _is_number(data.get("confidence_pct")) or not (0 <= data["confidence_pct"] <= 100):
        return False
    if not isinstance(data.get("reason"), str) or not isinstance(data.get("scenario"), str):
        return False
    for key in ("suggested_sl_price", "suggested_tp_price"):
        value = data.get(key)
        if value is not None and not _is_number(value):
            return False
    return True


def validate_briefing(data) -> bool:
    if not isinstance(data, dict):
        return False
    if not isinstance(data.get("drivers"), str) or not isinstance(data.get("big_players"), str):
        return False
    if not isinstance(data.get("stay_out_reason"), str):
        return False
    scenarios = data.get("scenarios")
    if not isinstance(scenarios, list) or not scenarios:
        return False
    total_probability = 0.0
    for scenario in scenarios:
        if not isinstance(scenario, dict):
            return False
        if not isinstance(scenario.get("label"), str) or not isinstance(scenario.get("trigger"), str):
            return False
        if not isinstance(scenario.get("target_zone"), str):
            return False
        if not _is_number(scenario.get("probability_pct")):
            return False
        total_probability += scenario["probability_pct"]
    if not (95 <= total_probability <= 105):  # allow a little rounding slack, must still sum to ~100%
        return False
    key_levels = data.get("key_levels")
    if not isinstance(key_levels, list):
        return False
    for level in key_levels:
        if not isinstance(level, dict) or not isinstance(level.get("label"), str) or not _is_number(level.get("price")):
            return False
    return True


def validate_risk_view(data) -> bool:
    """message-2 item 4: advisory text only — nothing here is a number or
    a rule, so the only thing worth checking is that it's a real,
    reasonably-sized block of prose, not empty or absurdly long.
    """
    if not isinstance(data, dict):
        return False
    text = data.get("view")
    return isinstance(text, str) and 10 <= len(text.strip()) <= 1500
