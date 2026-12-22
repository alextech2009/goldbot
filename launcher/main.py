"""The real entry point PyInstaller builds into GoldBot.exe (FR-PKG-01).

Deliberately does NOT call django.setup() — the launcher process never
touches the database directly, only through the two `manage.py`
subprocesses process_manager.py spawns, each of which sets up Django for
itself. That keeps this process lightweight and means a bug in launcher
code can never corrupt app state the way a bug in a process with a live
ORM connection could.

Runs the tray icon (FR-PKG-04) in a background thread — pystray's Windows
backend supports that — and the launcher window (FR-PKG-03) on the main
thread, since pywebview requires the main thread on every platform it
supports.
"""

import threading

from launcher import tray, window
from launcher.controller import LauncherController


def main() -> None:
    controller = LauncherController(auto_restart=False)
    tray_icon = tray.build_tray_icon(controller)
    threading.Thread(target=tray_icon.run, daemon=True).start()
    window.run(controller)


if __name__ == "__main__":
    main()
