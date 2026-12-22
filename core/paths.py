"""Resolves where GoldBot stores its data (database, keys, backups, logs).

FR-PKG-06: Installed mode uses %LOCALAPPDATA%\\GoldBot\\. Portable mode (ZIP,
detected via a portable.flag file next to manage.py) keeps data alongside
the app. On non-Windows dev machines, data lives in a local ./devdata folder
so the Mac mock-mode setup (section 1.3) never touches a real install path.
"""

import os
import sys
from pathlib import Path

BASE_DIR = Path(__file__).resolve().parent.parent
PORTABLE_FLAG = BASE_DIR / "portable.flag"


def get_data_dir() -> Path:
    if sys.platform != "win32":
        data_dir = BASE_DIR / "devdata"
    elif PORTABLE_FLAG.exists():
        data_dir = BASE_DIR / "data"
    else:
        data_dir = Path(os.environ["LOCALAPPDATA"]) / "GoldBot"

    data_dir.mkdir(parents=True, exist_ok=True)
    return data_dir


def get_logs_dir() -> Path:
    """Where goldbot.log lives (FR-PKG-08's diagnostics export reads this).

    The packaged launcher hides the console window (FR-PKG-03), so this
    file is the only record of what happened once that's true.
    """
    logs_dir = get_data_dir() / "logs"
    logs_dir.mkdir(parents=True, exist_ok=True)
    return logs_dir
