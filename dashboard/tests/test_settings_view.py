import zipfile
from io import BytesIO
from unittest.mock import Mock, patch

from django.contrib.auth import get_user_model
from django.test import TestCase
from django.urls import reverse

from ai.claude_code_client import ClaudeCodeUsageLimitedError
from ai.skill_manager import default_skill_text, is_default, read_skill, write_skill
from config import DEFAULTS
from core.models import AccountRiskState, AccountSnapshot, AuditLog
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

    def test_settings_page_has_a_tab_bar(self):
        from django.utils.html import escape
        response = self.client.get(reverse("dashboard:settings"))
        for _key, label in self.view_tabs():
            self.assertContains(response, escape(label))
        self.assertContains(response, 'data-tab="general"')
        self.assertContains(response, 'data-tab="broker"')

    def test_risk_group_renders_under_the_strategy_tab(self):
        response = self.client.get(reverse("dashboard:settings"))
        content = response.content.decode()
        strategy_panel_start = content.index('<div class="tab-panel" data-tab="strategy">')
        risk_heading_index = content.index("<h2>Risk</h2>")
        ai_panel_start = content.index('<div class="tab-panel" data-tab="ai_news">')
        self.assertTrue(strategy_panel_start < risk_heading_index < ai_panel_start)

    @staticmethod
    def view_tabs():
        from dashboard.views import SettingsView
        return SettingsView.TABS

    def test_momentum_threshold_shows_atr_and_price_for_symbols_with_enough_history(self):
        from marketdata.models import CandleBar

        base_time = 1_700_000_000
        CandleBar.objects.bulk_create([
            CandleBar(
                symbol="XAUUSDm", timeframe="M5", time=base_time + i * 300,
                open=2650.0 + i, high=2651.0 + i, low=2649.0 + i, close=2650.5 + i, volume=10,
            )
            for i in range(20)
        ])
        response = self.client.get(reverse("dashboard:settings"))
        self.assertContains(response, "XAUUSDm: ATR(M5)")

    def test_momentum_threshold_list_is_empty_without_enough_candle_history(self):
        response = self.client.get(reverse("dashboard:settings"))
        self.assertNotContains(response, 'id="momentum-threshold-list"')

    def test_save_updates_a_plain_setting(self):
        response = self.client.post(reverse("dashboard:settings"), {
            "notifications_sound_enabled": ["off", "on"],
        })
        self.assertRedirects(response, reverse("dashboard:settings"))
        self.assertTrue(get_setting("notifications_sound_enabled"))

    def test_save_can_turn_a_boolean_setting_back_off(self):
        """The settings form sends a hidden "off" input alongside every
        checkbox (see settings.html), so an unchecked box still submits a
        value instead of vanishing from POST — otherwise no boolean
        setting could ever be turned off this way.
        """
        set_setting("notifications_sound_enabled", True, user=self.user)
        self.client.post(reverse("dashboard:settings"), {
            "notifications_sound_enabled": "off",
        })
        self.assertFalse(get_setting("notifications_sound_enabled"))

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

    def test_save_keys_saves_telegram_bot_token_and_chat_id(self):
        self.client.post(reverse("dashboard:settings"), {
            "action": "save_keys", "telegram_bot_token": "abc123", "telegram_chat_id": "999",
            "confirm_password": "correct-horse-battery",
        })
        self.assertEqual(get_secret("telegram_bot_token"), "abc123")
        self.assertEqual(get_secret("telegram_chat_id"), "999")
        self.assertTrue(AuditLog.objects.filter(action="api_key_changed", detail="telegram_bot_token").exists())

    def test_test_telegram_requires_password_confirmation(self):
        response = self.client.post(reverse("dashboard:settings"), {"action": "test_telegram"})
        self.assertRedirects(response, reverse("dashboard:settings"))
        self.assertNotIn("telegram_test_result", self.client.session)

    @patch("core.telegram.requests.post")
    def test_test_telegram_reports_success(self, mock_post):
        from core.secrets_store import set_secret
        set_secret("telegram_bot_token", "abc123")
        set_secret("telegram_chat_id", "999")
        mock_response = Mock()
        mock_response.ok = True
        mock_post.return_value = mock_response

        response = self.client.post(reverse("dashboard:settings"), {
            "action": "test_telegram", "confirm_password": "correct-horse-battery",
        }, follow=True)

        self.assertContains(response, "Test message sent.")

    def test_test_telegram_reports_failure_when_not_configured(self):
        response = self.client.post(reverse("dashboard:settings"), {
            "action": "test_telegram", "confirm_password": "correct-horse-battery",
        }, follow=True)
        self.assertContains(response, "Telegram test failed")

    @patch("dashboard.views.sys.platform", "darwin")
    def test_mac_ea_bridge_card_shows_when_install_is_found(self):
        with patch("dashboard.views.mt5_detect.find_macos_wine_data_folder", return_value=None):
            response = self.client.get(reverse("dashboard:settings"))
        self.assertContains(response, "Mac EA bridge setup")
        self.assertContains(response, "not found")

    @patch("dashboard.views.sys.platform", "linux")
    def test_mac_ea_bridge_card_hidden_off_macos(self):
        response = self.client.get(reverse("dashboard:settings"))
        self.assertNotContains(response, "Mac EA bridge setup")

    @patch("dashboard.views.sys.platform", "darwin")
    def test_install_eabridge_ea_reports_when_no_install_found(self):
        with patch("dashboard.views.mt5_detect.find_macos_wine_data_folder", return_value=None):
            response = self.client.post(
                reverse("dashboard:settings"), {"action": "install_eabridge_ea"}, follow=True,
            )
        self.assertContains(response, "No Mac MT5 install found")

    @patch("dashboard.views.sys.platform", "darwin")
    def test_install_eabridge_ea_copies_the_file_when_found(self):
        import tempfile
        from pathlib import Path
        with tempfile.TemporaryDirectory() as tmp_dir:
            data_folder = Path(tmp_dir)
            with patch("dashboard.views.mt5_detect.find_macos_wine_data_folder", return_value=data_folder):
                response = self.client.post(
                    reverse("dashboard:settings"), {"action": "install_eabridge_ea"}, follow=True,
                )
            self.assertTrue((data_folder / "MQL5" / "Experts" / "GoldBotBridge.mq5").is_file())
        self.assertContains(response, "MetaEditor")

    @patch("dashboard.views.sys.platform", "darwin")
    @patch("dashboard.views.launch_mt5_terminal", return_value=(True, "Asked macOS to open MetaTrader 5."))
    def test_launch_mt5_terminal_action_reports_success(self, mock_launch):
        response = self.client.post(
            reverse("dashboard:settings"), {"action": "launch_mt5_terminal"}, follow=True,
        )
        self.assertContains(response, "Asked macOS to open MetaTrader 5.")

    @patch("dashboard.views.sys.platform", "linux")
    def test_launch_mt5_terminal_action_noop_off_macos(self):
        response = self.client.post(reverse("dashboard:settings"), {"action": "launch_mt5_terminal"})
        self.assertRedirects(response, reverse("dashboard:settings"))

    def test_toggle_live_requires_password_confirmation(self):
        self.client.post(reverse("dashboard:settings"), {
            "action": "toggle_live", "live_trading_enabled": "on", "live_confirm": "I ACCEPT",
        })
        self.assertFalse(get_setting("live_trading_enabled"))

        self.client.post(reverse("dashboard:settings"), {
            "action": "toggle_live", "live_trading_enabled": "on", "live_confirm": "I ACCEPT",
            "confirm_password": "correct-horse-battery",
        })
        self.assertTrue(get_setting("live_trading_enabled"))
        self.assertTrue(AuditLog.objects.filter(action="live_trading_changed").exists())

    def test_toggle_live_on_requires_typed_confirmation(self):
        # message-2 amendment: turning live trading ON also needs "I
        # ACCEPT" typed — the password alone isn't enough any more.
        self.client.post(reverse("dashboard:settings"), {
            "action": "toggle_live", "live_trading_enabled": "on",
            "confirm_password": "correct-horse-battery",
        })
        self.assertFalse(get_setting("live_trading_enabled"))

    def test_toggle_live_off_does_not_need_typed_confirmation(self):
        set_setting("live_trading_enabled", True, user=self.user)
        self.client.post(reverse("dashboard:settings"), {
            "action": "toggle_live", "confirm_password": "correct-horse-battery",
        })
        self.assertFalse(get_setting("live_trading_enabled"))

    def test_reset_kill_switch_requires_password_confirmation(self):
        AccountSnapshot.objects.create(
            account_login=1, balance=100.0, equity=100.0, currency="USD",
        )
        AccountRiskState.objects.create(account_login=1, kill_switch_locked=True)
        self.client.post(reverse("dashboard:settings"), {"action": "reset_kill_switch"})
        self.assertTrue(AccountRiskState.objects.get(account_login=1).kill_switch_locked)

        self.client.post(reverse("dashboard:settings"), {
            "action": "reset_kill_switch", "confirm_password": "correct-horse-battery",
            "kill_switch_confirm": "RESET",
        })
        self.assertFalse(AccountRiskState.objects.get(account_login=1).kill_switch_locked)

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

    def test_save_updates_claude_code_settings(self):
        self.client.post(reverse("dashboard:settings"), {
            "ai_claude_code_enabled": "on",
            "ai_claude_code_method": "cli",
            "ai_claude_code_model": "opus",
            "ai_claude_code_timeout_seconds": "60",
        })
        self.assertTrue(get_setting("ai_claude_code_enabled"))
        self.assertEqual(get_setting("ai_claude_code_model"), "opus")
        self.assertEqual(get_setting("ai_claude_code_timeout_seconds"), 60)

    def test_save_skill_persists_edited_text(self):
        self.client.post(reverse("dashboard:settings"), {
            "action": "save_skill", "skill_text": "a custom skill",
        })
        self.assertEqual(read_skill(), "a custom skill")

    def test_reset_skill_restores_default(self):
        write_skill("a custom skill", user=self.user)
        self.client.post(reverse("dashboard:settings"), {"action": "reset_skill"})
        self.assertTrue(is_default(read_skill()))
        self.assertEqual(read_skill(), default_skill_text())

    @patch("dashboard.views.get_configured_claude_code_client")
    @patch("dashboard.views.test_skill")
    def test_test_claude_code_stores_result_in_session(self, mock_test_skill, mock_get_client):
        mock_get_client.return_value = (Mock(), "")
        mock_test_skill.return_value = {"bias": "bullish", "confidence_pct": 70, "reason": "ok", "cost_usd": 0.01}
        response = self.client.post(reverse("dashboard:settings"), {"action": "test_claude_code"}, follow=True)
        self.assertEqual(response.context["claude_code_test_result"]["bias"], "bullish")

        # Shown only once.
        second = self.client.get(reverse("dashboard:settings"))
        self.assertIsNone(second.context["claude_code_test_result"])

    @patch("dashboard.views.get_configured_claude_code_client")
    def test_test_claude_code_shows_error_when_client_unavailable(self, mock_get_client):
        mock_get_client.return_value = (None, "claude CLI not found")
        response = self.client.post(reverse("dashboard:settings"), {"action": "test_claude_code"}, follow=True)
        messages = [str(m) for m in response.context["messages"]]
        self.assertTrue(any("claude CLI not found" in m for m in messages))

    @patch("dashboard.views.get_configured_claude_code_client")
    @patch("dashboard.views.test_skill")
    def test_test_claude_code_shows_usage_limit_message(self, mock_test_skill, mock_get_client):
        mock_get_client.return_value = (Mock(), "")
        mock_test_skill.side_effect = ClaudeCodeUsageLimitedError("usage limit reached")
        response = self.client.post(reverse("dashboard:settings"), {"action": "test_claude_code"}, follow=True)
        messages = [str(m) for m in response.context["messages"]]
        self.assertTrue(any("usage limit" in m.lower() for m in messages))

    @patch("dashboard.views.is_customer_build", return_value=True)
    def test_claude_code_card_absent_in_customer_build(self, _mock_is_customer):
        # The dedicated card (detection/skill editor/Test button) is gone
        # (CC-14's real guarantee) — "Claude Code (personal)" as a routing
        # *choice* can still legitimately appear elsewhere on the page
        # (see core/settings_schema.py's comment on that known, documented gap).
        response = self.client.get(reverse("dashboard:settings"))
        self.assertNotIn("claude_code_detection", response.context)
        self.assertNotContains(response, "connection & skill (CC-01")
        self.assertNotContains(response, "Skill editor")

    @patch("dashboard.views.is_customer_build", return_value=True)
    def test_save_skill_is_a_no_op_in_customer_build(self, _mock_is_customer):
        write_skill("original", user=self.user)
        self.client.post(reverse("dashboard:settings"), {
            "action": "save_skill", "skill_text": "attempted override",
        })
        self.assertEqual(read_skill(), "original")

    @patch("dashboard.views.is_customer_build", return_value=True)
    def test_plain_save_cannot_touch_claude_code_settings_in_customer_build(self, _mock_is_customer):
        before = get_setting("ai_claude_code_enabled")
        self.client.post(reverse("dashboard:settings"), {
            "ai_claude_code_enabled": "on",
        })
        self.assertEqual(get_setting("ai_claude_code_enabled"), before)
