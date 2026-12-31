"""FR-EXEC-07: the backtester. Runs the real FR-STRAT-01/03/04/06/09 logic
(strategy/engine.py's evaluate_signal(), completely unmodified) plus
FR-EXEC-01 position sizing bar by bar over historical M5/M15/H1 data, with
a simplified in-backtest trade manager for FR-EXEC-03 (breakeven + ATR
trailing; partial profit-taking is skipped — it only changes remaining
volume/blended P&L bookkeeping, not whether a trade is a net win or loss,
so it isn't worth the extra complexity for backtest reporting).

News (FR-STRAT-02/05) can't be backtested — there's no historical AI/news
feed replay — so it's always off here, which is exactly what a
StrategyContext with its news fields left at their defaults already does.

A constant spread (in points) and a flat commission per lot are assumed,
since copy_rates() only returns OHLC, not historical bid/ask spread.
"""

from dataclasses import dataclass
from datetime import UTC, datetime

from execution.sizing import calculate_volume
from marketdata.indicators import atr
from priceaction.history import SummaryCache
from strategy.context import StrategyContext
from strategy.engine import evaluate_signal

MIN_M15_BARS = 60
MIN_H1_BARS = 210  # EMA200 needs ~200+ for a sane value


@dataclass
class BacktestTrade:
    """Duck-type compatible with journal.models.Trade for reuse with
    journal.analytics.trade_summary() — same attribute names, read-only.
    """
    symbol: str
    direction: str
    volume: float
    pnl: float
    r_multiple: float | None
    opened_at: datetime
    closed_at: datetime


def _is_tighter(direction: str, candidate_sl: float, existing_sl: float) -> bool:
    return candidate_sl >= existing_sl if direction == "buy" else candidate_sl <= existing_sl


def _manage_and_maybe_close(position: dict, m5_bar, m15_slice: list, settings: dict, now: datetime):
    direction = position["direction"]
    entry = position["entry_price"]
    initial_sl_distance = position["initial_sl_distance"]
    sl, tp = position["sl"], position["tp"]

    hit_sl = (m5_bar.low <= sl) if direction == "buy" else (m5_bar.high >= sl)
    hit_tp = (m5_bar.high >= tp) if direction == "buy" else (m5_bar.low <= tp)

    if hit_sl or hit_tp:
        exit_price = sl if hit_sl else tp  # conservative: SL wins if both touch the same bar
        price_move = (exit_price - entry) if direction == "buy" else (entry - exit_price)
        pnl = price_move * position["volume"] * settings["contract_size"] - settings["commission_per_lot"] * position["volume"]
        r_multiple = (price_move / initial_sl_distance) if initial_sl_distance else None
        return BacktestTrade(
            symbol=settings["symbol"], direction=direction, volume=position["volume"], pnl=pnl,
            r_multiple=r_multiple, opened_at=position["open_time"], closed_at=now,
        )

    current_price = m5_bar.close
    moved = (current_price - entry) if direction == "buy" else (entry - current_price)
    r = (moved / initial_sl_distance) if initial_sl_distance else 0.0

    if not position["breakeven_done"] and r >= settings["exec_breakeven_r"]:
        spread_price = settings["spread_points"] * settings["point"]
        breakeven_sl = entry + spread_price if direction == "buy" else entry - spread_price
        if _is_tighter(direction, breakeven_sl, position["sl"]):
            position["sl"] = breakeven_sl
            position["breakeven_done"] = True

    if r >= settings["exec_trail_start_r"]:
        atr_value = atr(m15_slice, period=14)
        if atr_value > 0:
            trail_distance = settings["exec_trail_atr_mult"] * atr_value
            trail_sl = current_price - trail_distance if direction == "buy" else current_price + trail_distance
            if _is_tighter(direction, trail_sl, position["sl"]):
                position["sl"] = trail_sl

    return None


def run_backtest(symbol: str, h1_bars: list, m15_bars: list, m5_bars: list, settings: dict, *,
                  starting_balance: float = 1000.0, d1_bars: list | None = None,
                  pa_filters: bool = True, canonical: str | None = None) -> dict:
    """`settings` carries both strategy settings (session_start, adx_min,
    etc. — same keys as StrategyContext.settings) and symbol/execution
    settings: point, contract_size, tick_value, volume_min, volume_max,
    volume_step, spread_points, commission_per_lot, max_risk_pct,
    exec_breakeven_r, exec_trail_start_r, exec_trail_atr_mult.

    PA-13: pass `d1_bars` to recompute the price-action summary bar by bar
    (priceaction.history.SummaryCache, no look-ahead) and feed it to the
    strategy layer exactly like live trading does. `pa_filters=False` runs
    with the identical summary available but every PA-10 filter/TP rule
    switched off (see strategy.pa_filters._enabled) — the two runs let the
    backtest page show filters-on vs filters-off (PA-13). With no
    `d1_bars`, behaviour is exactly the pre-Phase-13 backtest.
    """
    settings = {**settings, "symbol": symbol, "pa_filters_on": pa_filters}
    balance = starting_balance
    equity_curve = []
    closed_trades = []
    open_position = None
    pa_cache = SummaryCache(symbol, canonical) if d1_bars else None

    h1_idx, m15_idx, d1_idx = 0, 0, 0
    point = settings["point"]
    spread_price = settings["spread_points"] * point

    for i, m5_bar in enumerate(m5_bars):
        t = m5_bar.time
        while h1_idx + 1 < len(h1_bars) and h1_bars[h1_idx + 1].time <= t:
            h1_idx += 1
        while m15_idx + 1 < len(m15_bars) and m15_bars[m15_idx + 1].time <= t:
            m15_idx += 1
        if d1_bars:
            while d1_idx + 1 < len(d1_bars) and d1_bars[d1_idx + 1].time <= t:
                d1_idx += 1

        h1_slice = h1_bars[:h1_idx + 1]
        m15_slice = m15_bars[:m15_idx + 1]
        m5_slice = m5_bars[:i + 1]
        now = datetime.fromtimestamp(t, tz=UTC)

        if open_position is not None:
            closed = _manage_and_maybe_close(open_position, m5_bar, m15_slice, settings, now)
            if closed is not None:
                closed_trades.append(closed)
                balance += closed.pnl
                open_position = None

        if open_position is None and len(m15_slice) >= MIN_M15_BARS and len(h1_slice) >= MIN_H1_BARS:
            bid = m5_bar.close
            ask = bid + spread_price
            pa = None
            if pa_cache is not None:
                pa = pa_cache.at(
                    d1=d1_bars[:d1_idx + 1], h1=h1_slice, m15=m15_slice, m5=m5_slice, now_ts=t, price=bid,
                )
            ctx = StrategyContext(
                symbol=symbol, now=now, bid=bid, ask=ask, spread_points=settings["spread_points"],
                point=point, h1_candles=h1_slice, m15_candles=m15_slice, m5_candles=m5_slice,
                pa=pa, settings=settings,
            )
            result = evaluate_signal(ctx)
            if result.took_trade:
                risk_budget = balance * (settings.get("max_risk_pct", 2.0) / 100)
                volume, _message = calculate_volume(
                    risk_budget, abs(result.entry_price - result.sl_price), settings["tick_value"],
                    settings["volume_min"], settings["volume_max"], settings["volume_step"], point,
                )
                if volume:
                    open_position = {
                        "direction": result.direction, "entry_price": result.entry_price,
                        "sl": result.sl_price, "tp": result.tp_price, "volume": volume,
                        "initial_sl_distance": abs(result.entry_price - result.sl_price),
                        "breakeven_done": False, "open_time": now,
                    }

        equity_curve.append({"time": now.isoformat(), "balance": balance})

    return {
        "starting_balance": starting_balance,
        "ending_balance": balance,
        "trades": closed_trades,
        "equity_curve": equity_curve,
    }
