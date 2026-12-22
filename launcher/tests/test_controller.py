import sys
from unittest.mock import Mock, patch

from launcher.controller import LauncherController


def _controller():
    pm = Mock()
    controller = LauncherController(process_manager=pm)
    return controller, pm


class TestLauncherController:
    def test_start_starts_both_processes_and_waits_for_ready(self):
        controller, pm = _controller()
        pm.wait_until_web_ready.return_value = True
        assert controller.start() is True
        pm.start_web.assert_called_once()
        pm.start_bot.assert_called_once()

    def test_stop_stops_everything_and_tells_the_watchdog(self):
        controller, pm = _controller()
        controller.watchdog.note_stopped = Mock()
        controller.stop()
        pm.stop_all.assert_called_once()
        controller.watchdog.note_stopped.assert_called_once()

    @patch("launcher.controller.webbrowser.open")
    def test_open_dashboard_opens_the_browser(self, mock_open):
        controller, _pm = _controller()
        controller.open_dashboard()
        mock_open.assert_called_once_with("http://127.0.0.1:8000/")

    @patch("launcher.controller.webbrowser.open")
    def test_open_settings_opens_the_settings_page(self, mock_open):
        controller, _pm = _controller()
        controller.open_settings()
        mock_open.assert_called_once_with("http://127.0.0.1:8000/settings/")

    def test_status_is_stopped_when_web_is_not_running(self):
        controller, pm = _controller()
        pm.is_web_running.return_value = False
        assert controller.status() == "stopped"

    def test_status_delegates_to_watchdog_when_web_is_running(self):
        controller, pm = _controller()
        pm.is_web_running.return_value = True
        controller.watchdog.poll = Mock(return_value="running")
        assert controller.status() == "running"

    @patch("launcher.controller.subprocess.run")
    def test_view_logs_opens_the_folder_on_mac(self, mock_run):
        controller, _pm = _controller()
        with patch.object(sys, "platform", "darwin"):
            controller.view_logs()
        assert mock_run.call_args[0][0][0] == "open"
