from dataclasses import dataclass
from datetime import UTC, datetime


@dataclass
class Bar:
    time: float
    open: float
    high: float
    low: float
    close: float
    volume: int = 0


def utc(year, month, day, hour=0, minute=0) -> float:
    return datetime(year, month, day, hour, minute, tzinfo=UTC).timestamp()


def flat_bars(count, *, start=0.0, seconds=3600, price=100.0, half_range=1.0):
    """`count` identical quiet candles (range 2*half_range), so ATR ~= 2*half_range."""
    return [
        Bar(start + i * seconds, price, price + half_range, price - half_range, price)
        for i in range(count)
    ]


def daily_bars(count, *, end_day_start, day_range=10.0, price=100.0):
    """`count` ordinary days ending with the one that opens at `end_day_start`."""
    days = []
    for i in range(count):
        t = end_day_start - (count - 1 - i) * 86400
        days.append(Bar(t, price, price + day_range, price, price + day_range / 2))
    return days
