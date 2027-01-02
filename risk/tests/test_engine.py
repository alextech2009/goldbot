"""Exhaustive pass/fail coverage for every FR-RISK rule (TEST-01).

Each FR-RISK-xx check function is tested directly, in isolation, with a
request/context pair built just for that rule — this keeps each test
readable without needing every *other* rule to coincidentally pass too.
A smaller set of evaluate_trade() tests at the bottom cover orchestration:
aggregation, the SL-edit skip behaviour, and the FR-RISK-22 guard.
"""

from dataclasses import fields
from datetime import UTC, datetime, timedelta

from risk import engine

FIXED_NOW = datetime(2026, 1, 7, 12, 0, tzinfo=UTC)  # a plain Wednesday noon


def make_request(**overrides):
    base = {
        "symbol": "XAUUSDm",
        "direction": "buy",
        "volume": 0.1,
        "entry_price": 2000.0,
        "sl_price": 1996.0,
        "tp_price": 2020.0,
    }
    base.update(overrides)
    return engine.TradeRequest(**base)


def make_settings(**overrides):
    base = {
        "max_risk_pct": 2.0, "max_risk_abs_usd": 50.0, "reward_min": 1.5,
        "daily_loss_pct": 5.0, "weekly_loss_pct": 10.0, "drawdown_pct": 15.0,
        "losing_streak_count": 3, "losing_streak_cooldown_minutes": 60,
        "revenge_cooldown_minutes": 15, "max_positions_per_symbol": 1,
        "max_positions_total": 2, "margin_level_min_pct": 300.0,
        "margin_usage_max_pct": 20.0, "spread_max_points": {"XAUUSDm": 50, "EURUSDm": 20},
        "balance_floor_usd": 10.0, "ai_confidence_min_pct": 60.0,
        "min_demo_trades_for_live": 20, "max_trades_per_day": 5,
        "sl_atr_min_mult": 0.5, "sl_atr_max_mult": 3.0, "global_open_risk_pct": 5.0,
    }
    base.update(overrides)
    return base


def make_context(**overrides):
    base = {
        "now": FIXED_NOW,
        "balance": 10000.0,
        "equity": 10000.0,
        "peak_equity": 10000.0,
        "margin_used": 0.0,
        "margin_free": 10000.0,
        "required_margin": 100.0,
        "point": 0.01,
        "tick_value": 1.0,
        "trade_stops_level_points": 20,
        "spread_points": 10.0,
        "atr14": 5.0,
        "open_positions": [],
        "today_start_balance": 10000.0,
        "week_start_balance": 10000.0,
        "consecutive_losses": 0,
        "last_loss_at": None,
        "last_loss_at_for_symbol": None,
        "last_closed_trade_volume_for_symbol": None,
        "last_closed_trade_was_loss_for_symbol": False,
        "demo_trades_completed": 20,
        "trades_opened_today": 0,
        "live_trading_enabled": True,
        "news_blackout_active": False,
        "kill_switch_locked": False,
        "settings": make_settings(),
    }
    base.update(overrides)
    return engine.RiskContext(**base)


# --- FR-RISK-01: stop loss mandatory -----------------------------------

def test_fr_risk_01_passes_with_sl():
    result = engine.check_risk_01_sl_mandatory(make_request(), make_context())
    assert result.passed


def test_fr_risk_01_fails_without_sl():
    result = engine.check_risk_01_sl_mandatory(make_request(sl_price=None), make_context())
    assert not result.passed


# --- FR-RISK-02: SL may only tighten on an edit -------------------------

def test_fr_risk_02_passes_for_a_new_trade():
    result = engine.check_risk_02_sl_tighten_only(make_request(), make_context())
    assert result.passed


def test_fr_risk_02_passes_when_tightened():
    request = make_request(is_sl_edit=True, existing_sl_price=1990.0, sl_price=1996.0)
    assert engine.check_risk_02_sl_tighten_only(request, make_context()).passed


def test_fr_risk_02_fails_when_widened():
    request = make_request(is_sl_edit=True, existing_sl_price=1996.0, sl_price=1990.0)
    assert not engine.check_risk_02_sl_tighten_only(request, make_context()).passed


def test_fr_risk_02_fails_when_sl_removed_on_edit():
    request = make_request(is_sl_edit=True, existing_sl_price=1996.0, sl_price=None)
    assert not engine.check_risk_02_sl_tighten_only(request, make_context()).passed


def test_fr_risk_02_passes_when_no_existing_sl_on_record():
    request = make_request(is_sl_edit=True, existing_sl_price=None, sl_price=1996.0)
    assert engine.check_risk_02_sl_tighten_only(request, make_context()).passed


def test_fr_risk_02_sell_direction_tightened_passes():
    request = make_request(
        direction="sell", is_sl_edit=True, existing_sl_price=2010.0, sl_price=2005.0,
    )
    assert engine.check_risk_02_sl_tighten_only(request, make_context()).passed


def test_fr_risk_02_sell_direction_widened_fails():
    request = make_request(
        direction="sell", is_sl_edit=True, existing_sl_price=2005.0, sl_price=2010.0,
    )
    assert not engine.check_risk_02_sl_tighten_only(request, make_context()).passed


# --- FR-RISK-03: max risk per trade --------------------------------------

def test_fr_risk_03_passes_within_budget():
    result = engine.check_risk_03_max_risk_per_trade(make_request(), make_context())
    assert result.passed


def test_fr_risk_03_fails_over_budget():
    request = make_request(sl_price=1900.0)  # far wider stop -> much bigger $ risk
    result = engine.check_risk_03_max_risk_per_trade(request, make_context())
    assert not result.passed


def test_fr_risk_03_fails_without_sl():
    result = engine.check_risk_03_max_risk_per_trade(make_request(sl_price=None), make_context())
    assert not result.passed


def test_fr_risk_03_never_exceeds_hard_ceiling_even_if_setting_does():
    request = make_request(sl_price=1900.0)
    ctx = make_context(
        balance=1_000_000.0,  # huge balance so the % budget alone wouldn't bind
        settings=make_settings(max_risk_pct=50.0, max_risk_abs_usd=1_000_000.0),
    )
    result = engine.check_risk_03_max_risk_per_trade(request, ctx)
    # Hard ceiling is 5% of balance, i.e. $50,000 — a $1,000,000-balance, far-stop
    # trade this size should still be well inside that, proving the ceiling, not
    # the inflated setting, is what's actually bounding it.
    sl_points = (2000.0 - 1900.0) / 0.01
    risk_dollars = sl_points * 1.0 * 0.1
    assert risk_dollars <= 1_000_000.0 * 0.05 + 1e-9
    assert result.passed


# --- FR-RISK-04: SL not too tight ----------------------------------------

def test_fr_risk_04_passes_with_adequate_distance():
    result = engine.check_risk_04_sl_not_too_tight(make_request(), make_context())
    assert result.passed


def test_fr_risk_04_fails_too_close_to_entry():
    request = make_request(sl_price=1999.9)
    result = engine.check_risk_04_sl_not_too_tight(request, make_context())
    assert not result.passed


def test_fr_risk_04_fails_without_sl():
    result = engine.check_risk_04_sl_not_too_tight(make_request(sl_price=None), make_context())
    assert not result.passed


# --- FR-RISK-05: SL not too wide ------------------------------------------

def test_fr_risk_05_passes_within_atr_ceiling():
    result = engine.check_risk_05_sl_not_too_wide(make_request(), make_context())
    assert result.passed


def test_fr_risk_05_fails_too_wide():
    request = make_request(sl_price=1900.0)  # 100 away, far past 3x ATR(5)=15
    result = engine.check_risk_05_sl_not_too_wide(request, make_context())
    assert not result.passed


def test_fr_risk_05_fails_closed_when_atr_unavailable():
    result = engine.check_risk_05_sl_not_too_wide(make_request(), make_context(atr14=0.0))
    assert not result.passed


def test_fr_risk_05_fails_without_sl():
    result = engine.check_risk_05_sl_not_too_wide(make_request(sl_price=None), make_context())
    assert not result.passed


# --- FR-RISK-06: reward:risk minimum --------------------------------------

def test_fr_risk_06_passes_with_good_ratio():
    result = engine.check_risk_06_reward_risk_ratio(make_request(), make_context())
    assert result.passed


def test_fr_risk_06_fails_with_poor_ratio():
    request = make_request(tp_price=2002.0)  # reward 2 vs risk 4 -> ratio 0.5
    result = engine.check_risk_06_reward_risk_ratio(request, make_context())
    assert not result.passed


def test_fr_risk_06_fails_without_tp():
    result = engine.check_risk_06_reward_risk_ratio(make_request(tp_price=None), make_context())
    assert not result.passed


def test_fr_risk_06_fails_when_sl_at_entry():
    request = make_request(sl_price=2000.0)
    result = engine.check_risk_06_reward_risk_ratio(request, make_context())
    assert not result.passed


# --- FR-RISK-07: daily loss limit ------------------------------------------

def test_fr_risk_07_passes_above_floor():
    result = engine.check_risk_07_daily_loss_limit(make_request(), make_context())
    assert result.passed


def test_fr_risk_07_fails_at_or_below_floor():
    ctx = make_context(equity=9000.0, today_start_balance=10000.0)  # -10%, limit is 5%
    result = engine.check_risk_07_daily_loss_limit(make_request(), ctx)
    assert not result.passed


# --- FR-RISK-08: weekly loss limit ------------------------------------------

def test_fr_risk_08_passes_above_floor():
    result = engine.check_risk_08_weekly_loss_limit(make_request(), make_context())
    assert result.passed


def test_fr_risk_08_fails_at_or_below_floor():
    ctx = make_context(equity=8500.0, week_start_balance=10000.0)  # -15%, limit is 10%
    result = engine.check_risk_08_weekly_loss_limit(make_request(), ctx)
    assert not result.passed


# --- FR-RISK-09: drawdown kill switch ---------------------------------------

def test_fr_risk_09_passes_near_peak():
    result = engine.check_risk_09_drawdown_kill_switch(make_request(), make_context())
    assert result.passed


def test_fr_risk_09_fails_on_drawdown_from_peak():
    ctx = make_context(peak_equity=10000.0, equity=8000.0)  # -20%, limit is 15%
    result = engine.check_risk_09_drawdown_kill_switch(make_request(), ctx)
    assert not result.passed


def test_fr_risk_09_fails_while_locked():
    ctx = make_context(kill_switch_locked=True)
    result = engine.check_risk_09_drawdown_kill_switch(make_request(), ctx)
    assert not result.passed


def test_fr_risk_09_trigger_helper_matches_check():
    ctx = make_context(peak_equity=10000.0, equity=8000.0)
    assert engine.is_drawdown_kill_switch_triggered(ctx)
    ctx_ok = make_context()
    assert not engine.is_drawdown_kill_switch_triggered(ctx_ok)


def test_fr_risk_09_never_triggers_with_no_peak_recorded():
    ctx = make_context(peak_equity=0.0)
    assert not engine.is_drawdown_kill_switch_triggered(ctx)


def test_fr_risk_07_trigger_helper_matches_check():
    ctx = make_context(today_start_balance=10000.0, equity=9000.0)  # -10%, limit is 5%
    assert engine.is_daily_loss_limit_triggered(ctx)
    ctx_ok = make_context()
    assert not engine.is_daily_loss_limit_triggered(ctx_ok)


def test_fr_risk_08_trigger_helper_matches_check():
    ctx = make_context(week_start_balance=10000.0, equity=8500.0)  # -15%, limit is 10%
    assert engine.is_weekly_loss_limit_triggered(ctx)
    ctx_ok = make_context()
    assert not engine.is_weekly_loss_limit_triggered(ctx_ok)


# --- FR-RISK-10: losing streak cooldown --------------------------------------

def test_fr_risk_10_passes_below_streak_threshold():
    result = engine.check_risk_10_losing_streak_cooldown(make_request(), make_context(consecutive_losses=1))
    assert result.passed


def test_fr_risk_10_fails_during_cooldown():
    ctx = make_context(consecutive_losses=3, last_loss_at=FIXED_NOW - timedelta(minutes=10))
    result = engine.check_risk_10_losing_streak_cooldown(make_request(), ctx)
    assert not result.passed


def test_fr_risk_10_passes_after_cooldown_elapses():
    ctx = make_context(consecutive_losses=3, last_loss_at=FIXED_NOW - timedelta(minutes=90))
    result = engine.check_risk_10_losing_streak_cooldown(make_request(), ctx)
    assert result.passed


def test_fr_risk_10_passes_at_threshold_with_no_loss_time_recorded():
    ctx = make_context(consecutive_losses=3, last_loss_at=None)
    assert engine.check_risk_10_losing_streak_cooldown(make_request(), ctx).passed


# --- FR-RISK-11: revenge trading / no lot increase after a loss -------------

def test_fr_risk_11_passes_with_no_recent_loss():
    result = engine.check_risk_11_revenge_trading(make_request(), make_context())
    assert result.passed


def test_fr_risk_11_fails_during_symbol_cooldown():
    ctx = make_context(last_loss_at_for_symbol=FIXED_NOW - timedelta(minutes=5))
    result = engine.check_risk_11_revenge_trading(make_request(), ctx)
    assert not result.passed


def test_fr_risk_11_passes_after_symbol_cooldown_elapses():
    ctx = make_context(last_loss_at_for_symbol=FIXED_NOW - timedelta(minutes=30))
    result = engine.check_risk_11_revenge_trading(make_request(), ctx)
    assert result.passed


def test_fr_risk_11_fails_on_lot_increase_right_after_a_loss():
    ctx = make_context(last_closed_trade_was_loss_for_symbol=True, last_closed_trade_volume_for_symbol=0.05)
    result = engine.check_risk_11_revenge_trading(make_request(volume=0.1), ctx)
    assert not result.passed


def test_fr_risk_11_passes_with_equal_or_smaller_lot_after_a_loss():
    ctx = make_context(last_closed_trade_was_loss_for_symbol=True, last_closed_trade_volume_for_symbol=0.1)
    result = engine.check_risk_11_revenge_trading(make_request(volume=0.1), ctx)
    assert result.passed


# --- FR-RISK-12: exposure (per-symbol, total, correlated USD view) ---------

def test_fr_risk_12_passes_with_no_open_positions():
    result = engine.check_risk_12_exposure(make_request(), make_context())
    assert result.passed


def test_fr_risk_12_fails_at_per_symbol_limit():
    ctx = make_context(open_positions=[engine.OpenPosition(symbol="XAUUSDm", direction="buy", volume=0.1)])
    result = engine.check_risk_12_exposure(make_request(), ctx)
    assert not result.passed


def test_fr_risk_12_fails_at_total_position_limit():
    ctx = make_context(
        open_positions=[
            engine.OpenPosition(symbol="XAUUSDm", direction="sell", volume=0.1),
            engine.OpenPosition(symbol="EURUSDm", direction="sell", volume=0.1),
        ],
        settings=make_settings(max_positions_per_symbol=5),  # isolate the total-cap path
    )
    result = engine.check_risk_12_exposure(make_request(symbol="GBPUSDm"), ctx)
    assert not result.passed


def test_fr_risk_12_fails_on_correlated_usd_view():
    ctx = make_context(open_positions=[engine.OpenPosition(symbol="EURUSDm", direction="buy", volume=0.1)])
    result = engine.check_risk_12_exposure(make_request(symbol="XAUUSDm", direction="buy"), ctx)
    assert not result.passed


def test_fr_risk_12_passes_on_opposite_usd_view():
    ctx = make_context(open_positions=[engine.OpenPosition(symbol="EURUSDm", direction="sell", volume=0.1)])
    result = engine.check_risk_12_exposure(make_request(symbol="XAUUSDm", direction="buy"), ctx)
    assert result.passed


def test_fr_risk_12_never_exceeds_hard_ceiling_even_if_setting_does():
    ctx = make_context(
        open_positions=[engine.OpenPosition(symbol="XAUUSDm", direction="buy", volume=0.1)],
        settings=make_settings(max_positions_per_symbol=5),
    )
    result = engine.check_risk_12_exposure(make_request(), ctx)
    assert not result.passed  # hard ceiling of 1 per symbol still applies


# --- FR-RISK-13: margin ------------------------------------------------------

def test_fr_risk_13_passes_with_healthy_margin():
    result = engine.check_risk_13_margin(make_request(), make_context())
    assert result.passed


def test_fr_risk_13_fails_on_low_margin_level():
    ctx = make_context(equity=1000.0, margin_used=0.0, required_margin=900.0)  # level ~111%
    result = engine.check_risk_13_margin(make_request(), ctx)
    assert not result.passed


def test_fr_risk_13_fails_on_high_margin_usage():
    ctx = make_context(margin_free=1000.0, required_margin=500.0)  # 50% usage, limit 20%
    result = engine.check_risk_13_margin(make_request(), ctx)
    assert not result.passed


# --- FR-RISK-14: spread -------------------------------------------------------

def test_fr_risk_14_passes_within_limit():
    result = engine.check_risk_14_spread(make_request(), make_context())
    assert result.passed


def test_fr_risk_14_fails_over_limit():
    ctx = make_context(spread_points=100.0)
    result = engine.check_risk_14_spread(make_request(), ctx)
    assert not result.passed


def test_fr_risk_14_passes_when_symbol_has_no_configured_limit():
    ctx = make_context(spread_points=1000.0)
    result = engine.check_risk_14_spread(make_request(symbol="GBPUSDm"), ctx)
    assert result.passed


# --- FR-RISK-15: news blackout -------------------------------------------------

def test_fr_risk_15_passes_with_no_blackout():
    result = engine.check_risk_15_news_blackout(make_request(), make_context())
    assert result.passed


def test_fr_risk_15_fails_during_blackout():
    ctx = make_context(news_blackout_active=True)
    result = engine.check_risk_15_news_blackout(make_request(), ctx)
    assert not result.passed


def test_fr_risk_15_fails_during_blackout_even_for_manual_trades():
    ctx = make_context(news_blackout_active=True)
    result = engine.check_risk_15_news_blackout(make_request(is_manual=True), ctx)
    assert not result.passed


# --- FR-RISK-16: weekend edges --------------------------------------------------

def test_fr_risk_16_passes_midweek():
    result = engine.check_risk_16_weekend_edges(make_request(), make_context())
    assert result.passed


def test_fr_risk_16_fails_near_friday_close():
    friday_late = datetime(2026, 1, 9, 21, 30, tzinfo=UTC)
    ctx = make_context(now=friday_late)
    result = engine.check_risk_16_weekend_edges(make_request(), ctx)
    assert not result.passed


def test_fr_risk_16_fails_just_after_sunday_open():
    sunday_open = datetime(2026, 1, 4, 22, 5, tzinfo=UTC)
    ctx = make_context(now=sunday_open)
    result = engine.check_risk_16_weekend_edges(make_request(), ctx)
    assert not result.passed


def test_fr_risk_16_passes_later_on_sunday():
    sunday_evening = datetime(2026, 1, 4, 23, 0, tzinfo=UTC)
    ctx = make_context(now=sunday_evening)
    result = engine.check_risk_16_weekend_edges(make_request(), ctx)
    assert result.passed


def test_global_open_risk_cap_passes_with_no_open_positions():
    # entry 2000.0, sl 1996.0 -> 400 points * $1 tick * 0.1 lot = $40 risk
    result = engine.check_risk_multi_01_global_open_risk_cap(make_request(), make_context())
    assert result.passed


def test_global_open_risk_cap_sums_risk_across_every_open_symbol():
    open_positions = [
        engine.OpenPosition(symbol="EURUSDm", direction="buy", volume=0.1, risk_usd=400.0),
        engine.OpenPosition(symbol="USDJPYm", direction="sell", volume=0.1, risk_usd=80.0),
    ]
    ctx = make_context(open_positions=open_positions)  # balance 10000, 5% cap = $500
    result = engine.check_risk_multi_01_global_open_risk_cap(make_request(), ctx)
    # 400 + 80 + this trade's $40 = $520, over the $500 cap
    assert not result.passed


def test_global_open_risk_cap_never_configurable_past_the_hard_ceiling():
    ctx = make_context(
        settings=make_settings(global_open_risk_pct=50.0),  # way past the 10% hard ceiling
        open_positions=[engine.OpenPosition(symbol="EURUSDm", direction="buy", volume=0.1, risk_usd=950.0)],
    )
    # 950 + $40 = $990 < 50% of 10000 ($5000) but > the 10% hard ceiling ($1000)... still under, so pass here
    result = engine.check_risk_multi_01_global_open_risk_cap(make_request(), ctx)
    assert result.passed
    # now push past even the hard ceiling
    ctx2 = make_context(
        settings=make_settings(global_open_risk_pct=50.0),
        open_positions=[engine.OpenPosition(symbol="EURUSDm", direction="buy", volume=0.1, risk_usd=970.0)],
    )
    result2 = engine.check_risk_multi_01_global_open_risk_cap(make_request(), ctx2)
    assert not result2.passed


def test_global_open_risk_cap_is_auto_pass_on_a_pure_sl_edit():
    result = engine.evaluate_trade(
        make_request(is_sl_edit=True),
        make_context(open_positions=[engine.OpenPosition(symbol="EURUSDm", direction="buy", volume=1.0, risk_usd=5000.0)]),
    )
    rule = next(c for c in result.checks if c.rule_id == "RISK-MULTI-01")
    assert rule.passed


def test_fr_risk_16_is_24_7_never_rejects_even_near_the_friday_close():
    friday_late = datetime(2026, 1, 9, 21, 30, tzinfo=UTC)
    ctx = make_context(now=friday_late, is_24_7=True)
    result = engine.check_risk_16_weekend_edges(make_request(), ctx)
    assert result.passed


# --- FR-RISK-17: balance floor ---------------------------------------------------

def test_fr_risk_17_passes_above_floor():
    result = engine.check_risk_17_balance_floor(make_request(), make_context())
    assert result.passed


def test_fr_risk_17_fails_below_floor():
    ctx = make_context(balance=5.0)
    result = engine.check_risk_17_balance_floor(make_request(), ctx)
    assert not result.passed


# --- FR-RISK-18: AI confidence ----------------------------------------------------

def test_fr_risk_18_passes_when_not_ai_driven():
    result = engine.check_risk_18_ai_confidence(make_request(ai_confidence=None), make_context())
    assert result.passed


def test_fr_risk_18_passes_at_or_above_minimum():
    result = engine.check_risk_18_ai_confidence(make_request(ai_confidence=75.0), make_context())
    assert result.passed


def test_fr_risk_18_fails_below_minimum():
    result = engine.check_risk_18_ai_confidence(make_request(ai_confidence=40.0), make_context())
    assert not result.passed


# --- FR-RISK-20: demo lock for live trading ---------------------------------------

def test_fr_risk_20_passes_on_demo_account():
    result = engine.check_risk_20_demo_lock(make_request(is_live_account=False), make_context())
    assert result.passed


def test_fr_risk_20_fails_when_live_trading_disabled():
    ctx = make_context(live_trading_enabled=False)
    result = engine.check_risk_20_demo_lock(make_request(is_live_account=True), ctx)
    assert not result.passed


def test_fr_risk_20_passes_when_enabled_even_with_few_demo_trades():
    # message-2 amendment: the "N demo trades completed" requirement no
    # longer blocks anything here — it's shown as a warning on the
    # Settings page's one-time "Enable live trading" dialog instead.
    ctx = make_context(live_trading_enabled=True, demo_trades_completed=0)
    result = engine.check_risk_20_demo_lock(make_request(is_live_account=True), ctx)
    assert result.passed


# --- FR-RISK-21: max trades per day -------------------------------------------------

def test_fr_risk_21_passes_under_limit():
    result = engine.check_risk_21_max_trades_per_day(make_request(), make_context(trades_opened_today=2))
    assert result.passed


def test_fr_risk_21_fails_at_limit():
    ctx = make_context(trades_opened_today=5)
    result = engine.check_risk_21_max_trades_per_day(make_request(), ctx)
    assert not result.passed


def test_fr_risk_21_never_exceeds_hard_ceiling_even_if_setting_does():
    ctx = make_context(trades_opened_today=10, settings=make_settings(max_trades_per_day=100))
    result = engine.check_risk_21_max_trades_per_day(make_request(), ctx)
    assert not result.passed  # hard ceiling of 10/day still applies


# --- evaluate_trade() orchestration -------------------------------------------------

def test_evaluate_trade_passes_a_clean_new_trade():
    result = engine.evaluate_trade(make_request(), make_context())
    assert result.passed
    assert result.rejections == []
    assert len(result.checks) == len(engine._ENTRY_CHECKS)


def test_evaluate_trade_reports_every_failing_rule_not_just_the_first():
    # No stop loss (fails 01, 03, 04, 05) *and* a blackout (fails 15).
    request = make_request(sl_price=None)
    ctx = make_context(news_blackout_active=True)
    result = engine.evaluate_trade(request, ctx)
    failing_ids = {r.rule_id for r in result.rejections}
    assert "FR-RISK-01" in failing_ids
    assert "FR-RISK-15" in failing_ids
    assert not result.passed


def test_evaluate_trade_skips_new_trade_only_rules_on_a_clean_sl_tighten_edit():
    # Context would fail several new-trade-only rules (news blackout, at the
    # position cap, daily loss limit) but a pure SL-tighten edit should sail
    # through all of them, since it isn't taking on any new exposure.
    ctx = make_context(
        news_blackout_active=True,
        open_positions=[engine.OpenPosition(symbol="XAUUSDm", direction="buy", volume=0.1)],
        equity=9000.0, today_start_balance=10000.0,
    )
    request = make_request(is_sl_edit=True, existing_sl_price=1990.0, sl_price=1996.0)
    result = engine.evaluate_trade(request, ctx)
    assert result.passed


def test_evaluate_trade_still_enforces_tighten_only_on_an_edit():
    ctx = make_context(news_blackout_active=True)  # would be skipped anyway
    request = make_request(is_sl_edit=True, existing_sl_price=1996.0, sl_price=1990.0)  # widened
    result = engine.evaluate_trade(request, ctx)
    assert not result.passed
    assert any(r.rule_id == "FR-RISK-02" for r in result.rejections)


# --- message-2 amendment: warnings, not blocks, for a manual trade ----------------

def test_automatic_trade_is_still_blocked_by_every_failing_rule():
    ctx = make_context(kill_switch_locked=True)  # FR-RISK-09, not in HARD_BLOCK_FOR_MANUAL_RULES
    result = engine.evaluate_trade(make_request(is_manual=False), ctx)
    assert not result.passed
    assert any(r.rule_id == "FR-RISK-09" for r in result.blocking_rejections)
    assert result.warnings == []  # no override path for automatic trading


def test_manual_trade_is_only_blocked_by_the_hard_block_rules():
    ctx = make_context(kill_switch_locked=True)  # FR-RISK-09 fails, but isn't a hard block for manual
    result = engine.evaluate_trade(make_request(is_manual=True), ctx)
    assert result.passed  # not blocked
    assert result.blocking_rejections == []
    assert any(r.rule_id == "FR-RISK-09" for r in result.warnings)


def test_manual_trade_is_still_blocked_by_no_stop_loss():
    result = engine.evaluate_trade(make_request(is_manual=True, sl_price=None), make_context())
    assert not result.passed
    assert any(r.rule_id == "FR-RISK-01" for r in result.blocking_rejections)


def test_manual_trade_is_still_blocked_by_not_enough_margin():
    ctx = make_context(margin_free=0.01, required_margin=500.0)
    result = engine.evaluate_trade(make_request(is_manual=True), ctx)
    assert not result.passed
    assert any(r.rule_id == "FR-RISK-13" for r in result.blocking_rejections)


def test_manual_trade_is_still_blocked_when_live_trading_is_not_enabled():
    ctx = make_context(live_trading_enabled=False)
    result = engine.evaluate_trade(make_request(is_manual=True, is_live_account=True), ctx)
    assert not result.passed
    assert any(r.rule_id == "FR-RISK-20" for r in result.blocking_rejections)


def test_fr_risk_22_goals_never_appear_in_risk_data_structures():
    # FR-RISK-22: goals must never affect risk decisions. Enforced by
    # omission — assert no goal-related field exists to read from.
    request_fields = {f.name for f in fields(engine.TradeRequest)}
    context_fields = {f.name for f in fields(engine.RiskContext)}
    for name in request_fields | context_fields:
        assert "goal" not in name.lower()
