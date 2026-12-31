from priceaction.energy import analyse_energy
from priceaction.entry import analyse_entry
from priceaction.hours import analyse_hours, body_trend, mean_overlap, structure
from priceaction.levels import build_levels, round_step
from priceaction.tests.helpers import Bar, daily_bars, flat_bars, utc


def stepping(direction, n=10):
    out = []
    for i in range(n):
        base = 100 + direction * i * 2
        out.append(Bar(i * 3600, base, base + 2.5, base - 0.5, base + 2))
    return out


class TestHours:
    def test_structure_up_down_mixed(self):
        assert structure(stepping(+1)) == "HH/HL"
        assert structure(stepping(-1)) == "LH/LL"
        assert structure(flat_bars(8)) == "mixed"

    def test_body_trend(self):
        small = [Bar(i, 100, 102, 98, 100.5) for i in range(3)]
        big = [Bar(i, 100, 105, 99, 104) for i in range(3)]
        assert body_trend(small + big)[0] == "growing"
        assert body_trend(big + small)[0] == "shrinking"
        assert body_trend(small + small)[0] == "flat"
        assert body_trend(small)[0] == "flat"

    def test_overlap(self):
        assert mean_overlap(flat_bars(5)) == 1.0
        assert mean_overlap(stepping(+1, 5)) < 0.6

    def test_analyse_hours_and_distance_from_yesterday(self):
        out = analyse_hours(stepping(+1, 30), 130.0, {"high": 120.0, "low": 90.0, "close": 110.0})
        assert out["available"] and out["structure"] == "HH/HL"
        assert set(out["vs_yesterday_atr"]) == {"high", "low", "close"}

    def test_unavailable_on_short_data(self):
        assert analyse_hours(stepping(+1, 4), 100.0, None)["available"] is False


class TestLevels:
    NOW = utc(2026, 12, 30, 9, 0)  # a Wednesday
    TODAY = utc(2026, 12, 30)

    def test_yesterday_day_before_week_and_round(self):
        d1 = daily_bars(10, end_day_start=self.TODAY, day_range=10, price=2300)
        lv = build_levels(d1, [], self.NOW, 2312.0, "XAUUSD", 3.0)
        assert lv["y_high"] == 2310 and lv["y_low"] == 2300 and lv["y_close"] == 2305
        assert lv["dby_high"] == 2310
        assert lv["round_below"] == 2300 and lv["round_above"] == 2350
        assert "week_high" in lv

    def test_asia_range_only_from_todays_session(self):
        d1 = daily_bars(3, end_day_start=self.TODAY)
        intraday = [
            Bar(self.TODAY + 3600, 100, 105, 99, 101),
            Bar(self.TODAY + 2 * 3600, 101, 104, 97, 100),
            Bar(self.TODAY + 8 * 3600, 100, 120, 80, 100),  # after Asia
            Bar(self.TODAY - 3600, 100, 130, 70, 100),      # yesterday
        ]
        lv = build_levels(d1, intraday, self.NOW, 100.0, "XAUUSD", 3.0)
        assert lv["asia_high"] == 105 and lv["asia_low"] == 97

    def test_no_data_means_no_level_not_a_made_up_one(self):
        lv = build_levels([], [], self.NOW, 100.0, "XAUUSD", 3.0)
        assert "y_high" not in lv and "asia_high" not in lv and "week_high" not in lv

    def test_round_step_defaults(self):
        assert round_step("XAUUSD", 3.0) == 50.0
        assert round_step("EURUSD", 0.001) == 0.005
        assert round_step("UNKNOWN", 0.5) > 0


class TestEntry:
    def test_pullback_to_ema_in_an_uptrend_with_rejection_wick(self):
        candles = [Bar(i * 300, 100 + i, 101 + i, 99.5 + i, 100.8 + i) for i in range(60)]
        # a pullback candle back toward EMA20 with a long lower wick
        candles += [Bar(60 * 300, 150, 150.5, 140, 150.3)]
        out = analyse_entry(candles, "M5")
        assert out["available"] and out["trend_side"] == "up"
        assert out["timeframe"] == "M5"
        assert out["rejection_wick"] in ("bullish", None)

    def test_unavailable_on_short_data(self):
        assert analyse_entry(flat_bars(10), "M15")["available"] is False


class TestEnergy:
    def test_normal_slow_and_active(self):
        today = Bar(0, 100, 105, 100, 104)  # range 5
        noon = 12 * 3600
        out = analyse_energy(today, 10.0, noon)  # half the day, half the ADR
        assert out["energy"] == 50 and out["label"].startswith("normal")
        slow = analyse_energy(Bar(0, 100, 101, 100, 100.5), 10.0, noon)
        assert slow["energy"] < 35 and slow["label"].startswith("below")
        busy = analyse_energy(Bar(0, 100, 112, 100, 111), 10.0, noon)
        assert busy["energy"] == 100 and busy["label"].startswith("above")

    def test_too_early_in_the_day(self):
        out = analyse_energy(Bar(0, 100, 101, 100, 100.5), 10.0, 3600)
        assert out["energy"] is None

    def test_unavailable_without_adr_or_today(self):
        assert analyse_energy(None, 10.0, 0)["available"] is False
        assert analyse_energy(Bar(0, 1, 2, 0, 1), None, 0)["available"] is False
