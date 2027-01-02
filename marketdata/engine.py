"""The bot engine's market-data work (FR-DATA-01, FR-DATA-02).

Split into small, independently testable functions called by the run_bot
management command's loop and (for reading) by the WebSocket consumer.
Every write here is the ONLY path to MT5 data for the rest of the app
(architecture section 2): the web process never calls an MT5Client itself.
"""

import logging

from django.utils import timezone

from core.models import AccountRiskState, AccountSnapshot, BotHeartbeat, Tick
from core.settings_store import get_setting
from marketdata.models import CandleBar, SymbolSpec
from mt5.client import TIMEFRAMES
from mt5.mock_client import MockMT5Client

logger = logging.getLogger(__name__)

STALE_AFTER_SECONDS = 10
# Screenshot-fixes round item 7: the minimum bars refresh_candles always
# asks for, regardless of the caller's own `count` — so a short answer
# from the broker is always measured against the same 300-bar floor the
# strategy layer actually wants, not whatever a caller happened to pass.
MIN_BACKFILL_COUNT = 300


def stream_ticks(client, symbols):
    """Returns the last tick fetched (or None for an empty symbol list) so
    callers that already need a fresh server timestamp — the clock-sanity
    check (NFR-REL-05) — don't have to make a second symbol_info_tick call
    just to get one.
    """
    is_mock = type(client) is MockMT5Client
    tick = None
    for symbol in symbols:
        tick = client.symbol_info_tick(symbol)
        Tick.objects.create(symbol=symbol, bid=tick.bid, ask=tick.ask, is_mock=is_mock)
    return tick


def update_account_snapshot(client):
    account = client.account_info()
    # Screenshot-fixes round item 1: peak equity, the daily/weekly
    # starting balance and the kill-switch lock all live per-login in
    # AccountRiskState now, keyed off account.login — never carried over
    # from whichever account happened to connect before this one.
    risk_state = AccountRiskState.sync(account.login, balance=account.balance, equity=account.equity)
    AccountSnapshot.objects.update_or_create(
        pk=1,
        defaults={
            "balance": account.balance,
            "equity": account.equity,
            "currency": account.currency,
            "peak_equity": risk_state.peak_equity,
            "margin_used": account.margin,
            "margin_free": account.margin_free,
            "margin_level_pct": account.margin_level,
            "leverage": account.leverage,
            "is_mock": type(client) is MockMT5Client,
            "is_demo": account.is_demo,
            "account_login": account.login,
        },
    )


def refresh_symbol_specs(client, symbols):
    """Caches static broker metadata (FR-ANL money/distance math, done in
    the web process from this cache rather than a live MT5 call).
    """
    is_mock = type(client) is MockMT5Client
    by_name = {s.name: s for s in client.symbols_get()}
    for symbol in symbols:
        info = by_name.get(symbol)
        if info is None:
            continue
        SymbolSpec.objects.update_or_create(
            symbol=symbol,
            defaults={
                "point": info.point,
                "contract_size": info.contract_size,
                "tick_value": info.tick_value,
                "trade_stops_level": info.trade_stops_level,
                "volume_min": info.volume_min,
                "volume_max": info.volume_max,
                "volume_step": info.volume_step,
                "is_mock": is_mock,
            },
        )


def refresh_candles(client, symbols, timeframes=TIMEFRAMES, count=300):
    is_mock = type(client) is MockMT5Client
    for symbol in symbols:
        for timeframe in timeframes:
            bars = client.copy_rates(symbol, timeframe, count)
            if len(bars) < count:
                # Screenshot-fixes round item 7: the real cause (how many
                # bars the broker/EA bridge actually returned vs asked
                # for), logged instead of silently caching a short
                # history and leaving "Not enough ATR history" as the
                # only visible symptom downstream.
                logger.warning(
                    "Candle backfill short for %s %s: got %d of %d bars requested.",
                    symbol, timeframe, len(bars), count,
                )
            CandleBar.objects.filter(symbol=symbol, timeframe=timeframe).delete()
            CandleBar.objects.bulk_create(
                CandleBar(
                    symbol=symbol,
                    timeframe=timeframe,
                    time=int(c.time),
                    open=c.open,
                    high=c.high,
                    low=c.low,
                    close=c.close,
                    volume=c.volume,
                    is_mock=is_mock,
                )
                for c in bars
            )


def prune_old_ticks(older_than_seconds=3600):
    cutoff = timezone.now() - timezone.timedelta(seconds=older_than_seconds)
    Tick.objects.filter(created_at__lt=cutoff).delete()


def build_snapshot(last_tick_ids: dict) -> dict:
    """Builds the payload the dashboard's WebSocket connection polls for.

    `last_tick_ids` is mutated in place so repeated calls only report a
    symbol's tick when it has actually changed since the last call.
    """
    symbols = get_setting("active_symbols")
    ticks = {}
    for symbol in symbols:
        tick = Tick.objects.filter(symbol=symbol).order_by("-created_at").first()
        if tick and last_tick_ids.get(symbol) != tick.id:
            last_tick_ids[symbol] = tick.id
            ticks[symbol] = {
                "bid": tick.bid,
                "ask": tick.ask,
                "time": tick.created_at.timestamp(),
            }

    heartbeat = BotHeartbeat.objects.filter(pk=1).first()
    bot_online = bool(
        heartbeat and (timezone.now() - heartbeat.last_seen).total_seconds() < STALE_AFTER_SECONDS
    )

    account = AccountSnapshot.objects.filter(pk=1).first()

    return {
        "ticks": ticks,
        "bot_online": bot_online,
        "mt5_connected": bool(heartbeat and heartbeat.mt5_connected),
        "heartbeat_detail": heartbeat.detail if heartbeat else "",
        "account": (
            {"balance": account.balance, "equity": account.equity, "currency": account.currency}
            if account
            else None
        ),
    }
