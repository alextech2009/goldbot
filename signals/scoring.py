"""Combines the four 0-100% scores (AI confidence, Maths/history, Trader
checklist, News) into one weighted "Overall" score. A score that isn't
available yet (no AI opinion, not enough history) is left out and the
rest re-weighted — never treated as 0 or 100, and the weights don't need
to add to 100.
"""


def overall_score(*, ai_pct, maths_pct, checklist_pct, news_pct, weights: dict) -> float | None:
    parts = [
        (ai_pct, weights.get("sig_score_ai_weight", 30.0)),
        (maths_pct, weights.get("sig_score_maths_weight", 30.0)),
        (checklist_pct, weights.get("sig_score_checklist_weight", 25.0)),
        (news_pct, weights.get("sig_score_news_weight", 15.0)),
    ]
    available = [(value, weight) for value, weight in parts if value is not None and weight > 0]
    total_weight = sum(weight for _, weight in available)
    if total_weight <= 0:
        return None
    return sum(value * weight for value, weight in available) / total_weight
