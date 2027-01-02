import pytest

from priceaction.days import adr, analyse_days, classify_day, open_crossings
from priceaction.tests.helpers import Bar, daily_bars, utc

PREV = Bar(0, 100, 110, 100, 105)  # range 10, so ADR = 10 below makes ranges read as multiples


def day(o, h, l, c, t=86400):
    return Bar(t, o, h, l, c)


class TestDayTypes:
    def test_strong_bull(self):
        # range 1.3x ADR, body 96%, closed on the high, no new low
        assert classify_day(day(100, 113, 100, 112.5), PREV, 10.0) == "strong_bull"

    def test_strong_bear(self):
        prev = Bar(0, 100, 115, 100, 110)
        assert classify_day(day(112, 112, 99, 99.5), prev, 10.0) == "strong_bear"

    def test_reversal_bear_new_high_then_closes_in_bottom_third(self):
        assert classify_day(day(108, 112, 104, 105), PREV, 10.0) == "reversal_bear"

    def test_reversal_bull_new_low_then_closes_in_top_third(self):
        assert classify_day(day(100, 104, 98, 103), PREV, 10.0) == "reversal_bull"

    def test_reversal_wins_over_strong_trend(self):
        # spikes over the old high, then dumps: big and directional, but a failed breakout first
        assert classify_day(day(111, 112, 98, 98.5), PREV, 10.0) == "reversal_bear"

    def test_choppy_big_range_small_body(self):
        prev = Bar(0, 100, 115, 95, 105)
        assert classify_day(day(105, 112, 100, 106), prev, 10.0) == "choppy"

    def test_sluggish_by_small_range(self):
        prev = Bar(0, 100, 115, 95, 105)
        assert classify_day(day(104, 107, 102, 105), prev, 10.0) == "sluggish"

    def test_sluggish_by_small_body_and_repeated_open_crossings(self):
        prev = Bar(0, 100, 115, 95, 105)
        quiet_but_crossing = day(105, 109, 101, 106)  # range 0.8x ADR, body 12%
        assert classify_day(quiet_but_crossing, prev, 10.0, crossings=3) == "sluggish"
        assert classify_day(quiet_but_crossing, prev, 10.0, crossings=2) == "normal"

    def test_normal(self):
        prev = Bar(0, 100, 115, 95, 105)
        assert classify_day(day(100, 108, 100, 107), prev, 10.0) == "normal"

    def test_unknown_without_an_adr_or_a_previous_day(self):
        assert classify_day(day(100, 113, 100, 112.5), PREV, None) == "unknown"
        assert classify_day(day(100, 113, 100, 112.5), None, 10.0) == "unknown"

    def test_a_zero_range_day_is_unknown_not_a_crash(self):
        assert classify_day(day(100, 100, 100, 100), PREV, 10.0) == "unknown"


class TestAdrAndCrossings:
    def test_adr_is_the_mean_range_of_the_last_20_days(self):
        days = [Bar(i, 0, r, 0, 0) for i, r in enumerate([99] * 5 + [10] * 10 + [20] * 10)]
        assert adr(days) == pytest.approx(15.0)  # last 20: 10 x 10 and 10 x 20

    def test_adr_needs_20_days(self):
        assert adr([Bar(i, 0, 10, 0, 0) for i in range(19)]) is None

    def test_open_crossings_counts_side_switches_of_h1_closes(self):
        d = Bar(0, 100, 0, 0, 0)
        closes = [101, 99, 101, 99, 99.5, 101]  # sides: + - + - - +  -> 4 switches
        h1 = [Bar(i * 3600, 100, 102, 98, c) for i, c in enumerate(closes)]
        assert open_crossings(d, h1) == 4

    def test_open_crossings_ignores_candles_outside_that_day(self):
        d = Bar(0, 100, 0, 0, 0)
        h1 = [Bar(-3600, 100, 102, 98, 101), Bar(0, 100, 102, 98, 99), Bar(86400, 100, 102, 98, 101)]
        assert open_crossings(d, h1) == 0


class TestAnalyseDays:
    NOW = utc(2026, 12, 30, 9, 0)
    TODAY = utc(2026, 12, 30)

    def test_labels_the_last_ten_completed_days_and_drops_the_forming_one(self):
        d1 = daily_bars(30, end_day_start=self.TODAY)  # last bar is today's, still forming
        result = analyse_days(d1, [], self.NOW)
        assert result["available"]
        assert len(result["last_days"]) == 10
        assert result["yesterday"]["date_ts"] == self.TODAY - 86400
        assert result["adr20"] == pytest.approx(10.0)

    def test_early_days_without_20_prior_days_are_unknown(self):
        d1 = daily_bars(10, end_day_start=self.TODAY)
        result = analyse_days(d1, [], self.NOW)
        assert result["last_days"] == ["unknown"] * 9

    def test_unavailable_with_under_two_completed_days(self):
        d1 = daily_bars(2, end_day_start=self.TODAY)  # one completed + today forming
        result = analyse_days(d1, [], self.NOW)
        assert result["available"] is False
        assert result["days_used"] == 1

    def test_days_used_counts_every_completed_day_not_just_the_last_ten_shown(self):
        d1 = daily_bars(30, end_day_start=self.TODAY)
        assert analyse_days(d1, [], self.NOW)["days_used"] == 29  # 30 bars, today's still forming

    def test_break_of_previous_high_is_marked_held_or_reversed(self):
        d1 = daily_bars(30, end_day_start=self.TODAY)
        held = Bar(self.TODAY - 86400, 100, 112, 100, 111)  # beat 110, closed above it
        d1[-2] = held
        assert analyse_days(d1, [], self.NOW)["yesterday"]["prev_high_break"] == "held"
        d1[-2] = Bar(self.TODAY - 86400, 100, 112, 100, 108)  # beat 110, closed back under
        assert analyse_days(d1, [], self.NOW)["yesterday"]["prev_high_break"] == "reversed"
