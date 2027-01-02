"""run_bot's own `--autoreload` (dev-only, off by default): restart the
bot engine automatically when one of its own Python files changes, the
same convenience `runserver` already gives the web process.

Deliberately NOT `django.utils.autoreload.run_with_reloader` — that runs
the watched function on a daemon thread and kills the whole process with
`sys.exit(3)` from a *different* thread the instant a file changes, which
is fine for a dev HTTP server and not fine for something that might be
mid-way through placing or managing a trade. The watcher here instead
only ever flips the exact same `stop_requested` flag a real Stop bot
click or Ctrl-C already sets (run_bot's own SIGTERM/SIGINT handler) — so
a reload is always a graceful stop of the main loop first, on its own
thread, and only then a respawn of a brand new process. Open positions'
SL/TP live on the broker regardless (run_bot's existing shutdown comment),
so a graceful stop here never risks them either way — this is about never
interrupting an order_send/risk-check/DB write mid-flight for no reason.
"""

import os
import subprocess
import sys
from pathlib import Path

CHILD_ENV_FLAG = "GOLDBOT_RUN_BOT_AUTORELOAD_CHILD"
RELOAD_EXIT_CODE = 3


def is_packaged_build() -> bool:
    """PyInstaller sets sys.frozen on a packaged build — launcher/process_
    manager.py's own _is_frozen() check, duplicated rather than imported
    since that module is launcher-side and this is core-side, and it's a
    one-line check.
    """
    return getattr(sys, "frozen", False)


def is_autoreload_child() -> bool:
    """True inside the subprocess run_supervised() spawns — tells that
    inner process it's the one that should actually connect to MT5 and
    run the loop, not spawn yet another supervised copy of itself.
    """
    return os.environ.get(CHILD_ENV_FLAG) == "1"


def run_supervised(argv: list[str], *, cwd: Path) -> int:
    """The outer loop: runs `argv` (this exact `manage.py run_bot
    --autoreload` invocation) as a child process, respawning it for as
    long as it keeps exiting with RELOAD_EXIT_CODE — a real stop (Stop
    bot, Ctrl-C, a crash) exits some other way and this returns that code
    instead of respawning.
    """
    env = {**os.environ, CHILD_ENV_FLAG: "1"}
    while True:
        result = subprocess.run([sys.executable, *argv], cwd=str(cwd), env=env, check=False)
        if result.returncode != RELOAD_EXIT_CODE:
            return result.returncode


def watch_for_changes(on_change):
    """Starts watching every imported Python module file for a change, on
    a background daemon thread — reuses Django's own file-watching (the
    same StatReloader/WatchmanReloader `runserver` uses), but connects to
    its `file_changed` signal instead of letting it call `sys.exit(3)`
    itself, and returns True from that receiver so it never does. Calls
    `on_change(file_path)` at most once; the respawned process gets a
    fresh watcher for the files as they now are.
    """
    import threading

    from django.utils.autoreload import file_changed, get_reloader

    reloader = get_reloader()
    fired = {"flag": False}

    def _on_file_changed(sender, file_path, **kwargs):
        if not fired["flag"]:
            fired["flag"] = True
            reloader.stop()
            on_change(file_path)
        return True  # suppress the reloader's own sys.exit(3)

    # A fixed dispatch_uid: each respawned process calls this at most
    # once anyway (a fresh interpreter, a fresh signal registry), so this
    # only matters for tests — it lets one disconnect cleanly by uid
    # instead of needing to hold onto the closure it connected.
    file_changed.connect(_on_file_changed, weak=False, dispatch_uid="goldbot-run-bot-autoreload")
    thread = threading.Thread(target=reloader.run_loop, daemon=True, name="run_bot-autoreload-watcher")
    thread.start()
    return thread
