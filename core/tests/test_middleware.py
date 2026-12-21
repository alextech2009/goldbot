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
