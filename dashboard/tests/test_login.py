from django.contrib.auth import get_user_model
from django.test import TestCase
from django.urls import reverse

from core.models import AuditLog, LoginAttempt


class LoginTests(TestCase):
    def setUp(self):
        self.user = get_user_model().objects.create_user(
            username="trader", password="correct-horse-battery"
        )

    def test_login_page_loads(self):
        response = self.client.get(reverse("login"))
        self.assertEqual(response.status_code, 200)

    def test_wrong_password_is_rejected_and_audited(self):
        response = self.client.post(
            reverse("login"), {"username": "trader", "password": "wrong"}
        )
        self.assertEqual(response.status_code, 200)
        self.assertFalse(response.context["user"].is_authenticated)
        self.assertTrue(LoginAttempt.objects.filter(username="trader", successful=False).exists())
        self.assertTrue(AuditLog.objects.filter(action="login_failed").exists())

    def test_correct_password_logs_in_and_audits(self):
        response = self.client.post(
            reverse("login"),
            {"username": "trader", "password": "correct-horse-battery"},
        )
        self.assertRedirects(response, reverse("dashboard:overview"))
        self.assertTrue(AuditLog.objects.filter(action="login_success").exists())

    def test_lockout_after_five_failures(self):
        for _ in range(5):
            self.client.post(reverse("login"), {"username": "trader", "password": "wrong"})

        response = self.client.post(
            reverse("login"),
            {"username": "trader", "password": "correct-horse-battery"},
        )
        self.assertContains(response, "Too many failed sign-ins")
        self.assertFalse(response.context["user"].is_authenticated)
