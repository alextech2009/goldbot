"""The wire protocol spoken between the Python bridge server and the MQL5
EA (MAC-01a condition 2): message shapes, every command the official
MetaTrader5 package exposes, and the full TRADE_RETCODE_* table.

Pure stdlib, no Django, no app imports (MAC-01a condition 1) — this module
has to be understandable and portable on its own. One newline-delimited
JSON object per line, in both directions:

    {"type": "request",   "id": "...", "command": "...", "params": {...}, "ts": 1700000000.0}
    {"type": "response",  "id": "...", "command": "...", "ok": true, "result": {...}, "error": null, "ts": 1700000000.1}
    {"type": "heartbeat", "ts": 1700000000.0, "account": {...}}

`id` is a client-generated opaque string (the Python side's request id);
the EA must echo it back unchanged on the matching response so the caller
can correlate request/response pairs and reject late or duplicate ones.
"""

import json
import time
import uuid
from dataclasses import dataclass, field
from enum import Enum

# MAC-04: a request older than this when the EA goes to execute it is
# refused as stale rather than acted on; a response to a request id the
# caller has already given up on (or already received once) is dropped.
MAX_MESSAGE_AGE_SECONDS = 10.0

# MAC-04/EA safety net: how often the EA pushes a heartbeat, and how long
# of silence means "bridge disconnected" for BridgeServer.is_connected().
HEARTBEAT_INTERVAL_SECONDS = 1.0
HEARTBEAT_TIMEOUT_SECONDS = 5.0


class MessageType(str, Enum):
    REQUEST = "request"
    RESPONSE = "response"
    HEARTBEAT = "heartbeat"
    HELLO = "hello"  # first message from the EA: token + account/terminal identity


class Command(str, Enum):
    """One entry per official MetaTrader5 function/function-family this
    bridge covers (condition 2) — see README.md's parity table for the
    official-function-to-command mapping and each one's build status.
    """

    ACCOUNT_INFO = "account_info"
    TERMINAL_INFO = "terminal_info"

    SYMBOLS_GET = "symbols_get"
    SYMBOL_INFO = "symbol_info"
    SYMBOL_INFO_TICK = "symbol_info_tick"

    COPY_RATES = "copy_rates"
    COPY_TICKS = "copy_ticks"

    POSITIONS_GET = "positions_get"
    ORDERS_GET = "orders_get"
    HISTORY_ORDERS_GET = "history_orders_get"
    HISTORY_DEALS_GET = "history_deals_get"

    ORDER_CALC_MARGIN = "order_calc_margin"
    ORDER_CALC_PROFIT = "order_calc_profit"
    ORDER_CHECK = "order_check"

    ORDER_SEND = "order_send"
    ORDER_MODIFY = "order_modify"
    POSITION_CLOSE = "position_close"
    # Message-1 item 6 ("limit orders") — not an official MetaTrader5
    # function name itself (that's mt5.order_send with a TRADE_ACTION_
    # PENDING/TRADE_ACTION_REMOVE request), but its own bridge command
    # since placing/cancelling a pending order needs different EA-side
    # validation (BuyLimit/SellLimit/OrderDelete) than order_send/
    # order_modify/position_close already do.
    ORDER_SEND_PENDING = "order_send_pending"
    ORDER_CANCEL = "order_cancel"


# The full official TRADE_RETCODE_* table (condition 2: "full retcodes"),
# kept numeric so a response's retcode passes straight through to
# mt5.client.OrderResult without translation. mt5/client.py defines its own
# RETCODE_MESSAGES subset for the app's everyday use; this is the complete
# list for the bridge layer and for a future mt5compat wrapper.
RETCODES = {
    10004: "REQUOTE",
    10006: "REJECT",
    10007: "CANCEL",
    10008: "PLACED",
    10009: "DONE",
    10010: "DONE_PARTIAL",
    10011: "ERROR",
    10012: "TIMEOUT",
    10013: "INVALID",
    10014: "INVALID_VOLUME",
    10015: "INVALID_PRICE",
    10016: "INVALID_STOPS",
    10017: "TRADE_DISABLED",
    10018: "MARKET_CLOSED",
    10019: "NO_MONEY",
    10020: "PRICE_CHANGED",
    10021: "PRICE_OFF",
    10022: "INVALID_EXPIRATION",
    10023: "ORDER_CHANGED",
    10024: "TOO_MANY_REQUESTS",
    10025: "NO_CHANGES",
    10026: "SERVER_DISABLES_AT",
    10027: "CLIENT_DISABLES_AT",
    10028: "LOCKED",
    10029: "FROZEN",
    10030: "INVALID_FILL",
    10031: "CONNECTION",
    10032: "ONLY_REAL",
    10033: "LIMIT_ORDERS",
    10034: "LIMIT_VOLUME",
    10035: "INVALID_ORDER",
    10036: "POSITION_CLOSED",
    10038: "INVALID_CLOSE_VOLUME",
    10039: "CLOSE_ORDER_EXIST",
    10040: "LIMIT_POSITIONS",
    10041: "REJECT_CANCEL",
    10042: "LONG_ONLY",
    10043: "SHORT_ONLY",
    10044: "CLOSE_ONLY",
    10045: "FIFO_CLOSE",
    10046: "HEDGE_PROHIBITED",
}

# Bridge-local retcodes (not official MT5 codes — never collide with the
# 10000+ range above) for failures the EA detects before ever calling a
# trade function: its own safety net (MAC-05), independent of the app's
# risk engine.
RETCODE_BAD_TOKEN = -1
RETCODE_STALE_REQUEST = -2
RETCODE_NO_SL = -3
RETCODE_VOLUME_OVER_CAP = -4
RETCODE_UNKNOWN_COMMAND = -5
RETCODE_SYMBOL_NOT_FOUND = -6

BRIDGE_RETCODE_MESSAGES = {
    RETCODE_BAD_TOKEN: "The EA rejected this request: wrong bridge token.",
    RETCODE_STALE_REQUEST: "The EA dropped this request: it was older than 10 seconds.",
    RETCODE_NO_SL: "The EA refused this order: no stop loss was attached.",
    RETCODE_VOLUME_OVER_CAP: "The EA refused this order: volume is above its configured maximum.",
    RETCODE_UNKNOWN_COMMAND: "The EA does not recognise this command.",
    RETCODE_SYMBOL_NOT_FOUND: "The broker does not offer this symbol — check the spelling/suffix in Market Watch.",
}


def new_message_id() -> str:
    return uuid.uuid4().hex


@dataclass
class Request:
    command: Command | str
    params: dict = field(default_factory=dict)
    id: str = field(default_factory=new_message_id)
    ts: float = field(default_factory=time.time)
    token: str | None = None  # MAC-05: the EA checks this on every request, not just the hello

    def to_dict(self) -> dict:
        return {
            "type": MessageType.REQUEST.value,
            "id": self.id,
            "command": self.command.value if isinstance(self.command, Command) else self.command,
            "params": self.params,
            "ts": self.ts,
            "token": self.token,
        }

    def is_stale(self, now: float | None = None) -> bool:
        return (now if now is not None else time.time()) - self.ts > MAX_MESSAGE_AGE_SECONDS


@dataclass
class Response:
    id: str
    command: str
    ok: bool
    result: dict | None = None
    error: str | None = None
    retcode: int | None = None
    ts: float = field(default_factory=time.time)

    def to_dict(self) -> dict:
        return {
            "type": MessageType.RESPONSE.value,
            "id": self.id,
            "command": self.command,
            "ok": self.ok,
            "result": self.result,
            "error": self.error,
            "retcode": self.retcode,
            "ts": self.ts,
        }


@dataclass
class Heartbeat:
    account_login: int | None = None
    account_balance: float | None = None
    transport: str | None = None  # the EA's own report of which channel it's using ("socket"/"file")
    ts: float = field(default_factory=time.time)

    def to_dict(self) -> dict:
        return {
            "type": MessageType.HEARTBEAT.value,
            "ts": self.ts,
            "account": {"login": self.account_login, "balance": self.account_balance},
            "transport": self.transport,
        }


@dataclass
class Hello:
    token: str
    account_login: int | None = None
    terminal_build: int | None = None
    ts: float = field(default_factory=time.time)

    def to_dict(self) -> dict:
        return {
            "type": MessageType.HELLO.value,
            "token": self.token,
            "account_login": self.account_login,
            "terminal_build": self.terminal_build,
            "ts": self.ts,
        }


class ProtocolError(Exception):
    """A line could not be parsed as a known message type."""


def encode_line(message) -> str:
    """`message` is a Request/Response/Heartbeat/Hello, or a plain dict."""
    payload = message.to_dict() if hasattr(message, "to_dict") else message
    return json.dumps(payload, separators=(",", ":"))


def decode_line(line: str) -> dict:
    line = line.strip()
    if not line:
        raise ProtocolError("empty line")
    try:
        payload = json.loads(line)
    except json.JSONDecodeError as exc:
        raise ProtocolError(f"not valid JSON: {exc}") from exc
    if not isinstance(payload, dict) or "type" not in payload:
        raise ProtocolError("missing 'type' field")
    return payload
