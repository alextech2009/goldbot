import sys
from unittest.mock import patch

from build_packaging.entrypoint import main


class TestEntrypointDispatch:
    @patch("django.core.management.execute_from_command_line")
    def test_django_flag_dispatches_to_management_command(self, mock_execute):
        with patch.object(sys, "argv", ["GoldBot.exe", "--django", "migrate", "--noinput"]):
            main()
        mock_execute.assert_called_once_with(["GoldBot.exe", "migrate", "--noinput"])

    @patch("launcher.main.main")
    def test_no_args_shows_the_launcher(self, mock_launcher_main):
        with patch.object(sys, "argv", ["GoldBot.exe"]):
            main()
        mock_launcher_main.assert_called_once()
