"""Runs the socket and file transports at once (MAC-03's "retry the socket
in the background, switch up automatically once it connects"): the EA
decides which channel it's actually using by which one it sends real
traffic over, and this picks up whichever one most recently delivered a
line, preferring the socket when both are currently live.

No Django, no app imports: both sub-transports are handed in already
constructed, same as everywhere else in this package.
"""

import time
from collections.abc import Callable

from mt5.eabridge.protocol import HEARTBEAT_TIMEOUT_SECONDS


class CompositeTransport:
    def __init__(self, socket_transport, file_transport):
        self.socket = socket_transport
        self.file = file_transport
        self._last_socket_line_at = 0.0
        self._last_file_line_at = 0.0
        self._on_line: Callable[[str], None] | None = None

    def start(self, on_line: Callable[[str], None], on_connect: Callable[[], None] | None = None) -> None:
        self._on_line = on_line
        self.socket.start(on_line=self._wrap("socket"), on_connect=on_connect)
        self.file.start(on_line=self._wrap("file"), on_connect=on_connect)

    def _wrap(self, name: str):
        def handler(line: str) -> None:
            now = time.time()
            if name == "socket":
                self._last_socket_line_at = now
            else:
                self._last_file_line_at = now
            self._on_line(line)
        return handler

    def stop(self) -> None:
        self.socket.stop()
        self.file.stop()

    @property
    def active_transport_name(self) -> str:
        now = time.time()
        socket_fresh = (now - self._last_socket_line_at) < HEARTBEAT_TIMEOUT_SECONDS
        file_fresh = (now - self._last_file_line_at) < HEARTBEAT_TIMEOUT_SECONDS
        if socket_fresh:
            return "socket"
        if file_fresh:
            return "file"
        return "none"

    @property
    def is_connected(self) -> bool:
        return self.active_transport_name != "none"

    def send_line(self, line: str) -> None:
        active = self.active_transport_name
        if active == "socket":
            self.socket.send_line(line)
        elif active == "file":
            self.file.send_line(line)
        else:
            raise ConnectionError("No transport (socket or file) is currently active.")

    def read_ticks(self) -> dict | None:
        """The EA only pushes ticks.json while it's on the file fallback
        (it has no need to — and the spec doesn't ask it to — once the
        socket is live and a request/response round-trip is fast), so
        only trust the cache when that's the transport actually in use.
        """
        if self.active_transport_name != "file":
            return None
        return self.file.read_ticks()
