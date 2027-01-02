"""Simulated MT5 client so the whole app runs on the Mac (section 1.3)."""

import random
import time

from mt5.client import (
    RETCODE_DONE,
    RETCODE_INVALID_REQUEST,
    RETCODE_MESSAGES,
    TIMEFRAMES,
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

_MOCK_SYMBOLS = {
    "XAUUSDm": {
        "description": "Gold vs US Dollar",
        "digits": 2,
        "price": 2650.00,
        "spread_points": 30,
        "point": 0.01,
        "contract_size": 100.0,
        "tick_value": 1.0,
        "trade_stops_level": 50,
        "volume_min": 0.01,
        "volume_max": 50.0,
        "volume_step": 0.01,
    },
    "EURUSDm": {
        "description": "Euro vs US Dollar",
        "digits": 5,
        "price": 1.05000,
        "spread_points": 10,
        "point": 0.00001,
        "contract_size": 100000.0,
        "tick_value": 1.0,
        "trade_stops_level": 100,
        "volume_min": 0.01,
        "volume_max": 100.0,
        "volume_step": 0.01,
    },
    "USDJPYm": {
        "description": "US Dollar vs Japanese Yen",
        "digits": 3,  # 3 decimals, unlike the 5 of EURUSDm-style pairs
        "price": 150.000,
        "spread_points": 15,
        "point": 0.001,
        "contract_size": 100000.0,
        "tick_value": 1.0,
        "trade_stops_level": 100,
        "volume_min": 0.01,
        "volume_max": 100.0,
        "volume_step": 0.01,
    },
    "BTCUSDm": {
        "description": "Bitcoin vs US Dollar",
        "digits": 2,
        "price": 45000.00,
        "spread_points": 5000,  # wider in cash terms; still tiny relative to price
        "point": 0.01,
        "contract_size": 1.0,  # 1 lot = 1 BTC, unlike a forex 100,000-unit lot
        "tick_value": 1.0,
        "trade_stops_level": 500,
        "volume_min": 0.01,
        "volume_max": 10.0,
        "volume_step": 0.01,
    },
}

_TIMEFRAME_SECONDS = {"M1": 60, "M5": 300, "M15": 900, "H1": 3600, "H4": 14400, "D1": 86400}


class MockMT5Client(MT5Client):
    def __init__(self):
        self._connected = False
        self._login = None
        self._prices = {name: data["price"] for name, data in _MOCK_SYMBOLS.items()}
        self._positions: list[Position] = []
        self._pending_orders: list[PendingOrderInfo] = []
        self._next_ticket = 1
        self._force_next_order_retcode = None  # test hook for TEST-02 scenarios

    def force_next_order_result(self, retcode):
        """Test hook: makes the next order_send() call fail with this retcode
        instead of filling, so TEST-02 scenarios (rejection, no-money, a
        requote) don't have to rely on randomness.
        """
        self._force_next_order_retcode = retcode

    def open_position(self, symbol, direction, volume, open_price, sl=0.0, tp=0.0, profit=0.0, magic=0):
        """Test helper: seeds an already-open position directly, bypassing
        order_send() — used by tests that need a pre-existing position
        rather than exercising execution itself.
        """
        position = Position(
            ticket=self._next_ticket,
            symbol=symbol,
            direction=direction,
            volume=volume,
            open_price=open_price,
            sl=sl,
            tp=tp,
            profit=profit,
            magic=magic,
        )
        self._next_ticket += 1
        self._positions.append(position)
        return position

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
        balance = 33.0
        used_margin = sum(self.order_calc_margin(p.symbol, p.direction, p.volume, p.open_price) for p in self._positions)
        floating_pnl = sum(p.profit for p in self._positions)
        equity = balance + floating_pnl
        margin_free = equity - used_margin
        margin_level = (equity / used_margin * 100) if used_margin else 0.0
        return AccountInfo(
            login=self._login,
            balance=balance,
            equity=equity,
            currency="USD",
            leverage=500,
            is_demo=True,
            margin=used_margin,
            margin_free=margin_free,
            margin_level=margin_level,
        )

    def symbols_get(self):
        self._require_connected()
        return [self._symbol_info(name) for name in _MOCK_SYMBOLS]

    def symbol_select(self, symbol):
        self._require_connected()
        return symbol in _MOCK_SYMBOLS

    def _symbol_info(self, symbol):
        meta = _MOCK_SYMBOLS[symbol]
        return SymbolInfo(
            name=symbol,
            description=meta["description"],
            digits=meta["digits"],
            point=meta["point"],
            contract_size=meta["contract_size"],
            tick_value=meta["tick_value"],
            trade_stops_level=meta["trade_stops_level"],
            volume_min=meta["volume_min"],
            volume_max=meta["volume_max"],
            volume_step=meta["volume_step"],
        )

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

    def positions_get(self):
        self._require_connected()
        return list(self._positions)

    def order_calc_margin(self, symbol, direction, volume, price):
        self._require_connected()
        if symbol not in _MOCK_SYMBOLS:
            raise MT5ClientError(f"Symbol {symbol} is not available on this account.")
        meta = _MOCK_SYMBOLS[symbol]
        leverage = 500  # matches account_info(); no BrokerAccount model yet to vary this
        return (volume * meta["contract_size"] * price) / leverage

    def order_send(self, symbol, direction, volume, price, sl, tp, magic, comment):
        self._require_connected()
        if symbol not in _MOCK_SYMBOLS:
            return OrderResult(False, None, RETCODE_INVALID_REQUEST, RETCODE_MESSAGES[RETCODE_INVALID_REQUEST])

        if self._force_next_order_retcode is not None:
            retcode = self._force_next_order_retcode
            self._force_next_order_retcode = None
            return OrderResult(False, None, retcode, RETCODE_MESSAGES.get(retcode, "Order rejected."))

        position = Position(
            ticket=self._next_ticket, symbol=symbol, direction=direction, volume=volume,
            open_price=price, sl=sl, tp=tp, profit=0.0, magic=magic,
        )
        self._next_ticket += 1
        self._positions.append(position)
        return OrderResult(True, position.ticket, RETCODE_DONE, RETCODE_MESSAGES[RETCODE_DONE])

    def order_modify(self, ticket, sl=None, tp=None):
        self._require_connected()
        for position in self._positions:
            if position.ticket == ticket:
                if sl is not None:
                    position.sl = sl
                if tp is not None:
                    position.tp = tp
                return OrderResult(True, ticket, RETCODE_DONE, RETCODE_MESSAGES[RETCODE_DONE])
        return OrderResult(False, None, RETCODE_INVALID_REQUEST, "No open position with that ticket.")

    def close_position(self, ticket, volume=None):
        self._require_connected()
        for index, position in enumerate(self._positions):
            if position.ticket != ticket:
                continue
            close_volume = position.volume if volume is None else volume
            if close_volume >= position.volume - 1e-9:
                self._positions.pop(index)
            else:
                position.volume = round(position.volume - close_volume, 2)
            return OrderResult(True, ticket, RETCODE_DONE, RETCODE_MESSAGES[RETCODE_DONE])
        return OrderResult(False, None, RETCODE_INVALID_REQUEST, "No open position with that ticket.")

    def order_send_limit(self, symbol, direction, volume, price, sl, tp, expiration, magic, comment):
        self._require_connected()
        if symbol not in _MOCK_SYMBOLS:
            return OrderResult(False, None, RETCODE_INVALID_REQUEST, RETCODE_MESSAGES[RETCODE_INVALID_REQUEST])

        if self._force_next_order_retcode is not None:
            retcode = self._force_next_order_retcode
            self._force_next_order_retcode = None
            return OrderResult(False, None, retcode, RETCODE_MESSAGES.get(retcode, "Order rejected."))

        order = PendingOrderInfo(
            ticket=self._next_ticket, symbol=symbol, direction=direction, volume=volume,
            price=price, sl=sl, tp=tp, expiration=expiration, magic=magic,
        )
        self._next_ticket += 1
        self._pending_orders.append(order)
        return OrderResult(True, order.ticket, RETCODE_DONE, RETCODE_MESSAGES[RETCODE_DONE])

    def orders_get_pending(self):
        self._require_connected()
        return list(self._pending_orders)

    def order_cancel(self, ticket):
        self._require_connected()
        for index, order in enumerate(self._pending_orders):
            if order.ticket == ticket:
                self._pending_orders.pop(index)
                return OrderResult(True, ticket, RETCODE_DONE, RETCODE_MESSAGES[RETCODE_DONE])
        return OrderResult(False, None, RETCODE_INVALID_REQUEST, "No pending order with that ticket.")

    def simulate_pending_order_fill(self, ticket):
        """Test helper: moves a pending order into an open position, as
        if price had reached its limit price on the broker's side —
        there's no real price-crossing simulation here, just a
        deterministic way for a test to exercise "it filled" without
        relying on mock_client's own randomised tick walk to get there.
        """
        for index, order in enumerate(self._pending_orders):
            if order.ticket != ticket:
                continue
            self._pending_orders.pop(index)
            return self.open_position(
                symbol=order.symbol, direction=order.direction, volume=order.volume,
                open_price=order.price, sl=order.sl, tp=order.tp, magic=order.magic,
            )
        return None
