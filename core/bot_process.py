"""Starts/stops `run_bot` from the dashboard's own process — the Overview
page's Start/Stop bot button, for a Mac user who'd rather not open
Terminal. This is a deliberate, narrow crack in "the dashboard never
touches the engine, only reads what it already wrote" (README
architecture section): it may launch or signal the OS process, but it
still never talks to MT5 or places a trade itself — that stays entirely
inside `run_bot`.

Mirrors launcher/process_manager.py's spawn/terminate behaviour (same
no-console-window flag, same terminate-then-kill grace period) so a
user who switches between the Windows launcher and running by hand on
Mac/Linux gets the same semantics either way.

Safety is the entire point of this module: start() refuses to launch a
second run_bot while a *fresh* BotHeartbeat already exists, even one
this module didn't start itself (e.g. one running in another terminal) —
two run_bot processes sharing one MT5 login would double every trade.
"""

import os
import signal
import subprocess
import sys
import time
from pathlib import Path

from django.utils import timezone

from core.models import BotHeartbeat, BotProcess
from marketdata.engine import STALE_AFTER_SECONDS

BASE_DIR = Path(__file__).resolve().parent.parent
MANAGE_PY = BASE_DIR / "manage.py"
_NO_WINDOW_FLAGS = subprocess.CREATE_NO_WINDOW if sys.platform == "win32" else 0
_STOP_GRACE_SECONDS = 10


def _is_alive(pid: int) -> bool:
    # `start_new_session=True` detaches the child from this process's
    # controlling terminal, but it's still this process's *child* for
    # wait() purposes — a crashed run_bot would otherwise sit as a
    # zombie forever, and a zombie's pid still answers os.kill(pid, 0)
    # as if it were alive. Reap it here first so a dead child is
    # reported dead, not stuck showing "Starting..." indefinitely.
    if sys.platform != "win32":
        try:
            reaped_pid, _status = os.waitpid(pid, os.WNOHANG)
            if reaped_pid == pid:
                return False
        except ChildProcessError:
            pass  # not our child (e.g. this process restarted) — fall through

    try:
        os.kill(pid, 0)
    except ProcessLookupError:
        return False
    except PermissionError:
        return True  # alive, just owned by someone else
    return True


def heartbeat_is_fresh() -> bool:
    """Same staleness check the Overview page's WebSocket snapshot uses
    for `bot_online` (marketdata/engine.py) — kept in one place here so
    the Start/Stop button's server-rendered initial state can never
    disagree with it.
    """
    heartbeat = BotHeartbeat.objects.filter(pk=1).first()
    return bool(heartbeat and (timezone.now() - heartbeat.last_seen).total_seconds() < STALE_AFTER_SECONDS)


def is_tracked_as_running() -> bool:
    """Whether *this module* started the process we're still tracking."""
    state = BotProcess.current()
    return state.pid is not None and _is_alive(state.pid)


def start(user=None) -> tuple[bool, str]:
    """Returns (started, message). Never launches a second run_bot."""
    if is_tracked_as_running():
        return False, "The bot is already running."
    if heartbeat_is_fresh():
        return False, "A bot process is already sending a heartbeat — not starting a second one."

    process = subprocess.Popen(
        [sys.executable, str(MANAGE_PY), "run_bot"],
        cwd=str(BASE_DIR),
        creationflags=_NO_WINDOW_FLAGS,
        start_new_session=(sys.platform != "win32"),
    )
    state = BotProcess.current()
    state.pid = process.pid
    state.started_at = timezone.now()
    state.started_by = user
    state.save()
    return True, "Bot started."


def stop() -> tuple[bool, str]:
    """Returns (stopped, message). Only ever signals a process this module started."""
    state = BotProcess.current()
    if state.pid is None:
        return False, "No bot process was started from this page."
    if not _is_alive(state.pid):
        state.pid = None
        state.started_at = None
        state.save()
        return False, "That process had already stopped."

    os.kill(state.pid, signal.SIGTERM)
    pid = state.pid
    state.pid = None
    state.started_at = None
    state.save()

    deadline = timezone.now().timestamp() + _STOP_GRACE_SECONDS
    while _is_alive(pid) and timezone.now().timestamp() < deadline:
        time.sleep(0.2)
    if _is_alive(pid):
        os.kill(pid, signal.SIGKILL)
    return True, "Bot stopped."
