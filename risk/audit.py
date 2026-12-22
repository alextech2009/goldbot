"""Persists a RiskCheckResult as RiskCheck rows — the audit trail for every
trade attempt the risk engine ever evaluated, approved or not.
"""

from risk.models import RiskCheck


def record_risk_check_result(symbol: str, result, trade=None) -> list[RiskCheck]:
    rows = [
        RiskCheck(symbol=symbol, rule_id=check.rule_id, passed=check.passed, message=check.message, trade=trade)
        for check in result.checks
    ]
    return RiskCheck.objects.bulk_create(rows)
