from priceaction.patterns import detect_at, detect_patterns
from priceaction.tests.helpers import Bar, flat_bars


def b(o, h, l, c, t=0):
    return Bar(t, o, h, l, c)


def names(candles, i):
    return detect_at(candles, i)


def test_bullish_engulfing():
    assert ("engulfing", "bullish") in names([b(105, 106, 100, 101), b(100, 108, 99, 107)], 1)


def test_bearish_engulfing():
    assert ("engulfing", "bearish") in names([b(100, 106, 99, 105), b(106, 107, 98, 99)], 1)


def test_small_candle_does_not_engulf():
    assert ("engulfing", "bullish") not in names([b(110, 111, 100, 101), b(102, 104, 101, 103)], 1)


def test_inside_bar():
    assert ("inside_bar", "neutral") in names([b(100, 110, 90, 105), b(101, 106, 95, 102)], 1)


def test_bullish_pin_bar_hammer():
    # body 10% at the top, long lower wick
    assert ("pin_bar", "bullish") in names([b(100, 101, 99, 100), b(104, 105, 95, 104.5)], 1)


def test_bearish_pin_bar_shooting_star():
    assert ("pin_bar", "bearish") in names([b(100, 101, 99, 100), b(100.5, 110, 99.9, 100)], 1)


def test_doji():
    assert ("doji", "neutral") in names([b(100, 101, 99, 100), b(100, 105, 95, 100.2)], 1)


def test_three_strong_bullish_and_bearish():
    up = [b(100, 106, 99.5, 105), b(105, 111, 104.5, 110), b(110, 116, 109.5, 115)]
    down = [b(115, 115.5, 109, 110), b(110, 110.5, 104, 105), b(105, 105.5, 99, 100)]
    assert ("three_strong", "bullish") in names(up, 2)
    assert ("three_strong", "bearish") in names(down, 2)


def test_two_strong_candles_are_not_three():
    mixed = [b(100, 101, 99, 100.2), b(105, 111, 104.5, 110), b(110, 116, 109.5, 115)]
    assert ("three_strong", "bullish") not in names(mixed, 2)


def test_zero_range_candle_gives_nothing():
    assert names([b(100, 100, 100, 100)], 0) == []


def _history_then(last_candles):
    return flat_bars(20, price=100.0, half_range=1.0, seconds=300) + last_candles


def test_pattern_at_a_level_is_reported():
    hammer = Bar(20 * 300, 100.5, 101, 95, 100.8)
    out = detect_patterns(_history_then([hammer]), "M5", {"y_low": 95.2})
    pin = [p for p in out if p["type"] == "pin_bar"]
    assert len(pin) == 1
    assert pin[0]["level"] == "y_low" and pin[0]["timeframe"] == "M5" and pin[0]["direction"] == "bullish"


def test_same_pattern_far_from_any_level_is_ignored():
    hammer = Bar(20 * 300, 100.5, 101, 95, 100.8)
    assert detect_patterns(_history_then([hammer]), "M5", {"y_low": 60.0}) == []


def test_too_few_candles_gives_nothing():
    assert detect_patterns(flat_bars(5), "M5", {"x": 100.0}) == []
