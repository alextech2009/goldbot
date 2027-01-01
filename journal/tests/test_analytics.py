from datetime import timedelta

import pytest
from django.utils import timezone

from journal.analytics import per_symbol_summary, today_pnl_by_symbol, trade_csv_rows, trade_summary
from journal.models import Trade


def _trade(symbol="XAUUSDm", direction="buy", pnl=10.0, r_multiple=1.0, closed_at=None, is_demo=True):
    closed_at = closed_at or timezone.now()
    return Trade.objects.create(
        symbol=symbol, direction=direction, volume=0.01, open_price=2650.0, close_price=2660.0,
        opened_at=closed_at - timedelta(minutes=30), closed_at=closed_at, pnl=pnl, r_multiple=r_multiple,
        is_demo=is_demo,
    )


@pytest.mark.django_db
def test_empty_trade_list_returns_the_empty_summary():
    result = trade_summary(Trade.objects.none())
    assert result["count"] == 0
    assert result["win_rate_pct"] is None


@pytest.mark.django_db
def test_open_trades_are_excluded_from_the_summary():
    Trade.objects.create(symbol="XAUUSDm", direction="buy", volume=0.01, open_price=2650.0, opened_at=timezone.now())
    result = trade_summary(Trade.objects.all())
    assert result["count"] == 0


@pytest.mark.django_db
def test_win_rate_and_profit_factor():
    _trade(pnl=100.0, r_multiple=2.0)
    _trade(pnl=100.0, r_multiple=2.0)
    _trade(pnl=-50.0, r_multiple=-1.0)
    result = trade_summary(Trade.objects.all())
    assert result["count"] == 3
    assert round(result["win_rate_pct"], 2) == 66.67
    assert result["profit_factor"] == 4.0  # 200 gross profit / 50 gross loss
    assert round(result["expectancy_usd"], 2) == 50.0  # (100+100-50)/3


@pytest.mark.django_db
def test_profit_factor_is_infinite_with_no_losses():
    _trade(pnl=100.0)
    result = trade_summary(Trade.objects.all())
    assert result["profit_factor"] == float("inf")


@pytest.mark.django_db
def test_max_drawdown_tracks_the_worst_pullback_from_peak():
    now = timezone.now()
    _trade(pnl=100.0, closed_at=now - timedelta(hours=3))
    _trade(pnl=-30.0, closed_at=now - timedelta(hours=2))
    _trade(pnl=-20.0, closed_at=now - timedelta(hours=1))
    result = trade_summary(Trade.objects.all())
    assert result["max_drawdown_usd"] == 50.0  # peak 100 -> trough 50


@pytest.mark.django_db
def test_pnl_by_symbol_sums_per_symbol():
    _trade(symbol="XAUUSDm", pnl=50.0)
    _trade(symbol="EURUSDm", pnl=-20.0)
    result = trade_summary(Trade.objects.all())
    assert result["pnl_by_symbol"] == {"XAUUSDm": 50.0, "EURUSDm": -20.0}


@pytest.mark.django_db
def test_r_multiple_histogram_buckets_to_nearest_half_r():
    _trade(r_multiple=1.1)
    _trade(r_multiple=1.3)
    result = trade_summary(Trade.objects.all())
    assert result["r_multiple_histogram"] == {1.0: 1, 1.5: 1}


@pytest.mark.django_db
def test_trade_csv_rows_includes_a_header_then_one_row_per_trade():
    _trade(pnl=10.0)
    rows = list(trade_csv_rows(Trade.objects.all()))
    assert rows[0][0] == "opened_at"
    assert len(rows) == 2
    assert rows[1][2] == "XAUUSDm"


@pytest.mark.django_db
def test_avg_r_multiple_is_the_mean_of_closed_trades_with_an_r():
    _trade(r_multiple=1.0)
    _trade(r_multiple=2.0)
    _trade(r_multiple=None)  # no R yet — excluded, not treated as 0
    result = trade_summary(Trade.objects.all())
    assert result["avg_r_multiple"] == pytest.approx(1.5)


@pytest.mark.django_db
def test_avg_r_multiple_is_none_with_no_closed_trades():
    result = trade_summary(Trade.objects.none())
    assert result["avg_r_multiple"] is None


@pytest.mark.django_db
def test_per_symbol_summary_isolates_each_symbols_own_metrics():
    _trade(symbol="XAUUSDm", pnl=100.0, r_multiple=2.0)
    _trade(symbol="XAUUSDm", pnl=-50.0, r_multiple=-1.0)
    _trade(symbol="EURUSDm", pnl=30.0, r_multiple=1.0)

    result = per_symbol_summary(Trade.objects.all(), ["XAUUSDm", "EURUSDm", "USDJPYm"])

    assert result["XAUUSDm"]["count"] == 2
    assert result["XAUUSDm"]["win_rate_pct"] == pytest.approx(50.0)
    assert result["EURUSDm"]["count"] == 1
    assert result["EURUSDm"]["avg_r_multiple"] == pytest.approx(1.0)
    assert result["USDJPYm"]["count"] == 0  # no trades yet — the empty summary, not a missing key


@pytest.mark.django_db
def test_today_pnl_by_symbol_only_counts_trades_closed_today():
    today = timezone.localtime().date()
    _trade(symbol="XAUUSDm", pnl=40.0)
    t2 = _trade(symbol="XAUUSDm", pnl=10.0)
    t2.closed_at = t2.closed_at - timedelta(days=1)
    t2.save(update_fields=["closed_at"])
    _trade(symbol="EURUSDm", pnl=5.0)

    result = today_pnl_by_symbol(Trade.objects.all(), ["XAUUSDm", "EURUSDm", "USDJPYm"], today=today)

    assert result["XAUUSDm"] == pytest.approx(40.0)  # yesterday's trade excluded
    assert result["EURUSDm"] == pytest.approx(5.0)
    assert result["USDJPYm"] == 0.0
