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
    PendingOrderInfo,
    Position,
    SymbolInfo,
    Tick,
)
from mt5.eabridge.protocol import BRIDGE_RETCODE_MESSAGES
from mt5.eabridge.server import BridgeError, BridgeNotConnectedError, BridgeServer, BridgeTimeoutError
from mt5.eabridge.transport_composite import CompositeTransport
from mt5.eabridge.transport_file import FileTransport
from mt5.eabridge.transport_socket import SocketTransport
from mt5.eabridge_candle_cache import CandleCache

logger = logging.getLogger(__name__)

CONNECT_TIMEOUT_SECONDS = 20.0
ALL_RETCODE_MESSAGES = {**BRIDGE_RETCODE_MESSAGES, **RETCODE_MESSAGES}

# MAC-01a's "chunk big requests (e.g. 500 bars per request)": one copy_rates
# call to the EA never asks for more than this; copy_rates() pages through
# start_pos until it has enough, or the EA runs out of history.
CANDLE_CHUNK_SIZE = 500

# Once the cache already holds a fresh, complete window for this
# symbol/timeframe, only this many of the most recent bars are re-fetched
# per call (to pick up the still-forming current bar and any newly closed
# one) instead of the full requested count — "fetch only new bars after
# the first load".
CANDLE_REFRESH_COUNT = 50

# The *first* copy_rates call MT5 ever makes for a given symbol/timeframe
# can block for several seconds while the terminal synchronously backfills
# history from the broker — nothing either side of the bridge can do about
# that. A full-size chunk gets a long leash for this one-time cost; the
# cache means every call after it is small and fast enough for the normal
# default timeout.
CANDLE_FETCH_TIMEOUT_SECONDS = 30.0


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
        self._candle_cache: CandleCache | None = None

    def connect(self, login, password, server, terminal_path=None):
        # run_bot reconnects by calling connect() again on the same client;
        # a previous server left running keeps its poller alive and steals
        # this one's responses.
        self.disconnect()
        token = get_or_create_bridge_token()
        transport_kind = get_setting("mt5_eabridge_transport")
        port = get_setting("mt5_eabridge_port")
        file_dir = get_setting("mt5_eabridge_file_dir")

        if transport_kind == "socket":
            transport = SocketTransport(host="127.0.0.1", port=port)
        elif transport_kind == "file":
            if not file_dir:
                raise MT5ClientError(
                    "mt5_eabridge_transport is 'file' but mt5_eabridge_file_dir is blank — "
                    "set it to the terminal's MQL5/Files/goldbot_bridge (Common/Files) folder."
                )
            transport = FileTransport(file_dir)
        else:
            # "auto" (the default): run both at once, so the EA's own
            # 10s socket retry-and-upgrade has something live to switch
            # onto — see CompositeTransport and MAC-03.
            if not file_dir:
                raise MT5ClientError(
                    "mt5_eabridge_transport is 'auto' but mt5_eabridge_file_dir is blank — "
                    "set it to the terminal's MQL5/Files/goldbot_bridge (Common/Files) folder, "
                    "the fallback half of the hybrid transport."
                )
            transport = CompositeTransport(
                SocketTransport(host="127.0.0.1", port=port),
                FileTransport(file_dir),
            )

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
            f"No EA connected to the bridge ({transport_kind} transport) within "
            f"{self._connect_timeout_seconds:.0f}s. Make sure GoldBotBridge.mq5 is attached to a "
            "chart with Algo Trading enabled, and its inputs match GoldBot's bridge settings."
        )

    def disconnect(self):
        if self._server is not None:
            self._server.stop()
            self._server = None

    def is_connected(self):
        return self._server is not None and self._server.is_connected()

    def active_transport_name(self) -> str:
        """For a dashboard line (MAC-03): "socket", "file", "none" (the
        hybrid transport but neither side is currently live) or
        "unknown" (not connected, or a forced single transport that
        doesn't track this itself).
        """
        if self._server is None:
            return "unknown"
        return self._server.active_transport_name()

    def _require_server(self) -> BridgeServer:
        if self._server is None:
            raise MT5ClientError("Not connected to the EA bridge.")
        return self._server

    def _call(self, command, params=None, timeout=10.0) -> dict:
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

    def symbol_select(self, symbol):
        try:
            self._call("symbol_select", {"symbol": symbol})
            return True
        except MT5ClientError:
            return False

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
        cached = self._read_cached_tick(symbol)
        if cached is not None:
            return cached
        tick = self._call("symbol_info_tick", {"symbol": symbol})
        return Tick(symbol=tick["symbol"], bid=tick["bid"], ask=tick["ask"], time=tick["time"])

    def _read_cached_tick(self, symbol: str) -> Tick | None:
        """MAC-01a's "write only when bid/ask changed, at most once a
        second": under the file fallback, a plain request/response round
        trip per tick is what overloaded it under load, so read the EA's
        pushed ticks.json side channel first and only fall back to a
        full round trip when there's no cache to read (e.g. on a pure
        socket transport, which doesn't need one).
        """
        transport = self._require_server().transport
        read_ticks = getattr(transport, "read_ticks", None)
        if read_ticks is None:
            return None
        ticks = read_ticks()
        if not ticks:
            return None
        row = ticks.get(symbol)
        if row is None:
            return None
        return Tick(symbol=symbol, bid=row["bid"], ask=row["ask"], time=row["time"])

    def _get_candle_cache(self) -> CandleCache:
        if self._candle_cache is None:
            self._candle_cache = CandleCache()
        return self._candle_cache

    def copy_rates(self, symbol, timeframe, count):
        cache = self._get_candle_cache()
        if cache.count(symbol, timeframe) >= count:
            # Already has this much depth from an earlier load — only ask
            # for a small catch-up window, no matter how stale the gap is
            # (MT5/the EA having been offline for a while doesn't mean
            # redoing the full historical fetch — that's the slow part).
            self._fetch_candles_into_cache(symbol, timeframe, min(count, CANDLE_REFRESH_COUNT))
        else:
            self._fetch_candles_into_cache(symbol, timeframe, count)
        return cache.most_recent(symbol, timeframe, count)

    def _fetch_candles_into_cache(self, symbol: str, timeframe: str, count: int) -> None:
        cache = self._get_candle_cache()
        remaining = count
        start_pos = 0
        while remaining > 0:
            chunk_count = min(remaining, CANDLE_CHUNK_SIZE)
            rows = self._call(
                "copy_rates",
                {"symbol": symbol, "timeframe": timeframe, "count": chunk_count, "start_pos": start_pos},
                timeout=CANDLE_FETCH_TIMEOUT_SECONDS,
            )
            if not rows:
                break
            candles = [
                Candle(time=r["time"], open=r["open"], high=r["high"], low=r["low"], close=r["close"], volume=r["volume"])
                for r in rows
            ]
            cache.store(symbol, timeframe, candles)
            if len(rows) < chunk_count:
                break  # the EA ran out of history before filling this chunk
            remaining -= chunk_count
            start_pos += chunk_count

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

    def order_send_limit(self, symbol, direction, volume, price, sl, tp, expiration, magic, comment):
        response = self._require_server().call_raw("order_send_pending", {
            "symbol": symbol, "direction": direction, "volume": volume, "price": price,
            "sl": sl, "tp": tp, "expiration": int(expiration), "magic": magic, "comment": comment,
        })
        return self._order_result_from_response(response)

    def orders_get_pending(self):
        rows = self._call("orders_get")
        return [
            PendingOrderInfo(
                ticket=o["ticket"], symbol=o["symbol"], direction=o["direction"], volume=o["volume"],
                price=o["price_open"], sl=o["sl"], tp=o["tp"], expiration=o.get("expiration", 0),
                magic=o.get("magic", 0),
            )
            for o in rows
        ]

    def order_cancel(self, ticket):
        response = self._require_server().call_raw("order_cancel", {"ticket": ticket})
        return self._order_result_from_response(response)
