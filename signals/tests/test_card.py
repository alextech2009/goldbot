from datetime import UTC, datetime, timedelta
from unittest.mock import patch

import pytest

from ai.models import TradePlan
from core.models import AccountRiskState, AccountSnapshot, Tick
from core.settings_store import get_setting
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
            "account_login": 1,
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


def test_pullback_limit_price_is_the_rounded_m15_ema20_from_the_checklist():
    # screenshot-fixes round item 4: the "Limit price" pre-fill.
    seed_analysis_cache()
    seed_m15_candles()
    checklist = [
        *_passing_checklist(),
        CheckResult("STRAT-06", "Entry trigger (pullback)", True, "ok", {"m15_ema20": 1.050127}),
    ]
    with (
        patch.object(card, "check_strat_04_trend_agreement", return_value=(True, "ok", {"direction": "buy"})),
        patch.object(card, "evaluate_direction_verbose", return_value=checklist),
        patch.object(card, "resolve_sl_tp", return_value=(1.0490, 1.0530, "")),
    ):
        result = card.build_signal_card("EURUSDm", now=_NOW)
    assert result.pullback_limit_price == pytest.approx(1.05013)


def test_pullback_limit_price_is_none_without_a_strat_06_result():
    seed_analysis_cache()
    seed_m15_candles()
    with (
        patch.object(card, "check_strat_04_trend_agreement", return_value=(True, "ok", {"direction": "buy"})),
        patch.object(card, "evaluate_direction_verbose", return_value=_passing_checklist()),
        patch.object(card, "resolve_sl_tp", return_value=(1.0490, 1.0530, "")),
    ):
        result = card.build_signal_card("EURUSDm", now=_NOW)
    assert result.pullback_limit_price is None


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
    AccountRiskState.objects.create(account_login=1, kill_switch_locked=True)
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


def test_amber_when_budget_too_small_builds_at_broker_minimum_lot():
    # message-3 amendment: a budget too small for the desired size is no
    # longer WAIT — it's built at the broker's minimum lot and shown as
    # AMBER (Place trade stays enabled, behind "I ACCEPT"), with a warning
    # naming the exact $ and % of balance that smallest trade would risk.
    seed_analysis_cache()
    seed_m15_candles()
    AccountSnapshot.objects.update_or_create(
        pk=1, defaults={"balance": 50.0, "equity": 50.0, "peak_equity": 50.0},
    )
    with (
        patch.object(card, "check_strat_04_trend_agreement", return_value=(True, "ok", {"direction": "buy"})),
        patch.object(card, "evaluate_direction_verbose", return_value=_passing_checklist()),
        patch.object(card, "resolve_sl_tp", return_value=(1.0490, 1.0530, "")),
    ):
        result = card.build_signal_card("EURUSDm", now=_NOW)
    assert result.status == "AMBER"
    assert result.volume == pytest.approx(0.01)  # the seeded volume_min
    assert not result.risk_rejections  # not a hard block
    warning = next(w for w in result.warnings if w["rule_id"] == "FR-RISK-03")
    assert "Smallest possible trade" in warning["message"]
    assert "$1.10" in warning["message"]
    assert "% of your $50.00 balance" in warning["message"]
    assert "your setting is 2.0%" in warning["message"]


def test_red_when_margin_is_not_enough_even_at_the_minimum_lot():
    seed_analysis_cache()
    seed_m15_candles()
    AccountSnapshot.objects.update_or_create(
        pk=1, defaults={"balance": 30.0, "equity": 30.0, "margin_free": 0.01, "margin_used": 0.0},
    )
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


def test_card_stays_frozen_and_reuses_entry_sl_tp_across_calls():
    # Real-time-page amendment: the Trade/Signals pages poll this every
    # 5s — the same signal must keep showing the same numbers and the
    # same "generated at" time, not silently re-price against the live
    # tick on every single poll.
    seed_analysis_cache()
    seed_m15_candles()
    with (
        patch.object(card, "check_strat_04_trend_agreement", return_value=(True, "ok", {"direction": "buy"})),
        patch.object(card, "evaluate_direction_verbose", return_value=_passing_checklist()),
        patch.object(card, "resolve_sl_tp", return_value=(1.0490, 1.0530, "")),
    ):
        first = card.build_signal_card("EURUSDm", now=_NOW)
    assert first.created_at == _NOW
    assert first.active is True

    # Price ticks and a live re-evaluation would now propose different
    # levels — the card should still show the first signal's own numbers.
    Tick.objects.create(symbol="EURUSDm", bid=1.0505, ask=1.0506)
    later = _NOW + timedelta(minutes=5)
    with (
        patch.object(card, "check_strat_04_trend_agreement", return_value=(True, "ok", {"direction": "buy"})),
        patch.object(card, "evaluate_direction_verbose", return_value=_passing_checklist()),
        patch.object(card, "resolve_sl_tp", return_value=(1.0495, 1.0540, "")),
    ):
        second = card.build_signal_card("EURUSDm", now=later)
    assert second.entry_price == first.entry_price == pytest.approx(1.0501)
    assert second.sl_price == pytest.approx(1.0490)
    assert second.tp_price == pytest.approx(1.0530)
    assert second.created_at == first.created_at == _NOW
    assert second.active is True


def test_card_becomes_inactive_once_it_hits_take_profit_then_refreshes():
    seed_analysis_cache()
    seed_m15_candles()
    with (
        patch.object(card, "check_strat_04_trend_agreement", return_value=(True, "ok", {"direction": "buy"})),
        patch.object(card, "evaluate_direction_verbose", return_value=_passing_checklist()),
        patch.object(card, "resolve_sl_tp", return_value=(1.0490, 1.0530, "")),
    ):
        first = card.build_signal_card("EURUSDm", now=_NOW)
    assert first.active is True

    # Price now trades beyond the frozen take-profit.
    Tick.objects.create(symbol="EURUSDm", bid=1.0545, ask=1.0546)
    later = _NOW + timedelta(minutes=5)
    with (
        patch.object(card, "check_strat_04_trend_agreement", return_value=(True, "ok", {"direction": "buy"})),
        patch.object(card, "evaluate_direction_verbose", return_value=_passing_checklist()),
        patch.object(card, "resolve_sl_tp", return_value=(1.0490, 1.0530, "")),
    ):
        resolved = card.build_signal_card("EURUSDm", now=later)
    assert resolved.active is False
    assert resolved.lifecycle_note == "Hit take-profit"
    assert resolved.entry_price == pytest.approx(1.0501)  # the frozen numbers, one last time
    assert resolved.created_at == _NOW

    # The next poll freezes a brand-new setup (fresh created_at/entry).
    even_later = _NOW + timedelta(minutes=6)
    with (
        patch.object(card, "check_strat_04_trend_agreement", return_value=(True, "ok", {"direction": "buy"})),
        patch.object(card, "evaluate_direction_verbose", return_value=_passing_checklist()),
        patch.object(card, "resolve_sl_tp", return_value=(1.0500, 1.0580, "")),
    ):
        fresh = card.build_signal_card("EURUSDm", now=even_later)
    assert fresh.active is True
    assert fresh.created_at == even_later
    assert fresh.entry_price == pytest.approx(1.0546)


def test_a_taken_card_resolving_never_logs_a_second_not_traded_row():
    # Never-overwrite-signals feature, point 1: once a card's setup was
    # actually traded (taken_trade set), its own later resolution must
    # not also log a "card_preview" ("Not traded") row for the same
    # setup — the real, trade-linked Signal row already is its History
    # entry.
    from journal.models import Trade
    from signals.models import Signal as SignalsSignal
    from signals.models import SignalCardState

    seed_analysis_cache()
    seed_m15_candles()
    with (
        patch.object(card, "check_strat_04_trend_agreement", return_value=(True, "ok", {"direction": "buy"})),
        patch.object(card, "evaluate_direction_verbose", return_value=_passing_checklist()),
        patch.object(card, "resolve_sl_tp", return_value=(1.0490, 1.0530, "")),
    ):
        card.build_signal_card("EURUSDm", now=_NOW)

    trade = Trade.objects.create(
        symbol="EURUSDm", direction="buy", volume=0.01, open_price=1.0501, sl=1.0490, tp=1.0530,
        opened_at=_NOW, is_demo=True,
    )
    state = SignalCardState.objects.get(symbol="EURUSDm")
    state.taken_trade = trade
    state.save(update_fields=["taken_trade"])

    Tick.objects.create(symbol="EURUSDm", bid=1.0545, ask=1.0546)
    later = _NOW + timedelta(minutes=5)
    with (
        patch.object(card, "check_strat_04_trend_agreement", return_value=(True, "ok", {"direction": "buy"})),
        patch.object(card, "evaluate_direction_verbose", return_value=_passing_checklist()),
        patch.object(card, "resolve_sl_tp", return_value=(1.0490, 1.0530, "")),
    ):
        resolved = card.build_signal_card("EURUSDm", now=later)
    assert resolved.active is False
    assert resolved.lifecycle_note == "Hit take-profit"
    assert not SignalsSignal.objects.filter(source="card_preview").exists()
    assert not SignalCardState.objects.filter(symbol="EURUSDm").exists()


def test_card_expires_and_refreshes_after_sig_expiry_minutes():
    seed_analysis_cache()
    seed_m15_candles()
    with (
        patch.object(card, "check_strat_04_trend_agreement", return_value=(True, "ok", {"direction": "buy"})),
        patch.object(card, "evaluate_direction_verbose", return_value=_passing_checklist()),
        patch.object(card, "resolve_sl_tp", return_value=(1.0490, 1.0530, "")),
    ):
        first = card.build_signal_card("EURUSDm", now=_NOW)
    assert first.active is True

    expiry_minutes = get_setting("sig_expiry_minutes")
    much_later = _NOW + timedelta(minutes=expiry_minutes + 1)
    with (
        patch.object(card, "check_strat_04_trend_agreement", return_value=(True, "ok", {"direction": "buy"})),
        patch.object(card, "evaluate_direction_verbose", return_value=_passing_checklist()),
        patch.object(card, "resolve_sl_tp", return_value=(1.0490, 1.0530, "")),
    ):
        result = card.build_signal_card("EURUSDm", now=much_later)
    assert result.active is False
    assert result.lifecycle_note == "Expired"

    # Never-overwrite-signals feature, point 1: expired_at, not
    # resolved_at — the row keeps being virtually tracked.
    from signals.models import Signal as SignalsSignal

    sig = SignalsSignal.objects.get(status="expired", source="card_preview")
    assert sig.expired_at is not None
    assert sig.resolved_at is None
    assert sig.result_r is None


def test_card_refreezes_immediately_when_direction_flips():
    seed_analysis_cache()
    seed_m15_candles()
    with (
        patch.object(card, "check_strat_04_trend_agreement", return_value=(True, "ok", {"direction": "buy"})),
        patch.object(card, "evaluate_direction_verbose", return_value=_passing_checklist()),
        patch.object(card, "resolve_sl_tp", return_value=(1.0490, 1.0530, "")),
    ):
        first = card.build_signal_card("EURUSDm", now=_NOW)
    assert first.direction == "buy"

    later = _NOW + timedelta(minutes=1)
    with (
        patch.object(card, "check_strat_04_trend_agreement", return_value=(True, "ok", {"direction": "sell"})),
        patch.object(card, "evaluate_direction_verbose", return_value=_passing_checklist()),
        patch.object(card, "resolve_sl_tp", return_value=(1.0520, 1.0470, "")),
    ):
        flipped = card.build_signal_card("EURUSDm", now=later)
    assert flipped.direction == "sell"
    assert flipped.created_at == later
    assert flipped.active is True


def test_card_clears_frozen_state_once_no_direction_remains():
    seed_analysis_cache()
    seed_m15_candles()
    with (
        patch.object(card, "check_strat_04_trend_agreement", return_value=(True, "ok", {"direction": "buy"})),
        patch.object(card, "evaluate_direction_verbose", return_value=_passing_checklist()),
        patch.object(card, "resolve_sl_tp", return_value=(1.0490, 1.0530, "")),
    ):
        card.build_signal_card("EURUSDm", now=_NOW)
    from signals.models import SignalCardState

    assert SignalCardState.objects.filter(symbol="EURUSDm").exists()

    later = _NOW + timedelta(minutes=1)
    with patch.object(card, "check_strat_04_trend_agreement", return_value=(False, "no trend", {})):
        result = card.build_signal_card("EURUSDm", now=later)
    assert result.status == "WAIT"
    assert not SignalCardState.objects.filter(symbol="EURUSDm").exists()


def test_gap_usd_display_puts_the_minus_before_the_dollar_sign_on_a_losing_move():
    """Screenshot-fixes follow-up: the live price line must read "-$5.00",
    never "$-5.00" — regression test for a template bug where the minus
    landed after the "$" because it came from floatformat on a raw float.
    """
    seed_analysis_cache()
    seed_m15_candles()
    with (
        patch.object(card, "check_strat_04_trend_agreement", return_value=(True, "ok", {"direction": "buy"})),
        patch.object(card, "evaluate_direction_verbose", return_value=_passing_checklist()),
        patch.object(card, "resolve_sl_tp", return_value=(1.0400, 1.0600, "")),
    ):
        first = card.build_signal_card("EURUSDm", now=_NOW)
    assert first.entry_price == 1.0501  # frozen at the ask when the card was built

    # Price drops well below the frozen buy entry — an unfavorable move.
    Tick.objects.create(symbol="EURUSDm", bid=1.0450, ask=1.0451)
    later = _NOW + timedelta(seconds=5)
    with (
        patch.object(card, "check_strat_04_trend_agreement", return_value=(True, "ok", {"direction": "buy"})),
        patch.object(card, "evaluate_direction_verbose", return_value=_passing_checklist()),
    ):
        result = card.build_signal_card("EURUSDm", now=later)

    assert result.gap_usd < 0
    assert result.gap_usd_display == f"-${abs(result.gap_usd):.2f}"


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
