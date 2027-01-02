from django.contrib.auth import get_user_model
from django.test import TestCase
from django.urls import reverse

from ai.models import Briefing
from core.models import Command
from core.settings_store import set_setting


class BriefingViewTests(TestCase):
    def setUp(self):
        self.user = get_user_model().objects.create_user(
            username="briefed", password="correct-horse-battery"
        )
        self.url = reverse("dashboard:briefing")

    def test_anonymous_user_is_redirected_to_login(self):
        response = self.client.get(self.url)
        self.assertEqual(response.status_code, 302)
        self.assertIn(reverse("login"), response.url)

    def test_authenticated_user_sees_empty_state_with_no_briefing(self):
        self.client.force_login(self.user)
        response = self.client.get(self.url)
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "No briefing yet")

    def test_page_shows_the_latest_briefing(self):
        self.client.force_login(self.user)
        Briefing.objects.create(
            symbol="XAUUSD",
            drivers="Safe-haven flows are dominating.",
            big_players="Central banks are accumulating.",
            scenarios=[
                {"label": "bullish", "probability_pct": 40, "trigger": "break above 2650", "target_zone": "2680"},
                {"label": "base", "probability_pct": 35, "trigger": "range-bound", "target_zone": "2630-2650"},
                {"label": "bearish", "probability_pct": 25, "trigger": "break below 2620", "target_zone": "2590"},
            ],
            key_levels=[{"label": "Recent swing high", "price": 2660.0}],
            stay_out_reason="Avoid trading into the FOMC statement.",
        )
        response = self.client.get(self.url)
        self.assertContains(response, "Safe-haven flows are dominating.")
        self.assertContains(response, "Avoid trading into the FOMC statement.")

    def test_generate_now_queues_a_command(self):
        self.client.force_login(self.user)
        response = self.client.post(self.url, {"symbol": "XAUUSDm"})
        self.assertRedirects(response, f"{self.url}?tab=XAUUSDm")
        command = Command.objects.get()
        self.assertEqual(command.action, "generate_briefing")
        self.assertEqual(command.symbol, "XAUUSDm")
        self.assertEqual(command.created_by, self.user)

    def test_generate_now_without_a_symbol_is_rejected(self):
        self.client.force_login(self.user)
        self.client.post(self.url, {"symbol": ""})
        self.assertEqual(Command.objects.count(), 0)

    def test_defaults_to_the_first_active_symbol_as_a_tab(self):
        self.client.force_login(self.user)
        response = self.client.get(self.url)
        self.assertEqual(response.context["tab"], "XAUUSDm")
        self.assertContains(response, 'class="tab-link active">XAUUSDm<')

    def test_one_tab_per_active_symbol_and_an_off_symbol_has_none(self):
        set_setting("active_symbols", ["XAUUSDm", "EURUSDm"])
        self.client.force_login(self.user)
        response = self.client.get(self.url)
        self.assertContains(response, ">XAUUSDm<")
        self.assertContains(response, ">EURUSDm<")
        self.assertNotContains(response, ">USDJPYm<")
        self.assertNotContains(response, ">BTCUSDm<")

    def test_selecting_a_tab_shows_that_symbols_briefing(self):
        Briefing.objects.create(symbol="XAUUSD", drivers="Gold driver.")
        Briefing.objects.create(symbol="EURUSD", drivers="Euro driver.")
        self.client.force_login(self.user)

        response = self.client.get(self.url, {"tab": "EURUSDm"})
        self.assertEqual(response.context["tab"], "EURUSDm")
        self.assertContains(response, "Euro driver.")
        self.assertNotContains(response, "Gold driver.")

    def test_an_unknown_tab_falls_back_to_the_first_active_symbol(self):
        self.client.force_login(self.user)
        response = self.client.get(self.url, {"tab": "NOTREAL"})
        self.assertEqual(response.context["tab"], "XAUUSDm")
