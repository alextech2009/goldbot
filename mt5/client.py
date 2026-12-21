"""The interface every MT5 client (real or mock) implements (NFR-MNT-02).

Only connection, read-only account/symbol/tick methods and candle history
exist so far (Foundation + market-data phases). Order placement and
positions are added to this interface when the execution phase lands.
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


@dataclass
class SymbolInfo:
    name: str
    description: str
    digits: int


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
