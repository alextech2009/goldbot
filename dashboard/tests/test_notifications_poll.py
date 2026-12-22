from django.contrib.auth import get_user_model
from django.test import TestCase
from django.urls import reverse

from core.models import NotificationEvent


class NotificationsPollTests(TestCase):
    def setUp(self):
        self.user = get_user_model().objects.create_user(
            username="trader", password="correct-horse-battery"
        )
        self.client.force_login(self.user)

    def test_anonymous_request_is_redirected(self):
        self.client.logout()
        response = self.client.get(reverse("dashboard:notifications_poll"))
        self.assertEqual(response.status_code, 302)

    def test_returns_events_after_since_id(self):
        e1 = NotificationEvent.objects.create(kind="trade_opened", symbol="XAUUSDm", message="Opened.")
        e2 = NotificationEvent.objects.create(kind="trade_closed", symbol="XAUUSDm", message="Closed.")

        response = self.client.get(reverse("dashboard:notifications_poll"), {"since": e1.id})
        data = response.json()
        self.assertEqual(len(data["events"]), 1)
        self.assertEqual(data["events"][0]["id"], e2.id)
        self.assertEqual(data["last_id"], e2.id)

    def test_no_new_events_returns_empty_list(self):
        e1 = NotificationEvent.objects.create(kind="trade_opened", symbol="XAUUSDm", message="Opened.")
        response = self.client.get(reverse("dashboard:notifications_poll"), {"since": e1.id})
        data = response.json()
        self.assertEqual(data["events"], [])
        self.assertEqual(data["last_id"], e1.id)
