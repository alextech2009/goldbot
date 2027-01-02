"""MAC-01's "every adapter must pass the same contract test suite": generic
MT5Client behavior, run against every concrete backend. Asserts only what
the ABC itself promises — never a backend-specific helper like
MockMT5Client.force_next_order_result() (that stays in test_mock_client.py).

RealMT5Client isn't parametrized here — it only runs on Windows against a
real terminal, nothing this suite can reach. EABridgeClient is: it tries a
short, real connect and skips (not fails) when no EA is actually attached
and running — the normal case everywhere except the user's own Mac during
Phase 11's live build-order checks.
"""

import pytest

from mt5.client import Candle, MT5ClientError, OrderResult, SymbolInfo
from mt5.eabridge_client import EABridgeClient
from mt5.mock_client import MockMT5Client


def _connected_mock():
    client = MockMT5Client()
    client.connect(login=12345, password="hunter2", server="Exness-Demo")
    return client


def _connected_eabridge():
    client = EABridgeClient(connect_timeout_seconds=1.0)
    try:
        client.connect(login=0, password="", server="")
    except MT5ClientError:
        pytest.skip("No EA is connected to the bridge on this machine.")
    return client


BACKENDS = [
    pytest.param(_connected_mock, id="mock"),
    pytest.param(_connected_eabridge, id="eabridge"),
]


@pytest.fixture(params=BACKENDS)
def client(request):
    return request.param()


@pytest.mark.django_db
class TestMT5ClientContract:
    def test_is_connected_after_connect(self, client):
        assert client.is_connected()

    def test_account_info_has_the_documented_fields(self, client):
        info = client.account_info()
        assert info.balance >= 0
        assert info.equity >= 0
        assert info.currency
        assert isinstance(info.is_demo, bool)
        assert isinstance(info.leverage, int)

    def test_symbols_get_returns_symbol_info_rows(self, client):
        symbols = client.symbols_get()
        assert symbols
        for symbol in symbols:
            assert isinstance(symbol, SymbolInfo)
            assert symbol.volume_min > 0
            assert symbol.volume_step > 0

    def test_symbol_info_tick_has_ask_at_or_above_bid(self, client):
        symbol = client.symbols_get()[0].name
        tick = client.symbol_info_tick(symbol)
        assert tick.ask >= tick.bid
        assert tick.symbol == symbol

    def test_symbol_info_tick_rejects_an_unknown_symbol(self, client):
        with pytest.raises(MT5ClientError):
            client.symbol_info_tick("NOT-A-REAL-SYMBOL")

    def test_symbol_select_is_true_for_a_symbol_the_broker_offers(self, client):
        symbol = client.symbols_get()[0].name
        assert client.symbol_select(symbol) is True

    def test_symbol_select_is_false_for_an_unknown_symbol(self, client):
        assert client.symbol_select("NOT-A-REAL-SYMBOL") is False

    def test_copy_rates_returns_the_requested_count_oldest_first(self, client):
        symbol = client.symbols_get()[0].name
        candles = client.copy_rates(symbol, "M15", 20)
        assert len(candles) == 20
        times = [c.time for c in candles]
        assert times == sorted(times)
        for candle in candles:
            assert isinstance(candle, Candle)
            assert candle.low <= candle.open <= candle.high
            assert candle.low <= candle.close <= candle.high

    def test_copy_rates_rejects_an_unsupported_timeframe(self, client):
        symbol = client.symbols_get()[0].name
        with pytest.raises(MT5ClientError):
            client.copy_rates(symbol, "W1", 10)

    def test_positions_get_starts_empty(self, client):
        assert client.positions_get() == []

    def test_order_calc_margin_is_positive_for_a_valid_symbol(self, client):
        spec = client.symbols_get()[0]
        tick = client.symbol_info_tick(spec.name)
        margin = client.order_calc_margin(spec.name, "buy", spec.volume_min, tick.ask)
        assert margin > 0

    def test_order_calc_margin_rejects_an_unknown_symbol(self, client):
        with pytest.raises(MT5ClientError):
            client.order_calc_margin("NOT-A-REAL-SYMBOL", "buy", 0.01, 1000.0)

    def test_order_send_modify_close_round_trip(self, client):
        spec = client.symbols_get()[0]
        tick = client.symbol_info_tick(spec.name)
        distance = spec.point * max(spec.trade_stops_level, 50) * 3
        price = tick.ask
        sl = price - distance
        tp = price + distance

        opened = client.order_send(spec.name, "buy", spec.volume_min, price, sl, tp, magic=999001, comment="contract-test")
        assert isinstance(opened, OrderResult)
        assert opened.success, opened.message
        assert opened.ticket is not None
        assert any(p.ticket == opened.ticket for p in client.positions_get())

        modified = client.order_modify(opened.ticket, sl=sl + distance * 0.1)
        assert isinstance(modified, OrderResult)
        assert modified.success, modified.message

        closed = client.close_position(opened.ticket)
        assert isinstance(closed, OrderResult)
        assert closed.success, closed.message
        assert not any(p.ticket == opened.ticket for p in client.positions_get())

    def test_order_send_rejects_an_unknown_symbol(self, client):
        result = client.order_send("NOT-A-REAL-SYMBOL", "buy", 0.1, 1000.0, 990.0, 1010.0, magic=1, comment="test")
        assert not result.success
        assert result.ticket is None

    def test_order_modify_rejects_an_unknown_ticket(self, client):
        result = client.order_modify(999999, sl=1.0)
        assert not result.success

    def test_close_position_rejects_an_unknown_ticket(self, client):
        result = client.close_position(999999)
        assert not result.success

    def test_orders_get_pending_starts_empty(self, client):
        assert client.orders_get_pending() == []

    def test_order_send_limit_then_cancel(self, client):
        spec = client.symbols_get()[0]
        tick = client.symbol_info_tick(spec.name)
        distance = spec.point * max(spec.trade_stops_level, 50) * 3
        limit_price = tick.ask - distance * 2  # below market — valid for a BUY LIMIT
        sl = limit_price - distance
        tp = limit_price + distance

        placed = client.order_send_limit(
            spec.name, "buy", spec.volume_min, limit_price, sl, tp, 0, magic=999002, comment="contract-test",
        )
        assert isinstance(placed, OrderResult)
        assert placed.success, placed.message
        assert placed.ticket is not None
        assert any(o.ticket == placed.ticket for o in client.orders_get_pending())

        cancelled = client.order_cancel(placed.ticket)
        assert isinstance(cancelled, OrderResult)
        assert cancelled.success, cancelled.message
        assert not any(o.ticket == placed.ticket for o in client.orders_get_pending())

    def test_order_cancel_rejects_an_unknown_ticket(self, client):
        result = client.order_cancel(999999)
        assert not result.success

    def test_disconnect_blocks_further_reads(self, client):
        client.disconnect()
        assert not client.is_connected()
        with pytest.raises(MT5ClientError):
            client.account_info()
