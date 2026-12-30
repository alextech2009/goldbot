import pytest

from mt5.factory import get_client
from mt5.mock_client import MockMT5Client


@pytest.mark.django_db
def test_returns_mock_client_on_non_windows(monkeypatch):
    monkeypatch.setattr("mt5.factory.sys.platform", "darwin")
    assert isinstance(get_client(), MockMT5Client)


def test_force_mock_setting_overrides_windows(monkeypatch, settings):
    monkeypatch.setattr("mt5.factory.sys.platform", "win32")
    settings.GOLDBOT_FORCE_MOCK_MT5 = True
    assert isinstance(get_client(), MockMT5Client)
