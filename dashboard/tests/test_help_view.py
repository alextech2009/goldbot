from django.contrib.auth import get_user_model
from django.test import TestCase
from django.urls import reverse


class HelpViewTests(TestCase):
    def setUp(self):
        self.user = get_user_model().objects.create_user(
            username="trader", password="correct-horse-battery"
        )
        self.client.force_login(self.user)

    def test_page_renders_with_glossary(self):
        response = self.client.get(reverse("dashboard:help"))
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "ATR")
        self.assertContains(response, "Drawdown")
