from unittest.mock import MagicMock, patch

from django.contrib.auth import get_user_model
from django.test import TestCase
from django.urls import reverse

from core.models import BotHeartbeat, BotProcess
from core.settings_store import get_setting, set_setting


class OverviewViewTests(TestCase):
    def setUp(self):
        self.user = get_user_model().objects.create_user(
            username="trader", password="correct-horse-battery"
        )

    def test_anonymous_user_is_redirected_to_login(self):
        response = self.client.get(reverse("dashboard:overview"))
        self.assertEqual(response.status_code, 302)
        self.assertIn(reverse("login"), response.url)

    def test_authenticated_user_sees_overview(self):
        self.client.force_login(self.user)
        response = self.client.get(reverse("dashboard:overview"))
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "Overview")

    def test_nav_bar_shows_bot_start_time_and_commit(self):
        BotHeartbeat.record_startup("abc123def4567890")
        self.client.force_login(self.user)

        with patch("core.context_processors.current_git_commit", return_value="abc123def4567890"):
            response = self.client.get(reverse("dashboard:overview"))

        self.assertContains(response, "Bot since")
        self.assertContains(response, "abc123d")
        self.assertNotContains(response, "Bot is running old code")

    def test_nav_bar_warns_when_the_bot_is_running_old_code(self):
        BotHeartbeat.record_startup("old0000000000000000000000000000000000000")
        self.client.force_login(self.user)

        with patch("core.context_processors.current_git_commit", return_value="new1111111111111111111111111111111111111"):
            response = self.client.get(reverse("dashboard:overview"))

        self.assertContains(response, "Bot is running old code, restart it.")

    def test_placeholder_pages_render(self):
        self.client.force_login(self.user)
        response = self.client.get(reverse("dashboard:settings"))
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "Settings")

    def test_session_override_is_off_by_default_and_shown(self):
        self.client.force_login(self.user)
        response = self.client.get(reverse("dashboard:overview"))
        self.assertContains(response, "Trade outside session (override)")

    def test_toggling_session_override_flips_the_setting(self):
        self.client.force_login(self.user)
        self.assertFalse(get_setting("strategy_ignore_session_window"))

        response = self.client.post(
            reverse("dashboard:overview"), {"action": "toggle_session_override"}, follow=True,
        )

        self.assertTrue(get_setting("strategy_ignore_session_window"))
        self.assertContains(response, "look for trades any time")

    def test_toggling_session_override_again_turns_it_back_off(self):
        self.client.force_login(self.user)
        set_setting("strategy_ignore_session_window", True)

        response = self.client.post(
            reverse("dashboard:overview"), {"action": "toggle_session_override"}, follow=True,
        )

        self.assertFalse(get_setting("strategy_ignore_session_window"))
        self.assertContains(response, "configured session times apply again")

    def test_overview_shows_a_start_bot_button_when_offline(self):
        self.client.force_login(self.user)
        response = self.client.get(reverse("dashboard:overview"))
        self.assertContains(response, "Start bot")

    def test_starting_the_bot_from_overview_spawns_and_tracks_a_process(self):
        self.client.force_login(self.user)
        fake_process = MagicMock(pid=1234)

        with patch("core.bot_process.subprocess.Popen", return_value=fake_process):
            response = self.client.post(reverse("dashboard:overview"), {"action": "start_bot"}, follow=True)

        self.assertEqual(BotProcess.current().pid, 1234)
        self.assertContains(response, "Bot started.")

    def test_starting_the_bot_refuses_a_second_launch_while_a_heartbeat_is_fresh(self):
        self.client.force_login(self.user)
        BotHeartbeat.beat(mt5_connected=True)

        with patch("core.bot_process.subprocess.Popen") as popen:
            response = self.client.post(reverse("dashboard:overview"), {"action": "start_bot"}, follow=True)

        popen.assert_not_called()
        self.assertContains(response, "already sending a heartbeat")

    def test_stopping_the_bot_signals_the_tracked_process(self):
        self.client.force_login(self.user)
        state = BotProcess.current()
        state.pid = 4321
        state.save()

        with patch("core.bot_process._is_alive", side_effect=[True, False, False]), \
             patch("core.bot_process.os.kill") as kill:
            response = self.client.post(reverse("dashboard:overview"), {"action": "stop_bot"}, follow=True)

        self.assertEqual(kill.call_count, 1)
        self.assertIsNone(BotProcess.current().pid)
        self.assertContains(response, "Bot stopped.")

    def test_kill_port_action_signals_whatever_is_listening(self):
        self.client.force_login(self.user)

        with patch("core.port_check.find_listener", return_value={"pid": 1, "command": "x", "port": 53535}), \
             patch("core.port_check.os.kill") as kill:
            response = self.client.post(reverse("dashboard:overview"), {"action": "kill_port"}, follow=True)

        kill.assert_called_once()
        self.assertContains(response, "Sent a stop signal")

    def test_kill_port_action_reports_when_nothing_is_there(self):
        self.client.force_login(self.user)

        with patch("core.port_check.find_listener", return_value=None):
            response = self.client.post(reverse("dashboard:overview"), {"action": "kill_port"}, follow=True)

        self.assertContains(response, "Nothing is using port")

    def test_overview_shows_a_port_conflict_warning_when_something_holds_the_bridge_port(self):
        self.client.force_login(self.user)
        conflict = {"pid": 42, "command": "stale_bot", "port": 53535}

        with patch("dashboard.views.port_check.find_listener", return_value=conflict):
            response = self.client.get(reverse("dashboard:overview"))

        self.assertContains(response, "Port 53535")
        self.assertContains(response, "stale_bot")

    def test_overview_skips_the_port_check_once_the_bot_is_tracked_as_running(self):
        self.client.force_login(self.user)
        state = BotProcess.current()
        state.pid = 1
        state.save()

        with patch("core.bot_process._is_alive", return_value=True), \
             patch("dashboard.views.port_check.find_listener") as find_listener:
            self.client.get(reverse("dashboard:overview"))

        find_listener.assert_not_called()

    def test_start_bot_redirects_to_next_when_posted_from_another_page(self):
        self.client.force_login(self.user)
        fake_process = MagicMock(pid=1234)

        with patch("core.bot_process.subprocess.Popen", return_value=fake_process):
            response = self.client.post(
                reverse("dashboard:overview"),
                {"action": "start_bot", "next": reverse("dashboard:signals")},
            )

        self.assertRedirects(response, reverse("dashboard:signals"))

    def test_start_bot_ignores_an_unsafe_next_value(self):
        self.client.force_login(self.user)
        fake_process = MagicMock(pid=1234)

        with patch("core.bot_process.subprocess.Popen", return_value=fake_process):
            response = self.client.post(
                reverse("dashboard:overview"),
                {"action": "start_bot", "next": "https://evil.example/"},
            )

        self.assertRedirects(response, reverse("dashboard:overview"))
