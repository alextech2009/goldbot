import sys
from unittest.mock import MagicMock, patch

import launcher.startup as startup


class TestStartupNonWindows:
    def test_set_is_a_noop_off_windows(self):
        with patch.object(sys, "platform", "darwin"):
            startup.set_launch_on_windows_startup(True)  # must not raise

    def test_is_enabled_is_false_off_windows(self):
        with patch.object(sys, "platform", "darwin"):
            assert startup.is_launch_on_windows_startup_enabled() is False


class TestStartupWindows:
    """winreg doesn't exist off-Windows, so it's faked via sys.modules."""

    def setup_method(self):
        self.fake_winreg = MagicMock()
        self.fake_winreg.HKEY_CURRENT_USER = "HKCU"
        self.fake_winreg.KEY_SET_VALUE = 1
        self.fake_winreg.KEY_READ = 2
        self.fake_winreg.REG_SZ = 1
        self._patched_modules = patch.dict(sys.modules, {"winreg": self.fake_winreg})
        self._patched_modules.start()
        self._patched_platform = patch.object(sys, "platform", "win32")
        self._patched_platform.start()

    def teardown_method(self):
        self._patched_platform.stop()
        self._patched_modules.stop()

    def test_enabling_sets_the_registry_value(self):
        key_cm = self.fake_winreg.OpenKey.return_value.__enter__.return_value
        startup.set_launch_on_windows_startup(True, exe_path=r"C:\GoldBot\GoldBot.exe")
        self.fake_winreg.SetValueEx.assert_called_once_with(
            key_cm, "GoldBot", 0, self.fake_winreg.REG_SZ, r"C:\GoldBot\GoldBot.exe"
        )

    def test_disabling_deletes_the_registry_value(self):
        startup.set_launch_on_windows_startup(False)
        self.fake_winreg.DeleteValue.assert_called_once()

    def test_disabling_tolerates_a_missing_value(self):
        self.fake_winreg.DeleteValue.side_effect = FileNotFoundError
        startup.set_launch_on_windows_startup(False)  # must not raise

    def test_is_enabled_true_when_value_exists(self):
        assert startup.is_launch_on_windows_startup_enabled() is True

    def test_is_enabled_false_when_value_missing(self):
        self.fake_winreg.QueryValueEx.side_effect = FileNotFoundError
        assert startup.is_launch_on_windows_startup_enabled() is False
