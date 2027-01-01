"""Maps a broker-suffixed MT5 symbol (e.g. "XAUUSDm") to the canonical
symbol class the spec talks about for news/AI purposes ("gold" / "EUR/USD"),
since news analysis and scoring are per symbol *class*, not per broker.
"""

CANONICAL_SYMBOLS = ["XAUUSD", "EURUSD", "USDJPY", "BTCUSD"]


def canonical_symbol(broker_symbol: str) -> str | None:
    upper = broker_symbol.upper()
    for canonical in CANONICAL_SYMBOLS:
        if upper.startswith(canonical):
            return canonical
    return None
