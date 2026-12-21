"""The interface every MT5 client (real or mock) implements (NFR-MNT-02).

Connection, read-only account/symbol/tick/position methods, candle history
and margin calculation exist so far (Foundation + market-data + risk-engine
phases). Order placement is added when the execution phase lands — nothing
in this codebase calls it before then, and even then only through the risk
engine (architecture section 2, FR-RISK intro).
"""

from abc import ABC, abstractmethod
from dataclasses import dataclass

TIMEFRAMES = ("M1", "M5", "M15", "H1", "H4")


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
