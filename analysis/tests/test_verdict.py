from analysis.verdict import verdict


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
