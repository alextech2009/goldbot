from django.contrib.auth import get_user_model
from django.test import TestCase
from django.urls import reverse

from config import DEFAULTS
from core.models import AuditLog
from core.secrets_store import get_secret
from core.settings_store import get_setting, set_setting


class SettingsViewTests(TestCase):
    def setUp(self):
        self.user = get_user_model().objects.create_user(
            username="trader", password="correct-horse-battery"
        )
        self.client.force_login(self.user)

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

    def test_save_keys_does_not_wipe_existing_key_on_blank_submit(self):
        self.client.post(reverse("dashboard:settings"), {
            "action": "save_keys", "news_finnhub_api_key": "abc123",
        })
        self.assertEqual(get_secret("news_finnhub_api_key"), "abc123")

        self.client.post(reverse("dashboard:settings"), {
            "action": "save_keys", "news_finnhub_api_key": "",
        })
        self.assertEqual(get_secret("news_finnhub_api_key"), "abc123")

    def test_toggle_live_requires_password_confirmation(self):
        response = self.client.post(reverse("dashboard:settings"), {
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
