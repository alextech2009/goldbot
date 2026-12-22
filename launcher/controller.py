"""The testable core behind both the launcher window (FR-PKG-03) and the
tray icon (FR-PKG-04): Start bot, Stop bot, Open dashboard, View logs, and
a status for the window's status light / the tray icon's state. Both
window.py and tray.py just wire their buttons/menu items to a shared
LauncherController instead of owning any process or watchdog logic
themselves — that's what keeps this testable without ever opening a GUI.
"""

import subprocess
import sys
import webbrowser

from launcher.process_manager import DASHBOARD_URL, ProcessManager
from launcher.watchdog import Watchdog

try:
    from core.paths import get_logs_dir
except Exception:  # pragma: no cover — only if run outside the repo layout
    get_logs_dir = None


class LauncherController:
    def __init__(self, process_manager: ProcessManager | None = None, auto_restart: bool = False):
        self.process_manager = process_manager or ProcessManager()
        self.watchdog = Watchdog(self.process_manager, auto_restart=auto_restart)

    def start(self) -> bool:
        """FR-PKG-03: Start runs the web server and bot hidden, waits for
        the server to answer, then the caller (window.py) opens the
        dashboard. Returns whether the server became ready in time.
        """
        self.process_manager.start_web()
        self.process_manager.start_bot()
        return self.process_manager.wait_until_web_ready()

    def stop(self) -> None:
        self.process_manager.stop_all()
        self.watchdog.note_stopped()

    def open_dashboard(self) -> None:
        webbrowser.open(DASHBOARD_URL)

    def open_settings(self) -> None:
        webbrowser.open(DASHBOARD_URL.rstrip("/") + "/settings/")

    def view_logs(self) -> None:
        if get_logs_dir is None:
            return
        logs_dir = get_logs_dir()
        if sys.platform == "win32":
            import os

            os.startfile(logs_dir)  # noqa: S606 — opening our own log folder
        elif sys.platform == "darwin":
            subprocess.run(["open", str(logs_dir)])
        else:
            subprocess.run(["xdg-open", str(logs_dir)])

    def status(self) -> str:
        """"running" / "stopped" / "crashed" — FR-PKG-03's status light,
        NFR-REL-04's red-and-offer-restart.
        """
        if not self.process_manager.is_web_running():
            return "stopped"
        return self.watchdog.poll()
