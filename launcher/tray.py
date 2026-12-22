"""FR-PKG-04: the system tray icon — Start/Stop/Open/Quit, with the icon's
colour matching the same running/stopped/crashed status the launcher
window shows. Quit calls LauncherController.stop(), which shuts both
processes down cleanly (SL/TP stay in place on the broker).
"""

import threading
import time

import pystray
from PIL import Image, ImageDraw

from launcher.controller import LauncherController

POLL_INTERVAL_SECONDS = 2

_STATUS_COLORS = {"running": (53, 197, 106), "crashed": (232, 96, 95), "stopped": (146, 152, 166)}


def _make_icon_image(status: str) -> Image.Image:
    color = _STATUS_COLORS.get(status, _STATUS_COLORS["stopped"])
    image = Image.new("RGBA", (64, 64), (0, 0, 0, 0))
    draw = ImageDraw.Draw(image)
    draw.ellipse((8, 8, 56, 56), fill=color)
    return image


def build_tray_icon(controller: LauncherController | None = None) -> pystray.Icon:
    controller = controller or LauncherController(auto_restart=False)

    def on_start(icon, item):
        controller.start()

    def on_stop(icon, item):
        controller.stop()

    def on_open(icon, item):
        controller.open_dashboard()

    def on_quit(icon, item):
        controller.stop()
        icon.stop()

    menu = pystray.Menu(
        pystray.MenuItem("Start bot", on_start),
        pystray.MenuItem("Stop bot", on_stop),
        pystray.MenuItem("Open dashboard", on_open),
        pystray.MenuItem("Quit", on_quit),
    )
    icon = pystray.Icon("goldbot", _make_icon_image("stopped"), "GoldBot", menu)

    def poll_status():
        while True:
            try:
                icon.icon = _make_icon_image(controller.status())
            except Exception:
                return
            time.sleep(POLL_INTERVAL_SECONDS)

    threading.Thread(target=poll_status, daemon=True).start()
    return icon


def run() -> None:
    build_tray_icon().run()


if __name__ == "__main__":
    run()
