import time

from django.contrib.auth import get_user_model
from django.test import TestCase
from django.urls import reverse


class IdleTimeoutTests(TestCase):
    def setUp(self):
        self.user = get_user_model().objects.create_user(
            username="trader", password="correct-horse-battery"
        )
        self.client.force_login(self.user)

    def test_recent_activity_keeps_session_alive(self):
        session = self.client.session
        session["last_activity"] = time.time()
        session.save()

        response = self.client.get(reverse("dashboard:overview"))
        self.assertEqual(response.status_code, 200)

    def test_stale_session_is_logged_out(self):
        session = self.client.session
        session["last_activity"] = time.time() - 60 * 60  # 1 hour ago, > 30 min default
        session.save()

        response = self.client.get(reverse("dashboard:overview"))
        self.assertEqual(response.status_code, 302)
        self.assertIn(reverse("login"), response.url)


class ContentSecurityPolicyTests(TestCase):
    def setUp(self):
        self.user = get_user_model().objects.create_user(
            username="trader", password="correct-horse-battery"
        )
        self.client.force_login(self.user)

    def test_every_response_carries_a_strict_csp_header(self):
        response = self.client.get(reverse("dashboard:overview"))
        csp = response["Content-Security-Policy"]
        self.assertIn("default-src 'self'", csp)
        self.assertIn("script-src 'self'", csp)
        self.assertIn("frame-ancestors 'none'", csp)
        self.assertIn("object-src 'none'", csp)


class FirstRunRedirectTests(TestCase):
    """FR-SET-02: an anonymous visitor is only ever sent to the setup
    wizard when zero users exist at all — never once any user has been
    created, even if they're not the one currently logged in.
    """

    def test_anonymous_visitor_is_redirected_when_no_users_exist(self):
        response = self.client.get(reverse("dashboard:overview"))
        self.assertRedirects(response, reverse("dashboard:setup_wizard"))

    def test_setup_wizard_itself_is_not_redirected(self):
        response = self.client.get(reverse("dashboard:setup_wizard"))
        self.assertEqual(response.status_code, 200)

    def test_anonymous_visitor_is_not_redirected_once_a_user_exists(self):
        get_user_model().objects.create_user(username="trader", password="correct-horse-battery")
        response = self.client.get(reverse("dashboard:overview"))
        self.assertEqual(response.status_code, 302)
        self.assertIn(reverse("login"), response.url)
