import pytest

from mt5.eabridge_client import EABridgeClient
from mt5.factory import get_client
from mt5.mock_client import MockMT5Client


@pytest.mark.django_db
def test_returns_mock_client_on_non_windows_non_mac(monkeypatch):
    monkeypatch.setattr("mt5.factory.sys.platform", "linux")
    assert isinstance(get_client(), MockMT5Client)


@pytest.mark.django_db
def test_auto_on_mac_stays_on_mock_when_no_mt5_install_found(monkeypatch):
    monkeypatch.setattr("mt5.factory.sys.platform", "darwin")
    monkeypatch.setattr("core.mt5_detect.find_macos_wine_data_folder", lambda: None)
    assert isinstance(get_client(), MockMT5Client)


@pytest.mark.django_db
def test_auto_on_mac_picks_eabridge_when_mt5_install_found(monkeypatch, tmp_path):
    monkeypatch.setattr("mt5.factory.sys.platform", "darwin")
    monkeypatch.setattr("core.mt5_detect.find_macos_wine_data_folder", lambda: tmp_path)
    assert isinstance(get_client(), EABridgeClient)


def test_force_mock_setting_overrides_windows(monkeypatch, settings):
    monkeypatch.setattr("mt5.factory.sys.platform", "win32")
    settings.GOLDBOT_FORCE_MOCK_MT5 = True
    assert isinstance(get_client(), MockMT5Client)
