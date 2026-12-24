import zipfile
from io import BytesIO
from unittest.mock import patch

from django.contrib.auth import get_user_model
from django.test import TestCase
from django.urls import reverse

from config import DEFAULTS
from core.models import AuditLog
from core.paths import get_lan_access_flag_path
from core.secrets_store import get_secret
from core.settings_store import get_setting, set_setting


class SettingsViewTests(TestCase):
    def setUp(self):
        self.user = get_user_model().objects.create_user(
            username="trader", password="correct-horse-battery"
        )
        self.client.force_login(self.user)
        self.addCleanup(lambda: get_lan_access_flag_path().unlink(missing_ok=True))

    def test_settings_page_renders(self):
        response = self.client.get(reverse("dashboard:settings"))
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "Settings")

    def test_save_updates_a_plain_setting(self):
        response = self.client.post(reverse("dashboard:settings"), {
            "notifications_sound_enabled": "on",
        })
        self.assertRedirects(response, reverse("dashboard:settings"))
        self.assertTrue(get_setting("notifications_sound_enabled"))

    def test_save_updates_a_risk_setting_through_the_gate(self):
        self.client.post(reverse("dashboard:settings"), {
            "risk_max_risk_pct": "1.0",
        })
        self.assertEqual(get_setting("risk_max_risk_pct"), 1.0)

    def test_reset_defaults_restores_config_defaults(self):
        set_setting("notifications_sound_enabled", False, user=self.user)
        self.client.post(reverse("dashboard:settings"), {"action": "reset_defaults"})
        self.assertEqual(get_setting("notifications_sound_enabled"), DEFAULTS["notifications_sound_enabled"])

    def test_save_keys_requires_password_confirmation(self):
        response = self.client.post(reverse("dashboard:settings"), {
            "action": "save_keys", "news_finnhub_api_key": "abc123",
        })
        self.assertRedirects(response, reverse("dashboard:settings"))
        self.assertEqual(get_secret("news_finnhub_api_key"), "")

        self.client.post(reverse("dashboard:settings"), {
            "action": "save_keys", "news_finnhub_api_key": "abc123",
            "confirm_password": "correct-horse-battery",
        })
        self.assertEqual(get_secret("news_finnhub_api_key"), "abc123")
        self.assertTrue(AuditLog.objects.filter(action="api_key_changed", detail="news_finnhub_api_key").exists())

    def test_save_keys_does_not_wipe_existing_key_on_blank_submit(self):
        self.client.post(reverse("dashboard:settings"), {
            "action": "save_keys", "news_finnhub_api_key": "abc123",
            "confirm_password": "correct-horse-battery",
        })
        self.assertEqual(get_secret("news_finnhub_api_key"), "abc123")

        self.client.post(reverse("dashboard:settings"), {
            "action": "save_keys", "news_finnhub_api_key": "",
            "confirm_password": "correct-horse-battery",
        })
        self.assertEqual(get_secret("news_finnhub_api_key"), "abc123")

    def test_toggle_live_requires_password_confirmation(self):
        self.client.post(reverse("dashboard:settings"), {
            "action": "toggle_live", "live_trading_enabled": "on",
        })
        self.assertFalse(get_setting("live_trading_enabled"))

        self.client.post(reverse("dashboard:settings"), {
            "action": "toggle_live", "live_trading_enabled": "on",
            "confirm_password": "correct-horse-battery",
        })
        self.assertTrue(get_setting("live_trading_enabled"))
        self.assertTrue(AuditLog.objects.filter(action="live_trading_changed").exists())

    def test_reset_kill_switch_requires_password_confirmation(self):
        set_setting("risk_kill_switch_locked", True, user=self.user)
        self.client.post(reverse("dashboard:settings"), {"action": "reset_kill_switch"})
        self.assertTrue(get_setting("risk_kill_switch_locked"))

        self.client.post(reverse("dashboard:settings"), {
            "action": "reset_kill_switch", "confirm_password": "correct-horse-battery",
        })
        self.assertFalse(get_setting("risk_kill_switch_locked"))

    @patch("dashboard.views.check_for_updates")
    def test_check_updates_shows_result_on_next_load(self, mock_check):
        mock_check.return_value = {
            "checked": True, "update_available": True, "current_version": "0.8.0",
            "latest_version": "0.9.0", "notes": "", "download_url": "", "reason": "",
        }
        response = self.client.post(reverse("dashboard:settings"), {"action": "check_updates"}, follow=True)
        self.assertEqual(response.context["update_check_result"]["latest_version"], "0.9.0")

        # Shown only once — a second load doesn't repeat it.
        second = self.client.get(reverse("dashboard:settings"))
        self.assertIsNone(second.context["update_check_result"])

    def test_export_diagnostics_returns_a_zip(self):
        response = self.client.get(reverse("dashboard:export_diagnostics"))
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response["Content-Type"], "application/zip")
        with zipfile.ZipFile(BytesIO(response.content)) as zf:
            self.assertIn("settings.json", zf.namelist())
        self.assertTrue(AuditLog.objects.filter(action="diagnostics_exported").exists())

    def test_set_lan_access_requires_password_confirmation(self):
        self.client.post(reverse("dashboard:settings"), {
            "action": "set_lan_access", "lan_access_allowed": "on",
        })
        self.assertFalse(get_lan_access_flag_path().exists())

        self.client.post(reverse("dashboard:settings"), {
            "action": "set_lan_access", "lan_access_allowed": "on",
            "confirm_password": "correct-horse-battery",
        })
        self.assertTrue(get_lan_access_flag_path().exists())
        self.assertTrue(AuditLog.objects.filter(action="lan_access_changed", detail="enabled=True").exists())

    def test_set_lan_access_can_turn_it_back_off(self):
        get_lan_access_flag_path().touch()
        self.client.post(reverse("dashboard:settings"), {
            "action": "set_lan_access",
            "confirm_password": "correct-horse-battery",
        })
        self.assertFalse(get_lan_access_flag_path().exists())
