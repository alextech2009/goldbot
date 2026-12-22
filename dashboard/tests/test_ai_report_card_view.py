from django.contrib.auth import get_user_model
from django.test import TestCase
from django.urls import reverse

from ai.models import AiCallLog, PredictionOutcome, TradePlan


class AiReportCardViewTests(TestCase):
    def setUp(self):
        self.user = get_user_model().objects.create_user(username="reportcard", password="correct-horse-battery")
        self.url = reverse("dashboard:ai_report_card")

    def test_anonymous_user_is_redirected_to_login(self):
        response = self.client.get(self.url)
        self.assertEqual(response.status_code, 302)
        self.assertIn(reverse("login"), response.url)

    def test_authenticated_user_sees_the_page(self):
        self.client.force_login(self.user)
        response = self.client.get(self.url)
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "AI Report Card")
        self.assertContains(response, "estimate")

    def test_page_reflects_an_evaluated_prediction(self):
        plan = TradePlan.objects.create(symbol="XAUUSD", bias="bullish", confidence_pct=70.0, reason="r")
        PredictionOutcome.objects.create(trade_plan=plan, evaluated_4h=True, correct_4h=True)
        self.client.force_login(self.user)
        response = self.client.get(self.url)
        self.assertEqual(response.context["accuracy_by_symbol"]["XAUUSD"]["hit_rate_4h_pct"], 100.0)

    def test_page_shows_todays_call_budget(self):
        AiCallLog.objects.create(purpose="trade_plan", success=True)
        self.client.force_login(self.user)
        response = self.client.get(self.url)
        self.assertEqual(response.context["call_budget"]["calls_today"], 1)
