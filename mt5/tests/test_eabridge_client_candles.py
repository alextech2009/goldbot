"""EABridgeClient's candle cache/chunking and tick-cache read-through
(MAC-01a: "chunk big requests, cache candles ... fetch only new bars",
"write only when bid/ask changed"). A fake BridgeServer stands in — no
real socket/file transport or live EA needed.
"""

import time

import pytest

from mt5.eabridge_candle_cache import CandleCache
from mt5.eabridge_client import CANDLE_REFRESH_COUNT, EABridgeClient


class FakeServerForCandles:
    """Answers copy_rates with `count` bars, `bar_seconds` apart, counting
    backwards from "now" starting at `start_pos` bars back — enough to
    exercise chunking and cache-freshness without a real EA.
    """

    def __init__(self, bar_seconds=60):
        self.bar_seconds = bar_seconds
        self.calls = []
        self.transport = object()  # no read_ticks attribute

    def call(self, command, params=None, timeout=10.0):
        self.calls.append(dict(params))
        count = params["count"]
        start_pos = params["start_pos"]
        now = time.time()
        return [
            {
                "time": now - (start_pos + i) * self.bar_seconds,
                "open": 1.0, "high": 1.0, "low": 1.0, "close": 1.0, "volume": 1,
            }
            for i in range(count)
        ]


def _client_with_fake_server(server, tmp_path):
    client = EABridgeClient()
    client._server = server
    client._candle_cache = CandleCache(tmp_path / "cache.sqlite3")
    return client


def test_copy_rates_returns_the_requested_count(tmp_path):
    client = _client_with_fake_server(FakeServerForCandles(), tmp_path)
    candles = client.copy_rates("XAUUSDm", "M1", 200)
    assert len(candles) == 200


def test_copy_rates_chunks_a_large_request_into_500_bar_calls(tmp_path):
    server = FakeServerForCandles()
    client = _client_with_fake_server(server, tmp_path)
    candles = client.copy_rates("XAUUSDm", "M1", 700)
    assert len(candles) == 700
    assert len(server.calls) == 2
    assert server.calls[0]["count"] == 500 and server.calls[0]["start_pos"] == 0
    assert server.calls[1]["count"] == 200 and server.calls[1]["start_pos"] == 500


def test_copy_rates_only_refetches_a_small_window_once_it_has_enough_depth(tmp_path):
    server = FakeServerForCandles()
    client = _client_with_fake_server(server, tmp_path)

    client.copy_rates("XAUUSDm", "M1", 200)
    assert len(server.calls) == 1  # 200 < 500, so a single chunk loaded the cache

    client.copy_rates("XAUUSDm", "M1", 200)
    # the cache already has >= 200 bars, so only a small "catch up" window
    # is asked for instead of the full 200 again
    assert server.calls[-1]["count"] == CANDLE_REFRESH_COUNT
    assert server.calls[-1]["start_pos"] == 0


def test_copy_rates_only_refetches_a_small_window_even_when_the_cache_has_gone_stale(tmp_path):
    """Regression: an earlier version gated the small catch-up fetch on
    CandleCache.is_fresh(), so a bridge restart (cache present but stale)
    forced a full re-fetch — exactly the slow, blocking request this
    cache exists to avoid. Depth alone must be enough.
    """
    server = FakeServerForCandles()
    client = _client_with_fake_server(server, tmp_path)
    client.copy_rates("XAUUSDm", "M15", 300)
    assert len(server.calls) == 1

    # Simulate the bridge having been offline for a long time: push every
    # cached bar's time far into the past, well past is_fresh()'s window.
    with client._candle_cache._connect() as conn:
        conn.execute("UPDATE candles SET time = time - 100000")

    client.copy_rates("XAUUSDm", "M15", 300)
    assert server.calls[-1]["count"] == CANDLE_REFRESH_COUNT
    assert server.calls[-1]["start_pos"] == 0


@pytest.mark.django_db
def test_reconnecting_stops_the_previous_bridge_server(tmp_path):
    """Regression: run_bot reconnects by calling connect() again, and the
    old server's file poller kept running and stole the new one's
    responses — every reconnect added another thief.
    """
    from core.settings_store import set_setting

    set_setting("mt5_eabridge_transport", "file")
    set_setting("mt5_eabridge_file_dir", str(tmp_path))
    (tmp_path / "heartbeat.json").write_text('{"type":"heartbeat","ts":0,"account":{"login":1,"balance":0}}')

    class OldServer:
        stopped = False

        def stop(self):
            self.stopped = True

    old = OldServer()
    client = EABridgeClient(connect_timeout_seconds=2.0)
    client._server = old
    client.connect(None, None, None)
    try:
        assert old.stopped
        assert client._server is not old
    finally:
        client.disconnect()


def test_symbol_info_tick_reads_the_push_cache_when_the_transport_has_one(tmp_path):
    class FakeTicksTransport:
        def read_ticks(self):
            return {"XAUUSDm": {"bid": 3500.1, "ask": 3500.3, "time": 123.0}}

    class FakeServer:
        def __init__(self):
            self.transport = FakeTicksTransport()

        def call(self, command, params=None, timeout=10.0):
            raise AssertionError("should not fall back to a round trip when the cache has this symbol")

    client = EABridgeClient()
    client._server = FakeServer()
    tick = client.symbol_info_tick("XAUUSDm")
    assert tick.bid == 3500.1
    assert tick.ask == 3500.3


def test_symbol_info_tick_falls_back_to_a_round_trip_without_a_cached_transport(tmp_path):
    class FakeServer:
        def __init__(self):
            self.transport = object()  # no read_ticks attribute at all

        def call(self, command, params=None, timeout=10.0):
            return {"symbol": "XAUUSDm", "bid": 1.0, "ask": 1.1, "time": 99.0}

    client = EABridgeClient()
    client._server = FakeServer()
    tick = client.symbol_info_tick("XAUUSDm")
    assert tick.bid == 1.0


def test_symbol_info_tick_falls_back_when_the_symbol_is_missing_from_the_cache(tmp_path):
    class FakeTicksTransport:
        def read_ticks(self):
            return {"EURUSDm": {"bid": 1.0, "ask": 1.1, "time": 1.0}}

    class FakeServer:
        def __init__(self):
            self.transport = FakeTicksTransport()
            self.called_through = False

        def call(self, command, params=None, timeout=10.0):
            self.called_through = True
            return {"symbol": "XAUUSDm", "bid": 2.0, "ask": 2.1, "time": 1.0}

    server = FakeServer()
    client = EABridgeClient()
    client._server = server
    tick = client.symbol_info_tick("XAUUSDm")
    assert server.called_through
    assert tick.bid == 2.0
