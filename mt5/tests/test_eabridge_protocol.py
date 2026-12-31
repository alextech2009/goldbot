"""mt5/eabridge/ is self-contained (MAC-01a condition 1), so it's tested
entirely with a fake in-memory transport — no real socket, no real EA,
no Django. Covers the wire format and MAC-04's staleness/duplicate/
heartbeat rules on the Python side.
"""

import time

import pytest

from mt5.eabridge.protocol import (
    Heartbeat,
    Hello,
    ProtocolError,
    Request,
    Response,
    decode_line,
    encode_line,
)
from mt5.eabridge.server import (
    BridgeError,
    BridgeNotConnectedError,
    BridgeServer,
    BridgeTimeoutError,
)

TOKEN = "test-token-123"


class FakeTransport:
    """Stands in for SocketTransport/transport_file.FileTransport: a line
    `send_line()`s is appended to `.sent`, and `auto_respond` (if given)
    is called with the decoded request to synthesize the EA's reply,
    delivered synchronously before send_line returns — so BridgeServer's
    blocking `call()` never actually has to wait.
    """

    def __init__(self, auto_respond=None):
        self.sent = []
        self._on_line = None
        self.auto_respond = auto_respond

    def start(self, on_line, on_connect=None):
        self._on_line = on_line

    def stop(self):
        pass

    def deliver(self, line: str) -> None:
        self._on_line(line)

    def send_line(self, line: str) -> None:
        self.sent.append(line)
        if self.auto_respond is not None:
            request = decode_line(line)
            response = self.auto_respond(request)
            if response is not None:
                self.deliver(encode_line(response))


def _connected_server(auto_respond=None) -> tuple[BridgeServer, FakeTransport]:
    transport = FakeTransport(auto_respond=auto_respond)
    server = BridgeServer(transport, token=TOKEN)
    server.start()
    transport.deliver(encode_line(Hello(token=TOKEN, account_login=12345)))
    return server, transport


class TestProtocolEncoding:
    def test_request_round_trips_through_encode_and_decode(self):
        request = Request(command="account_info", params={"a": 1}, token=TOKEN)
        payload = decode_line(encode_line(request))
        assert payload["type"] == "request"
        assert payload["id"] == request.id
        assert payload["command"] == "account_info"
        assert payload["params"] == {"a": 1}
        assert payload["token"] == TOKEN

    def test_response_round_trips(self):
        response = Response(id="abc", command="symbols_get", ok=True, result={"x": 1}, retcode=0)
        payload = decode_line(encode_line(response))
        assert isinstance(payload.pop("ts"), float)
        assert payload == {
            "type": "response", "id": "abc", "command": "symbols_get",
            "ok": True, "result": {"x": 1}, "error": None, "retcode": 0,
        }

    def test_heartbeat_round_trips(self):
        payload = decode_line(encode_line(Heartbeat(account_login=1, account_balance=100.0)))
        assert payload["type"] == "heartbeat"
        assert payload["account"] == {"login": 1, "balance": 100.0}

    def test_heartbeat_carries_the_eas_self_reported_transport(self):
        payload = decode_line(encode_line(Heartbeat(transport="file")))
        assert payload["transport"] == "file"

    def test_request_is_stale_once_past_the_max_age(self):
        old_request = Request(command="account_info", ts=time.time() - 999)
        assert old_request.is_stale()

    def test_request_is_not_stale_when_fresh(self):
        assert not Request(command="account_info").is_stale()

    def test_decode_rejects_a_non_json_line(self):
        with pytest.raises(ProtocolError):
            decode_line("not json at all")

    def test_decode_rejects_a_line_with_no_type_field(self):
        with pytest.raises(ProtocolError):
            decode_line('{"id": "x"}')


class TestBridgeServerConnection:
    def test_not_connected_before_any_heartbeat_or_hello(self):
        transport = FakeTransport()
        server = BridgeServer(transport, token=TOKEN)
        server.start()
        assert not server.is_connected()

    def test_becomes_connected_after_a_matching_hello(self):
        server, _ = _connected_server()
        assert server.is_connected()
        assert server.account_login() == 12345

    def test_a_hello_with_the_wrong_token_is_ignored(self):
        transport = FakeTransport()
        server = BridgeServer(transport, token=TOKEN)
        server.start()
        transport.deliver(encode_line(Hello(token="wrong-token", account_login=1)))
        assert not server.is_connected()

    def test_heartbeat_keeps_the_connection_alive(self):
        server, transport = _connected_server()
        transport.deliver(encode_line(Heartbeat()))
        assert server.last_heartbeat_age() < 1.0

    def test_call_raises_when_no_ea_has_ever_connected(self):
        transport = FakeTransport()
        server = BridgeServer(transport, token=TOKEN)
        server.start()
        with pytest.raises(BridgeNotConnectedError):
            server.call("account_info")

    def test_active_transport_name_is_unknown_before_any_heartbeat(self):
        transport = FakeTransport()
        server = BridgeServer(transport, token=TOKEN)
        server.start()
        assert server.active_transport_name() == "unknown"

    def test_active_transport_name_follows_the_eas_self_report(self):
        server, transport = _connected_server()
        transport.deliver(encode_line(Heartbeat(transport="file")))
        assert server.active_transport_name() == "file"
        transport.deliver(encode_line(Heartbeat(transport="socket")))
        assert server.active_transport_name() == "socket"

    def test_active_transport_name_prefers_a_composite_transports_own_view(self):
        class FakeComposite(FakeTransport):
            active_transport_name = "file"  # the composite transport's own property

        transport = FakeComposite()
        server = BridgeServer(transport, token=TOKEN)
        server.start()
        transport.deliver(encode_line(Heartbeat(transport="socket")))
        # the EA self-reports "socket", but the composite transport's own
        # view (which channel actually delivered the last line) wins
        assert server.active_transport_name() == "file"


class TestBridgeServerCalls:
    def test_call_returns_the_result_from_a_matching_response(self):
        def answer(request):
            return Response(id=request["id"], command=request["command"], ok=True, result={"balance": 1000.0})

        server, transport = _connected_server(auto_respond=answer)
        result = server.call("account_info")
        assert result == {"balance": 1000.0}
        assert decode_line(transport.sent[-1])["token"] == TOKEN

    def test_call_raises_bridge_error_when_the_ea_reports_failure(self):
        def answer(request):
            return Response(id=request["id"], command=request["command"], ok=False, error="no stop loss", retcode=-3)

        server, _ = _connected_server(auto_respond=answer)
        with pytest.raises(BridgeError, match="no stop loss"):
            server.call("order_send", {"sl": 0})

    def test_call_raw_does_not_raise_on_an_ea_reported_failure(self):
        def answer(request):
            return Response(id=request["id"], command=request["command"], ok=False, error="volume too big", retcode=-4)

        server, _ = _connected_server(auto_respond=answer)
        response = server.call_raw("order_send", {"volume": 99})
        assert response["ok"] is False
        assert response["retcode"] == -4

    def test_call_times_out_when_nothing_answers(self):
        server, _ = _connected_server(auto_respond=lambda request: None)
        with pytest.raises(BridgeTimeoutError):
            server.call("account_info", timeout=0.05)

    def test_a_response_with_an_unknown_id_is_silently_dropped(self):
        _server, transport = _connected_server(auto_respond=lambda request: None)
        transport.deliver(encode_line(Response(id="not-a-real-request-id", command="account_info", ok=True, result={})))
        # no crash, no pending call affected — nothing to assert beyond "it didn't raise"

    def test_a_duplicate_response_for_the_same_id_is_ignored_once_the_first_is_applied(self):
        def answer(request):
            primary = Response(id=request["id"], command=request["command"], ok=True, result={"n": 1})
            transport.deliver(encode_line(primary))
            # A retransmitted duplicate arriving right after the first must be ignored.
            return Response(id=request["id"], command=request["command"], ok=True, result={"n": 999})

        server, transport = _connected_server()
        transport.auto_respond = answer
        result = server.call("account_info")
        assert result == {"n": 1}
