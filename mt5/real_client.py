"""Wraps the official MetaTrader5 package (Windows only, section 1.3).

Imported lazily inside each method so this module can exist in the codebase
without the MetaTrader5 package being installed on a non-Windows machine.
"""

from mt5.client import (
    RETCODE_MESSAGES,
    AccountInfo,
    Candle,
    MT5Client,
    MT5ClientError,
    OrderResult,
    PendingOrderInfo,
    Position,
    SymbolInfo,
    Tick,
)

_DIRECTION_BY_POSITION_TYPE = {0: "buy", 1: "sell"}

_TIMEFRAME_ATTRS = {
    "M1": "TIMEFRAME_M1",
    "M5": "TIMEFRAME_M5",
    "M15": "TIMEFRAME_M15",
    "H1": "TIMEFRAME_H1",
    "H4": "TIMEFRAME_H4",
    "D1": "TIMEFRAME_D1",
}


def _plain_error(mt5_error) -> str:
    return f"MT5 error {mt5_error[0]}: {mt5_error[1]}"


class RealMT5Client(MT5Client):
    def __init__(self):
        self._mt5 = None

    def connect(self, login, password, server, terminal_path=None):
        import MetaTrader5 as mt5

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
            margin=info.margin,
            margin_free=info.margin_free,
            margin_level=info.margin_level,
        )

    def symbols_get(self):
        symbols = self._mt5.symbols_get()
        if symbols is None:
            raise MT5ClientError(_plain_error(self._mt5.last_error()))
        return [
            SymbolInfo(
                name=s.name,
                description=s.description,
                digits=s.digits,
                point=s.point,
                contract_size=s.trade_contract_size,
                tick_value=s.trade_tick_value,
                trade_stops_level=s.trade_stops_level,
                volume_min=s.volume_min,
                volume_max=s.volume_max,
                volume_step=s.volume_step,
            )
            for s in symbols
        ]

    def symbol_select(self, symbol):
        return bool(self._mt5.symbol_select(symbol, True))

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

    def positions_get(self):
        positions = self._mt5.positions_get()
        if positions is None:
            raise MT5ClientError(_plain_error(self._mt5.last_error()))
        return [
            Position(
                ticket=p.ticket,
                symbol=p.symbol,
                direction=_DIRECTION_BY_POSITION_TYPE.get(p.type, "buy"),
                volume=p.volume,
                open_price=p.price_open,
                sl=p.sl,
                tp=p.tp,
                profit=p.profit,
                magic=p.magic,
            )
            for p in positions
        ]

    def order_calc_margin(self, symbol, direction, volume, price):
        order_type = self._mt5.ORDER_TYPE_BUY if direction == "buy" else self._mt5.ORDER_TYPE_SELL
        margin = self._mt5.order_calc_margin(order_type, symbol, volume, price)
        if margin is None:
            raise MT5ClientError(_plain_error(self._mt5.last_error()))
        return margin

    def _order_result(self, result) -> OrderResult:
        if result is None:
            return OrderResult(False, None, 0, _plain_error(self._mt5.last_error()))
        success = result.retcode == self._mt5.TRADE_RETCODE_DONE
        message = RETCODE_MESSAGES.get(result.retcode, result.comment or "Order was not filled.")
        return OrderResult(success=success, ticket=result.order if success else None, retcode=result.retcode, message=message)

    def order_send(self, symbol, direction, volume, price, sl, tp, magic, comment):
        order_type = self._mt5.ORDER_TYPE_BUY if direction == "buy" else self._mt5.ORDER_TYPE_SELL
        request = {
            "action": self._mt5.TRADE_ACTION_DEAL,
            "symbol": symbol,
            "volume": volume,
            "type": order_type,
            "price": price,
            "sl": sl,
            "tp": tp,
            "deviation": 20,
            "magic": magic,
            "comment": comment,
            "type_time": self._mt5.ORDER_TIME_GTC,
            "type_filling": self._mt5.ORDER_FILLING_IOC,
        }
        return self._order_result(self._mt5.order_send(request))

    def order_send_limit(self, symbol, direction, volume, price, sl, tp, expiration, magic, comment):
        order_type = self._mt5.ORDER_TYPE_BUY_LIMIT if direction == "buy" else self._mt5.ORDER_TYPE_SELL_LIMIT
        request = {
            "action": self._mt5.TRADE_ACTION_PENDING,
            "symbol": symbol,
            "volume": volume,
            "type": order_type,
            "price": price,
            "sl": sl,
            "tp": tp,
            "magic": magic,
            "comment": comment,
            "type_time": self._mt5.ORDER_TIME_SPECIFIED,
            "expiration": int(expiration),
            "type_filling": self._mt5.ORDER_FILLING_RETURN,
        }
        return self._order_result(self._mt5.order_send(request))

    def orders_get_pending(self):
        orders = self._mt5.orders_get()
        if orders is None:
            return []
        return [
            PendingOrderInfo(
                ticket=o.ticket, symbol=o.symbol,
                direction="sell" if o.type == self._mt5.ORDER_TYPE_SELL_LIMIT else "buy",
                volume=o.volume_current, price=o.price_open, sl=o.sl, tp=o.tp,
                expiration=o.time_expiration, magic=o.magic,
            )
            for o in orders
        ]

    def order_cancel(self, ticket):
        request = {"action": self._mt5.TRADE_ACTION_REMOVE, "order": ticket}
        return self._order_result(self._mt5.order_send(request))

    def order_modify(self, ticket, sl=None, tp=None):
        positions = self._mt5.positions_get(ticket=ticket)
        if not positions:
            raise MT5ClientError(f"No open position with ticket {ticket}.")
        position = positions[0]
        request = {
            "action": self._mt5.TRADE_ACTION_SLTP,
            "position": ticket,
            "symbol": position.symbol,
            "sl": sl if sl is not None else position.sl,
            "tp": tp if tp is not None else position.tp,
        }
        return self._order_result(self._mt5.order_send(request))

    def close_position(self, ticket, volume=None):
        positions = self._mt5.positions_get(ticket=ticket)
        if not positions:
            raise MT5ClientError(f"No open position with ticket {ticket}.")
        position = positions[0]
        close_volume = position.volume if volume is None else volume
        opposite_type = (
            self._mt5.ORDER_TYPE_SELL if position.type == self._mt5.ORDER_TYPE_BUY else self._mt5.ORDER_TYPE_BUY
        )
        tick = self._mt5.symbol_info_tick(position.symbol)
        price = tick.bid if opposite_type == self._mt5.ORDER_TYPE_SELL else tick.ask
        request = {
            "action": self._mt5.TRADE_ACTION_DEAL,
            "symbol": position.symbol,
            "volume": close_volume,
            "type": opposite_type,
            "position": ticket,
            "price": price,
            "deviation": 20,
            "magic": position.magic,
            "comment": "close",
            "type_time": self._mt5.ORDER_TIME_GTC,
            "type_filling": self._mt5.ORDER_FILLING_IOC,
        }
        return self._order_result(self._mt5.order_send(request))
