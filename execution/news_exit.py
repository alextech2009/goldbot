"""NX-01 to NX-08: protects open profit from bad news. Checked once a
minute (from run_bot's loop) against every open trade — an ordinary
auto-trade or one taken from a signal alike — for a high-impact calendar
event due soon, a headline scored heavily against it, or a sharp adverse
sentiment swing (NX-01, checked in that order per NX-04's "scheduled
events first"). Only acts once the trade is already comfortably in
profit (NX-03); below that it only alerts, once, and keeps watching.

Every close or SL move goes through the same `close_position`/
`order_modify` calls `execution.trade_management` already uses for the
rest of position management (NX-06) — the SL only ever tightens, the
same rule applied there. A trade linked to a `signals.Signal` has its
`current_sl`/targets kept in sync here too, so
`signals.trade_management.manage_taken_signals` (which also modifies
this same position) never acts on a stale idea of where the SL is.
"""

from datetime import timedelta

from django.utils import timezone

from core.settings_store import get_setting
from journal.models import NewsExitEvent, Trade
from marketdata.models import CandleBar, SymbolSpec
from news.models import CalendarEvent, Headline, NewsScoreSnapshot
from news.symbols import canonical_symbol
from signals.alerts import notify_signal_event
from signals.models import SignalEvent
from signals.resolution import compute_result_r_and_usd
from strategy.engine import detect_jpy_intervention_move

_OPPOSING_DIRECTION = {"buy": "bearish", "sell": "bullish"}


def _news_exit_settings() -> dict:
    return {
        "enabled": get_setting("nx_enabled"),
        "action": get_setting("nx_action"),
        "lead_minutes": get_setting("nx_calendar_lead_minutes"),
        "breaking_impact_min": get_setting("nx_breaking_impact_min"),
        "breaking_confidence_min": get_setting("nx_breaking_confidence_min"),
        "flip_points": get_setting("nx_sentiment_flip_points"),
        "flip_window_minutes": get_setting("nx_sentiment_flip_window_minutes"),
        "min_profit_r": get_setting("nx_min_profit_r"),
    }


def _scheduled_event_trigger(canonical, now, settings):
    window_end = now + timedelta(minutes=settings["lead_minutes"])
    for event in CalendarEvent.objects.filter(impact="high", event_time__gte=now, event_time__lte=window_end).order_by("event_time"):
        if event.affects(canonical):
            minutes_left = int((event.event_time - now).total_seconds() / 60)
            return "scheduled", f"{event.title} ({event.currency}) due in {minutes_left} min."
    return None


def _breaking_news_trigger(canonical, direction, settings):
    against = _OPPOSING_DIRECTION[direction]
    headlines = Headline.objects.filter(
        analyzed=True, impact_score__gte=settings["breaking_impact_min"],
        confidence_pct__gte=settings["breaking_confidence_min"],
    ).order_by("-published_at")[:20]
    for headline in headlines:
        if headline.affects(canonical) and headline.direction_for(canonical) == against:
            return "breaking", f"Breaking: {headline.headline[:150]}"
    return None


def _sentiment_flip_trigger(canonical, direction, now, settings):
    window_start = now - timedelta(minutes=settings["flip_window_minutes"])
    recent = list(NewsScoreSnapshot.objects.filter(symbol=canonical, computed_at__gte=window_start).order_by("computed_at"))
    if len(recent) < 2:
        return None
    move = recent[-1].score - recent[0].score
    against_move = -move if direction == "buy" else move
    if against_move >= settings["flip_points"]:
        return "sentiment", f"News sentiment moved {abs(move):.0f} points against this trade in the last {settings['flip_window_minutes']} min."
    return None


def _jpy_intervention_trigger(canonical, symbol):
    """STRAT-JPY-01's pause also applies here (NX's own extension, not a
    canonical NX-* item): a USD/JPY intervention-risk spike feeds into the
    same news-exit handling as any other trigger, on whichever open
    USD/JPY trade(s) exist, regardless of their direction.
    """
    if canonical != "USDJPY":
        return None
    jpy_settings = {
        "jpy_intervention_atr_mult": get_setting("strategy_jpy_intervention_atr_mult"),
        "jpy_intervention_pause_hours": get_setting("strategy_jpy_intervention_pause_hours"),
    }
    h1_candles = list(CandleBar.objects.filter(symbol=symbol, timeframe="H1").order_by("-time")[:250])
    h1_candles.reverse()
    m15_candles = list(CandleBar.objects.filter(symbol=symbol, timeframe="M15").order_by("-time")[:50])
    m15_candles.reverse()
    if not h1_candles or not m15_candles:
        return None
    spike = detect_jpy_intervention_move(h1_candles, m15_candles, jpy_settings)
    if spike is None:
        return None
    return "intervention", "USD/JPY moved sharply against the trend — BoJ-style intervention risk."


def find_trigger(symbol: str, direction: str, now, settings: dict):
    """Returns (trigger_type, detail) for the first matching trigger, or
    None — scheduled events checked first (NX-04), then the USD/JPY
    intervention-risk spike (which isn't part of NX-04's own ordering).
    """
    canonical = canonical_symbol(symbol)
    if canonical is None:
        return None
    for finder, args in (
        (_scheduled_event_trigger, (canonical, now, settings)),
        (_breaking_news_trigger, (canonical, direction, settings)),
        (_sentiment_flip_trigger, (canonical, direction, now, settings)),
        (_jpy_intervention_trigger, (canonical, symbol)),
    ):
        result = finder(*args)
        if result:
            return result
    return None


def _is_tighter(direction: str, new_sl: float, existing_sl: float) -> bool:
    return new_sl >= existing_sl if direction == "buy" else new_sl <= existing_sl


def _profit_r_after_spread(trade: Trade, mt5_client) -> float:
    if not trade.initial_sl_distance:
        return 0.0
    tick = mt5_client.symbol_info_tick(trade.symbol)
    current_price = tick.bid if trade.direction == "buy" else tick.ask
    spread = tick.ask - tick.bid
    moved = (current_price - trade.open_price) if trade.direction == "buy" else (trade.open_price - current_price)
    return (moved - spread) / trade.initial_sl_distance


def _sync_linked_signal(trade: Trade, *, detail: str, price: float, now, target1_closed: bool = False, fully_closed: bool = False) -> None:
    signal = trade.signals.first()
    if signal is None:
        return

    if target1_closed:
        t1 = signal.targets.filter(target_index=1).first()
        if t1 is not None and not t1.reached:
            t1.reached = True
            t1.reached_at = now
            t1.save(update_fields=["reached", "reached_at"])

    if fully_closed:
        reached_targets = list(signal.targets.filter(reached=True))
        signal.result_r, signal.result_usd = compute_result_r_and_usd(signal, reached_targets, price)
        signal.status = "cancelled"
        signal.resolved_at = now
        signal.current_sl = trade.sl
        signal.save(update_fields=["status", "resolved_at", "result_r", "result_usd", "current_sl"])
    else:
        signal.current_sl = trade.sl
        signal.save(update_fields=["current_sl"])

    SignalEvent.objects.create(signal=signal, event_type="news_exit", detail=detail, price=price)


def _apply_partial_protect(mt5_client, trade: Trade, position, now) -> tuple[str, bool]:
    """Closes TP1's own lot on a signal-linked trade (the spec's own
    wording), or 50% otherwise. Returns (detail, target1_closed).
    """
    signal = trade.signals.first()
    target1 = signal.targets.order_by("target_index").first() if signal is not None else None
    if target1 is not None:
        close_volume = min(target1.lot, position.volume)
        target1_closed = True
    else:
        close_volume = round(position.volume * 0.5, 2)
        target1_closed = False

    if 0 < close_volume < position.volume:
        mt5_client.close_position(position.ticket, volume=close_volume)

    tick = mt5_client.symbol_info_tick(trade.symbol)
    spread = tick.ask - tick.bid
    breakeven_sl = trade.open_price + spread if trade.direction == "buy" else trade.open_price - spread
    if (trade.sl is None or _is_tighter(trade.direction, breakeven_sl, trade.sl)) and mt5_client.order_modify(position.ticket, sl=breakeven_sl).success:
        trade.sl = breakeven_sl
    return "Closed part and moved the stop to breakeven.", target1_closed


def _apply_close_all(mt5_client, position) -> str:
    mt5_client.close_position(position.ticket)
    return "Closed the whole trade at market."


def _apply_tighten(mt5_client, trade: Trade, position, current_price: float) -> str:
    moved = (current_price - trade.open_price) if trade.direction == "buy" else (trade.open_price - current_price)
    if moved <= 0:
        return "Not past breakeven yet — nothing to lock in."
    lock_distance = moved * 0.5
    new_sl = trade.open_price + lock_distance if trade.direction == "buy" else trade.open_price - lock_distance
    if (trade.sl is None or _is_tighter(trade.direction, new_sl, trade.sl)) and mt5_client.order_modify(position.ticket, sl=new_sl).success:
        trade.sl = new_sl
        return "Tightened the stop to lock in half the open profit."
    return "Stop already at least this tight."


def check_news_exits(mt5_client) -> None:
    settings = _news_exit_settings()
    if not settings["enabled"]:
        return

    now = timezone.now()
    open_positions = {p.ticket: p for p in mt5_client.positions_get()}

    candidates = Trade.objects.filter(closed_at__isnull=True, ticket__isnull=False, news_exit_triggered_at__isnull=True)
    for trade in candidates:
        position = open_positions.get(trade.ticket)
        if position is None:
            continue

        trigger = find_trigger(trade.symbol, trade.direction, now, settings)
        if trigger is None:
            continue
        trigger_type, detail = trigger

        if _profit_r_after_spread(trade, mt5_client) < settings["min_profit_r"]:
            if not trade.news_exit_alert_sent:
                notify_signal_event(
                    "news_exit_alert",
                    f"{trade.symbol} {trade.direction.upper()}: {detail} Not yet in enough profit to act automatically.",
                    symbol=trade.symbol,
                )
                trade.news_exit_alert_sent = True
                trade.save(update_fields=["news_exit_alert_sent"])
            continue

        action = settings["action"]
        tick = mt5_client.symbol_info_tick(trade.symbol)
        current_price = tick.bid if trade.direction == "buy" else tick.ask
        original_sl, original_tp = trade.sl, trade.tp
        target1_closed = False
        fully_closed = False

        if action == "partial_protect":
            action_detail, target1_closed = _apply_partial_protect(mt5_client, trade, position, now)
            message = f"Closed half of {trade.symbol} {trade.direction.upper()} at {current_price:.5g} ({action_detail}): {detail}"
        elif action == "close_all":
            action_detail = _apply_close_all(mt5_client, position)
            fully_closed = True
            message = f"Closed {trade.symbol} {trade.direction.upper()} at {current_price:.5g}: {detail}"
        elif action == "tighten":
            action_detail = _apply_tighten(mt5_client, trade, position, current_price)
            message = f"{trade.symbol} {trade.direction.upper()}: {action_detail} {detail}"
        else:  # alert_only
            action_detail = "No automatic action taken."
            message = (
                f"{trade.symbol} {trade.direction.upper()} is in profit and {detail} "
                "Consider: partial close, close all, or tighten the stop."
            )

        trade.news_exit_triggered_at = now
        trade.save(update_fields=["news_exit_triggered_at", "sl"])
        NewsExitEvent.objects.create(
            trade=trade, trigger_type=trigger_type, detail=f"{detail} {action_detail}".strip(),
            action=action, price=current_price, original_sl=original_sl, original_tp=original_tp,
        )
        _sync_linked_signal(trade, detail=detail, price=current_price, now=now, target1_closed=target1_closed, fully_closed=fully_closed)
        notify_signal_event("news_exit", message, symbol=trade.symbol)


def simulate_without_news_exit(event: NewsExitEvent) -> float | None:
    """NX-07: what would have happened had the original SL/TP been left
    alone, walking cached M15 candles from the action onward — the same
    touch-based resolution `signals.outcome` uses, for a single SL/TP
    pair. Returns None if the candles needed aren't cached yet, or the
    outcome is still undecided (ambiguous same-candle touch, or still
    open) — never guessed.
    """
    if event.original_sl is None or event.original_tp is None:
        return None
    trade = event.trade
    spec = SymbolSpec.objects.filter(symbol=trade.symbol).first()
    if spec is None:
        return None

    sign = 1 if trade.direction == "buy" else -1
    candles = CandleBar.objects.filter(
        symbol=trade.symbol, timeframe="M15", time__gte=event.created_at.timestamp(),
    ).order_by("time")
    for candle in candles:
        sl_touched = candle.low <= event.original_sl <= candle.high
        tp_touched = candle.low <= event.original_tp <= candle.high
        if sl_touched and tp_touched:
            return None
        if sl_touched:
            exit_price = event.original_sl
        elif tp_touched:
            exit_price = event.original_tp
        else:
            continue
        moved = (exit_price - trade.open_price) * sign
        return moved * trade.volume * spec.contract_size
    return None


def news_exit_savings_stats(events=None) -> dict:
    """NX-07's "$ saved vs $ given up" — only over news exits that actually
    changed the outcome (never `alert_only`, which touched nothing) and
    whose alternate path can be resolved from cached candles.
    """
    events = events if events is not None else NewsExitEvent.objects.exclude(action="alert_only")
    saved_usd = 0.0
    count = 0
    for event in events:
        if event.simulated_pnl is None:
            event.simulated_pnl = simulate_without_news_exit(event)
            if event.simulated_pnl is not None:
                event.save(update_fields=["simulated_pnl"])
        if event.simulated_pnl is None or event.trade.pnl is None:
            continue
        saved_usd += event.trade.pnl - event.simulated_pnl
        count += 1
    return {"count": count, "total_saved_usd": saved_usd if count else None}
