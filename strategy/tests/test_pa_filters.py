from strategy.context import StrategyContext
from strategy.pa_filters import (
    apply_sluggish_cap,
    build_pa_context,
    check_direction_filters,
    nearest_level_ahead,
    yesterday_type,
)


def _ctx(pa=None, news_bias=None, news_confidence_pct=None, python_only=False, **settings_overrides):
    settings = {"adx_min": 20.0, "tp_min_r": 1.5}
    settings.update(settings_overrides)
    return StrategyContext(
        symbol="XAUUSDm", now=None, bid=100.0, ask=100.1, spread_points=0, point=0.01,
        m15_candles=[], pa=pa, python_only=python_only,
        news_bias=news_bias, news_confidence_pct=news_confidence_pct, settings=settings,
    )


def _pa(label, levels=None, patterns=None, hour=None, energy=None, days_used=None):
    day = {"available": True, "yesterday": {"label": label}}
    if days_used is not None:
        day["days_used"] = days_used
    return {
        "day": day,
        "levels": levels or {},
        "patterns": patterns or [],
        "hour": hour or {"available": False},
        "energy": energy or {"available": False},
    }


def test_yesterday_type_reads_label_or_none():
    assert yesterday_type(_pa("strong_bull")) == "strong_bull"
    assert yesterday_type(None) is None
    assert yesterday_type({"day": {"available": False}}) is None


def test_no_pa_data_means_every_filter_auto_passes():
    ctx = _ctx(pa=None)
    passed, reason, blocked = check_direction_filters(ctx, "buy")
    assert passed is True
    assert blocked is None
    assert "not applicable" in reason.lower()


class TestStrongDayFilter:
    def test_trend_following_trade_is_unaffected(self):
        ctx = _ctx(pa=_pa("strong_bull"))
        assert check_direction_filters(ctx, "buy")[0] is True

    def test_counter_trend_without_ai_confidence_is_blocked(self):
        ctx = _ctx(pa=_pa("strong_bull"))
        passed, _reason, blocked = check_direction_filters(ctx, "sell")
        assert not passed and blocked == "strong_day"

    def test_counter_trend_with_enough_ai_confidence_passes(self):
        ctx = _ctx(pa=_pa("strong_bull"), news_bias="sell", news_confidence_pct=80.0)
        assert check_direction_filters(ctx, "sell")[0] is True

    def test_counter_trend_in_python_only_mode_is_blocked_no_ai_available(self):
        ctx = _ctx(pa=_pa("strong_bull"), python_only=True)
        assert check_direction_filters(ctx, "sell")[0] is False

    def test_switched_off_lets_counter_trend_through(self):
        ctx = _ctx(pa=_pa("strong_bull"), pa_filter_strong_day=False)
        assert check_direction_filters(ctx, "sell")[0] is True


class TestReversalDayFilter:
    def test_trade_matching_the_reversal_direction_passes(self):
        ctx = _ctx(pa=_pa("reversal_bull"))
        assert check_direction_filters(ctx, "buy")[0] is True

    def test_trade_against_the_reversal_direction_is_blocked(self):
        ctx = _ctx(pa=_pa("reversal_bull"))
        passed, _, blocked = check_direction_filters(ctx, "sell")
        assert not passed and blocked == "reversal_day"


class TestChoppyDayFilter:
    def test_blocked_when_adx_does_not_clearly_pass(self):
        from mt5.client import Candle
        flat = [Candle(time=i, open=100, high=100.1, low=99.9, close=100, volume=1) for i in range(30)]
        ctx = _ctx(pa=_pa("choppy"), m15_candles=flat, adx_min=20.0)
        passed, _, blocked = check_direction_filters(ctx, "buy")
        assert not passed and blocked == "choppy_day"


def test_day_filter_flags_a_short_d1_history_instead_of_acting_as_normal():
    ctx = _ctx(pa=_pa("normal", days_used=10))
    _passed, reason, _blocked = check_direction_filters(ctx, "buy")
    assert "only 10 days of history" in reason
    assert "needs 21" in reason


def test_day_filter_has_no_history_caveat_once_there_is_enough():
    ctx = _ctx(pa=_pa("normal", days_used=77))
    _passed, reason, _blocked = check_direction_filters(ctx, "buy")
    assert "days of history" not in reason


def test_normal_day_is_never_blocked():
    ctx = _ctx(pa=_pa("normal"))
    passed, reason, blocked = check_direction_filters(ctx, "buy")
    assert passed is True
    assert blocked is None
    assert "normal day" in reason.lower()
    passed, reason, blocked = check_direction_filters(ctx, "sell")
    assert passed is True
    assert blocked is None
    assert "normal day" in reason.lower()


class TestNearestLevelAhead:
    def test_buy_picks_the_closest_level_above(self):
        assert nearest_level_ahead({"a": 110.0, "b": 105.0, "c": 95.0}, "buy", 100.0) == 105.0

    def test_sell_picks_the_closest_level_below(self):
        assert nearest_level_ahead({"a": 110.0, "b": 95.0, "c": 90.0}, "sell", 100.0) == 95.0

    def test_no_level_ahead_gives_none(self):
        assert nearest_level_ahead({"a": 90.0}, "buy", 100.0) is None


class TestSluggishCap:
    def test_not_sluggish_leaves_tp_unchanged(self):
        ctx = _ctx(pa=_pa("normal", levels={"y_high": 103.0}))
        tp, skip = apply_sluggish_cap(ctx, "buy", 100.0, 98.0, 110.0)
        assert tp == 110.0 and skip is None

    def test_sluggish_with_a_nearer_level_that_still_clears_min_r_caps_tp(self):
        ctx = _ctx(pa=_pa("sluggish", levels={"y_high": 105.0}))
        tp, skip = apply_sluggish_cap(ctx, "buy", 100.0, 98.0, 110.0)  # risk 2, 1.5R = 3 -> 105 clears
        assert tp == 105.0 and skip is None

    def test_sluggish_with_a_nearer_level_below_min_r_skips(self):
        ctx = _ctx(pa=_pa("sluggish", levels={"y_high": 101.0}))
        _tp, skip = apply_sluggish_cap(ctx, "buy", 100.0, 98.0, 110.0)  # 1R=2, level only 1 away
        assert skip is not None

    def test_sluggish_without_a_nearer_level_leaves_tp_unchanged(self):
        ctx = _ctx(pa=_pa("sluggish", levels={"y_high": 200.0}))
        tp, skip = apply_sluggish_cap(ctx, "buy", 100.0, 98.0, 110.0)
        assert tp == 110.0 and skip is None

    def test_switched_off_leaves_tp_unchanged(self):
        ctx = _ctx(pa=_pa("sluggish", levels={"y_high": 105.0}), pa_filter_sluggish_day=False)
        tp, skip = apply_sluggish_cap(ctx, "buy", 100.0, 98.0, 110.0)
        assert tp == 110.0 and skip is None


class TestBuildPaContext:
    def test_shape_with_pa_data(self):
        ctx = _ctx(pa=_pa(
            "strong_bull",
            patterns=[{"type": "pin_bar"}, {"type": "pin_bar"}, {"type": "doji"}],
            hour={"available": True, "structure": "HH/HL"},
            energy={"available": True, "energy": 80},
        ), python_only=True)
        record = build_pa_context(ctx, "strong_day")
        assert record == {
            "prev_day_type": "strong_bull", "hour_structure": "HH/HL", "energy": 80,
            "patterns": ["doji", "pin_bar"], "python_only": True, "filter_blocked": "strong_day",
        }

    def test_shape_without_pa_data(self):
        ctx = _ctx(pa=None)
        assert build_pa_context(ctx, None) == {
            "prev_day_type": None, "hour_structure": None, "energy": None,
            "patterns": [], "python_only": False, "filter_blocked": None,
        }
