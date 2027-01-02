"""The interface every MT5 client (real or mock) implements (NFR-MNT-02).

This is also the addon spec's "one BrokerAdapter interface" (MAC-01) —
already satisfied by this ABC rather than a separate class under a new
name, since every backend (real, mock, and eabridge_client.py's
EABridgeClient) implements it identically and nothing outside this app
calls MetaTrader5 (or the EA bridge) directly. mt5/tests/test_contract.py
runs the same behavioral suite against every concrete implementation.

Connection, read-only account/symbol/tick/position methods, candle history,
margin calculation and order placement/modification/closing all live here.
Nothing outside the execution app calls order_send/order_modify/
close_position, and even execution only calls them after the risk engine
has approved the trade (architecture section 2, FR-RISK intro).
"""

from abc import ABC, abstractmethod
from dataclasses import dataclass

TIMEFRAMES = ("M1", "M5", "M15", "H1", "H4", "D1")  # D1 feeds the PA day layer (PA-01)

# A subset of MT5's own TRADE_RETCODE_* values (FR-EXEC-02), kept numeric so
# the mock and real clients return the exact same codes the rest of the app
# handles identically either way.
RETCODE_DONE = 10009
RETCODE_REQUOTE = 10004
RETCODE_REJECT = 10006
RETCODE_INVALID_VOLUME = 10014
RETCODE_INVALID_STOPS = 10016
RETCODE_MARKET_CLOSED = 10018
RETCODE_NO_MONEY = 10019
RETCODE_PRICE_CHANGED = 10020
RETCODE_CONNECTION = 10031
RETCODE_INVALID_REQUEST = 10013

RETCODE_MESSAGES = {
    RETCODE_DONE: "Order filled.",
    RETCODE_REQUOTE: "Price moved before the order could be filled (requote).",
    RETCODE_REJECT: "The broker rejected the order.",
    RETCODE_INVALID_VOLUME: "The requested lot size is invalid for this symbol.",
    RETCODE_INVALID_STOPS: "The stop loss or take profit is invalid for this symbol.",
    RETCODE_MARKET_CLOSED: "The market is closed for this symbol.",
    RETCODE_NO_MONEY: "Not enough free margin for this trade.",
    RETCODE_PRICE_CHANGED: "Price changed before the order could be filled.",
    RETCODE_CONNECTION: "Lost connection to the trade server.",
    RETCODE_INVALID_REQUEST: "The order request was invalid.",
}


@dataclass
class AccountInfo:
    login: int
    balance: float
    equity: float
    currency: str
    leverage: int
    is_demo: bool
    margin: float = 0.0
    margin_free: float = 0.0
    margin_level: float = 0.0  # percent; 0 means "no open positions"


@dataclass
class SymbolInfo:
    name: str
    description: str
    digits: int
    point: float = 0.01
    contract_size: float = 100.0
    tick_value: float = 1.0  # account-currency value of one point move, one lot
    trade_stops_level: int = 0  # points; broker's minimum SL/TP distance
    volume_min: float = 0.01
    volume_max: float = 100.0
    volume_step: float = 0.01


@dataclass
class Position:
    ticket: int
    symbol: str
    direction: str  # "buy" or "sell"
    volume: float
    open_price: float
    sl: float
    tp: float
    profit: float
    magic: int = 0  # identifies which EA/instance opened it (FR-EXEC-02/06)


@dataclass
class Tick:
    symbol: str
    bid: float
    ask: float
    time: float


@dataclass
class Candle:
    time: float
    open: float
    high: float
    low: float
    close: float
    volume: int


@dataclass
class OrderResult:
    success: bool
    ticket: int | None
    retcode: int
    message: str  # plain English, from RETCODE_MESSAGES (FR-EXEC-02)


@dataclass
class PendingOrderInfo:
    """message-1 item 6 ("limit orders"): a BUY_LIMIT/SELL_LIMIT sitting
    on the broker's book, not yet filled — `price` is the limit price,
    not an open price. `expiration` is a Unix timestamp (epoch seconds),
    0 meaning "the broker reports none" (shouldn't happen for an order
    this app placed — every one of ours sets ORDER_TIME_SPECIFIED).
    """

    ticket: int
    symbol: str
    direction: str  # "buy" or "sell"
    volume: float
    price: float
    sl: float
    tp: float
    expiration: float = 0.0
    magic: int = 0


class MT5ClientError(Exception):
    """Raised for connection and request failures, with a plain message."""


class MT5Client(ABC):
    @abstractmethod
    def connect(self, login: int, password: str, server: str, terminal_path: str | None = None) -> None:
        """Connects to the terminal. Raises MT5ClientError with a plain-English reason on failure."""

    @abstractmethod
    def disconnect(self) -> None:
        ...

    @abstractmethod
    def is_connected(self) -> bool:
        ...

    @abstractmethod
    def account_info(self) -> AccountInfo:
        ...

    @abstractmethod
    def symbols_get(self) -> list[SymbolInfo]:
        ...

    @abstractmethod
    def symbol_select(self, symbol: str) -> bool:
        """Adds `symbol` to Market Watch so the rest of this interface
        (symbols_get, symbol_info_tick, order_send, ...) can see it.
        Returns whether the broker actually offers the symbol. Needed
        before a brand-new symbol (e.g. USDJPY/BTCUSD) can be traded at
        all, since nothing here auto-discovers a symbol that isn't
        already in Market Watch.
        """

    @abstractmethod
    def symbol_info_tick(self, symbol: str) -> Tick:
        ...

    @abstractmethod
    def copy_rates(self, symbol: str, timeframe: str, count: int) -> list[Candle]:
        """Returns up to `count` most recent closed candles, oldest first.

        `timeframe` is one of TIMEFRAMES.
        """

    @abstractmethod
    def positions_get(self) -> list[Position]:
        """Returns every position currently open on the account."""

    @abstractmethod
    def order_calc_margin(self, symbol: str, direction: str, volume: float, price: float) -> float:
        """Returns the margin (in account currency) a trade of this size would require."""

    @abstractmethod
    def order_send(
        self, symbol: str, direction: str, volume: float, price: float,
        sl: float, tp: float, magic: int, comment: str,
    ) -> OrderResult:
        """Opens a new position. SL/TP are sent with the order itself (FR-EXEC-02)."""

    @abstractmethod
    def order_modify(self, ticket: int, sl: float | None = None, tp: float | None = None) -> OrderResult:
        """Changes the SL and/or TP of an open position."""

    @abstractmethod
    def close_position(self, ticket: int, volume: float | None = None) -> OrderResult:
        """Closes a position fully, or partially when `volume` is less than its full size."""

    @abstractmethod
    def order_send_limit(
        self, symbol: str, direction: str, volume: float, price: float,
        sl: float, tp: float, expiration: float, magic: int, comment: str,
    ) -> OrderResult:
        """Places a pending BUY_LIMIT/SELL_LIMIT order — fills only if
        price reaches `price`. `expiration` (Unix timestamp) is sent
        with the order itself (ORDER_TIME_SPECIFIED) so the broker
        cancels it on its own even if this app is offline; 0 means no
        broker-side expiry at all, which this app never actually sends.
        """

    @abstractmethod
    def orders_get_pending(self) -> list[PendingOrderInfo]:
        """Returns every pending order currently on the broker's book."""

    @abstractmethod
    def order_cancel(self, ticket: int) -> OrderResult:
        """Cancels a pending order that hasn't filled yet."""
