"""SETUP-07 (the safe slice): starts, or brings to the front, the Mac MT5
terminal app — so GoldBot can nudge it back open if it's closed instead of
just waiting forever for an EA that will never connect.

Deliberately never touches login or credentials, the same boundary
EABridgeClient.connect() already draws ("the Mac terminal is already
logged in directly; the bridge talks to whatever account that terminal is
running" — mt5/eabridge/README.md's parity table). Injecting a saved
account/password into a generated startup config was considered and
rejected: it would mean writing a real account password in plaintext into
a file inside the Wine prefix, which is a real step down from this
project's encrypted-at-rest secret storage everywhere else, and it cuts
against a boundary this codebase drew on purpose. The terminal keeps
whatever session it already had — same as a human double-clicking the
app icon.

`open -a` on an already-running app just activates it (macOS doesn't
launch a second copy), so calling this repeatedly from a reconnect loop
is safe.
"""

import shutil
import subprocess

APP_NAME = "MetaTrader 5"
LAUNCH_TIMEOUT_SECONDS = 15


def launch_mt5_terminal() -> tuple[bool, str]:
    if shutil.which("open") is None:
        return False, "The macOS 'open' command isn't available (not running on macOS?)."
    try:
        subprocess.run(
            ["open", "-a", APP_NAME], check=True, timeout=LAUNCH_TIMEOUT_SECONDS,
            capture_output=True,
        )
    except subprocess.CalledProcessError as exc:
        stderr = exc.stderr.decode(errors="replace").strip() if exc.stderr else ""
        return False, f"macOS couldn't open '{APP_NAME}'{f': {stderr}' if stderr else ''}."
    except subprocess.TimeoutExpired:
        return False, f"Timed out asking macOS to open '{APP_NAME}'."
    return True, f"Asked macOS to open or bring forward '{APP_NAME}'."
