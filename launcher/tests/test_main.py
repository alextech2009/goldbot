import sys
from unittest.mock import Mock, patch

from launcher.main import main


@patch("launcher.main.threading.Thread")
@patch("launcher.main.window.run")
@patch("launcher.main.tray.build_tray_icon")
@patch("launcher.main.LauncherController")
def test_windows_runs_tray_in_a_thread_and_window_on_the_main_thread(
    mock_controller_cls, mock_build_tray, mock_window_run, mock_thread,
):
    mock_icon = Mock()
    mock_build_tray.return_value = mock_icon
    with patch.object(sys, "platform", "win32"):
        main()

    mock_thread.assert_called_once_with(target=mock_icon.run, daemon=True)
    mock_thread.return_value.start.assert_called_once()
    mock_window_run.assert_called_once_with(mock_controller_cls.return_value)


@patch("launcher.main.threading.Thread")
@patch("launcher.main.window.run")
@patch("launcher.main.tray.build_tray_icon")
@patch("launcher.main.LauncherController")
def test_macos_runs_only_the_tray_icon_on_the_main_thread(
    mock_controller_cls, mock_build_tray, mock_window_run, mock_thread,
):
    mock_icon = Mock()
    mock_build_tray.return_value = mock_icon
    with patch.object(sys, "platform", "darwin"):
        main()

    mock_icon.run.assert_called_once()
    mock_thread.assert_not_called()
    mock_window_run.assert_not_called()
