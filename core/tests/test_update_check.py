from unittest.mock import Mock, patch

from django.test import TestCase

from core.settings_store import set_setting
from core.update_check import check_for_updates
from core.version import __version__


class UpdateCheckTests(TestCase):
    def test_blank_url_reports_not_checked(self):
        result = check_for_updates()
        self.assertFalse(result["checked"])
        self.assertFalse(result["update_available"])

    @patch("core.update_check.requests.get")
    def test_newer_version_is_reported_as_available(self, mock_get):
        set_setting("update_check_url", "https://example.com/manifest.json")
        mock_response = Mock()
        mock_response.json.return_value = {"version": "99.0.0", "notes": "Big release", "url": "https://example.com/setup.exe"}
        mock_response.raise_for_status.return_value = None
        mock_get.return_value = mock_response

        result = check_for_updates()
        self.assertTrue(result["checked"])
        self.assertTrue(result["update_available"])
        self.assertEqual(result["latest_version"], "99.0.0")
        self.assertEqual(result["download_url"], "https://example.com/setup.exe")

    @patch("core.update_check.requests.get")
    def test_same_or_older_version_is_not_an_update(self, mock_get):
        set_setting("update_check_url", "https://example.com/manifest.json")
        mock_response = Mock()
        mock_response.json.return_value = {"version": __version__}
        mock_response.raise_for_status.return_value = None
        mock_get.return_value = mock_response

        result = check_for_updates()
        self.assertTrue(result["checked"])
        self.assertFalse(result["update_available"])

    @patch("core.update_check.requests.get", side_effect=ConnectionError("no network"))
    def test_network_failure_degrades_safely(self, mock_get):
        set_setting("update_check_url", "https://example.com/manifest.json")
        result = check_for_updates()
        self.assertFalse(result["checked"])
        self.assertFalse(result["update_available"])
        self.assertIn("no network", result["reason"])
