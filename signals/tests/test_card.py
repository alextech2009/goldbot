from datetime import UTC, datetime
from unittest.mock import patch

import pytest

from ai.models import TradePlan
from core.models import AccountSnapshot, Tick
from core.settings_store import set_setting
from marketdata.models import CandleBar, SymbolSpec
from signals import card
from strategy.engine import CheckResult

pytestmark = pytest.mark.django_db

# A fixed, ordinary Wednesday — never near FR-RISK-16's Friday-close/weekend
# edge, so these tests don't flip RED depending on what day it's actually run.
_NOW = datetime(2025, 6, 4, 14, 0, tzinfo=UTC)


def seed_analysis_cache(symbol="EURUSDm"):
    AccountSnapshot.objects.update_or_create(
        pk=1, defaults={
            "balance": 1000.0, "equity": 1000.0, "currency": "USD", "peak_equity": 1000.0,
            "margin_used": 0.0, "margin_free": 1000.0, "margin_level_pct": 0.0, "leverage": 100,
        },
    )
    SymbolSpec.objects.update_or_create(
        symbol=symbol, defaults={
            "point": 0.00001, "contract_size": 100000.0, "tick_value": 1.0, "trade_stops_level": 50,
            "volume_min": 0.01, "volume_max": 100.0, "volume_step": 0.01,
        },
    )
    Tick.objects.create(symbol=symbol, bid=1.0500, ask=1.0501)


def seed_m15_candles(symbol="EURUSDm", count=30):
    base_time = 1_700_000_000
    rows = [
        CandleBar(
            symbol=symbol, timeframe="M15", time=base_time + i * 900,
            open=1.05, high=1.0505, low=1.0495, close=1.0502, volume=10,
        )
        for i in range(count)
    ]
    CandleBar.objects.bulk_create(rows)


def _passing_checklist():
    return [
        CheckResult("STRAT-00", "Market hours", True, "ok", {}),
        CheckResult("STRAT-03", "Market regime (ADX/ATR)", True, "ADX is healthy.", {"adx": 25.0}),
        CheckResult("STRAT-04", "H1/M15 trend agreement", True, "ok", {}),
        CheckResult("STRAT-07", "Spread", True, "ok", {}),
    ]


def _failing_checklist():
    return [
        CheckResult("STRAT-00", "Market hours", True, "ok", {}),
        CheckResult(
            "STRAT-03", "Market regime (ADX/ATR)", False, "ADX 18.9 is below the 20.0 minimum.",
            {"adx": 18.9, "adx_min": 20.0},
        ),
        CheckResult("STRAT-07", "Spread", True, "ok", {}),
    ]


def test_returns_none_without_cached_tick_or_spec():
    assert card.build_signal_card("EURUSDm", now=_NOW) is None


def test_waits_when_no_trend_and_no_ai_bias():
    seed_analysis_cache()
    seed_m15_candles()
    with patch.object(card, "check_strat_04_trend_agreement", return_value=(False, "no trend", {})):
        result = card.build_signal_card("EURUSDm", now=_NOW)
    assert result.status == "WAIT"
    assert result.direction is None


def test_ai_bias_is_used_as_the_direction_when_present():
    seed_analysis_cache()
    seed_m15_candles()
    TradePlan.objects.create(symbol="EURUSD", bias="bullish", confidence_pct=80.0, reason="r", scenario="s")
    with (
        patch.object(card, "check_strat_04_trend_agreement", return_value=(False, "no trend", {})),
        patch.object(card, "evaluate_direction_verbose", return_value=_passing_checklist()),
        patch.object(card, "resolve_sl_tp", return_value=(1.0490, 1.0530, "")),
    ):
        result = card.build_signal_card("EURUSDm", now=_NOW)
    assert result.direction == "buy"


def test_green_when_strategy_and_risk_both_pass():
    seed_analysis_cache()
    seed_m15_candles()
    with (
        patch.object(card, "check_strat_04_trend_agreement", return_value=(True, "ok", {"direction": "buy"})),
        patch.object(card, "evaluate_direction_verbose", return_value=_passing_checklist()),
        patch.object(card, "resolve_sl_tp", return_value=(1.0490, 1.0530, "")),
    ):
        result = card.build_signal_card("EURUSDm", now=_NOW)
    assert result.status == "GREEN"
    assert result.direction == "buy"
    assert result.entry_price == pytest.approx(1.0501)
    assert result.sl_price == pytest.approx(1.0490)
    assert result.tp_price == pytest.approx(1.0530)
    assert result.volume is not None
    assert result.r_multiple is not None
    assert not result.risk_rejections


def test_amber_when_a_strategy_check_fails_but_risk_passes():
    seed_analysis_cache()
    seed_m15_candles()
    with (
        patch.object(card, "check_strat_04_trend_agreement", return_value=(True, "ok", {"direction": "buy"})),
        patch.object(card, "evaluate_direction_verbose", return_value=_failing_checklist()),
        patch.object(card, "resolve_sl_tp", return_value=(1.0490, 1.0530, "")),
    ):
        result = card.build_signal_card("EURUSDm", now=_NOW)
    assert result.status == "AMBER"
    assert "ADX" in result.status_reason
    assert result.near_miss is not None
    assert "Almost" in result.near_miss


def test_amber_when_a_risk_rule_only_warns():
    # message-2 amendment: the kill switch is a warning for a manual
    # trade, not a block — the card still offers a Place button (under
    # "I ACCEPT"), it's just AMBER instead of hidden.
    seed_analysis_cache()
    seed_m15_candles()
    set_setting("risk_kill_switch_locked", True)
    with (
        patch.object(card, "check_strat_04_trend_agreement", return_value=(True, "ok", {"direction": "buy"})),
        patch.object(card, "evaluate_direction_verbose", return_value=_passing_checklist()),
        patch.object(card, "resolve_sl_tp", return_value=(1.0490, 1.0530, "")),
    ):
        result = card.build_signal_card("EURUSDm", now=_NOW)
    assert result.status == "AMBER"
    assert "FR-RISK-09" in result.status_reason
    assert any(w["rule_id"] == "FR-RISK-09" for w in result.warnings)
    assert not result.risk_rejections  # not a hard block


def test_red_when_margin_is_not_enough():
    # FR-RISK-13 is one of the few rules still a hard block for a manual
    # trade — the broker would reject an order it can't afford the margin
    # for regardless.
    seed_analysis_cache()
    seed_m15_candles()
    AccountSnapshot.objects.update_or_create(pk=1, defaults={"margin_free": 0.01, "margin_used": 0.0})
    with (
        patch.object(card, "check_strat_04_trend_agreement", return_value=(True, "ok", {"direction": "buy"})),
        patch.object(card, "evaluate_direction_verbose", return_value=_passing_checklist()),
        patch.object(card, "resolve_sl_tp", return_value=(1.0490, 1.0530, "")),
    ):
        result = card.build_signal_card("EURUSDm", now=_NOW)
    assert result.status == "RED"
    assert "FR-RISK-13" in result.status_reason
    assert any(r["rule_id"] == "FR-RISK-13" for r in result.risk_rejections)


def test_waits_when_sl_cannot_be_sized():
    seed_analysis_cache()
    seed_m15_candles()
    with (
        patch.object(card, "check_strat_04_trend_agreement", return_value=(True, "ok", {"direction": "buy"})),
        patch.object(card, "evaluate_direction_verbose", return_value=_passing_checklist()),
        patch.object(card, "resolve_sl_tp", return_value=(None, None, "")),
    ):
        result = card.build_signal_card("EURUSDm", now=_NOW)
    assert result.status == "WAIT"
    assert "ATR" in result.status_reason


def test_four_scores_are_present_on_a_built_card():
    seed_analysis_cache()
    seed_m15_candles()
    with (
        patch.object(card, "check_strat_04_trend_agreement", return_value=(True, "ok", {"direction": "buy"})),
        patch.object(card, "evaluate_direction_verbose", return_value=_passing_checklist()),
        patch.object(card, "resolve_sl_tp", return_value=(1.0490, 1.0530, "")),
    ):
        result = card.build_signal_card("EURUSDm", now=_NOW)
    assert result.checklist_score_pct == pytest.approx(100.0)
    assert result.ai_score_pct is None  # no fresh TradePlan seeded
    assert result.maths_score_pct is None  # not enough history yet
    assert result.news_score_pct is not None  # compute_news_score never returns None for a known symbol
    assert result.overall_score_pct is not None


def test_ai_risk_view_text_is_read_from_the_latest_cached_view():
    from ai.models import RiskView

    seed_analysis_cache()
    seed_m15_candles()
    RiskView.objects.create(
        symbol="EURUSD", direction="buy", status="GREEN", text="A clean, low-risk setup.",
    )
    with (
        patch.object(card, "check_strat_04_trend_agreement", return_value=(True, "ok", {"direction": "buy"})),
        patch.object(card, "evaluate_direction_verbose", return_value=_passing_checklist()),
        patch.object(card, "resolve_sl_tp", return_value=(1.0490, 1.0530, "")),
    ):
        result = card.build_signal_card("EURUSDm", now=_NOW)
    assert result.ai_risk_view_text == "A clean, low-risk setup."
    assert result.ai_risk_view_age_minutes is not None


def test_ai_risk_view_text_is_none_without_a_cached_view():
    seed_analysis_cache()
    seed_m15_candles()
    with (
        patch.object(card, "check_strat_04_trend_agreement", return_value=(True, "ok", {"direction": "buy"})),
        patch.object(card, "evaluate_direction_verbose", return_value=_passing_checklist()),
        patch.object(card, "resolve_sl_tp", return_value=(1.0490, 1.0530, "")),
    ):
        result = card.build_signal_card("EURUSDm", now=_NOW)
    assert result.ai_risk_view_text is None


def test_check_both_sides_returns_none_without_cached_tick_or_spec():
    assert card.check_both_sides("EURUSDm", now=_NOW) is None


def test_check_both_sides_returns_both_directions_breakdowns():
    seed_analysis_cache()
    seed_m15_candles()
    with patch("strategy.explain.evaluate_direction_verbose", return_value=_passing_checklist()):
        result = card.check_both_sides("EURUSDm", now=_NOW)
    assert result["symbol"] == "EURUSDm"
    assert result["buy"]["direction"] == "buy"
    assert result["sell"]["direction"] == "sell"
    assert result["buy"]["all_passed"] is True
    assert result["sell"]["all_passed"] is True


def test_check_both_sides_reflects_a_failing_side():
    seed_analysis_cache()
    seed_m15_candles()
    with patch("strategy.explain.evaluate_direction_verbose", return_value=_failing_checklist()):
        result = card.check_both_sides("EURUSDm", now=_NOW)
    assert result["buy"]["all_passed"] is False
    assert result["sell"]["all_passed"] is False
    assert result["buy"]["near_miss"] is not None


def test_target_prices_and_copy_text_are_populated_for_a_real_card():
    seed_analysis_cache()
    seed_m15_candles()
    with (
        patch.object(card, "check_strat_04_trend_agreement", return_value=(True, "ok", {"direction": "buy"})),
        patch.object(card, "evaluate_direction_verbose", return_value=_passing_checklist()),
        patch.object(card, "resolve_sl_tp", return_value=(1.0490, 1.0530, "")),
    ):
        result = card.build_signal_card("EURUSDm", now=_NOW)
    assert result.target_prices == [1.0530]  # no cached PA levels -> TP1 only
    assert result.target_lots == [result.volume]
    assert result.copy_text is not None
    assert "BUY EURUSDm" in result.copy_text
    assert "TP1" in result.copy_text
    assert result.status in result.copy_text
