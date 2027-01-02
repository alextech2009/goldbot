import pytest

from mt5.client import RETCODE_DONE, RETCODE_NO_MONEY, MT5ClientError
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


def test_no_positions_means_full_margin_level_zero():
    client = MockMT5Client()
    client.connect(login=12345, password="hunter2", server="Exness-Demo")
    info = client.account_info()
    assert info.margin == 0
    assert info.margin_level == 0
    assert info.equity == info.balance


def test_open_position_affects_equity_and_margin():
    client = MockMT5Client()
    client.connect(login=12345, password="hunter2", server="Exness-Demo")
    client.open_position("XAUUSDm", "buy", 0.1, 2650.0, profit=5.0)

    info = client.account_info()
    assert info.equity == pytest.approx(info.balance + 5.0)
    assert info.margin > 0
    assert info.margin_level > 0

    positions = client.positions_get()
    assert len(positions) == 1
    assert positions[0].symbol == "XAUUSDm"
    assert positions[0].profit == 5.0


def test_order_calc_margin_scales_with_volume():
    client = MockMT5Client()
    client.connect(login=12345, password="hunter2", server="Exness-Demo")
    small = client.order_calc_margin("XAUUSDm", "buy", 0.01, 2650.0)
    large = client.order_calc_margin("XAUUSDm", "buy", 0.1, 2650.0)
    assert large == pytest.approx(small * 10)


def test_order_calc_margin_rejects_unknown_symbol():
    client = MockMT5Client()
    client.connect(login=12345, password="hunter2", server="Exness-Demo")
    with pytest.raises(MT5ClientError):
        client.order_calc_margin("BTCUSD", "buy", 0.01, 1000.0)


def test_symbols_get_includes_trade_metadata():
    client = MockMT5Client()
    client.connect(login=12345, password="hunter2", server="Exness-Demo")
    gold = next(s for s in client.symbols_get() if s.name == "XAUUSDm")
    assert gold.contract_size == 100.0
    assert gold.trade_stops_level == 50


def test_order_send_opens_a_position():
    client = MockMT5Client()
    client.connect(login=12345, password="hunter2", server="Exness-Demo")
    result = client.order_send("XAUUSDm", "buy", 0.1, 2650.0, 2640.0, 2670.0, magic=1, comment="test")
    assert result.success
    assert result.retcode == RETCODE_DONE
    assert result.ticket is not None

    positions = client.positions_get()
    assert len(positions) == 1
    assert positions[0].ticket == result.ticket
    assert positions[0].sl == 2640.0
    assert positions[0].tp == 2670.0


def test_order_send_rejects_unknown_symbol():
    client = MockMT5Client()
    client.connect(login=12345, password="hunter2", server="Exness-Demo")
    result = client.order_send("BTCUSD", "buy", 0.1, 1000.0, 990.0, 1010.0, magic=1, comment="test")
    assert not result.success
    assert result.ticket is None


def test_order_send_honours_forced_retcode():
    client = MockMT5Client()
    client.connect(login=12345, password="hunter2", server="Exness-Demo")
    client.force_next_order_result(RETCODE_NO_MONEY)
    result = client.order_send("XAUUSDm", "buy", 0.1, 2650.0, 2640.0, 2670.0, magic=1, comment="test")
    assert not result.success
    assert result.retcode == RETCODE_NO_MONEY
    assert "margin" in result.message.lower()
    assert client.positions_get() == []

    # The forced failure only applies once; the next order goes through.
    result = client.order_send("XAUUSDm", "buy", 0.1, 2650.0, 2640.0, 2670.0, magic=1, comment="test")
    assert result.success


def test_order_modify_changes_sl_and_tp():
    client = MockMT5Client()
    client.connect(login=12345, password="hunter2", server="Exness-Demo")
    position = client.open_position("XAUUSDm", "buy", 0.1, 2650.0, sl=2640.0, tp=2670.0)
    result = client.order_modify(position.ticket, sl=2645.0)
    assert result.success
    updated = client.positions_get()[0]
    assert updated.sl == 2645.0
    assert updated.tp == 2670.0  # unchanged, since tp wasn't passed


def test_order_modify_unknown_ticket_fails():
    client = MockMT5Client()
    client.connect(login=12345, password="hunter2", server="Exness-Demo")
    result = client.order_modify(999, sl=1.0)
    assert not result.success


def test_close_position_full():
    client = MockMT5Client()
    client.connect(login=12345, password="hunter2", server="Exness-Demo")
    position = client.open_position("XAUUSDm", "buy", 0.1, 2650.0)
    result = client.close_position(position.ticket)
    assert result.success
    assert client.positions_get() == []


def test_close_position_partial():
    client = MockMT5Client()
    client.connect(login=12345, password="hunter2", server="Exness-Demo")
    position = client.open_position("XAUUSDm", "buy", 0.1, 2650.0)
    result = client.close_position(position.ticket, volume=0.04)
    assert result.success
    remaining = client.positions_get()[0]
    assert remaining.volume == pytest.approx(0.06)


def test_close_position_unknown_ticket_fails():
    client = MockMT5Client()
    client.connect(login=12345, password="hunter2", server="Exness-Demo")
    result = client.close_position(999)
    assert not result.success


def test_order_send_limit_places_a_pending_order_not_a_position():
    client = MockMT5Client()
    client.connect(login=12345, password="hunter2", server="Exness-Demo")
    result = client.order_send_limit("XAUUSDm", "buy", 0.1, 2600.0, 2590.0, 2620.0, 0, magic=1, comment="test")
    assert result.success
    assert result.ticket is not None
    assert client.positions_get() == []
    pending = client.orders_get_pending()
    assert len(pending) == 1
    assert pending[0].ticket == result.ticket
    assert pending[0].price == 2600.0
    assert pending[0].sl == 2590.0
    assert pending[0].tp == 2620.0


def test_order_send_limit_rejects_unknown_symbol():
    client = MockMT5Client()
    client.connect(login=12345, password="hunter2", server="Exness-Demo")
    result = client.order_send_limit("BTCUSD", "buy", 0.1, 1000.0, 990.0, 1010.0, 0, magic=1, comment="test")
    assert not result.success
    assert result.ticket is None


def test_order_cancel_removes_a_pending_order():
    client = MockMT5Client()
    client.connect(login=12345, password="hunter2", server="Exness-Demo")
    result = client.order_send_limit("XAUUSDm", "buy", 0.1, 2600.0, 2590.0, 2620.0, 0, magic=1, comment="test")
    cancel = client.order_cancel(result.ticket)
    assert cancel.success
    assert client.orders_get_pending() == []


def test_order_cancel_unknown_ticket_fails():
    client = MockMT5Client()
    client.connect(login=12345, password="hunter2", server="Exness-Demo")
    result = client.order_cancel(999)
    assert not result.success


def test_simulate_pending_order_fill_moves_it_to_a_position():
    client = MockMT5Client()
    client.connect(login=12345, password="hunter2", server="Exness-Demo")
    placed = client.order_send_limit("XAUUSDm", "buy", 0.1, 2600.0, 2590.0, 2620.0, 0, magic=1, comment="test")
    position = client.simulate_pending_order_fill(placed.ticket)
    assert position is not None
    assert client.orders_get_pending() == []
    assert client.positions_get() == [position]
    assert position.open_price == 2600.0
    assert position.sl == 2590.0
    assert position.tp == 2620.0


def test_simulate_pending_order_fill_unknown_ticket_returns_none():
    client = MockMT5Client()
    client.connect(login=12345, password="hunter2", server="Exness-Demo")
    assert client.simulate_pending_order_fill(999) is None
