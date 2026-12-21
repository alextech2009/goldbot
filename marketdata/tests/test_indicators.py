from mt5.client import Candle
from marketdata.indicators import atr


def _candle(high, low, close):
    return Candle(time=0, open=close, high=high, low=low, close=close, volume=1)


def test_atr_needs_at_least_period_plus_one_candles():
    candles = [_candle(10, 9, 9.5) for _ in range(10)]
    assert atr(candles, period=14) == 0.0


def test_atr_of_flat_candles_is_their_range():
    candles = [_candle(10, 9, 9.5) for _ in range(20)]
    assert atr(candles, period=14) == 1.0


def test_atr_reflects_gap_between_candles():
    candles = [_candle(10, 9, 9.5) for _ in range(14)]
    candles.append(_candle(20, 19, 19.5))  # gap up from previous close of 9.5
    value = atr(candles, period=14)
    assert value > 1.0
