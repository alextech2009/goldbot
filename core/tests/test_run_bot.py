from unittest.mock import MagicMock, patch

import pytest

from core.management.commands.run_bot import (
    _connect_client_with_fallback,
    _should_attempt_mac_relaunch,
)
from mt5.client import MT5ClientError
from mt5.eabridge_client import EABridgeClient
from mt5.mock_client import MockMT5Client


class TestShouldAttemptMacRelaunch:
    def test_false_off_macos(self, monkeypatch):
        monkeypatch.setattr("core.management.commands.run_bot.sys.platform", "win32")
        assert _should_attempt_mac_relaunch(EABridgeClient(), now=1000.0, last_relaunch_at=0.0) is False

    def test_false_for_non_eabridge_client(self, monkeypatch):
        monkeypatch.setattr("core.management.commands.run_bot.sys.platform", "darwin")
        assert _should_attempt_mac_relaunch(MockMT5Client(), now=1000.0, last_relaunch_at=0.0) is False

    def test_false_before_the_throttle_window_elapses(self, monkeypatch):
        monkeypatch.setattr("core.management.commands.run_bot.sys.platform", "darwin")
        assert _should_attempt_mac_relaunch(EABridgeClient(), now=100.0, last_relaunch_at=0.0) is False

    def test_true_once_the_throttle_window_elapses(self, monkeypatch):
        monkeypatch.setattr("core.management.commands.run_bot.sys.platform", "darwin")
        assert _should_attempt_mac_relaunch(EABridgeClient(), now=121.0, last_relaunch_at=0.0) is True


@pytest.mark.django_db
class TestConnectClientWithFallback:
    def _fake_command(self):
        command = MagicMock()
        command.style.WARNING = lambda msg: msg
        return command

    def test_returns_the_same_client_when_connect_succeeds(self):
        client = MockMT5Client()
        command = self._fake_command()

        result = _connect_client_with_fallback(command, client)

        assert result is client
        assert client.is_connected()

    def test_reraises_when_adapter_is_explicitly_eabridge(self):
        from core.settings_store import set_setting
        set_setting("mt5_adapter", "eabridge")
        client = EABridgeClient(connect_timeout_seconds=0.01)

        with pytest.raises(MT5ClientError):
            _connect_client_with_fallback(self._fake_command(), client)

    def test_falls_back_to_mock_when_auto_and_eabridge_not_ready(self):
        from core.settings_store import set_setting
        set_setting("mt5_adapter", "auto")
        client = EABridgeClient(connect_timeout_seconds=0.01)
        command = self._fake_command()

        result = _connect_client_with_fallback(command, client)

        assert isinstance(result, MockMT5Client)
        assert result.is_connected()

    def test_reraises_non_eabridge_failures_even_in_auto_mode(self):
        from core.settings_store import set_setting
        set_setting("mt5_adapter", "auto")
        client = MockMT5Client()
        with patch.object(client, "connect", side_effect=RuntimeError("boom")), pytest.raises(RuntimeError):
            _connect_client_with_fallback(self._fake_command(), client)
