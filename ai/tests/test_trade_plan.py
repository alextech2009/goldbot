from unittest.mock import Mock

import pytest

from ai.models import TradePlan
from ai.trade_plan import build_prompt, generate_trade_plan
from mt5.client import Candle
from strategy.context import StrategyContext


def _candle(close, time=0):
    return Candle(time=time, open=close, high=close + 0.5, low=close - 0.5, close=close, volume=1)


def _ctx(bid=2650.0, ask=2650.2):
    h1 = [_candle(2600 + i, time=i) for i in range(210)]
    m15 = [_candle(2600 + i * 0.1, time=i) for i in range(30)]
    return StrategyContext(
        symbol="XAUUSDm", now=None, bid=bid, ask=ask, spread_points=20, point=0.01,
        h1_candles=h1, m15_candles=m15, settings={},
    )


@pytest.mark.django_db
def test_build_prompt_includes_price_and_says_none_for_empty_news():
    prompt = build_prompt("XAUUSD", _ctx())
    assert "2650.0" in prompt
    assert "(none)" in prompt


@pytest.mark.django_db
def test_generate_trade_plan_stores_a_plan_on_success():
    client = Mock()
    client.generate_json.return_value = {
        "bias": "bullish", "confidence_pct": 70, "reason": "Trend and news agree.",
        "scenario": "Breaks resistance.", "suggested_sl_price": 2630.0, "suggested_tp_price": 2690.0,
    }
    plan = generate_trade_plan(client, "XAUUSD", _ctx())
    assert isinstance(plan, TradePlan)
    assert plan.symbol == "XAUUSD"
    assert plan.bias == "bullish"
    assert plan.price_at_call == 2650.0
    assert TradePlan.objects.count() == 1


@pytest.mark.django_db
def test_generate_trade_plan_returns_none_and_stores_nothing_on_failure():
    client = Mock()
    client.generate_json.return_value = None
    plan = generate_trade_plan(client, "XAUUSD", _ctx())
    assert plan is None
    assert TradePlan.objects.count() == 0
