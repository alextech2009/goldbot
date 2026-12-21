"""The bot engine's market-data work (FR-DATA-01, FR-DATA-02).

Split into small, independently testable functions called by the run_bot
management command's loop and (for reading) by the WebSocket consumer.
Every write here is the ONLY path to MT5 data for the rest of the app
(architecture section 2): the web process never calls an MT5Client itself.
"""

from django.utils import timezone

from core.models import AccountSnapshot, BotHeartbeat, Tick
from core.settings_store import get_setting
from marketdata.models import CandleBar
from mt5.client import TIMEFRAMES

STALE_AFTER_SECONDS = 10


def stream_ticks(client, symbols):
    for symbol in symbols:
        tick = client.symbol_info_tick(symbol)
        Tick.objects.create(symbol=symbol, bid=tick.bid, ask=tick.ask)


def update_account_snapshot(client):
    account = client.account_info()
    existing_peak = AccountSnapshot.objects.filter(pk=1).values_list("peak_equity", flat=True).first() or 0.0
    AccountSnapshot.objects.update_or_create(
        pk=1,
        defaults={
            "balance": account.balance,
            "equity": account.equity,
            "currency": account.currency,
            "peak_equity": max(existing_peak, account.equity),
        },
    )


def refresh_candles(client, symbols, timeframes=TIMEFRAMES, count=300):
    for symbol in symbols:
        for timeframe in timeframes:
            bars = client.copy_rates(symbol, timeframe, count)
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
        "account": (
            {"balance": account.balance, "equity": account.equity, "currency": account.currency}
            if account
            else None
        ),
    }
