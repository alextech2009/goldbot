from django.contrib.auth import get_user_model
from django.test import TestCase
from django.urls import reverse

from backtest.models import BacktestRun


class BacktestViewTests(TestCase):
    def setUp(self):
        self.user = get_user_model().objects.create_user(username="backtester", password="correct-horse-battery")
        self.url = reverse("dashboard:backtest")

    def test_anonymous_user_is_redirected_to_login(self):
        response = self.client.get(self.url)
        self.assertEqual(response.status_code, 302)
        self.assertIn(reverse("login"), response.url)

    def test_authenticated_user_sees_the_empty_state(self):
        self.client.force_login(self.user)
        response = self.client.get(self.url)
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "No backtests run yet")

    def test_submitting_queues_a_backtest_run(self):
        self.client.force_login(self.user)
        response = self.client.post(self.url, {"symbol": "XAUUSDm", "months": "3"})
        self.assertRedirects(response, self.url)
        run = BacktestRun.objects.get()
        self.assertEqual(run.symbol, "XAUUSDm")
        self.assertEqual(run.months, 3)
        self.assertEqual(run.status, "pending")
        self.assertEqual(run.requested_by, self.user)

    def test_months_is_clamped_to_the_1_to_6_range(self):
        self.client.force_login(self.user)
        self.client.post(self.url, {"symbol": "XAUUSDm", "months": "99"})
        self.assertEqual(BacktestRun.objects.get().months, 6)

    def test_missing_symbol_is_rejected(self):
        self.client.force_login(self.user)
        self.client.post(self.url, {"symbol": "", "months": "3"})
        self.assertEqual(BacktestRun.objects.count(), 0)

    def test_a_done_run_shows_its_results(self):
        BacktestRun.objects.create(
            symbol="XAUUSDm", months=3, status="done",
            results={
                "starting_balance": 1000.0, "ending_balance": 1100.0,
                "overall": {"count": 10, "win_rate_pct": 60.0, "profit_factor": 1.8, "expectancy_usd": 10.0, "max_drawdown_usd": 30.0},
                "in_sample": {"count": 7, "win_rate_pct": 57.0, "profit_factor": 1.7, "expectancy_usd": 9.0},
                "out_of_sample": {"count": 3, "win_rate_pct": 66.0, "profit_factor": 2.0, "expectancy_usd": 12.0},
            },
        )
        self.client.force_login(self.user)
        response = self.client.get(self.url)
        self.assertContains(response, "1100.00")

    def test_a_failed_run_shows_its_error(self):
        BacktestRun.objects.create(symbol="XAUUSDm", months=3, status="failed", error="No cached symbol spec yet.")
        self.client.force_login(self.user)
        response = self.client.get(self.url)
        self.assertContains(response, "No cached symbol spec yet.")
