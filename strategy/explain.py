"""Builds the "why wasn't this published" explanation (message-1 item 1):
every failed check's reason and a plain-English fix, a near-miss flag for
a single close failure, and the opposite side's outcome on its own.

Pure presentation over `evaluate_direction_verbose`/`remediation` — never
gates anything, and the result is JSON-serializable for storing on a
`strategy.models.Signal` log row so the message can link straight to it.
"""

from strategy.engine import evaluate_direction_verbose
from strategy.remediation import near_miss_summary, suggest_fix


def explain_direction(ctx, direction: str) -> dict:
    checks = evaluate_direction_verbose(ctx, direction)
    return {
        "direction": direction,
        "checks": [
            {
                "rule_id": c.rule_id, "label": c.label, "passed": c.passed, "reason": c.reason,
                "fix": suggest_fix(c, ctx.settings),
            }
            for c in checks
        ],
        "all_passed": all(c.passed for c in checks),
        "near_miss": near_miss_summary(checks),
    }


def opposite_direction(direction: str) -> str:
    return "sell" if direction == "buy" else "buy"
