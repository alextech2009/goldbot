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
                                 deleted by the Python client that sent
                                 that request id (and only that one —
                                 several clients may share the folder);
                                 unclaimed files are removed once stale
    heartbeat.json              overwritten by the EA roughly once a
                                 second; Python reads it by mtime, never
                                 deletes it
    ticks.json                  a side channel (no request needed): the
                                 EA pushes {symbol: {bid, ask, time}} for
                                 every Market Watch symbol, written only
                                 when something changed, at most once a
                                 second (MAC-04's "file fallback survives
                                 load" — avoids a round trip file per tick
                                 poll). EABridgeClient reads it directly;
                                 read_ticks() below is the generic access.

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

# A response nobody claimed (its sender died or gave up) is deleted once
# it's this old. Longer than any call's timeout, so a slow-but-live call
# never loses its answer to this cleanup.
ORPHAN_RESPONSE_MAX_AGE_SECONDS = 120.0


class FileTransport:
    def __init__(self, base_dir: Path | str):
        self.base_dir = Path(base_dir)
        self.to_ea_dir = self.base_dir / "to_ea"
        self.from_ea_dir = self.base_dir / "from_ea"
        self.heartbeat_path = self.base_dir / "heartbeat.json"
        self.ticks_path = self.base_dir / "ticks.json"

        self._poll_thread: threading.Thread | None = None
        self._stopping = threading.Event()
        self._on_line: Callable[[str], None] | None = None
        self._on_connect: Callable[[], None] | None = None
        self._seen_any = False
        self._last_heartbeat_mtime: float | None = None
        # Ids this transport sent: only their responses are ours to take.
        # Several clients can share one folder (two run_bots, a diagnostic
        # script), and taking every file would steal each other's answers.
        self._outstanding_ids: dict[str, float] = {}  # id -> when it was sent
        self._outstanding_lock = threading.Lock()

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
        with self._outstanding_lock:
            self._outstanding_ids[request_id] = time.time()
        target = self.to_ea_dir / f"{request_id}.json"
        tmp = target.with_suffix(".tmp")
        tmp.write_text(line, encoding="utf-8")
        tmp.rename(target)  # atomic on the same filesystem; no half-written file is ever visible

    def read_ticks(self) -> dict | None:
        """The {symbol: {bid, ask, time}} side channel, or None if the EA
        hasn't written one yet. Read on demand, not polled on a thread —
        callers (EABridgeClient.symbol_info_tick) check this before
        falling back to a real request/response round trip.
        """
        import json

        try:
            raw = self.ticks_path.read_text(encoding="utf-8")
        except OSError:
            return None
        try:
            return json.loads(raw)
        except json.JSONDecodeError:
            return None  # caught mid-write despite the EA's own atomic rename; just retry next time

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
        now = time.time()
        with self._outstanding_lock:
            expired = [i for i, sent in self._outstanding_ids.items() if now - sent > ORPHAN_RESPONSE_MAX_AGE_SECONDS]
            for request_id in expired:
                del self._outstanding_ids[request_id]
        for path in response_files:
            with self._outstanding_lock:
                ours = path.stem in self._outstanding_ids
            if not ours:
                self._delete_if_orphaned(path, now)
                continue
            try:
                line = path.read_text(encoding="utf-8")
                path.unlink()
            except OSError:
                continue  # EA may still be writing it; pick it up next poll
            with self._outstanding_lock:
                self._outstanding_ids.pop(path.stem, None)
            if line.strip() and self._on_line is not None:
                self._on_line(line)

    @staticmethod
    def _delete_if_orphaned(path: Path, now: float) -> None:
        try:
            if now - path.stat().st_mtime > ORPHAN_RESPONSE_MAX_AGE_SECONDS:
                path.unlink()
        except OSError:
            pass  # another client got to it first
