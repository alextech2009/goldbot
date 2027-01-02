"""FR-ANL-08: one headline verdict combining the risk-rule preview,
expected value and news agreement.

GREEN: nothing blocks the trade and no risk rule warns, with EV positive
       and news not against it.
AMBER: nothing blocks the trade, but something needs an extra
       confirmation first — a risk-rule warning (message-2 amendment:
       every risk rule except "no stop loss"/"not enough margin"/"live
       trading not enabled" is a warning, not a block, for a manual
       trade), negative/uncertain EV, or conflicting news.
RED: blocked outright — no valid stop loss, not enough margin, or live
     trading isn't enabled. Can't be submitted at all, with or without
     confirmation.
"""


def verdict(*, risk_passed: bool, risk_warnings: list | None = None, ev_usd: float | None, news_agreement: str) -> dict:
    if not risk_passed:
        return {"verdict": "RED", "reason": "Blocked — this trade can't be submitted at all."}

    concerns = [f"{warning.rule_id}: {warning.message}" for warning in (risk_warnings or [])]
    if ev_usd is None or ev_usd <= 0:
        concerns.append("expected value is negative or uncertain")
    if news_agreement == "conflicts":
        concerns.append("the news score is against this trade's direction")

    if not concerns:
        return {"verdict": "GREEN", "reason": "Nothing blocks this trade and expected value is positive."}

    return {
        "verdict": "AMBER",
        "reason": "Needs your confirmation — " + "; ".join(concerns) + ".",
    }
