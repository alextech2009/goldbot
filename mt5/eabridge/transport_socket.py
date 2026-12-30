"""The primary transport (MAC-03): a plain TCP **server** on the Python
side, because MQL5 only has client sockets (SocketCreate/SocketConnect) —
the EA always dials out to us, never the other way round. One EA
connection at a time; a new one replaces whatever was there before (the
EA reconnecting after an MT5/terminal restart is the normal case, not an
error).

Newline-delimited JSON, decoded with mt5.eabridge.protocol. This module
only moves bytes/lines; it knows nothing about requests, responses or
staleness — that's server.py's job.
"""

import logging
import socket
import threading
from collections.abc import Callable

logger = logging.getLogger(__name__)


class SocketTransport:
    def __init__(self, host: str = "127.0.0.1", port: int = 53535):
        self.host = host
        self.port = port
        self._listener_sock: socket.socket | None = None
        self._conn: socket.socket | None = None
        self._conn_lock = threading.Lock()
        self._accept_thread: threading.Thread | None = None
        self._reader_thread: threading.Thread | None = None
        self._stopping = threading.Event()
        self._on_line: Callable[[str], None] | None = None
        self._on_connect: Callable[[], None] | None = None

    def start(self, on_line: Callable[[str], None], on_connect: Callable[[], None] | None = None) -> None:
        self._on_line = on_line
        self._on_connect = on_connect
        self._stopping.clear()
        self._listener_sock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        self._listener_sock.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        self._listener_sock.bind((self.host, self.port))
        self._listener_sock.listen(1)
        self._accept_thread = threading.Thread(target=self._accept_loop, daemon=True)
        self._accept_thread.start()

    def stop(self) -> None:
        self._stopping.set()
        with self._conn_lock:
            if self._conn is not None:
                try:
                    self._conn.close()
                except OSError:
                    pass
                self._conn = None
        if self._listener_sock is not None:
            try:
                self._listener_sock.close()
            except OSError:
                pass
            self._listener_sock = None

    @property
    def is_connected(self) -> bool:
        with self._conn_lock:
            return self._conn is not None

    def send_line(self, line: str) -> None:
        with self._conn_lock:
            if self._conn is None:
                raise ConnectionError("No EA connected to the bridge.")
            try:
                self._conn.sendall((line + "\n").encode("utf-8"))
            except OSError as exc:
                self._conn = None
                raise ConnectionError(f"Lost the EA connection: {exc}") from exc

    def _accept_loop(self) -> None:
        while not self._stopping.is_set():
            try:
                conn, addr = self._listener_sock.accept()
            except OSError:
                return  # listener closed during stop()
            logger.info("EA connected to the bridge from %s", addr)
            with self._conn_lock:
                if self._conn is not None:
                    try:
                        self._conn.close()
                    except OSError:
                        pass
                self._conn = conn
            if self._on_connect is not None:
                self._on_connect()
            self._reader_thread = threading.Thread(target=self._read_loop, args=(conn,), daemon=True)
            self._reader_thread.start()

    def _read_loop(self, conn: socket.socket) -> None:
        buffer = b""
        while not self._stopping.is_set():
            try:
                chunk = conn.recv(4096)
            except OSError:
                break
            if not chunk:
                break
            buffer += chunk
            while b"\n" in buffer:
                raw_line, buffer = buffer.split(b"\n", 1)
                line = raw_line.decode("utf-8", errors="replace").strip()
                if line and self._on_line is not None:
                    self._on_line(line)
        with self._conn_lock:
            if self._conn is conn:
                self._conn = None
        logger.info("EA connection closed.")
