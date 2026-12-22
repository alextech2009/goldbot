"""FR-DASH-11: trade history & analytics — win rate, average win/loss,
profit factor, expectancy, max drawdown, equity curve, P/L by symbol/hour/
weekday, and the R-multiple distribution. Pure functions over Trade rows,
so they're easy to test without touching MT5 or the rest of the app.
"""

from collections import defaultdict

from django.utils import timezone

EMPTY_SUMMARY = {
    "count": 0,
    "win_rate_pct": None,
    "avg_win_usd": None,
    "avg_loss_usd": None,
    "profit_factor": None,
    "expectancy_usd": None,
    "max_drawdown_usd": None,
    "equity_curve": [],
    "pnl_by_symbol": {},
    "pnl_by_hour": {},
    "pnl_by_weekday": {},
    "r_multiple_histogram": {},
}


def trade_summary(trades) -> dict:
    """`trades` is any iterable of journal.models.Trade rows — closed or
    not; only closed ones (pnl is not None) count toward the stats.
    """
    closed = [t for t in trades if t.pnl is not None]
    if not closed:
        return dict(EMPTY_SUMMARY)

    wins = [t for t in closed if t.pnl > 0]
    losses = [t for t in closed if t.pnl <= 0]
    gross_profit = sum(t.pnl for t in wins)
    gross_loss = abs(sum(t.pnl for t in losses))

    if gross_loss > 0:
        profit_factor = gross_profit / gross_loss
    else:
        profit_factor = float("inf") if gross_profit > 0 else 0.0

    ordered = sorted(closed, key=lambda t: t.closed_at)
    equity_curve = []
    running = 0.0
    peak = 0.0
    max_drawdown = 0.0
    for trade in ordered:
        running += trade.pnl
        peak = max(peak, running)
        max_drawdown = max(max_drawdown, peak - running)
        equity_curve.append({"time": trade.closed_at.isoformat(), "cumulative_pnl": running})

    pnl_by_symbol = defaultdict(float)
    pnl_by_hour = defaultdict(float)
    pnl_by_weekday = defaultdict(float)
    r_multiple_histogram = defaultdict(int)
    for trade in closed:
        pnl_by_symbol[trade.symbol] += trade.pnl
        local_closed_at = timezone.localtime(trade.closed_at)
        pnl_by_hour[local_closed_at.hour] += trade.pnl
        pnl_by_weekday[local_closed_at.strftime("%A")] += trade.pnl
        if trade.r_multiple is not None:
            bucket = round(trade.r_multiple * 2) / 2  # nearest 0.5R
            r_multiple_histogram[bucket] += 1

    return {
        "count": len(closed),
        "win_rate_pct": len(wins) / len(closed) * 100,
        "avg_win_usd": (gross_profit / len(wins)) if wins else 0.0,
        "avg_loss_usd": (sum(t.pnl for t in losses) / len(losses)) if losses else 0.0,
        "profit_factor": profit_factor,
        "expectancy_usd": sum(t.pnl for t in closed) / len(closed),
        "max_drawdown_usd": max_drawdown,
        "equity_curve": equity_curve,
        "pnl_by_symbol": dict(pnl_by_symbol),
        "pnl_by_hour": dict(pnl_by_hour),
        "pnl_by_weekday": dict(pnl_by_weekday),
        "r_multiple_histogram": dict(sorted(r_multiple_histogram.items())),
    }


CSV_COLUMNS = ["opened_at", "closed_at", "symbol", "direction", "volume", "open_price", "close_price", "sl", "tp", "pnl", "r_multiple", "is_demo"]


def trade_csv_rows(trades):
    """Yields one list of string values per trade, header row first —
    ready for csv.writer, used by the History page's CSV export."""
    yield CSV_COLUMNS
    for trade in trades:
        yield [
            trade.opened_at.isoformat(),
            trade.closed_at.isoformat() if trade.closed_at else "",
            trade.symbol,
            trade.direction,
            trade.volume,
            trade.open_price,
            trade.close_price if trade.close_price is not None else "",
            trade.sl if trade.sl is not None else "",
            trade.tp if trade.tp is not None else "",
            trade.pnl if trade.pnl is not None else "",
            trade.r_multiple if trade.r_multiple is not None else "",
            trade.is_demo,
        ]
