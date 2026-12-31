from priceaction.history import SummaryCache
from priceaction.tests.helpers import daily_bars, flat_bars


def test_recomputes_only_when_a_new_h1_bar_opens():
    cache = SummaryCache("XAUUSDm", "XAUUSD")
    d1 = daily_bars(30, end_day_start=0, price=100)
    h1 = flat_bars(30, seconds=3600, price=100)
    m15 = flat_bars(30, seconds=900, price=100)
    m5 = flat_bars(30, seconds=300, price=100)

    first = cache.at(d1=d1, h1=h1, m15=m15, m5=m5, now_ts=h1[-1].time + 1800, price=100.0)
    same_hour = cache.at(d1=d1, h1=h1, m15=m15, m5=m5 + flat_bars(1, start=m5[-1].time + 300, price=101.0),
                          now_ts=h1[-1].time + 2000, price=101.0)
    assert same_hour is first  # still inside the same H1 bar -> cached, unchanged price ignored

    h1_next = h1 + flat_bars(1, start=h1[-1].time + 3600, seconds=3600, price=102.0)
    new_hour = cache.at(d1=d1, h1=h1_next, m15=m15, m5=m5, now_ts=h1_next[-1].time + 1800, price=102.0)
    assert new_hour is not first


def test_never_sees_candles_after_now():
    cache = SummaryCache("XAUUSDm", "XAUUSD")
    d1 = daily_bars(30, end_day_start=0, price=100)
    h1 = flat_bars(5, seconds=3600, price=100)
    summary = cache.at(d1=d1, h1=h1, m15=[], m5=[], now_ts=h1[-1].time + 60, price=100.0)
    assert summary["hour"]["available"] is False  # too few H1 candles passed in on purpose
