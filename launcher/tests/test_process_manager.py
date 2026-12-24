import subprocess
import sys
from unittest.mock import Mock, patch

from launcher.process_manager import MANAGE_PY, ProcessManager, _django_command_args


def _bind_address(mock_popen) -> str:
    argv = mock_popen.call_args[0][0]
    return argv[argv.index("runserver") + 1]


def _fake_running_process():
    process = Mock()
    process.poll.return_value = None  # still running
    return process


def _fake_exited_process(code=0):
    process = Mock()
    process.poll.return_value = code
    return process


class TestProcessManager:
    def test_not_running_before_anything_starts(self):
        pm = ProcessManager()
        assert not pm.is_web_running()
        assert not pm.is_bot_running()

    @patch("launcher.process_manager.subprocess.Popen")
    @patch("launcher.process_manager.subprocess.run")
    def test_start_web_runs_migrations_then_spawns_runserver(self, mock_run, mock_popen):
        mock_run.return_value = Mock(returncode=0)
        mock_popen.return_value = _fake_running_process()

        pm = ProcessManager()
        pm.start_web()

        mock_run.assert_called_once()
        assert "migrate" in mock_run.call_args[0][0]
        mock_popen.assert_called_once()
        assert "runserver" in mock_popen.call_args[0][0]
        assert pm.is_web_running()

    @patch("launcher.process_manager.is_lan_access_allowed", return_value=False)
    @patch("launcher.process_manager.subprocess.Popen")
    @patch("launcher.process_manager.subprocess.run")
    def test_start_web_binds_localhost_only_by_default(self, mock_run, mock_popen, mock_allowed):
        mock_run.return_value = Mock(returncode=0)
        mock_popen.return_value = _fake_running_process()

        ProcessManager().start_web()

        assert _bind_address(mock_popen) == "127.0.0.1:8000"

    @patch("launcher.process_manager.is_lan_access_allowed", return_value=True)
    @patch("launcher.process_manager.subprocess.Popen")
    @patch("launcher.process_manager.subprocess.run")
    def test_start_web_binds_every_interface_when_lan_access_is_allowed(self, mock_run, mock_popen, mock_allowed):
        mock_run.return_value = Mock(returncode=0)
        mock_popen.return_value = _fake_running_process()

        ProcessManager().start_web()

        assert _bind_address(mock_popen) == "0.0.0.0:8000"

    @patch("launcher.process_manager.subprocess.Popen")
    def test_start_bot_spawns_run_bot(self, mock_popen):
        mock_popen.return_value = _fake_running_process()
        pm = ProcessManager()
        pm.start_bot()
        assert "run_bot" in mock_popen.call_args[0][0]
        assert pm.is_bot_running()

    @patch("launcher.process_manager.subprocess.Popen")
    def test_start_bot_is_a_noop_if_already_running(self, mock_popen):
        mock_popen.return_value = _fake_running_process()
        pm = ProcessManager()
        pm.start_bot()
        pm.start_bot()
        assert mock_popen.call_count == 1

    @patch("launcher.process_manager.subprocess.Popen")
    def test_stop_bot_terminates_the_process(self, mock_popen):
        process = _fake_running_process()
        mock_popen.return_value = process
        pm = ProcessManager()
        pm.start_bot()
        pm.stop_bot()
        process.terminate.assert_called_once()
        assert not pm.is_bot_running()

    @patch("launcher.process_manager.subprocess.Popen")
    def test_stop_bot_kills_if_terminate_times_out(self, mock_popen):
        process = _fake_running_process()
        process.wait.side_effect = subprocess.TimeoutExpired(cmd="x", timeout=10)
        mock_popen.return_value = process
        pm = ProcessManager()
        pm.start_bot()
        pm.stop_bot()
        process.kill.assert_called_once()

    @patch("launcher.process_manager.subprocess.Popen")
    def test_stop_all_stops_bot_before_web(self, mock_popen):
        bot_process = _fake_running_process()
        web_process = _fake_running_process()
        mock_popen.side_effect = [bot_process, web_process]

        pm = ProcessManager()
        pm._bot_process = bot_process
        pm._web_process = web_process
        pm.stop_all()
        bot_process.terminate.assert_called_once()
        web_process.terminate.assert_called_once()

    @patch("launcher.process_manager.urllib.request.urlopen")
    def test_wait_until_web_ready_returns_true_once_reachable(self, mock_urlopen):
        mock_urlopen.return_value = Mock()
        pm = ProcessManager()
        assert pm.wait_until_web_ready(timeout=1) is True

    @patch("launcher.process_manager.urllib.request.urlopen", side_effect=OSError("refused"))
    def test_wait_until_web_ready_times_out_if_never_reachable(self, mock_urlopen):
        pm = ProcessManager()
        assert pm.wait_until_web_ready(timeout=0.2) is False


class TestDjangoCommandArgs:
    """A packaged build has no `manage.py` to run as a script — the exe
    has to re-invoke itself with a --django flag instead (see the
    process_manager module docstring). Getting the branch wrong would
    make Start bot silently do nothing only once packaged, so both paths
    are tested explicitly.
    """

    def test_dev_mode_runs_manage_py_as_a_script(self):
        with patch.object(sys, "frozen", False, create=True):
            args = _django_command_args("run_bot")
        assert args == [sys.executable, str(MANAGE_PY), "run_bot"]

    def test_frozen_mode_re_invokes_the_exe_with_a_django_flag(self):
        with patch.object(sys, "frozen", True, create=True):
            args = _django_command_args("run_bot")
        assert args == [sys.executable, "--django", "run_bot"]
