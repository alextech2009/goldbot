from django.contrib.auth import get_user_model
from django.test import TestCase
from django.urls import reverse
from django.utils import timezone

from signals.models import Signal, SignalEvent


def _make_signal(status="active", **overrides):
    base = {
        "symbol": "EURUSDm", "direction": "buy", "entry_price": 1.0500, "sl_price": 1.0490,
        "risk_status": "GREEN", "risk_reason": "ok", "suggested_volume": 0.1,
        "expires_at": timezone.now() + timezone.timedelta(hours=1), "mode": "signals_only",
        "status": status,
    }
    base.update(overrides)
    return Signal.objects.create(**base)


class SignalsViewTests(TestCase):
    def setUp(self):
        self.user = get_user_model().objects.create_user(username="trader", password="correct-horse-battery")
        self.url = reverse("dashboard:signals")

    def test_anonymous_user_is_redirected_to_login(self):
        response = self.client.get(self.url)
        self.assertEqual(response.status_code, 302)
        self.assertIn(reverse("login"), response.url)

    def test_lists_only_active_signals(self):
        active = _make_signal(status="active")
        _make_signal(status="expired")
        _make_signal(status="rejected")

        self.client.force_login(self.user)
        response = self.client.get(self.url)

        self.assertEqual(response.status_code, 200)
        self.assertEqual(list(response.context["active_signals"]), [active])

    def test_renders_without_error_with_no_signals(self):
        self.client.force_login(self.user)
        response = self.client.get(self.url)
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "No active signals")

    def test_cancel_transitions_status_and_logs_an_event(self):
        sig = _make_signal(status="active")
        self.client.force_login(self.user)

        response = self.client.post(self.url, {"signal_id": sig.id})

        self.assertRedirects(response, self.url)
        sig.refresh_from_db()
        self.assertEqual(sig.status, "cancelled")
        self.assertTrue(SignalEvent.objects.filter(signal=sig, event_type="cancelled").exists())

    def test_cancel_only_affects_active_signals(self):
        sig = _make_signal(status="expired")
        self.client.force_login(self.user)

        response = self.client.post(self.url, {"signal_id": sig.id})

        self.assertEqual(response.status_code, 404)
        sig.refresh_from_db()
        self.assertEqual(sig.status, "expired")
