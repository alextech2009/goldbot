from django.contrib.auth import get_user_model
from django.test import TestCase
from django.urls import reverse

from core.models import AuditLog
from strategy.models import Signal


class LogsViewTests(TestCase):
    def setUp(self):
        self.user = get_user_model().objects.create_user(
            username="trader", password="correct-horse-battery"
        )
        self.client.force_login(self.user)
        Signal.objects.create(symbol="XAUUSDm", direction="buy", took_trade=True, reason="")
        Signal.objects.create(symbol="EURUSDm", direction="sell", took_trade=False, reason="spread too wide")
        AuditLog.objects.create(user=self.user, action="login_success", detail="")

    def test_page_renders_signals_and_audit_log(self):
        response = self.client.get(reverse("dashboard:logs"))
        self.assertEqual(response.status_code, 200)
        self.assertEqual(len(response.context["signals"]), 2)
        self.assertGreaterEqual(len(response.context["audit_log"]), 1)

    def test_filter_by_symbol(self):
        response = self.client.get(reverse("dashboard:logs"), {"symbol": "XAUUSDm"})
        self.assertEqual(len(response.context["signals"]), 1)

    def test_filter_by_outcome_skipped(self):
        response = self.client.get(reverse("dashboard:logs"), {"outcome": "skipped"})
        self.assertEqual(len(response.context["signals"]), 1)
        self.assertEqual(response.context["signals"][0].symbol, "EURUSDm")
