from django.contrib.auth import get_user_model
from django.test import TestCase
from django.urls import reverse

from core.models import Command


class TradeViewTests(TestCase):
    def setUp(self):
        self.user = get_user_model().objects.create_user(
            username="trader", password="correct-horse-battery"
        )
        self.url = reverse("dashboard:trade")

    def test_anonymous_user_is_redirected_to_login(self):
        response = self.client.get(self.url)
        self.assertEqual(response.status_code, 302)
        self.assertIn(reverse("login"), response.url)

    def test_authenticated_user_sees_trade_page(self):
        self.client.force_login(self.user)
        response = self.client.get(self.url)
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "Manual trade")

    def test_buy_queues_a_command(self):
        self.client.force_login(self.user)
        response = self.client.post(self.url, {"action": "buy", "symbol": "XAUUSDm"})
        self.assertRedirects(response, self.url)
        command = Command.objects.get()
        self.assertEqual(command.action, "buy")
        self.assertEqual(command.symbol, "XAUUSDm")
        self.assertEqual(command.created_by, self.user)
        self.assertEqual(command.status, "pending")

    def test_buy_preserves_the_symbol_suffix_case(self):
        # MT5 broker suffixes are case-sensitive (e.g. "XAUUSDm" vs "XAUUSDM"
        # is a different, unknown symbol), so the view must not upper() it.
        self.client.force_login(self.user)
        self.client.post(self.url, {"action": "buy", "symbol": "XAUUSDm"})
        self.assertEqual(Command.objects.get().symbol, "XAUUSDm")

    def test_sell_queues_a_command(self):
        self.client.force_login(self.user)
        self.client.post(self.url, {"action": "sell", "symbol": "EURUSD"})
        command = Command.objects.get()
        self.assertEqual(command.action, "sell")
        self.assertEqual(command.symbol, "EURUSD")

    def test_buy_without_a_symbol_is_rejected(self):
        self.client.force_login(self.user)
        self.client.post(self.url, {"action": "buy", "symbol": ""})
        self.assertEqual(Command.objects.count(), 0)

    def test_close_all_queues_a_command(self):
        self.client.force_login(self.user)
        self.client.post(self.url, {"action": "close_all"})
        command = Command.objects.get()
        self.assertEqual(command.action, "close_all")
        self.assertEqual(command.symbol, "")

    def test_pause_queues_a_command(self):
        self.client.force_login(self.user)
        self.client.post(self.url, {"action": "pause"})
        self.assertEqual(Command.objects.get().action, "pause")

    def test_resume_queues_a_command(self):
        self.client.force_login(self.user)
        self.client.post(self.url, {"action": "resume"})
        self.assertEqual(Command.objects.get().action, "resume")

    def test_unknown_action_queues_nothing(self):
        self.client.force_login(self.user)
        self.client.post(self.url, {"action": "nonsense"})
        self.assertEqual(Command.objects.count(), 0)

    def test_page_shows_recent_activity(self):
        self.client.force_login(self.user)
        Command.objects.create(created_by=self.user, action="pause")
        response = self.client.get(self.url)
        self.assertContains(response, "Pause")
