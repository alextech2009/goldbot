from priceaction.stats import stats_by_day_type, stats_by_mode, stats_by_pattern_presence


class _T:
    def __init__(self, pnl, r_multiple=None, pa_context=None):
        self.pnl = pnl
        self.r_multiple = r_multiple
        self.pa_context = pa_context


def _trades(n, pnl_pattern, **ctx):
    return [_T(pnl_pattern[i % len(pnl_pattern)], r_multiple=1.0 if pnl_pattern[i % len(pnl_pattern)] > 0 else -1.0,
               pa_context=dict(ctx)) for i in range(n)]


def test_day_type_buckets_need_ten_trades_before_reporting():
    trades = _trades(9, [10, -5], prev_day_type="normal")
    out = stats_by_day_type(trades)
    assert out["normal"]["available"] is False
    assert out["normal"]["count"] == 9


def test_day_type_buckets_report_once_there_are_enough():
    trades = _trades(10, [10, -5], prev_day_type="normal")
    out = stats_by_day_type(trades)["normal"]
    assert out["available"] is True
    assert out["win_rate_pct"] == 50.0
    assert out["expectancy_r"] == 0.0


def test_trades_with_no_pa_context_are_skipped_not_miscounted():
    trades = _trades(10, [10], prev_day_type="normal") + [_T(10, pa_context=None)]
    out = stats_by_day_type(trades)
    assert set(out) == {"normal"}
    assert out["normal"]["count"] == 10


def test_unlabelled_trades_do_not_leak_into_a_day_type_bucket():
    trades = [_T(10, pa_context={"prev_day_type": None})] * 20
    assert stats_by_day_type(trades) == {}


def test_pattern_presence_split():
    with_pat = _trades(10, [10], patterns=["pin_bar"])
    without_pat = _trades(10, [-5], patterns=[])
    out = stats_by_pattern_presence(with_pat + without_pat)
    assert out["with_pattern"]["win_rate_pct"] == 100.0
    assert out["without_pattern"]["win_rate_pct"] == 0.0


def test_mode_split_ai_vs_python_only():
    ai = _trades(10, [10], python_only=False)
    py = _trades(10, [-5], python_only=True)
    out = stats_by_mode(ai + py)
    assert out["ai_mode"]["win_rate_pct"] == 100.0
    assert out["python_only"]["win_rate_pct"] == 0.0


def test_only_closed_trades_count():
    open_trade = _T(None, pa_context={"prev_day_type": "normal"})
    closed = _trades(10, [10], prev_day_type="normal")
    out = stats_by_day_type([open_trade, *closed])
    assert out["normal"]["count"] == 10
