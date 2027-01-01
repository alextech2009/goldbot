from unittest.mock import MagicMock, patch

from django.test import SimpleTestCase

from core import port_check


class FindListenerTests(SimpleTestCase):
    def test_returns_none_when_lsof_finds_nothing(self):
        fake_result = MagicMock(stdout="COMMAND PID USER ...\n")
        with patch("core.port_check.subprocess.run", return_value=fake_result):
            self.assertIsNone(port_check.find_listener(53535))

    def test_parses_the_listening_process_from_lsof_output(self):
        fake_result = MagicMock(
            stdout=(
                "COMMAND   PID   USER   FD   TYPE\n"
                "python3  4242  mac    3u   IPv4\n"
            )
        )
        with patch("core.port_check.subprocess.run", return_value=fake_result):
            listener = port_check.find_listener(53535)

        self.assertEqual(listener, {"pid": 4242, "command": "python3", "port": 53535})

    def test_returns_none_if_lsof_is_missing(self):
        with patch("core.port_check.subprocess.run", side_effect=OSError):
            self.assertIsNone(port_check.find_listener(53535))

    def test_returns_none_on_any_unexpected_subprocess_failure(self):
        # A best-effort check: whatever goes wrong spawning `lsof` (a
        # sandboxed environment, a broken pipe, anything) must never
        # bubble up and crash the page that asked.
        with patch("core.port_check.subprocess.run", side_effect=ValueError("broken pipe")):
            self.assertIsNone(port_check.find_listener(53535))

    def test_returns_none_on_windows_without_shelling_out(self):
        with patch("core.port_check.sys.platform", "win32"), \
             patch("core.port_check.subprocess.run") as run:
            self.assertIsNone(port_check.find_listener(53535))
        run.assert_not_called()


class KillListenerTests(SimpleTestCase):
    def test_returns_false_when_nothing_is_listening(self):
        with patch("core.port_check.find_listener", return_value=None):
            self.assertFalse(port_check.kill_listener(53535))

    def test_signals_the_listening_pid(self):
        with patch("core.port_check.find_listener", return_value={"pid": 99, "command": "x", "port": 53535}), \
             patch("core.port_check.os.kill") as kill:
            result = port_check.kill_listener(53535)

        self.assertTrue(result)
        kill.assert_called_once()

    def test_returns_false_when_the_pid_is_already_gone(self):
        with patch("core.port_check.find_listener", return_value={"pid": 99, "command": "x", "port": 53535}), \
             patch("core.port_check.os.kill", side_effect=ProcessLookupError):
            self.assertFalse(port_check.kill_listener(53535))
