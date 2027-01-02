"""SIG-23/24: "past results, not a guarantee" stats for the Signals page's
Stats tab. Pure functions over Signal rows (with `targets` prefetched by
the caller), so they're easy to test without touching MT5 or the rest of
the app — the same pattern journal.analytics follows for the Trade
history page.
"""

from collections import defaultdict

from django.utils import timezone

CONFIDENCE_BANDS = [(50.0, 60.0), (60.0, 70.0), (70.0, 80.0), (80.0, 100.0001)]
# Wider than CONFIDENCE_BANDS (which starts at 50% since sig_min_confidence_pct
# never lets a lower AI confidence publish) — maths/checklist/news scores have
# no such floor, so their own band breakdown needs to cover the full 0-100%.
SCORE_BANDS = [(0.0, 50.0), (50.0, 60.0), (60.0, 70.0), (70.0, 80.0), (80.0, 100.0001)]

EMPTY_STATS = {
    "total_signals": 0,
    "resolved_count": 0,
    "pct_reaching_tp1": None,
    "pct_reaching_tp2": None,
    "pct_reaching_tp3": None,
    "pct_stopped_before_tp1": None,
    "avg_r": None,
    "expectancy_usd": None,
    "profit_factor": None,
    "current_streak": 0,
    "longest_win_streak": 0,
    "longest_loss_streak": 0,
    "win_rate_by_symbol": {},
    "win_rate_by_confidence_band": {},
    "win_rate_by_risk_status": {},
    "win_rate_by_session_hour": {},
    "win_rate_by_prev_day_type": {},
    "win_rate_by_provider": {},
    "win_rate_by_source": {},
    "win_rate_by_score_band": {"ai": {}, "maths": {}, "checklist": {}, "news": {}},
    "single_vs_multi_target": None,
}


def _confidence_band_label(confidence_pct) -> str:
    if confidence_pct is None:
        return "No AI opinion"
    for low, high in CONFIDENCE_BANDS:
        if low <= confidence_pct < high:
            return f"{int(low)}-{int(min(high, 100))}%"
    return "Other"


def _score_band_label(score_pct) -> str:
    if score_pct is None:
        return "No score"
    for low, high in SCORE_BANDS:
        if low <= score_pct < high:
            return f"{int(low)}-{int(min(high, 100))}%"
    return "Other"


def _win_rate_by(resolved, key_func) -> dict:
    buckets = defaultdict(list)
    for sig in resolved:
        buckets[key_func(sig)].append(sig)
    return {
        key: {
            "count": len(group),
            "win_rate_pct": len([s for s in group if s.result_r > 0]) / len(group) * 100,
        }
        for key, group in buckets.items()
    }


def _streaks(resolved_ordered) -> tuple[int, int, int]:
    """Returns (current_streak, longest_win_streak, longest_loss_streak).
    `current_streak` is positive for an ongoing win streak, negative for
    an ongoing loss streak, oldest-to-newest order assumed.
    """
    longest_win = longest_loss = 0
    run_win = run_loss = 0
    current = 0
    for sig in resolved_ordered:
        if sig.result_r > 0:
            run_win += 1
            run_loss = 0
            current = current + 1 if current >= 0 else 1
        else:
            run_loss += 1
            run_win = 0
            current = current - 1 if current <= 0 else -1
        longest_win = max(longest_win, run_win)
        longest_loss = max(longest_loss, run_loss)
    return current, longest_win, longest_loss


def single_vs_multi_target_comparison(resolved_with_targets) -> dict | None:
    """SIG-24: for signals that actually had more than one target, compare
    the real (multi-target) blended R against what a single-target-only
    version of the same signal (100% closed at TP1) would have made —
    simulated from data already on the row, not a second full backtest.
    """
    eligible = [s for s in resolved_with_targets if len(s.targets_list) > 1]
    if not eligible:
        return None

    single_r_values = []
    for sig in eligible:
        risk = abs(sig.entry_price - sig.sl_price)
        tp1 = next((t for t in sig.targets_list if t.target_index == 1), None)
        if tp1 is not None and tp1.reached and risk:
            single_r_values.append(abs(tp1.price - sig.entry_price) / risk)
        else:
            single_r_values.append(sig.result_r)  # never reached TP1 — same outcome either way

    return {
        "count": len(eligible),
        "multi_avg_r": sum(s.result_r for s in eligible) / len(eligible),
        "single_avg_r": sum(single_r_values) / len(single_r_values),
    }


def win_rate_by_source(resolved) -> dict:
    """message-2 item 7: the bot's own signals (source="pipeline") against
    every other way a signal got published — a manual Generate, a
    would-have-been-suggested opposite side (source="block_suggestion"),
    a blocked-by-the-momentum-filter simulation (source="momentum_filter_block",
    once that's logged this way elsewhere), or an AMBER "Place anyway"
    confirm (source="manual_override"). Uses the model's own display
    labels, matching SOURCE_CHOICES, rather than the raw stored value.
    """
    return _win_rate_by(resolved, lambda s: s.get_source_display())


def win_rate_by_score_band(resolved) -> dict:
    """message-2 item 7: one win-rate-by-band breakdown per score shown on
    the always-show-signal card — AI, maths, checklist, news — so "does a
    high score actually predict a win" becomes a checkable claim instead
    of an assumption. AI reuses _confidence_band_label/CONFIDENCE_BANDS
    (the same bands win_rate_by_confidence_band already uses, since it's
    the same field, confidence_pct); the other three use the wider
    SCORE_BANDS since they have no 50%-floor equivalent.
    """
    return {
        "ai": _win_rate_by(resolved, lambda s: _confidence_band_label(s.confidence_pct)),
        "maths": _win_rate_by(resolved, lambda s: _score_band_label(s.maths_score_pct)),
        "checklist": _win_rate_by(resolved, lambda s: _score_band_label(s.checklist_score_pct)),
        "news": _win_rate_by(resolved, lambda s: _score_band_label(s.news_score_pct)),
    }


def signal_stats(signals) -> dict:
    """`signals` is any iterable of Signal rows, ideally with `.targets`
    prefetched. Only resolved ones (result_r is not None — sl_hit/
    stopped_*/tpN_hit terminal states) count toward win-rate stats;
    ambiguous, cancelled, expired and rejected signals never resolve and
    are correctly left out (SIG-17).
    """
    signals = list(signals)
    resolved = [s for s in signals if s.result_r is not None]
    if not resolved:
        return dict(EMPTY_STATS, total_signals=len(signals))

    for sig in resolved:
        sig.targets_list = list(sig.targets.all())

    wins = [s for s in resolved if s.result_r > 0]
    losses = [s for s in resolved if s.result_r <= 0]
    gross_profit_r = sum(s.result_r for s in wins)
    gross_loss_r = abs(sum(s.result_r for s in losses))
    profit_factor = (gross_profit_r / gross_loss_r) if gross_loss_r > 0 else (float("inf") if gross_profit_r > 0 else 0.0)

    reached_tp1 = sum(1 for s in resolved if any(t.target_index == 1 and t.reached for t in s.targets_list))
    reached_tp2 = sum(1 for s in resolved if any(t.target_index == 2 and t.reached for t in s.targets_list))
    reached_tp3 = sum(1 for s in resolved if any(t.target_index == 3 and t.reached for t in s.targets_list))
    stopped_before_tp1 = sum(1 for s in resolved if s.status == "sl_hit")

    ordered = sorted(resolved, key=lambda s: s.resolved_at)
    current_streak, longest_win, longest_loss = _streaks(ordered)

    return {
        "total_signals": len(signals),
        "resolved_count": len(resolved),
        "pct_reaching_tp1": reached_tp1 / len(resolved) * 100,
        "pct_reaching_tp2": reached_tp2 / len(resolved) * 100,
        "pct_reaching_tp3": reached_tp3 / len(resolved) * 100,
        "pct_stopped_before_tp1": stopped_before_tp1 / len(resolved) * 100,
        "avg_r": sum(s.result_r for s in resolved) / len(resolved),
        "expectancy_usd": (
            sum(s.result_usd for s in resolved if s.result_usd is not None) / len(resolved)
            if any(s.result_usd is not None for s in resolved) else None
        ),
        "profit_factor": profit_factor,
        "current_streak": current_streak,
        "longest_win_streak": longest_win,
        "longest_loss_streak": longest_loss,
        "win_rate_by_symbol": _win_rate_by(resolved, lambda s: s.symbol),
        "win_rate_by_confidence_band": _win_rate_by(resolved, lambda s: _confidence_band_label(s.confidence_pct)),
        "win_rate_by_risk_status": _win_rate_by(resolved, lambda s: s.risk_status),
        "win_rate_by_session_hour": _win_rate_by(resolved, lambda s: timezone.localtime(s.created_at).hour),
        "win_rate_by_prev_day_type": _win_rate_by(resolved, lambda s: (s.pa_context or {}).get("prev_day_type") or "Unknown"),
        "win_rate_by_provider": _win_rate_by(resolved, lambda s: s.provider or "None"),
        "win_rate_by_source": win_rate_by_source(resolved),
        "win_rate_by_score_band": win_rate_by_score_band(resolved),
        "single_vs_multi_target": single_vs_multi_target_comparison(resolved),
    }


CSV_COLUMNS = [
    "created_at", "symbol", "direction", "entry_price", "sl_price", "confidence_pct", "provider",
    "risk_status", "status", "resolved_at", "result_r", "result_usd",
]


def signal_csv_rows(signals):
    yield CSV_COLUMNS
    for sig in signals:
        yield [
            sig.created_at.isoformat(), sig.symbol, sig.direction, sig.entry_price, sig.sl_price,
            sig.confidence_pct if sig.confidence_pct is not None else "", sig.provider,
            sig.risk_status, sig.status, sig.resolved_at.isoformat() if sig.resolved_at else "",
            sig.result_r if sig.result_r is not None else "", sig.result_usd if sig.result_usd is not None else "",
        ]
