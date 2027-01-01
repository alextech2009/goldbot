from django.contrib.auth import get_user_model
from django.test import TestCase
from django.urls import reverse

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
