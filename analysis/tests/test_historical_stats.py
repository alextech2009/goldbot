from dataclasses import dataclass

from analysis.historical_stats import compute_historical_stats


@dataclass
class Bar:
    time: int
    open: float
    high: float
    low: float
    close: float


def _trending_bars(n, start=100.0, step=0.3, wiggle=0.5):
    bars = []
    price = start
    for i in range(n):
        price += step
        bars.append(Bar(time=i * 900, open=price, high=price + wiggle, low=price - wiggle, close=price))
    return bars


def test_returns_empty_without_enough_history():
    assert compute_historical_stats(_trending_bars(5), "XAUUSD") == []


def test_computes_a_stat_per_direction_atr_multiple_and_hour():
    bars = _trending_bars(80)
    results = compute_historical_stats(bars, "XAUUSD", max_bars=20)
    assert results
    assert all(r["symbol"] == "XAUUSD" for r in results)
    assert all(r["direction"] in ("buy", "sell") for r in results)
    assert all(r["sample_size"] > 0 for r in results)
    assert all(0.0 <= r["tp_first_rate"] <= 1.0 for r in results)


def test_an_uptrend_favors_buy_tp_first_rate_over_sell():
    bars = _trending_bars(100, step=0.4, wiggle=0.3)
    results = compute_historical_stats(bars, "XAUUSD", max_bars=20)
    by_direction = {}
    for r in results:
        by_direction.setdefault(r["direction"], []).append(r["tp_first_rate"])
    avg_buy = sum(by_direction["buy"]) / len(by_direction["buy"])
    avg_sell = sum(by_direction["sell"]) / len(by_direction["sell"])
    assert avg_buy > avg_sell
