"""Finds and frees whatever process already holds the MT5 EA bridge's
TCP port (`mt5_eabridge_port`) — the situation that otherwise leaves
Start bot failing to connect to MT5 with no clue why, usually a stale
run_bot from an earlier session that never shut down cleanly.

Shells out to `lsof`, present on every Mac/Linux box, rather than
adding a psutil dependency for this one lookup. Windows has no `lsof`;
callers there get None and the launcher's own retry/err handling
(launcher/watchdog.py) is the existing safety net instead.
"""

import os
import signal
import subprocess
import sys


def find_listener(port: int) -> dict | None:
    """Returns {"pid", "command", "port"} for whatever is listening on
    `port` right now, or None if nothing is (or this can't be checked).
    """
    if sys.platform == "win32":
        return None
    try:
        result = subprocess.run(
            ["lsof", "-nP", f"-iTCP:{port}", "-sTCP:LISTEN"],
            capture_output=True, text=True, timeout=5, check=False,
        )
    except Exception:
        # This is a best-effort convenience check, never load-bearing —
        # `lsof` missing, a sandboxed environment refusing to spawn it,
        # or any other surprise here must never turn into a 500 on the
        # Overview page. A real `lsof` failure just means "can't tell".
        return None

    lines = result.stdout.strip().splitlines()
    if len(lines) < 2:
        return None
    fields = lines[1].split()
    if len(fields) < 2:
        return None
    try:
        pid = int(fields[1])
    except ValueError:
        return None
    return {"pid": pid, "command": fields[0], "port": port}


def kill_listener(port: int) -> bool:
    """Signals whatever `find_listener` finds on `port`. Returns whether
    there was anything there to signal.
    """
    listener = find_listener(port)
    if listener is None:
        return False
    try:
        os.kill(listener["pid"], signal.SIGTERM)
    except (ProcessLookupError, PermissionError):
        return False
    return True
