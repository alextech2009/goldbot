import subprocess
from unittest.mock import patch

from mt5.eabridge.terminal_launch import APP_NAME, launch_mt5_terminal


def test_opens_the_app_successfully():
    with patch("mt5.eabridge.terminal_launch.shutil.which", return_value="/usr/bin/open"), \
         patch("mt5.eabridge.terminal_launch.subprocess.run") as mock_run:
        success, detail = launch_mt5_terminal()

    assert success is True
    assert APP_NAME in detail
    mock_run.assert_called_once()
    assert mock_run.call_args.args[0] == ["open", "-a", APP_NAME]


def test_missing_open_command_fails_cleanly():
    with patch("mt5.eabridge.terminal_launch.shutil.which", return_value=None):
        success, detail = launch_mt5_terminal()

    assert success is False
    assert "open" in detail.lower()


def test_open_command_failure_is_reported():
    error = subprocess.CalledProcessError(1, ["open"], stderr=b"no such app")
    with patch("mt5.eabridge.terminal_launch.shutil.which", return_value="/usr/bin/open"), \
         patch("mt5.eabridge.terminal_launch.subprocess.run", side_effect=error):
        success, detail = launch_mt5_terminal()

    assert success is False
    assert "no such app" in detail


def test_timeout_is_reported():
    with patch("mt5.eabridge.terminal_launch.shutil.which", return_value="/usr/bin/open"), \
         patch("mt5.eabridge.terminal_launch.subprocess.run", side_effect=subprocess.TimeoutExpired("open", 15)):
        success, detail = launch_mt5_terminal()

    assert success is False
    assert "timed out" in detail.lower()
