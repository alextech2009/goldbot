from unittest.mock import Mock

import pytest

from ai.briefing import build_prompt, generate_briefing
from ai.models import Briefing
from mt5.client import Candle
from strategy.context import StrategyContext


def _candle(close, time=0):
    return Candle(time=time, open=close, high=close + 0.5, low=close - 0.5, close=close, volume=1)


def _ctx():
    m15 = [_candle(2600 + i * 0.1, time=i) for i in range(30)]
    return StrategyContext(
        symbol="XAUUSDm", now=None, bid=2650.0, ask=2650.2, spread_points=20, point=0.01,
        m15_candles=m15, settings={},
    )


VALID_RESPONSE = {
    "drivers": "Fed expectations are driving the market.",
    "big_players": "Funds are likely long.",
    "scenarios": [
        {"label": "bullish", "probability_pct": 35, "trigger": "break above", "target_zone": "2680-2700"},
        {"label": "base", "probability_pct": 40, "trigger": "range", "target_zone": "2620-2650"},
        {"label": "bearish", "probability_pct": 25, "trigger": "break below", "target_zone": "2570-2590"},
    ],
    "key_levels": [{"label": "Swing high", "price": 2650.0}],
    "stay_out_reason": "Ahead of FOMC.",
}


@pytest.mark.django_db
def test_build_prompt_includes_price():
    prompt = build_prompt("XAUUSD", _ctx())
    assert "2650.0" in prompt


@pytest.mark.django_db
def test_generate_briefing_stores_on_success():
    client = Mock()
    client.generate_json.return_value = VALID_RESPONSE
    briefing = generate_briefing(client, "XAUUSD", _ctx())
    assert isinstance(briefing, Briefing)
    assert briefing.symbol == "XAUUSD"
    assert len(briefing.scenarios) == 3
    assert Briefing.objects.count() == 1


@pytest.mark.django_db
def test_generate_briefing_returns_none_on_failure():
    client = Mock()
    client.generate_json.return_value = None
    briefing = generate_briefing(client, "XAUUSD", _ctx())
    assert briefing is None
    assert Briefing.objects.count() == 0
