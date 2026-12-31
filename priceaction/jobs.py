"""run_bot's periodic price-action job. Only reads the cached CandleBar
rows and a live tick the caller already has, so it never talks to MT5.
"""

import logging

from django.utils import timezone

from core.models import Tick
from marketdata.models import CandleBar
from news.symbols import canonical_symbol
from priceaction.models import PriceActionSnapshot
from priceaction.summary import build_summary

logger = logging.getLogger(__name__)

CANDLES_READ = {"D1": 60, "H1": 250, "M15": 150, "M5": 150}


def _candles(symbol: str, timeframe: str):
    rows = list(CandleBar.objects.filter(symbol=symbol, timeframe=timeframe).order_by("-time")[: CANDLES_READ[timeframe]])
    rows.reverse()
    return rows


def refresh_price_action(symbols, *, now=None) -> int:
    """Recomputes and stores the summary for each symbol. A symbol with no
    candles or tick yet is skipped. Returns how many were written. Never
    raises for one bad symbol.
    """
    now = now or timezone.now()
    written = 0
    for symbol in symbols:
        try:
            tick = Tick.objects.filter(symbol=symbol).order_by("-created_at").first()
            d1 = _candles(symbol, "D1")
            if tick is None or not d1:
                continue
            summary = build_summary(
                symbol, canonical_symbol(symbol),
                d1=d1, h1=_candles(symbol, "H1"), m15=_candles(symbol, "M15"), m5=_candles(symbol, "M5"),
                now_ts=now.timestamp(), price=(tick.bid + tick.ask) / 2,
            )
            PriceActionSnapshot.objects.update_or_create(
                symbol=symbol, defaults={"computed_at": now, "summary": summary},
            )
            written += 1
        except Exception:
            logger.exception("Price-action refresh failed for %s", symbol)
    return written
