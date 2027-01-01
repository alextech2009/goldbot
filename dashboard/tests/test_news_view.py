from django.contrib.auth import get_user_model
from django.test import TestCase
from django.urls import reverse

from news.models import CalendarEvent, Headline, HeadlineSymbolEffect, NewsScoreSnapshot


class NewsViewTests(TestCase):
    def setUp(self):
        self.user = get_user_model().objects.create_user(
            username="newswatcher", password="correct-horse-battery"
        )
        self.url = reverse("dashboard:news")

    def test_anonymous_user_is_redirected_to_login(self):
        response = self.client.get(self.url)
        self.assertEqual(response.status_code, 302)
        self.assertIn(reverse("login"), response.url)

    def test_authenticated_user_sees_news_page(self):
        self.client.force_login(self.user)
        response = self.client.get(self.url)
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "Headlines")

    def test_page_shows_an_analyzed_headline(self):
        self.client.force_login(self.user)
        headline = Headline.objects.create(
            source="Reuters",
            headline="Gold rallies on safe-haven demand",
            url="https://example.com/1",
            content_hash="hash1",
            analyzed=True,
            impact_score=70,
            confidence_pct=80,
            trade_effect="supports",
        )
        HeadlineSymbolEffect.objects.create(headline=headline, symbol="XAUUSD", affects=True, direction="bullish")
        response = self.client.get(self.url)
        self.assertContains(response, "Gold rallies on safe-haven demand")

    def test_page_hides_an_unanalyzed_headline(self):
        self.client.force_login(self.user)
        Headline.objects.create(
            source="Reuters",
            headline="Unprocessed headline",
            url="https://example.com/2",
            content_hash="hash2",
            analyzed=False,
        )
        response = self.client.get(self.url)
        self.assertNotContains(response, "Unprocessed headline")

    def test_page_shows_an_upcoming_calendar_event(self):
        self.client.force_login(self.user)
        from datetime import timedelta

        from django.utils import timezone

        CalendarEvent.objects.create(
            external_id="nfp-1",
            event_time=timezone.now() + timedelta(hours=2),
            country="US",
            currency="USD",
            title="Non-Farm Payrolls",
            impact="high",
            status="confirmed",
            pairs="XAU/USD EUR/USD",
            gold_relevant=True,
        )
        response = self.client.get(self.url)
        self.assertContains(response, "Non-Farm Payrolls")

    def test_page_includes_a_score_snapshot(self):
        self.client.force_login(self.user)
        NewsScoreSnapshot.objects.create(symbol="XAUUSD", score=42.0)
        response = self.client.get(self.url)
        self.assertEqual(response.status_code, 200)
