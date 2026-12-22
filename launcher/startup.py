"""FR-PKG-05: optional "Start with Windows", off by default. A per-user
Run registry key, since that's what Windows guarantees survives the same
way every other per-user app preference does (unlike a Startup-folder
shortcut, which some antivirus tools flag or clean up on their own).

A no-op on any platform other than Windows, so it's safe to import and
call from anywhere — including this Mac dev machine and the test suite.
`winreg` is imported lazily inside each function (it doesn't exist
off-Windows) so the module itself always imports cleanly.
"""

import sys

RUN_KEY_PATH = r"Software\Microsoft\Windows\CurrentVersion\Run"
RUN_VALUE_NAME = "GoldBot"


def set_launch_on_windows_startup(enabled: bool, exe_path: str | None = None) -> None:
    if sys.platform != "win32":
        return
    import winreg

    with winreg.OpenKey(winreg.HKEY_CURRENT_USER, RUN_KEY_PATH, 0, winreg.KEY_SET_VALUE) as key:
        if enabled:
            winreg.SetValueEx(key, RUN_VALUE_NAME, 0, winreg.REG_SZ, exe_path or sys.executable)
        else:
            try:
                winreg.DeleteValue(key, RUN_VALUE_NAME)
            except FileNotFoundError:
                pass


def is_launch_on_windows_startup_enabled() -> bool:
    if sys.platform != "win32":
        return False
    import winreg

    try:
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, RUN_KEY_PATH, 0, winreg.KEY_READ) as key:
            winreg.QueryValueEx(key, RUN_VALUE_NAME)
        return True
    except FileNotFoundError:
        return False
