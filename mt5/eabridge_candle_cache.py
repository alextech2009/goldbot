"""SQLite cache for candles fetched over the EA bridge (MAC-01a: "chunk big
requests, cache candles, fetch only new bars after the first load").

Only EABridgeClient uses this — RealMT5Client/MockMT5Client answer
copy_rates() fast enough not to need it. Lives outside mt5/eabridge/
since it uses core.paths (a bot import), unlike that self-contained
package.
"""

import sqlite3
import threading
from pathlib import Path

from core.paths import get_data_dir
from mt5.client import Candle

_TIMEFRAME_SECONDS = {"M1": 60, "M5": 300, "M15": 900, "H1": 3600, "H4": 14400, "D1": 86400}


class CandleCache:
    def __init__(self, db_path: Path | None = None):
        self.db_path = db_path or (get_data_dir() / "eabridge_candle_cache.sqlite3")
        self._lock = threading.Lock()
        self._init_db()

    def _connect(self) -> sqlite3.Connection:
        return sqlite3.connect(self.db_path, timeout=5.0)

    def _init_db(self) -> None:
        with self._lock, self._connect() as conn:
            conn.execute(
                "CREATE TABLE IF NOT EXISTS candles ("
                "symbol TEXT NOT NULL, timeframe TEXT NOT NULL, time INTEGER NOT NULL, "
                "open REAL, high REAL, low REAL, close REAL, volume INTEGER, "
                "PRIMARY KEY (symbol, timeframe, time))"
            )

    def latest_time(self, symbol: str, timeframe: str) -> float | None:
        with self._lock, self._connect() as conn:
            row = conn.execute(
                "SELECT MAX(time) FROM candles WHERE symbol=? AND timeframe=?", (symbol, timeframe)
            ).fetchone()
        return row[0] if row and row[0] is not None else None

    def count(self, symbol: str, timeframe: str) -> int:
        with self._lock, self._connect() as conn:
            row = conn.execute(
                "SELECT COUNT(*) FROM candles WHERE symbol=? AND timeframe=?", (symbol, timeframe)
            ).fetchone()
        return row[0] if row else 0

    def store(self, symbol: str, timeframe: str, candles: list[Candle]) -> None:
        if not candles:
            return
        with self._lock, self._connect() as conn:
            conn.executemany(
                "INSERT OR REPLACE INTO candles (symbol, timeframe, time, open, high, low, close, volume) "
                "VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
                [(symbol, timeframe, c.time, c.open, c.high, c.low, c.close, c.volume) for c in candles],
            )

    def most_recent(self, symbol: str, timeframe: str, count: int) -> list[Candle]:
        with self._lock, self._connect() as conn:
            rows = conn.execute(
                "SELECT time, open, high, low, close, volume FROM candles "
                "WHERE symbol=? AND timeframe=? ORDER BY time DESC LIMIT ?",
                (symbol, timeframe, count),
            ).fetchall()
        candles = [Candle(time=r[0], open=r[1], high=r[2], low=r[3], close=r[4], volume=r[5]) for r in rows]
        return list(reversed(candles))  # oldest first, matching MT5Client's contract

    def is_fresh(self, symbol: str, timeframe: str, now: float) -> bool:
        """True once the newest cached bar is recent enough that only a
        small "catch up" fetch (not the full requested count) is needed —
        two bar periods of slack for the still-forming current candle.
        """
        latest = self.latest_time(symbol, timeframe)
        if latest is None:
            return False
        bar_seconds = _TIMEFRAME_SECONDS.get(timeframe, 60)
        return (now - latest) < (2 * bar_seconds)
