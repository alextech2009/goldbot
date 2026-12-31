"""CandleCache (MAC-01a: "cache candles in SQLite, fetch only new bars
after the first load") — a plain SQLite file, tested directly with no
Django and no EA involved.
"""

from mt5.client import Candle
from mt5.eabridge_candle_cache import CandleCache


def _candle(t, close=1.0):
    return Candle(time=t, open=close, high=close, low=close, close=close, volume=1)


def test_empty_cache_has_no_latest_time_and_is_not_fresh(tmp_path):
    cache = CandleCache(tmp_path / "cache.sqlite3")
    assert cache.latest_time("XAUUSDm", "M15") is None
    assert cache.count("XAUUSDm", "M15") == 0
    assert not cache.is_fresh("XAUUSDm", "M15", now=1_000_000.0)


def test_store_then_most_recent_returns_oldest_first(tmp_path):
    cache = CandleCache(tmp_path / "cache.sqlite3")
    cache.store("XAUUSDm", "M15", [_candle(300), _candle(100), _candle(200)])
    candles = cache.most_recent("XAUUSDm", "M15", count=3)
    assert [c.time for c in candles] == [100, 200, 300]


def test_most_recent_respects_count(tmp_path):
    cache = CandleCache(tmp_path / "cache.sqlite3")
    cache.store("XAUUSDm", "M15", [_candle(t) for t in range(10)])
    candles = cache.most_recent("XAUUSDm", "M15", count=3)
    assert [c.time for c in candles] == [7, 8, 9]


def test_store_is_idempotent_on_the_same_bar(tmp_path):
    cache = CandleCache(tmp_path / "cache.sqlite3")
    cache.store("XAUUSDm", "M15", [_candle(100, close=1.0)])
    cache.store("XAUUSDm", "M15", [_candle(100, close=2.0)])  # same time, re-fetched later
    assert cache.count("XAUUSDm", "M15") == 1
    assert cache.most_recent("XAUUSDm", "M15", count=1)[0].close == 2.0


def test_symbols_and_timeframes_are_kept_separate(tmp_path):
    cache = CandleCache(tmp_path / "cache.sqlite3")
    cache.store("XAUUSDm", "M15", [_candle(100)])
    cache.store("EURUSDm", "M15", [_candle(200), _candle(300)])
    cache.store("XAUUSDm", "H1", [_candle(400)])
    assert cache.count("XAUUSDm", "M15") == 1
    assert cache.count("EURUSDm", "M15") == 2
    assert cache.count("XAUUSDm", "H1") == 1


def test_is_fresh_once_the_latest_bar_is_within_two_bar_periods(tmp_path):
    cache = CandleCache(tmp_path / "cache.sqlite3")
    now = 1_000_000.0
    cache.store("XAUUSDm", "M15", [_candle(now - 60)])  # one minute old
    assert cache.is_fresh("XAUUSDm", "M15", now)


def test_is_not_fresh_once_the_latest_bar_is_stale(tmp_path):
    cache = CandleCache(tmp_path / "cache.sqlite3")
    now = 1_000_000.0
    cache.store("XAUUSDm", "M15", [_candle(now - 10_000)])  # well past 2 M15 bars
    assert not cache.is_fresh("XAUUSDm", "M15", now)
