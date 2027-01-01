from django.contrib.auth import get_user_model
from django.test import TestCase
from django.urls import reverse
from django.utils import timezone

from core.models import AuditLog, InstrumentSettings, Tick
from core.settings_store import set_setting
from journal.models import Trade
from marketdata.models import SymbolSpec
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

    def test_page_has_one_select_button_and_one_panel_per_symbol(self):
        response = self.client.get(reverse("dashboard:instruments"))
        content = response.content.decode()
        for symbol in CANONICAL_SYMBOLS:
            self.assertIn(f'data-symbol="{symbol}"', content)
        self.assertEqual(content.count('class="instrument-tab-btn"'), len(CANONICAL_SYMBOLS))
        self.assertEqual(content.count('class="instrument-panel"'), len(CANONICAL_SYMBOLS))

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

    def test_current_spread_is_shown_from_the_latest_tick(self):
        SymbolSpec.objects.create(
            symbol="XAUUSDm", point=0.01, contract_size=100.0, tick_value=1.0, trade_stops_level=50,
            volume_min=0.01, volume_max=50.0, volume_step=0.01,
        )
        Tick.objects.create(symbol="XAUUSDm", bid=2650.00, ask=2650.30)  # 30 points
        response = self.client.get(reverse("dashboard:instruments"))
        self.assertContains(response, "30.0 pts")

    def test_session_status_reflects_the_override_setting(self):
        set_setting("strategy_ignore_session_window", True)
        response = self.client.get(reverse("dashboard:instruments"))
        self.assertContains(response, "Session open")
        self.assertNotContains(response, "Session closed")

    def test_todays_pnl_sums_only_trades_closed_today(self):
        now = timezone.now()
        Trade.objects.create(
            symbol="XAUUSDm", direction="buy", volume=0.01, open_price=2650.0, close_price=2660.0,
            opened_at=now, closed_at=now, pnl=42.0,
        )
        response = self.client.get(reverse("dashboard:instruments"))
        self.assertContains(response, "$42.00")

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
