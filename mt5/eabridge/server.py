"""Ties a transport (socket or file) to the protocol: sends requests,
matches responses back to them by id, tracks heartbeats, and enforces
MAC-04's staleness/duplicate rules on the Python side (the EA enforces
the same rules independently on its side — see ea/GoldBotBridge.mq5 —
so a compromised or buggy half of the bridge can't fool the other).

No Django, no app imports (MAC-01a condition 1): the host/port/token and
the transport instance are all passed in by the caller (mt5/eabridge_client.py).
"""

import logging
import threading
import time

from mt5.eabridge.protocol import (
    HEARTBEAT_TIMEOUT_SECONDS,
    MAX_MESSAGE_AGE_SECONDS,
    MessageType,
    ProtocolError,
    Request,
    decode_line,
    encode_line,
)

logger = logging.getLogger(__name__)


class BridgeError(Exception):
    """A request reached the EA (or didn't) and failed for a plain reason."""


class BridgeTimeoutError(BridgeError):
    """No response arrived within the call's timeout."""


class BridgeNotConnectedError(BridgeError):
    """No EA is currently connected to this transport."""


class _PendingCall:
    def __init__(self):
        self.event = threading.Event()
        self.response: dict | None = None


class BridgeServer:
    def __init__(self, transport, token: str | None = None):
        self.transport = transport
        self.token = token
        self._pending: dict[str, _PendingCall] = {}
        self._pending_lock = threading.Lock()
        self._last_heartbeat_at: float | None = None
        self._last_hello: dict | None = None
        self._last_reported_transport: str | None = None
        self._state_lock = threading.Lock()

    def start(self) -> None:
        self.transport.start(on_line=self._handle_line, on_connect=self._handle_connect)

    def stop(self) -> None:
        self.transport.stop()

    def _handle_connect(self) -> None:
        logger.info("EA transport connected.")

    def _handle_line(self, line: str) -> None:
        try:
            payload = decode_line(line)
        except ProtocolError:
            logger.warning("Dropping an unparsable line from the EA: %r", line)
            return

        msg_type = payload.get("type")
        if msg_type == MessageType.HEARTBEAT.value:
            with self._state_lock:
                self._last_heartbeat_at = time.time()
                if payload.get("transport"):
                    self._last_reported_transport = payload["transport"]
                if self._last_hello is None:
                    # The file transport has no separate hello handshake
                    # (MAC-03) — the heartbeat's own account block is the
                    # only source of account_login() until one arrives.
                    account = payload.get("account") or {}
                    if account.get("login") is not None:
                        self._last_hello = {"account_login": account["login"]}
            return

        if msg_type == MessageType.HELLO.value:
            if self.token is not None and payload.get("token") != self.token:
                logger.warning("EA sent a hello with the wrong bridge token; ignoring it.")
                return
            with self._state_lock:
                self._last_heartbeat_at = time.time()
                self._last_hello = payload
            return

        if msg_type == MessageType.RESPONSE.value:
            self._handle_response(payload)
            return

        logger.warning("Dropping a line of unknown type %r from the EA.", msg_type)

    def _handle_response(self, payload: dict) -> None:
        request_id = payload.get("id")
        if not request_id:
            return
        with self._pending_lock:
            pending = self._pending.get(request_id)
            if pending is None:
                return  # a duplicate, or a response to a call we already gave up on
            if pending.response is not None:
                return  # already answered once — a duplicate send from the EA is ignored, not re-processed
            pending.response = payload
        pending.event.set()

    def is_connected(self) -> bool:
        age = self.last_heartbeat_age()
        return age is not None and age < HEARTBEAT_TIMEOUT_SECONDS

    def last_heartbeat_age(self) -> float | None:
        with self._state_lock:
            if self._last_heartbeat_at is None:
                return None
            return time.time() - self._last_heartbeat_at

    def account_login(self) -> int | None:
        with self._state_lock:
            return (self._last_hello or {}).get("account_login")

    def active_transport_name(self) -> str:
        """For a dashboard line (MAC-03): the composite transport's own
        view if it has one (it knows which channel actually delivered the
        last heartbeat), else what the EA itself last reported, else
        "unknown" before any heartbeat has ever arrived.
        """
        composite_view = getattr(self.transport, "active_transport_name", None)
        if composite_view is not None:
            return composite_view
        with self._state_lock:
            return self._last_reported_transport or "unknown"

    def call_raw(self, command, params: dict | None = None, timeout: float = 5.0) -> dict:
        """Returns the full response (ok/result/error/retcode) without
        raising for a request the EA understood but refused (e.g. a
        rejected order) — only transport-level failures raise. Used for
        order_send/order_modify/position_close, where a rejection is an
        OrderResult the caller builds, not an exception.
        """
        if not self.is_connected():
            raise BridgeNotConnectedError("No EA is connected to the bridge right now.")

        request = Request(command=command, params=params or {}, token=self.token)
        pending = _PendingCall()
        with self._pending_lock:
            self._pending[request.id] = pending

        try:
            self.transport.send_line(encode_line(request))
            got_reply = pending.event.wait(timeout)
            if not got_reply:
                raise BridgeTimeoutError(f"No response to {request.command!r} within {timeout}s.")

            response = pending.response
            if time.time() - request.ts > MAX_MESSAGE_AGE_SECONDS:
                logger.warning("Response to %r arrived after the bridge's own staleness window.", request.command)
            return response
        finally:
            with self._pending_lock:
                self._pending.pop(request.id, None)

    def call(self, command, params: dict | None = None, timeout: float = 5.0) -> dict:
        """Returns just the result dict; raises BridgeError if the EA
        reported failure. For read-only queries, where a failure is
        exceptional (e.g. an unknown symbol) rather than a structured
        OrderResult the caller needs to build itself.
        """
        response = self.call_raw(command, params, timeout)
        if not response.get("ok", False):
            raise BridgeError(response.get("error") or f"{command} failed with no message.")
        return response.get("result") or {}
