"""FR-ANL-08: one headline verdict combining the risk-rule preview,
expected value and news agreement.

GREEN: every risk rule passes and EV is positive, with news not against it.
AMBER: passes every risk rule, but EV is negative/uncertain or news
conflicts — needs an extra confirmation before submitting.
RED: fails a risk rule outright — can't be submitted at all.
"""


def verdict(*, risk_passed: bool, ev_usd: float | None, news_agreement: str) -> dict:
    if not risk_passed:
        return {"verdict": "RED", "reason": "Fails a risk rule — this trade can't be submitted."}

    concerns = []
    if ev_usd is None or ev_usd <= 0:
        concerns.append("expected value is negative or uncertain")
    if news_agreement == "conflicts":
        concerns.append("the news score is against this trade's direction")

    if not concerns:
        return {"verdict": "GREEN", "reason": "All risk rules pass and expected value is positive."}

    return {
        "verdict": "AMBER",
        "reason": "Passes every risk rule, but " + " and ".join(concerns) + " — needs an extra confirmation.",
    }
