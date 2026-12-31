"""FR-EXEC-07 + FR-DASH-14: picks up a pending BacktestRun (queued by the
dashboard), fetches deep historical MT5 data (only run_bot may — this is
the one thing the "only run_bot touches MT5" rule costs here: a backtest
blocks the main loop for its duration, a deliberate, documented trade-off
for this single-process engine rather than adding a second worker
process), runs it, and stores the results.
"""

import logging

from django.utils import timezone

from backtest.engine import run_backtest
from backtest.models import BacktestRun
from core.settings_store import get_setting
from journal.analytics import trade_summary
from marketdata.models import SymbolSpec
from news.symbols import canonical_symbol
from strategy.context_builder import load_strategy_settings

logger = logging.getLogger(__name__)

BARS_PER_MONTH_H1 = 30 * 24
BARS_PER_MONTH_M15 = 30 * 24 * 4
BARS_PER_MONTH_M5 = 30 * 24 * 12
BARS_PER_MONTH_D1 = 30
WALK_FORWARD_SPLIT = 0.7  # first 70% in-sample, last 30% out-of-sample


def _backtest_settings(symbol: str) -> dict | None:
    spec = SymbolSpec.objects.filter(symbol=symbol).first()
    if spec is None:
        return None
    settings = load_strategy_settings()
    settings.update({
        "point": spec.point, "contract_size": spec.contract_size, "tick_value": spec.tick_value,
        "volume_min": spec.volume_min, "volume_max": spec.volume_max, "volume_step": spec.volume_step,
        "spread_points": get_setting("backtest_spread_points").get(symbol, 30),
        "commission_per_lot": get_setting("backtest_commission_per_lot"),
        "max_risk_pct": get_setting("risk_max_risk_pct"),
        "exec_breakeven_r": get_setting("exec_breakeven_r"),
        "exec_trail_start_r": get_setting("exec_trail_start_r"),
        "exec_trail_atr_mult": get_setting("exec_trail_atr_mult"),
    })
    return settings


def _json_safe_summary(summary: dict) -> dict:
    """trade_summary() returns float("inf") for profit_factor when there
    are wins but no losses — valid Python, but not valid JSON, and
    SQLite's JSON_VALID() check constraint on BacktestRun.results rejects
    it outright. None (same convention trade_summary already uses for
    "no data") is the JSON-safe stand-in.
    """
    safe = dict(summary)
    if safe.get("profit_factor") in (float("inf"), float("-inf")):
        safe["profit_factor"] = None
    return safe


def _run_one(run: BacktestRun, mt5_client, *, now=None) -> dict:
    now = now or timezone.now()
    settings = _backtest_settings(run.symbol)
    if settings is None:
        raise ValueError(f"No cached symbol spec for {run.symbol} yet — let run_bot cache it first.")

    months = max(run.months, 1)
    h1_bars = list(mt5_client.copy_rates(run.symbol, "H1", months * BARS_PER_MONTH_H1))
    m15_bars = list(mt5_client.copy_rates(run.symbol, "M15", months * BARS_PER_MONTH_M15))
    m5_bars = list(mt5_client.copy_rates(run.symbol, "M5", months * BARS_PER_MONTH_M5))
    # +40 days so the ADR(20) lookback (PA-01) is already warmed up at the
    # start of the requested window, not just from the window's own bars.
    d1_bars = list(mt5_client.copy_rates(run.symbol, "D1", months * BARS_PER_MONTH_D1 + 40))
    canonical = canonical_symbol(run.symbol)

    def _one(pa_filters: bool) -> dict:
        raw = run_backtest(
            run.symbol, h1_bars, m15_bars, m5_bars, settings,
            d1_bars=d1_bars, pa_filters=pa_filters, canonical=canonical,
        )
        trades = raw["trades"]
        split_index = int(len(trades) * WALK_FORWARD_SPLIT)
        return raw, {
            "starting_balance": raw["starting_balance"],
            "ending_balance": raw["ending_balance"],
            "equity_curve": raw["equity_curve"],
            "overall": _json_safe_summary(trade_summary(trades)),
            "in_sample": _json_safe_summary(trade_summary(trades[:split_index])),
            "out_of_sample": _json_safe_summary(trade_summary(trades[split_index:])),
        }

    _, filters_on = _one(pa_filters=True)
    _, filters_off = _one(pa_filters=False)

    # PA-13: the backtester runs with the PA-10 filters on and off so the
    # Backtest page can show both side by side. "filters_on" is also kept
    # at the top level (starting_balance/overall/...) so the pre-Phase-13
    # dashboard template keeps working unchanged.
    return {**filters_on, "pa_available": bool(d1_bars), "filters_on": filters_on, "filters_off": filters_off}


def process_pending_backtests(mt5_client, *, now=None) -> bool:
    """Runs at most one pending BacktestRun per call (so a slow run
    doesn't starve the rest of run_bot's loop across ticks any longer than
    it has to). Returns True if a run was processed.
    """
    now = now or timezone.now()
    run = BacktestRun.objects.filter(status="pending").order_by("requested_at").first()
    if run is None:
        return False

    run.status = "running"
    run.started_at = now
    run.save(update_fields=["status", "started_at"])

    try:
        results = _run_one(run, mt5_client, now=now)
        run.results = results
        run.status = "done"
    except Exception as exc:
        logger.warning("Backtest run %s failed: %s", run.pk, exc, exc_info=True)
        run.status = "failed"
        run.error = str(exc)[:500]
    run.completed_at = timezone.now()
    run.save(update_fields=["status", "results", "error", "completed_at"])
    return True
