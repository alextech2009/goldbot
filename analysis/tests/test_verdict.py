from analysis.verdict import verdict
from risk.engine import RuleResult


def test_red_when_risk_fails():
    result = verdict(risk_passed=False, ev_usd=100.0, news_agreement="agrees")
    assert result["verdict"] == "RED"


def test_green_when_everything_is_favorable():
    result = verdict(risk_passed=True, ev_usd=50.0, news_agreement="agrees")
    assert result["verdict"] == "GREEN"


def test_amber_when_ev_is_negative():
    result = verdict(risk_passed=True, ev_usd=-10.0, news_agreement="agrees")
    assert result["verdict"] == "AMBER"
    assert "expected value" in result["reason"]


def test_amber_when_news_conflicts():
    result = verdict(risk_passed=True, ev_usd=50.0, news_agreement="conflicts")
    assert result["verdict"] == "AMBER"
    assert "news" in result["reason"]


def test_amber_when_ev_unknown():
    result = verdict(risk_passed=True, ev_usd=None, news_agreement="neutral")
    assert result["verdict"] == "AMBER"


def test_amber_when_a_risk_rule_only_warns():
    # message-2 amendment: a non-blocking risk-rule warning (e.g. the
    # daily loss limit, for a manual trade) is an AMBER concern, not RED.
    warning = RuleResult("FR-RISK-09", False, "Drawdown kill switch is engaged.")
    result = verdict(risk_passed=True, risk_warnings=[warning], ev_usd=50.0, news_agreement="agrees")
    assert result["verdict"] == "AMBER"
    assert "FR-RISK-09" in result["reason"]
