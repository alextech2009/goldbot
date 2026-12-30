"""MAC-03's fallback transport, used only when the socket transport can't
reach the EA (e.g. a firewall blocking loopback sockets, or the broker's
sandboxing rules on that machine): the same protocol, carried as files
under the terminal's MQL5/Files/ folder instead of a TCP connection,
since that's the one filesystem location a sandboxed MQL5 script/EA may
read and write.

Layout under `base_dir` (normally .../MQL5/Files/goldbot_bridge/):

    to_ea/<request-id>.json     one file per request, written by Python,
                                 deleted by the EA once it has read it
    from_ea/<request-id>.json   one file per response, written by the EA,
                                 deleted by Python once it has read it
    heartbeat.json              overwritten by the EA roughly once a
                                 second; Python reads it by mtime, never
                                 deletes it

One file per message (rather than one shared log file) avoids the EA and
Python ever reading a half-written line — a real risk with file I/O
across two separate processes with no shared lock.
"""

import logging
import threading
import time
from collections.abc import Callable
from pathlib import Path

logger = logging.getLogger(__name__)

POLL_INTERVAL_SECONDS = 0.25


class FileTransport:
    def __init__(self, base_dir: Path | str):
        self.base_dir = Path(base_dir)
        self.to_ea_dir = self.base_dir / "to_ea"
        self.from_ea_dir = self.base_dir / "from_ea"
        self.heartbeat_path = self.base_dir / "heartbeat.json"

        self._poll_thread: threading.Thread | None = None
        self._stopping = threading.Event()
        self._on_line: Callable[[str], None] | None = None
        self._on_connect: Callable[[], None] | None = None
        self._seen_any = False
        self._last_heartbeat_mtime: float | None = None

    def start(self, on_line: Callable[[str], None], on_connect: Callable[[], None] | None = None) -> None:
        self._on_line = on_line
        self._on_connect = on_connect
        self.to_ea_dir.mkdir(parents=True, exist_ok=True)
        self.from_ea_dir.mkdir(parents=True, exist_ok=True)
        self._stopping.clear()
        self._poll_thread = threading.Thread(target=self._poll_loop, daemon=True)
        self._poll_thread.start()

    def stop(self) -> None:
        self._stopping.set()

    @property
    def is_connected(self) -> bool:
        if self._last_heartbeat_mtime is None:
            return False
        return (time.time() - self._last_heartbeat_mtime) < 5.0

    def send_line(self, line: str) -> None:
        """Only ever used for requests — responses/heartbeats flow the
        other way. The request's own `id` field names the file so the EA
        can match a response back to it without parsing every file.
        """
        import json

        payload = json.loads(line)
        request_id = payload.get("id") or str(time.time_ns())
        target = self.to_ea_dir / f"{request_id}.json"
        tmp = target.with_suffix(".tmp")
        tmp.write_text(line, encoding="utf-8")
        tmp.rename(target)  # atomic on the same filesystem; no half-written file is ever visible

    def _poll_loop(self) -> None:
        while not self._stopping.is_set():
            self._poll_heartbeat()
            self._poll_responses()
            time.sleep(POLL_INTERVAL_SECONDS)

    def _poll_heartbeat(self) -> None:
        try:
            mtime = self.heartbeat_path.stat().st_mtime
        except FileNotFoundError:
            return
        if mtime == self._last_heartbeat_mtime:
            return
        self._last_heartbeat_mtime = mtime
        if not self._seen_any:
            self._seen_any = True
            if self._on_connect is not None:
                self._on_connect()
        try:
            line = self.heartbeat_path.read_text(encoding="utf-8")
        except OSError:
            return
        if line.strip() and self._on_line is not None:
            self._on_line(line)

    def _poll_responses(self) -> None:
        try:
            response_files = sorted(self.from_ea_dir.glob("*.json"))
        except OSError:
            return
        for path in response_files:
            try:
                line = path.read_text(encoding="utf-8")
                path.unlink()
            except OSError:
                continue  # EA may still be writing it; pick it up next poll
            if line.strip() and self._on_line is not None:
                self._on_line(line)
