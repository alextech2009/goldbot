import pytest
from django.utils import timezone

from risk.audit import record_risk_check_result
from risk.engine import RiskCheckResult, RuleResult
from risk.models import RiskCheck


@pytest.mark.django_db
def test_records_one_risk_check_row_per_rule_result():
    result = RiskCheckResult(checks=[
        RuleResult(rule_id="FR-RISK-01", passed=True, message="Stop loss present"),
        RuleResult(rule_id="FR-RISK-03", passed=False, message="Risk exceeds the per-trade cap"),
    ])

    rows = record_risk_check_result("XAUUSD", result)

    assert len(rows) == 2
    assert RiskCheck.objects.count() == 2
    saved = {row.rule_id: row for row in RiskCheck.objects.all()}
    assert saved["FR-RISK-01"].passed is True
    assert saved["FR-RISK-03"].passed is False
    assert saved["FR-RISK-03"].message == "Risk exceeds the per-trade cap"
    assert saved["FR-RISK-01"].symbol == "XAUUSD"
    assert saved["FR-RISK-01"].trade is None


@pytest.mark.django_db
def test_links_the_rows_to_a_trade_when_one_is_given():
    from journal.models import Trade

    trade = Trade.objects.create(
        symbol="XAUUSD", direction="buy", volume=0.1, open_price=2650.0,
        sl=2640.0, tp=2670.0, initial_sl_distance=10.0, opened_at=timezone.now(),
    )
    result = RiskCheckResult(checks=[RuleResult(rule_id="FR-RISK-01", passed=True, message="ok")])

    rows = record_risk_check_result("XAUUSD", result, trade=trade)

    assert rows[0].trade_id == trade.id
