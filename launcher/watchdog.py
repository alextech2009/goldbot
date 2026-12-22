"""NFR-REL-04: notices when `run_bot` dies on its own (as opposed to being
stopped deliberately) and reports it, with an optional bounded
auto-restart — at most 3 tries per rolling hour, so a persistently broken
setup (bad credentials, say) doesn't spin forever.
"""

import time

MAX_AUTO_RESTARTS_PER_HOUR = 3
_ROLLING_WINDOW_SECONDS = 3600


class Watchdog:
    def __init__(self, process_manager, auto_restart: bool = False):
        self.process_manager = process_manager
        self.auto_restart = auto_restart
        self._restart_times: list[float] = []
        self._bot_was_running = False

    def _prune_restart_times(self, now: float) -> None:
        cutoff = now - _ROLLING_WINDOW_SECONDS
        self._restart_times = [t for t in self._restart_times if t > cutoff]

    def poll(self) -> str:
        """Call this every couple of seconds from the launcher's UI loop.

        Returns "running", "stopped" (never started, or stopped on
        purpose — see note_stopped()) or "crashed" (it was running and
        died without being asked to).
        """
        if self.process_manager.is_bot_running():
            self._bot_was_running = True
            return "running"

        if not self._bot_was_running:
            return "stopped"

        now = time.monotonic()
        self._prune_restart_times(now)
        if self.auto_restart and len(self._restart_times) < MAX_AUTO_RESTARTS_PER_HOUR:
            self._restart_times.append(now)
            self.process_manager.start_bot()
            return "running"
        return "crashed"

    def note_stopped(self) -> None:
        """Call when Stop/Quit stops the bot on purpose, so the next
        poll() doesn't mistake that for a crash.
        """
        self._bot_was_running = False
