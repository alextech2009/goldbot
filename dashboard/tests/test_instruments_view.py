from django.contrib.auth import get_user_model
from django.test import TestCase
from django.urls import reverse

from core.models import AuditLog, InstrumentSettings
from news.symbols import CANONICAL_SYMBOLS


class InstrumentsViewTests(TestCase):
    def setUp(self):
        self.user = get_user_model().objects.create_user(
            username="trader", password="correct-horse-battery"
        )
        self.client.force_login(self.user)

    def test_anonymous_user_is_redirected(self):
        self.client.logout()
        response = self.client.get(reverse("dashboard:instruments"))
        self.assertEqual(response.status_code, 302)

    def test_page_lists_every_canonical_symbol(self):
        response = self.client.get(reverse("dashboard:instruments"))
        self.assertEqual(response.status_code, 200)
        for symbol in CANONICAL_SYMBOLS:
            self.assertContains(response, symbol)
        self.assertEqual(InstrumentSettings.objects.count(), len(CANONICAL_SYMBOLS))

    def test_page_shows_the_new_symbols_as_signals_only_by_default(self):
        response = self.client.get(reverse("dashboard:instruments"))
        btc = InstrumentSettings.for_symbol("BTCUSD")
        self.assertEqual(btc.mode, "signals_only")
        self.assertContains(response, "Signals only")

    def test_saving_switches_mode_and_logs_an_audit_entry(self):
        InstrumentSettings.for_symbol("BTCUSD")
        response = self.client.post(reverse("dashboard:instruments"), {
            "symbol": "BTCUSD", "enabled": "on", "mode": "auto",
            "max_spread_points": "", "min_confidence_pct": "",
            "max_risk_pct": "1.5", "session_start": "", "session_end": "",
            "news_categories": "",
        })
        self.assertRedirects(response, reverse("dashboard:instruments"))
        btc = InstrumentSettings.objects.get(symbol="BTCUSD")
        self.assertEqual(btc.mode, "auto")
        self.assertEqual(btc.max_risk_pct, 1.5)
        self.assertTrue(AuditLog.objects.filter(action="instrument_settings_changed").exists())

    def test_saving_with_blank_overrides_clears_them(self):
        instrument = InstrumentSettings.for_symbol("BTCUSD")
        instrument.max_risk_pct = 3.0
        instrument.save()

        self.client.post(reverse("dashboard:instruments"), {
            "symbol": "BTCUSD", "enabled": "on", "mode": "signals_only",
            "max_spread_points": "", "min_confidence_pct": "",
            "max_risk_pct": "", "session_start": "", "session_end": "",
            "news_categories": "",
        })
        instrument.refresh_from_db()
        self.assertIsNone(instrument.max_risk_pct)

    def test_unchecking_enabled_disables_the_symbol(self):
        InstrumentSettings.for_symbol("USDJPY")
        self.client.post(reverse("dashboard:instruments"), {
            "symbol": "USDJPY", "mode": "signals_only",
            "max_spread_points": "", "min_confidence_pct": "",
            "max_risk_pct": "", "session_start": "", "session_end": "",
            "news_categories": "",
        })  # "enabled" omitted, like an unchecked checkbox
        instrument = InstrumentSettings.objects.get(symbol="USDJPY")
        self.assertFalse(instrument.enabled)
