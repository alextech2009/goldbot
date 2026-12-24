"""FR-PKG-03/04: starts and stops GoldBot's two processes — the web
server and `run_bot` — hidden, with no console windows. This is the only
module that touches `subprocess` directly; the launcher window, the tray
icon and the watchdog all go through this (usually via
`launcher.controller.LauncherController`) instead of spawning anything
themselves.

Migrations run automatically before the web server starts (FR-PKG-05), so
a non-programmer never has to open a terminal.

In dev, `sys.executable` is a real Python interpreter, so `manage.py` runs
as an ordinary script. In a PyInstaller build there's no such interpreter —
`sys.executable` IS GoldBot.exe, a single bundled entry point — so a
Django management command instead has to re-invoke that same exe with a
`--django <command>` flag the packaging/entrypoint.py dispatcher
recognizes (see that file's docstring for the other half of this). Getting
this wrong would mean Start bot silently does nothing in the packaged app
while working fine in dev, so both branches are covered by tests.
"""

import subprocess
import sys
import time
import urllib.error
import urllib.request
from pathlib import Path

from core.paths import is_lan_access_allowed

BASE_DIR = Path(__file__).resolve().parent.parent
MANAGE_PY = BASE_DIR / "manage.py"
# The admin's own "Open dashboard" button always targets localhost,
# regardless of NFR-SEC-04's LAN-access setting below — that setting is
# about letting *other* devices reach it, not about where this one opens.
DASHBOARD_URL = "http://127.0.0.1:8000/"
DEFAULT_READY_TIMEOUT_SECONDS = 20

# On Windows, CREATE_NO_WINDOW keeps a console box from flashing up behind
# the launcher. The constant doesn't exist on other platforms.
_NO_WINDOW_FLAGS = subprocess.CREATE_NO_WINDOW if sys.platform == "win32" else 0


def _is_frozen() -> bool:
    return getattr(sys, "frozen", False)


def _django_command_args(*command: str) -> list[str]:
    """Builds the argv for a Django management command, dev or packaged."""
    if _is_frozen():
        return [sys.executable, "--django", *command]
    return [sys.executable, str(MANAGE_PY), *command]


def _spawn(command: list[str]) -> subprocess.Popen:
    return subprocess.Popen(
        _django_command_args(*command),
        cwd=str(BASE_DIR),
        creationflags=_NO_WINDOW_FLAGS,
    )


class ProcessManager:
    """Owns the two subprocess handles. One instance per launcher run."""

    def __init__(self):
        self._web_process: subprocess.Popen | None = None
        self._bot_process: subprocess.Popen | None = None

    def is_web_running(self) -> bool:
        return self._web_process is not None and self._web_process.poll() is None

    def is_bot_running(self) -> bool:
        return self._bot_process is not None and self._bot_process.poll() is None

    def run_migrations(self) -> int:
        """Blocking — callers run this once before start_web()."""
        result = subprocess.run(
            _django_command_args("migrate", "--noinput"),
            cwd=str(BASE_DIR), creationflags=_NO_WINDOW_FLAGS, check=False,
        )
        return result.returncode

    def start_web(self) -> None:
        if self.is_web_running():
            return
        self.run_migrations()
        bind_address = "0.0.0.0:8000" if is_lan_access_allowed() else "127.0.0.1:8000"
        self._web_process = _spawn(["runserver", bind_address, "--noreload"])

    def start_bot(self) -> None:
        if self.is_bot_running():
            return
        self._bot_process = _spawn(["run_bot"])

    def stop_web(self) -> None:
        self._terminate(self._web_process)
        self._web_process = None

    def stop_bot(self) -> None:
        self._terminate(self._bot_process)
        self._bot_process = None

    def stop_all(self) -> None:
        """FR-PKG-04: Quit shuts down cleanly. Stop run_bot first — it's
        the one that owns the MT5 connection — then the web server. SL/TP
        stay in place on the broker side either way; there's nothing else
        to save.
        """
        self.stop_bot()
        self.stop_web()

    @staticmethod
    def _terminate(process: subprocess.Popen | None) -> None:
        if process is None or process.poll() is not None:
            return
        process.terminate()
        try:
            process.wait(timeout=10)
        except subprocess.TimeoutExpired:
            process.kill()

    def wait_until_web_ready(self, timeout: float = DEFAULT_READY_TIMEOUT_SECONDS) -> bool:
        """FR-PKG-03: Start waits for the server before opening the
        dashboard, rather than opening a browser tab to a connection
        refused error.
        """
        deadline = time.monotonic() + timeout
        while time.monotonic() < deadline:
            try:
                urllib.request.urlopen(DASHBOARD_URL, timeout=1)
                return True
            except urllib.error.URLError:
                time.sleep(0.5)
            except Exception:
                time.sleep(0.5)
        return False
