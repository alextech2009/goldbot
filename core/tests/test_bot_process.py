import subprocess
import sys
import time
from unittest.mock import MagicMock, patch

from django.test import TestCase

from core import bot_process
from core.models import BotHeartbeat, BotProcess


class IsAliveReapsZombiesTests(TestCase):
    """A crashed/exited child left unreaped is a zombie — its pid still
    answers os.kill(pid, 0) as if alive. `_is_alive` must reap its own
    child via waitpid first, or Start/Stop would see it as alive forever.
    """

    def test_a_child_that_has_exited_is_reported_dead_once_reaped(self):
        process = subprocess.Popen([sys.executable, "-c", "pass"])
        process.wait()  # ensure it has actually exited before checking

        self.assertFalse(bot_process._is_alive(process.pid))

    def test_a_still_running_child_is_reported_alive(self):
        process = subprocess.Popen([sys.executable, "-c", "import time; time.sleep(5)"])
        try:
            time.sleep(0.2)
            self.assertTrue(bot_process._is_alive(process.pid))
        finally:
            process.kill()
            process.wait()


class BotProcessTests(TestCase):
    def test_heartbeat_is_fresh_reflects_staleness(self):
        self.assertFalse(bot_process.heartbeat_is_fresh())
        BotHeartbeat.beat(mt5_connected=True)
        self.assertTrue(bot_process.heartbeat_is_fresh())

    def test_start_refuses_when_a_heartbeat_is_already_fresh(self):
        BotHeartbeat.beat(mt5_connected=True)

        with patch("core.bot_process.subprocess.Popen") as popen:
            started, message = bot_process.start()

        self.assertFalse(started)
        self.assertIn("already sending a heartbeat", message)
        popen.assert_not_called()

    def test_start_spawns_a_process_and_tracks_its_pid(self):
        fake_process = MagicMock(pid=4242)

        with patch("core.bot_process.subprocess.Popen", return_value=fake_process) as popen:
            started, _message = bot_process.start()

        self.assertTrue(started)
        popen.assert_called_once()
        self.assertEqual(BotProcess.current().pid, 4242)

    def test_start_refuses_a_second_launch_while_its_own_tracked_pid_is_alive(self):
        state = BotProcess.current()
        state.pid = 999
        state.save()

        with patch("core.bot_process._is_alive", return_value=True), \
             patch("core.bot_process.subprocess.Popen") as popen:
            started, message = bot_process.start()

        self.assertFalse(started)
        self.assertIn("already running", message)
        popen.assert_not_called()

    def test_stop_signals_the_tracked_pid_and_clears_it(self):
        state = BotProcess.current()
        state.pid = 777
        state.save()

        with patch("core.bot_process._is_alive", side_effect=[True, False, False]), \
             patch("core.bot_process.os.kill") as kill:
            stopped, _message = bot_process.stop()

        self.assertTrue(stopped)
        self.assertEqual(kill.call_count, 1)
        self.assertIsNone(BotProcess.current().pid)

    def test_stop_is_a_no_op_when_nothing_is_tracked(self):
        stopped, message = bot_process.stop()

        self.assertFalse(stopped)
        self.assertIn("No bot process", message)

    def test_stop_clears_a_stale_pid_that_had_already_died(self):
        state = BotProcess.current()
        state.pid = 555
        state.save()

        with patch("core.bot_process._is_alive", return_value=False), \
             patch("core.bot_process.os.kill") as kill:
            stopped, _message = bot_process.stop()

        self.assertFalse(stopped)
        kill.assert_not_called()
        self.assertIsNone(BotProcess.current().pid)
