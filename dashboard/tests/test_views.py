from django.contrib.auth import get_user_model
from django.test import TestCase
from django.urls import reverse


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
