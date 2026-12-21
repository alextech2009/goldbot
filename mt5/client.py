"""The interface every MT5 client (real or mock) implements (NFR-MNT-02).

Only connection and read-only account/symbol/tick methods exist so far
(Foundation + market-data phases). Order placement, positions and candle
history are added to this interface when the phases that need them land.
"""

from abc import ABC, abstractmethod
from dataclasses import dataclass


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
