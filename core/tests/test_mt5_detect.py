import sys
from pathlib import Path
from unittest.mock import patch

from core.mt5_detect import (
    find_installed_terminals,
    find_macos_terminals,
    find_macos_wine_data_folder,
    find_windows_terminals,
    real_terminal_detected,
)


class TestFindWindowsTerminals:
    def test_finds_a_terminal_under_appdata_metaquotes(self, tmp_path, monkeypatch):
        appdata = tmp_path / "AppData" / "Roaming"
        terminal_dir = appdata / "MetaQuotes" / "Terminal" / "ABC123"
        terminal_dir.mkdir(parents=True)
        (terminal_dir / "terminal64.exe").touch()
        monkeypatch.setenv("APPDATA", str(appdata))
        monkeypatch.delenv("ProgramFiles", raising=False)
        monkeypatch.delenv("ProgramFiles(x86)", raising=False)

        found = find_windows_terminals()

        assert found == [terminal_dir / "terminal64.exe"]

    def test_finds_a_broker_branded_terminal_under_program_files(self, tmp_path, monkeypatch):
        program_files = tmp_path / "Program Files"
        broker_dir = program_files / "ExampleBroker MT5"
        broker_dir.mkdir(parents=True)
        (broker_dir / "terminal64.exe").touch()
        monkeypatch.delenv("APPDATA", raising=False)
        monkeypatch.setenv("ProgramFiles", str(program_files))
        monkeypatch.delenv("ProgramFiles(x86)", raising=False)

        found = find_windows_terminals()

        assert found == [broker_dir / "terminal64.exe"]

    def test_no_env_vars_returns_empty(self, monkeypatch):
        monkeypatch.delenv("APPDATA", raising=False)
        monkeypatch.delenv("ProgramFiles", raising=False)
        monkeypatch.delenv("ProgramFiles(x86)", raising=False)

        assert find_windows_terminals() == []

    def test_missing_folder_is_skipped_without_raising(self, tmp_path, monkeypatch):
        monkeypatch.setenv("APPDATA", str(tmp_path / "does-not-exist"))
        monkeypatch.delenv("ProgramFiles", raising=False)
        monkeypatch.delenv("ProgramFiles(x86)", raising=False)

        assert find_windows_terminals() == []


class TestFindMacosTerminals:
    def test_finds_a_metatrader_app_bundle(self, tmp_path):
        app = tmp_path / "MetaTrader 5.app"
        app.mkdir()

        assert find_macos_terminals(applications_dir=tmp_path) == [app]

    def test_finds_a_broker_branded_bundle(self, tmp_path):
        app = tmp_path / "MetaTrader 5 - ExampleBroker.app"
        app.mkdir()

        assert find_macos_terminals(applications_dir=tmp_path) == [app]

    def test_ignores_unrelated_apps(self, tmp_path):
        (tmp_path / "Safari.app").mkdir()

        assert find_macos_terminals(applications_dir=tmp_path) == []

    def test_missing_applications_dir_returns_empty(self, tmp_path):
        assert find_macos_terminals(applications_dir=tmp_path / "nope") == []


class TestFindMacosWineDataFolder:
    def test_finds_the_data_folder_when_present(self, tmp_path, monkeypatch):
        monkeypatch.setattr(sys, "platform", "darwin")
        monkeypatch.setattr(Path, "home", lambda: tmp_path)
        data_folder = (
            tmp_path / "Library" / "Application Support" / "net.metaquotes.wine.metatrader5"
            / "drive_c" / "Program Files" / "MetaTrader 5"
        )
        data_folder.mkdir(parents=True)

        assert find_macos_wine_data_folder() == data_folder

    def test_returns_none_when_not_installed(self, tmp_path, monkeypatch):
        monkeypatch.setattr(sys, "platform", "darwin")
        monkeypatch.setattr(Path, "home", lambda: tmp_path)

        assert find_macos_wine_data_folder() is None

    def test_returns_none_off_macos(self, monkeypatch):
        monkeypatch.setattr(sys, "platform", "win32")

        assert find_macos_wine_data_folder() is None


class TestFindInstalledTerminals:
    def test_dispatches_to_windows_on_win32(self):
        with patch.object(sys, "platform", "win32"), patch("core.mt5_detect.find_windows_terminals", return_value=["x"]) as mock_fn:
            assert find_installed_terminals() == ["x"]
        mock_fn.assert_called_once()

    def test_dispatches_to_macos_on_darwin(self):
        with patch.object(sys, "platform", "darwin"), patch("core.mt5_detect.find_macos_terminals", return_value=["x"]) as mock_fn:
            assert find_installed_terminals() == ["x"]
        mock_fn.assert_called_once()

    def test_returns_empty_elsewhere(self):
        with patch.object(sys, "platform", "linux"):
            assert find_installed_terminals() == []


class TestRealTerminalDetected:
    def test_true_on_windows_with_a_terminal_found(self):
        with patch.object(sys, "platform", "win32"), patch("core.mt5_detect.find_windows_terminals", return_value=["x"]):
            assert real_terminal_detected() is True

    def test_false_on_windows_with_none_found(self):
        with patch.object(sys, "platform", "win32"), patch("core.mt5_detect.find_windows_terminals", return_value=[]):
            assert real_terminal_detected() is False

    def test_true_on_macos_with_the_wine_data_folder_found(self, tmp_path):
        with (
            patch.object(sys, "platform", "darwin"),
            patch("core.mt5_detect.find_macos_wine_data_folder", return_value=tmp_path),
        ):
            assert real_terminal_detected() is True

    def test_false_on_macos_without_the_wine_data_folder(self):
        with (
            patch.object(sys, "platform", "darwin"),
            patch("core.mt5_detect.find_macos_wine_data_folder", return_value=None),
        ):
            assert real_terminal_detected() is False

    def test_false_elsewhere(self):
        with patch.object(sys, "platform", "linux"):
            assert real_terminal_detected() is False
