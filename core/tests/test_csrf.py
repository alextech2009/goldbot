"""TEST-03: CSRF protection is on CsrfViewMiddleware's default, not opted
out of anywhere (confirmed by the absence of @csrf_exempt in the codebase),
but nothing had ever exercised it with a real CSRF-enforcing client.
"""
from django.contrib.auth import get_user_model
from django.test import Client, TestCase
from django.urls import reverse


class CsrfEnforcementTests(TestCase):
    def setUp(self):
        self.user = get_user_model().objects.create_user(
            username="trader", password="correct-horse-battery"
        )
        self.csrf_client = Client(enforce_csrf_checks=True)
        self.csrf_client.force_login(self.user)

    def test_a_post_without_a_csrf_token_is_rejected(self):
        response = self.csrf_client.post(reverse("dashboard:settings"), {
            "notifications_sound_enabled": "on",
        })
        self.assertEqual(response.status_code, 403)

    def test_a_post_with_the_real_csrf_token_succeeds(self):
        response = self.csrf_client.get(reverse("dashboard:settings"))
        token = response.cookies["csrftoken"].value

        response = self.csrf_client.post(
            reverse("dashboard:settings"),
            {"notifications_sound_enabled": "on", "csrfmiddlewaretoken": token},
        )
        self.assertEqual(response.status_code, 302)
