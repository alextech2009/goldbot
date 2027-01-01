from unittest.mock import Mock, patch

import requests
from django.test import TestCase

from core.secrets_store import set_secret
from core.settings_store import set_setting
from core.telegram import send_signal_alert, send_telegram_message


class TelegramTests(TestCase):
    def test_not_configured_reports_and_does_not_call_out(self):
        success, detail = send_telegram_message("hello")
        self.assertFalse(success)
        self.assertIn("aren't both set", detail)

    @patch("core.telegram.requests.post")
    def test_successful_send(self, mock_post):
        set_secret("telegram_bot_token", "abc123")
        set_secret("telegram_chat_id", "999")
        mock_response = Mock()
        mock_response.ok = True
        mock_post.return_value = mock_response

        success, _detail = send_telegram_message("hello")

        self.assertTrue(success)
        args, kwargs = mock_post.call_args
        self.assertIn("abc123", args[0])
        self.assertEqual(kwargs["data"]["chat_id"], "999")
        self.assertEqual(kwargs["data"]["text"], "hello")

    @patch("core.telegram.requests.post")
    def test_api_error_response_is_reported(self, mock_post):
        set_secret("telegram_bot_token", "abc123")
        set_secret("telegram_chat_id", "999")
        mock_response = Mock()
        mock_response.ok = False
        mock_response.status_code = 400
        mock_response.json.return_value = {"description": "chat not found"}
        mock_post.return_value = mock_response

        success, detail = send_telegram_message("hello")

        self.assertFalse(success)
        self.assertEqual(detail, "chat not found")

    @patch("core.telegram.requests.post", side_effect=requests.exceptions.ConnectionError("no network"))
    def test_network_failure_is_reported_not_raised(self, mock_post):
        set_secret("telegram_bot_token", "abc123")
        set_secret("telegram_chat_id", "999")

        success, detail = send_telegram_message("hello")

        self.assertFalse(success)
        self.assertIn("no network", detail)

    @patch("core.telegram.requests.post")
    def test_send_signal_alert_is_silent_when_disabled(self, mock_post):
        set_secret("telegram_bot_token", "abc123")
        set_secret("telegram_chat_id", "999")
        set_setting("telegram_enabled", False)

        send_signal_alert("hello")

        mock_post.assert_not_called()

    @patch("core.telegram.requests.post")
    def test_send_signal_alert_sends_when_enabled(self, mock_post):
        set_secret("telegram_bot_token", "abc123")
        set_secret("telegram_chat_id", "999")
        set_setting("telegram_enabled", True)
        mock_response = Mock()
        mock_response.ok = True
        mock_post.return_value = mock_response

        send_signal_alert("hello")

        mock_post.assert_called_once()
