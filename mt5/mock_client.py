"""Simulated MT5 client so the whole app runs on the Mac (section 1.3)."""

import random
import time

from mt5.client import TIMEFRAMES, AccountInfo, Candle, MT5Client, MT5ClientError, SymbolInfo, Tick

_MOCK_SYMBOLS = {
    "XAUUSDm": {"description": "Gold vs US Dollar", "digits": 2, "price": 2650.00, "spread_points": 30},
    "EURUSDm": {"description": "Euro vs US Dollar", "digits": 5, "price": 1.05000, "spread_points": 10},
}

_TIMEFRAME_SECONDS = {"M1": 60, "M5": 300, "M15": 900, "H1": 3600, "H4": 14400}


class MockMT5Client(MT5Client):
    def __init__(self):
        self._connected = False
        self._login = None
        self._prices = {name: data["price"] for name, data in _MOCK_SYMBOLS.items()}

    def connect(self, login, password, server, terminal_path=None):
        if not password:
            raise MT5ClientError("Wrong password. Check the password saved for this account.")
        self._connected = True
        self._login = login

    def disconnect(self):
        self._connected = False

    def is_connected(self):
        return self._connected

    def _require_connected(self):
        if not self._connected:
            raise MT5ClientError("Not connected to MT5. Connect an account first.")

    def account_info(self):
        self._require_connected()
        return AccountInfo(
            login=self._login,
            balance=33.0,
            equity=33.0,
            currency="USD",
            leverage=500,
            is_demo=True,
        )

    def symbols_get(self):
        self._require_connected()
        return [
            SymbolInfo(name=name, description=data["description"], digits=data["digits"])
            for name, data in _MOCK_SYMBOLS.items()
        ]

    def symbol_info_tick(self, symbol):
        self._require_connected()
        if symbol not in _MOCK_SYMBOLS:
            raise MT5ClientError(f"Symbol {symbol} is not available on this account.")
        meta = _MOCK_SYMBOLS[symbol]
        step = meta["price"] * 0.00005
        self._prices[symbol] += random.uniform(-step, step)
        bid = round(self._prices[symbol], meta["digits"])
        spread = meta["spread_points"] * (10 ** -meta["digits"])
        ask = round(bid + spread, meta["digits"])
        return Tick(symbol=symbol, bid=bid, ask=ask, time=time.time())

    def copy_rates(self, symbol, timeframe, count):
        self._require_connected()
        if symbol not in _MOCK_SYMBOLS:
            raise MT5ClientError(f"Symbol {symbol} is not available on this account.")
        if timeframe not in TIMEFRAMES:
            raise MT5ClientError(f"Unknown timeframe {timeframe}.")

        meta = _MOCK_SYMBOLS[symbol]
        seconds = _TIMEFRAME_SECONDS[timeframe]
        digits = meta["digits"]
        step = meta["price"] * 0.0004

        closes = [self._prices[symbol]]
        for _ in range(count - 1):
            closes.append(closes[-1] + random.uniform(-step, step))
        closes.reverse()  # oldest first now, closes[-1] anchored to the live price

        bar_start = int(time.time() // seconds) * seconds
        candles = []
        prev_close = closes[0] + random.uniform(-step, step)
        for i, close in enumerate(closes):
            open_ = prev_close
            high = max(open_, close) + random.uniform(0, step * 0.6)
            low = min(open_, close) - random.uniform(0, step * 0.6)
            candles.append(
                Candle(
                    time=bar_start - (count - 1 - i) * seconds,
                    open=round(open_, digits),
                    high=round(high, digits),
                    low=round(low, digits),
                    close=round(close, digits),
                    volume=random.randint(10, 200),
                )
            )
            prev_close = close
        return candles
