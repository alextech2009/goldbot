"""The real entry point PyInstaller builds into GoldBot.exe / GoldBot.app
(FR-PKG-01, MAC-08).

Deliberately does NOT call django.setup() — the launcher process never
touches the database directly, only through the two `manage.py`
subprocesses process_manager.py spawns, each of which sets up Django for
itself. That keeps this process lightweight and means a bug in launcher
code can never corrupt app state the way a bug in a process with a live
ORM connection could.

On Windows (and Linux): the tray icon (FR-PKG-04) runs in a background
thread — pystray's Windows backend supports that — and the launcher
window (FR-PKG-03) runs on the main thread, since pywebview requires the
main thread on every platform it supports.

On macOS, both toolkits want the *same* thread: pystray's darwin backend
drives `NSApplication.run()` (AppKit, main-thread-only), and pywebview's
cocoa backend needs that exact same main thread too — confirmed directly
against the installed pystray's `_darwin.py`, which calls `self._app.run()`
from whatever thread `Icon.run()` is called on, with no "already have a
host run loop" mode for a second GUI toolkit sharing it. Running one on a
background thread while the other owns the main thread crashes or never
shows a menu. Rather than fight that, macOS skips the separate launcher
window entirely and runs only the menu bar icon (MAC-08's own wording —
"menu bar icon with Start/Stop/Open dashboard/Quit" — never mentions a
window for Mac), on the main thread, where AppKit needs it. Settings and
View logs, window-only extras on Windows, stay reachable from the
dashboard itself on Mac.
"""

import sys
import threading

from launcher import tray, window
from launcher.controller import LauncherController


def _run_darwin(controller: LauncherController) -> None:
    tray.build_tray_icon(controller).run()


def _run_default(controller: LauncherController) -> None:
    tray_icon = tray.build_tray_icon(controller)
    threading.Thread(target=tray_icon.run, daemon=True).start()
    window.run(controller)


def main() -> None:
    controller = LauncherController(auto_restart=False)
    if sys.platform == "darwin":
        _run_darwin(controller)
    else:
        _run_default(controller)


if __name__ == "__main__":
    main()
