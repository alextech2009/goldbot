from types import SimpleNamespace

from news.calendar_meaning import meaning_for_event


def _event(currency, title):
    return SimpleNamespace(currency=currency, title=title)


def test_usd_payrolls_event_gets_specific_meaning():
    meaning = meaning_for_event(_event("USD", "Non-Farm Payrolls"))
    assert "jobs/payrolls" in meaning
    assert "dollar" in meaning


def test_usd_generic_event_gets_generic_usd_meaning():
    meaning = meaning_for_event(_event("USD", "Some other release"))
    assert "dollar" in meaning


def test_eur_event_gets_eur_meaning():
    meaning = meaning_for_event(_event("EUR", "ECB speech"))
    assert "euro" in meaning


def test_other_currency_gets_generic_meaning():
    meaning = meaning_for_event(_event("AUD", "Australia CPI"))
    assert "no strong, typical effect" in meaning
