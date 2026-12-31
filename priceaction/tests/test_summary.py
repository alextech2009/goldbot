import json

import pytest

from core.models import Tick
from marketdata.models import CandleBar
from mt5.client import TIMEFRAMES
from mt5.mock_client import MockMT5Client
from priceaction.jobs import refresh_price_action
from priceaction.models import PriceActionSnapshot
from priceaction.summary import build_summary
from priceaction.tests.helpers import daily_bars, flat_bars, utc

NOW = utc(2026, 12, 30, 9, 0)
TODAY = utc(2026, 12, 30)


def _inputs():
    d1 = daily_bars(30, end_day_start=TODAY, price=2300)
    h1 = flat_bars(250, start=NOW - 250 * 3600, seconds=3600, price=2305, half_range=2)
    m15 = flat_bars(150, start=NOW - 150 * 900, seconds=900, price=2305, half_range=1)
    m5 = flat_bars(150, start=NOW - 150 * 300, seconds=300, price=2305, half_range=0.5)
    return d1, h1, m15, m5


def test_d1_is_a_supported_timeframe():
    assert "D1" in TIMEFRAMES
    client = MockMT5Client()
    client.connect(1, "pw", "demo")
    bars = client.copy_rates("XAUUSDm", "D1", 5)
    assert len(bars) == 5 and bars[1].time - bars[0].time == 86400


def test_summary_shape_and_json_safe():
    d1, h1, m15, m5 = _inputs()
    s = build_summary("XAUUSDm", "XAUUSD", d1=d1, h1=h1, m15=m15, m5=m5, now_ts=NOW, price=2305.0)
    assert set(s) >= {"symbol", "computed_at", "price", "day", "hour", "entry", "levels", "patterns", "energy", "lines"}
    assert set(s["lines"]) == {"day", "hour", "entry", "levels", "energy"}
    assert all(isinstance(v, str) and v for v in s["lines"].values())
    json.dumps(s)  # the AI and the web read it as JSON
    assert s["day"]["available"] and s["levels"]["y_high"] == 2310


def test_summary_on_short_data_says_unavailable_instead_of_guessing():
    s = build_summary("XAUUSDm", "XAUUSD", d1=[], h1=[], m15=[], m5=[], now_ts=NOW, price=2305.0)
    assert s["day"]["available"] is False
    assert s["hour"]["available"] is False
    assert s["energy"]["available"] is False
    assert all(not e["available"] for e in s["entry"])
    assert s["patterns"] == []
    json.dumps(s)


@pytest.mark.django_db
class TestJob:
    def _store(self, symbol, timeframe, bars):
        CandleBar.objects.bulk_create(
            CandleBar(symbol=symbol, timeframe=timeframe, time=int(c.time), open=c.open, high=c.high, low=c.low, close=c.close)
            for c in bars
        )

    def test_writes_and_updates_one_snapshot_per_symbol(self):
        import datetime
        d1, h1, m15, m5 = _inputs()
        for tf, bars in (("D1", d1), ("H1", h1), ("M15", m15), ("M5", m5)):
            self._store("XAUUSDm", tf, bars)
        Tick.objects.create(symbol="XAUUSDm", bid=2305.0, ask=2305.4)
        now = datetime.datetime.fromtimestamp(NOW, tz=datetime.UTC)
        assert refresh_price_action(["XAUUSDm", "NOPE"], now=now) == 1
        assert refresh_price_action(["XAUUSDm"], now=now) == 1
        snap = PriceActionSnapshot.objects.get(symbol="XAUUSDm")
        assert snap.summary["day"]["available"]
        assert PriceActionSnapshot.objects.count() == 1

    def test_symbol_without_candles_is_skipped(self):
        assert refresh_price_action(["XAUUSDm"]) == 0


def test_narrative_is_a_plain_sentence_and_json_safe():
    d1, h1, m15, m5 = _inputs()
    s = build_summary("XAUUSDm", "XAUUSD", d1=d1, h1=h1, m15=m15, m5=m5, now_ts=NOW, price=2305.0)
    assert isinstance(s["narrative"], str) and len(s["narrative"]) > 10
    json.dumps(s)


def test_narrative_says_unavailable_on_short_data():
    s = build_summary("XAUUSDm", "XAUUSD", d1=[], h1=[], m15=[], m5=[], now_ts=NOW, price=2305.0)
    assert "not enough" in s["narrative"].lower()
