from news.symbols import canonical_symbol


def test_gold_broker_suffix_maps_to_xauusd():
    assert canonical_symbol("XAUUSDm") == "XAUUSD"


def test_eurusd_broker_suffix_maps_to_eurusd():
    assert canonical_symbol("EURUSDm") == "EURUSD"


def test_bare_symbol_still_matches():
    assert canonical_symbol("XAUUSD") == "XAUUSD"


def test_unrelated_symbol_returns_none():
    assert canonical_symbol("GBPJPYm") is None
