"""CompositeTransport (MAC-03's hybrid transport): runs a socket and a file
transport at once and picks whichever most recently delivered a line,
preferring the socket. Tested with two fake sub-transports — no real
socket or file I/O needed.
"""

from mt5.eabridge.protocol import HEARTBEAT_TIMEOUT_SECONDS
from mt5.eabridge.transport_composite import CompositeTransport


class FakeSubTransport:
    def __init__(self):
        self.started = False
        self.stopped = False
        self.sent = []
        self._on_line = None

    def start(self, on_line, on_connect=None):
        self.started = True
        self._on_line = on_line

    def stop(self):
        self.stopped = True

    def send_line(self, line):
        self.sent.append(line)

    def deliver(self, line):
        self._on_line(line)


class FakeFileSubTransport(FakeSubTransport):
    def __init__(self, ticks=None):
        super().__init__()
        self._ticks = ticks

    def read_ticks(self):
        return self._ticks


def test_starts_and_stops_both_sub_transports():
    socket, file_ = FakeSubTransport(), FakeSubTransport()
    composite = CompositeTransport(socket, file_)
    composite.start(on_line=lambda line: None)
    assert socket.started and file_.started
    composite.stop()
    assert socket.stopped and file_.stopped


def test_active_transport_is_none_before_either_side_delivers_anything():
    composite = CompositeTransport(FakeSubTransport(), FakeSubTransport())
    composite.start(on_line=lambda line: None)
    assert composite.active_transport_name == "none"
    assert not composite.is_connected


def test_prefers_socket_when_both_are_fresh():
    socket, file_ = FakeSubTransport(), FakeSubTransport()
    composite = CompositeTransport(socket, file_)
    composite.start(on_line=lambda line: None)
    file_.deliver("a line")
    socket.deliver("a line")
    assert composite.active_transport_name == "socket"


def test_falls_back_to_file_when_only_file_has_delivered_recently():
    socket, file_ = FakeSubTransport(), FakeSubTransport()
    composite = CompositeTransport(socket, file_)
    composite.start(on_line=lambda line: None)
    file_.deliver("a line")
    assert composite.active_transport_name == "file"
    assert composite.is_connected


def test_send_line_routes_to_the_currently_active_sub_transport():
    socket, file_ = FakeSubTransport(), FakeSubTransport()
    composite = CompositeTransport(socket, file_)
    composite.start(on_line=lambda line: None)
    file_.deliver("hello")
    composite.send_line("a request")
    assert file_.sent == ["a request"]
    assert socket.sent == []


def test_send_line_raises_when_neither_side_is_active():
    composite = CompositeTransport(FakeSubTransport(), FakeSubTransport())
    composite.start(on_line=lambda line: None)
    try:
        composite.send_line("a request")
        raise AssertionError("expected a ConnectionError")
    except ConnectionError:
        pass


def test_read_ticks_only_trusts_the_cache_while_file_is_the_active_transport():
    socket, file_ = FakeSubTransport(), FakeFileSubTransport(ticks={"XAUUSDm": {"bid": 1, "ask": 2, "time": 3}})
    composite = CompositeTransport(socket, file_)
    composite.start(on_line=lambda line: None)
    file_.deliver("heartbeat")
    assert composite.read_ticks() == {"XAUUSDm": {"bid": 1, "ask": 2, "time": 3}}

    socket.deliver("heartbeat")  # socket becomes fresher, so it's now "active"
    assert composite.active_transport_name == "socket"
    assert composite.read_ticks() is None


def test_old_lines_age_out_past_the_heartbeat_timeout():
    socket, file_ = FakeSubTransport(), FakeSubTransport()
    composite = CompositeTransport(socket, file_)
    composite.start(on_line=lambda line: None)
    file_.deliver("a line")
    composite._last_file_line_at -= HEARTBEAT_TIMEOUT_SECONDS + 1  # simulate the line having aged out
    assert composite.active_transport_name == "none"
