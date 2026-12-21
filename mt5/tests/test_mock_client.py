import pytest

from mt5.client import MT5ClientError
from mt5.mock_client import MockMT5Client


def test_requires_connection_before_use():
    client = MockMT5Client()
    with pytest.raises(MT5ClientError):
        client.account_info()


def test_connect_rejects_blank_password():
    client = MockMT5Client()
    with pytest.raises(MT5ClientError):
        client.connect(login=12345, password="", server="Exness-Demo")


def test_connect_then_read_account_and_symbols():
    client = MockMT5Client()
    client.connect(login=12345, password="hunter2", server="Exness-Demo")
    assert client.is_connected()

    info = client.account_info()
    assert info.is_demo is True
    assert info.currency == "USD"

    symbols = {s.name for s in client.symbols_get()}
    assert "XAUUSDm" in symbols
    assert "EURUSDm" in symbols


def test_tick_has_ask_above_bid():
    client = MockMT5Client()
    client.connect(login=12345, password="hunter2", server="Exness-Demo")
    tick = client.symbol_info_tick("XAUUSDm")
    assert tick.ask > tick.bid


def test_unknown_symbol_raises():
    client = MockMT5Client()
    client.connect(login=12345, password="hunter2", server="Exness-Demo")
    with pytest.raises(MT5ClientError):
        client.symbol_info_tick("BTCUSD")


def test_disconnect_blocks_further_reads():
    client = MockMT5Client()
    client.connect(login=12345, password="hunter2", server="Exness-Demo")
    client.disconnect()
    assert not client.is_connected()
    with pytest.raises(MT5ClientError):
        client.account_info()


def test_copy_rates_returns_requested_count_oldest_first():
    client = MockMT5Client()
    client.connect(login=12345, password="hunter2", server="Exness-Demo")
    candles = client.copy_rates("XAUUSDm", "M15", 50)
    assert len(candles) == 50
    times = [c.time for c in candles]
    assert times == sorted(times)
    for c in candles:
        assert c.low <= c.open <= c.high
        assert c.low <= c.close <= c.high


def test_copy_rates_last_close_matches_live_price():
    client = MockMT5Client()
    client.connect(login=12345, password="hunter2", server="Exness-Demo")
    candles = client.copy_rates("XAUUSDm", "M5", 10)
    tick = client.symbol_info_tick("XAUUSDm")
    assert candles[-1].close == pytest.approx(tick.bid, abs=5)


def test_copy_rates_rejects_unknown_timeframe():
    client = MockMT5Client()
    client.connect(login=12345, password="hunter2", server="Exness-Demo")
    with pytest.raises(MT5ClientError):
        client.copy_rates("XAUUSDm", "M30", 10)
