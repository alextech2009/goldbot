from datetime import timedelta

from django.contrib.auth import get_user_model
from django.test import TestCase
from django.urls import reverse
from django.utils import timezone

from journal.models import Trade


def _closed_trade(symbol="XAUUSDm", direction="buy", pnl=10.0, r_multiple=1.0, source=""):
    now = timezone.now()
    return Trade.objects.create(
        symbol=symbol, direction=direction, volume=0.01, open_price=2650.0, close_price=2660.0,
        opened_at=now - timedelta(minutes=30), closed_at=now, pnl=pnl, r_multiple=r_multiple,
        source=source,
    )


class HistoryViewTests(TestCase):
    def setUp(self):
        self.user = get_user_model().objects.create_user(username="historian", password="correct-horse-battery")
        self.url = reverse("dashboard:history")

    def test_anonymous_user_is_redirected_to_login(self):
        response = self.client.get(self.url)
        self.assertEqual(response.status_code, 302)
        self.assertIn(reverse("login"), response.url)

    def test_authenticated_user_sees_the_empty_state(self):
        self.client.force_login(self.user)
        response = self.client.get(self.url)
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "No closed trades yet")

    def test_page_shows_a_closed_trade_and_its_summary(self):
        _closed_trade(pnl=50.0)
        self.client.force_login(self.user)
        response = self.client.get(self.url)
        self.assertContains(response, "XAUUSDm")
        self.assertEqual(response.context["summary"]["count"], 1)

    def test_symbol_filter_excludes_other_symbols(self):
        _closed_trade(symbol="XAUUSDm")
        _closed_trade(symbol="EURUSDm")
        self.client.force_login(self.user)
        response = self.client.get(self.url, {"symbol": "XAUUSDm"})
        assert response.context["summary"]["count"] == 1

    def test_per_symbol_stats_isolates_each_active_symbol(self):
        _closed_trade(symbol="XAUUSDm", pnl=50.0)
        _closed_trade(symbol="EURUSDm", pnl=-20.0)
        self.client.force_login(self.user)
        response = self.client.get(self.url)
        stats = response.context["per_symbol_stats"]
        self.assertEqual(stats["XAUUSDm"]["count"], 1)
        self.assertEqual(stats["EURUSDm"]["count"], 1)
        self.assertContains(response, "Per-symbol performance")

    def test_csv_export_returns_a_header_and_one_row(self):
        _closed_trade(pnl=25.0)
        self.client.force_login(self.user)
        response = self.client.get(self.url, {"export": "csv"})
        self.assertEqual(response["Content-Type"], "text/csv")
        body = response.content.decode()
        lines = body.strip().split("\r\n")
        assert lines[0].startswith("opened_at")
        assert len(lines) == 2

    def test_override_trades_are_summarized_separately_from_everything_else(self):
        _closed_trade(pnl=50.0, r_multiple=2.0, source="manual_override")
        _closed_trade(pnl=-10.0, r_multiple=-1.0, source="manual_override")
        _closed_trade(pnl=30.0, r_multiple=1.0)
        self.client.force_login(self.user)
        response = self.client.get(self.url)
        self.assertEqual(response.context["override_summary"]["count"], 2)
        self.assertEqual(response.context["non_override_summary"]["count"], 1)
        self.assertContains(response, "Overrides vs. everything else")

    def test_no_override_section_when_there_are_no_override_trades(self):
        _closed_trade(pnl=30.0)
        self.client.force_login(self.user)
        response = self.client.get(self.url)
        self.assertEqual(response.context["override_summary"]["count"], 0)
        self.assertNotContains(response, "Overrides vs. everything else")

    def test_override_summary_respects_the_symbol_filter(self):
        _closed_trade(symbol="XAUUSDm", pnl=50.0, source="manual_override")
        _closed_trade(symbol="EURUSDm", pnl=-10.0, source="manual_override")
        self.client.force_login(self.user)
        response = self.client.get(self.url, {"symbol": "XAUUSDm"})
        self.assertEqual(response.context["override_summary"]["count"], 1)
