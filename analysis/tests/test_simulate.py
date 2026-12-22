from dataclasses import dataclass

from analysis.simulate import simulate_trade_forward


@dataclass
class Bar:
    time: int
    open: float
    high: float
    low: float
    close: float


def _bars(closes):
    return [Bar(time=i * 900, open=c, high=c + 0.5, low=c - 0.5, close=c) for i, c in enumerate(closes)]


def test_buy_hits_tp_first():
    bars = _bars([100, 100, 100, 101, 103])  # bar 4's high (103.5) clears TP
    outcome = simulate_trade_forward(bars, entry_index=0, direction="buy", sl_distance=2.0, tp_distance=2.0)
    assert outcome.result == "tp"
    assert outcome.bars_to_resolve == 4


def test_buy_hits_sl_first():
    bars = _bars([100, 100, 97, 103])  # bar 2's low (96.5) breaches SL before bar 3's high would hit TP
    outcome = simulate_trade_forward(bars, entry_index=0, direction="buy", sl_distance=2.0, tp_distance=2.0)
    assert outcome.result == "sl"
    assert outcome.bars_to_resolve == 2


def test_sell_hits_tp_first():
    bars = _bars([100, 100, 97])  # bar 2's low (96.5) clears a sell's TP (price falls)
    outcome = simulate_trade_forward(bars, entry_index=0, direction="sell", sl_distance=2.0, tp_distance=2.0)
    assert outcome.result == "tp"
    assert outcome.bars_to_resolve == 2


def test_sell_hits_sl_first():
    bars = _bars([100, 100, 103])  # bar 2's high (103.5) breaches a sell's SL (price rises)
    outcome = simulate_trade_forward(bars, entry_index=0, direction="sell", sl_distance=2.0, tp_distance=2.0)
    assert outcome.result == "sl"
    assert outcome.bars_to_resolve == 2


def test_same_bar_touching_both_assumes_sl_first():
    bars = _bars([100, 100])  # bar 1's range (99.5-100.5) wouldn't touch either with distance 2.0; use a wide bar instead
    bars[1].high, bars[1].low = 105.0, 95.0  # both SL (98) and TP (102) are inside this bar's range
    outcome = simulate_trade_forward(bars, entry_index=0, direction="buy", sl_distance=2.0, tp_distance=2.0)
    assert outcome.result == "sl"


def test_timeout_when_neither_is_touched_within_max_bars():
    bars = _bars([100] * 10)  # flat market, never moves
    outcome = simulate_trade_forward(bars, entry_index=0, direction="buy", sl_distance=2.0, tp_distance=2.0, max_bars=5)
    assert outcome.result == "timeout"
    assert outcome.bars_to_resolve == 5
