"""Implements MT5Client on top of mt5/eabridge/ (MAC-01/MAC-01a): the
backend `mt5/factory.py` picks on Mac once `mt5_adapter` is `"eabridge"`
or (once this file exists) `"auto"` on a non-Windows machine.

This is the one file allowed to bridge the self-contained mt5/eabridge/
package into the rest of the app — it reads/persists the port and the
auto-generated bridge token (MAC-06), and translates between the
bridge's plain dicts and this app's MT5Client dataclasses.
"""

import logging
import secrets
import stat
import time

from core.paths import get_data_dir
from core.settings_store import get_setting
from mt5.client import (
    RETCODE_MESSAGES,
    AccountInfo,
    Candle,
    MT5Client,
    MT5ClientError,
    OrderResult,
    Position,
    SymbolInfo,
    Tick,
)
from mt5.eabridge.protocol import BRIDGE_RETCODE_MESSAGES
from mt5.eabridge.server import BridgeError, BridgeNotConnectedError, BridgeServer, BridgeTimeoutError
from mt5.eabridge.transport_socket import SocketTransport

logger = logging.getLogger(__name__)

CONNECT_TIMEOUT_SECONDS = 20.0
ALL_RETCODE_MESSAGES = {**BRIDGE_RETCODE_MESSAGES, **RETCODE_MESSAGES}


def get_or_create_bridge_token() -> str:
    """MAC-06: auto-generated, never user-typed — the setup wizard shows
    it so the user can paste it into the EA's Token input. Same
    persist-to-a-restricted-file pattern as core/secret_key.py.
    """
    path = get_data_dir() / "secret" / "eabridge_token.key"
    path.parent.mkdir(parents=True, exist_ok=True)
    if path.exists():
        return path.read_text().strip()
    token = secrets.token_hex(16)
    path.write_text(token)
    path.chmod(stat.S_IRUSR | stat.S_IWUSR)
    return token


class EABridgeClient(MT5Client):
    def __init__(self, connect_timeout_seconds: float = CONNECT_TIMEOUT_SECONDS):
        self._server: BridgeServer | None = None
        self._connect_timeout_seconds = connect_timeout_seconds

    def connect(self, login, password, server, terminal_path=None):
        port = get_setting("mt5_eabridge_port")
        token = get_or_create_bridge_token()
        transport = SocketTransport(host="127.0.0.1", port=port)
        self._server = BridgeServer(transport, token=token)
        self._server.start()

        deadline = time.monotonic() + self._connect_timeout_seconds
        while time.monotonic() < deadline:
            if self._server.is_connected():
                return
            time.sleep(0.2)

        self._server.stop()
        self._server = None
        raise MT5ClientError(
            f"No EA connected to the bridge on port {port} within {self._connect_timeout_seconds:.0f}s. "
            "Make sure GoldBotBridge.mq5 is attached to a chart with Algo Trading enabled."
        )

    def disconnect(self):
        if self._server is not None:
            self._server.stop()
            self._server = None

    def is_connected(self):
        return self._server is not None and self._server.is_connected()

    def _require_server(self) -> BridgeServer:
        if self._server is None:
            raise MT5ClientError("Not connected to the EA bridge.")
        return self._server

    def _call(self, command, params=None, timeout=5.0) -> dict:
        try:
            return self._require_server().call(command, params, timeout)
        except (BridgeTimeoutError, BridgeNotConnectedError, BridgeError) as exc:
            raise MT5ClientError(str(exc)) from exc

    def account_info(self):
        info = self._call("account_info")
        return AccountInfo(
            login=info["login"], balance=info["balance"], equity=info["equity"],
            currency=info["currency"], leverage=info["leverage"], is_demo=info["is_demo"],
            margin=info.get("margin", 0.0), margin_free=info.get("margin_free", 0.0),
            margin_level=info.get("margin_level", 0.0),
        )

    def symbols_get(self):
        return [self._symbol_info_from_dict(s) for s in self._call("symbols_get")]

    @staticmethod
    def _symbol_info_from_dict(s: dict) -> SymbolInfo:
        return SymbolInfo(
            name=s["name"], description=s.get("description", ""), digits=s["digits"],
            point=s.get("point", 0.01), contract_size=s.get("contract_size", 100.0),
            tick_value=s.get("tick_value", 1.0), trade_stops_level=s.get("trade_stops_level", 0),
            volume_min=s.get("volume_min", 0.01), volume_max=s.get("volume_max", 100.0),
            volume_step=s.get("volume_step", 0.01),
        )

    def symbol_info_tick(self, symbol):
        tick = self._call("symbol_info_tick", {"symbol": symbol})
        return Tick(symbol=tick["symbol"], bid=tick["bid"], ask=tick["ask"], time=tick["time"])

    def copy_rates(self, symbol, timeframe, count):
        rows = self._call("copy_rates", {"symbol": symbol, "timeframe": timeframe, "count": count})
        candles = [
            Candle(time=r["time"], open=r["open"], high=r["high"], low=r["low"], close=r["close"], volume=r["volume"])
            for r in rows
        ]
        return sorted(candles, key=lambda c: c.time)

    def positions_get(self):
        rows = self._call("positions_get")
        return [
            Position(
                ticket=p["ticket"], symbol=p["symbol"], direction=p["direction"], volume=p["volume"],
                open_price=p["open_price"], sl=p["sl"], tp=p["tp"], profit=p["profit"], magic=p.get("magic", 0),
            )
            for p in rows
        ]

    def order_calc_margin(self, symbol, direction, volume, price):
        result = self._call("order_calc_margin", {"symbol": symbol, "direction": direction, "volume": volume, "price": price})
        return result["margin"]

    def _order_result_from_response(self, response: dict) -> OrderResult:
        retcode = response.get("retcode") or 0
        result = response.get("result") or {}
        message = response.get("error") or ALL_RETCODE_MESSAGES.get(retcode, "Order was not filled.")
        return OrderResult(success=bool(response.get("ok")), ticket=result.get("ticket") or None, retcode=retcode, message=message)

    def order_send(self, symbol, direction, volume, price, sl, tp, magic, comment):
        response = self._require_server().call_raw("order_send", {
            "symbol": symbol, "direction": direction, "volume": volume, "price": price,
            "sl": sl, "tp": tp, "magic": magic, "comment": comment,
        })
        return self._order_result_from_response(response)

    def order_modify(self, ticket, sl=None, tp=None):
        response = self._require_server().call_raw("order_modify", {"ticket": ticket, "sl": sl, "tp": tp})
        return self._order_result_from_response(response)

    def close_position(self, ticket, volume=None):
        response = self._require_server().call_raw("position_close", {"ticket": ticket, "volume": volume or 0})
        return self._order_result_from_response(response)
