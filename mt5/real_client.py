"""Wraps the official MetaTrader5 package (Windows only, section 1.3).

Imported lazily inside each method so this module can exist in the codebase
without the MetaTrader5 package being installed on a non-Windows machine.
"""

from mt5.client import AccountInfo, Candle, MT5Client, MT5ClientError, SymbolInfo, Tick

_TIMEFRAME_ATTRS = {
    "M1": "TIMEFRAME_M1",
    "M5": "TIMEFRAME_M5",
    "M15": "TIMEFRAME_M15",
    "H1": "TIMEFRAME_H1",
    "H4": "TIMEFRAME_H4",
}


def _plain_error(mt5_error) -> str:
    return f"MT5 error {mt5_error[0]}: {mt5_error[1]}"


class RealMT5Client(MT5Client):
    def __init__(self):
        self._mt5 = None

    def connect(self, login, password, server, terminal_path=None):
        import MetaTrader5 as mt5  # noqa: N813

        self._mt5 = mt5
        kwargs = {"login": login, "password": password, "server": server}
        ok = mt5.initialize(terminal_path, **kwargs) if terminal_path else mt5.initialize(**kwargs)
        if not ok:
            raise MT5ClientError(_plain_error(mt5.last_error()))

    def disconnect(self):
        if self._mt5:
            self._mt5.shutdown()

    def is_connected(self):
        return self._mt5 is not None and self._mt5.terminal_info() is not None

    def account_info(self):
        info = self._mt5.account_info()
        if info is None:
            raise MT5ClientError(_plain_error(self._mt5.last_error()))
        return AccountInfo(
            login=info.login,
            balance=info.balance,
            equity=info.equity,
            currency=info.currency,
            leverage=info.leverage,
            is_demo=info.trade_mode == 0,
        )

    def symbols_get(self):
        symbols = self._mt5.symbols_get()
        if symbols is None:
            raise MT5ClientError(_plain_error(self._mt5.last_error()))
        return [SymbolInfo(name=s.name, description=s.description, digits=s.digits) for s in symbols]

    def symbol_info_tick(self, symbol):
        tick = self._mt5.symbol_info_tick(symbol)
        if tick is None:
            raise MT5ClientError(f"Symbol {symbol} is not available on this account.")
        return Tick(symbol=symbol, bid=tick.bid, ask=tick.ask, time=tick.time)

    def copy_rates(self, symbol, timeframe, count):
        tf = getattr(self._mt5, _TIMEFRAME_ATTRS[timeframe])
        rates = self._mt5.copy_rates_from_pos(symbol, tf, 0, count)
        if rates is None:
            raise MT5ClientError(_plain_error(self._mt5.last_error()))
        return [
            Candle(time=r["time"], open=r["open"], high=r["high"], low=r["low"], close=r["close"], volume=r["tick_volume"])
            for r in rates
        ]
