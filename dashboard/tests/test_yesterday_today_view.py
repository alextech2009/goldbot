from django.contrib.auth import get_user_model
from django.test import TestCase
from django.urls import reverse
from django.utils import timezone

from priceaction.models import PriceActionSnapshot


class YesterdayTodayViewTests(TestCase):
    def setUp(self):
        self.user = get_user_model().objects.create_user(username="pa_viewer", password="correct-horse-battery")
        self.url = reverse("dashboard:yesterday_today")

    def test_anonymous_user_is_redirected_to_login(self):
        response = self.client.get(self.url)
        self.assertEqual(response.status_code, 302)
        self.assertIn(reverse("login"), response.url)

    def test_shows_a_wait_message_with_no_snapshot_yet(self):
        self.client.force_login(self.user)
        response = self.client.get(self.url, {"symbol": "XAUUSDm"})
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "No price-action summary yet")

    def test_shows_the_narrative_and_levels_for_a_stored_snapshot(self):
        PriceActionSnapshot.objects.create(
            symbol="XAUUSDm", computed_at=timezone.now(),
            summary={
                "narrative": "Yesterday was a strong bull day.",
                "day": {
                    "available": True,
                    "yesterday": {"label": "strong_bull", "range_adr": 1.3, "close_zone": "top"},
                    "days": [
                        {"label": "strong_bull", "open": 100, "high": 110, "low": 99, "close": 109},
                    ],
                },
                "hour": {"available": False, "reason": "not enough completed H1 candles"},
                "energy": {"available": True, "energy": 80, "label": "above normal for this hour", "today_range_adr": 0.9},
                "levels": {"y_high": 110.0, "y_low": 99.0},
                "patterns": [{"timeframe": "M15", "type": "pin_bar", "direction": "bullish", "level": "y_high", "level_price": 110.0}],
            },
        )
        self.client.force_login(self.user)
        response = self.client.get(self.url, {"symbol": "XAUUSDm"})
        self.assertContains(response, "Yesterday was a strong bull day.")
        self.assertContains(response, "strong_bull")
        self.assertContains(response, "y_high")
        self.assertContains(response, "pin_bar")
        self.assertEqual(len(response.context["day_candles"]), 1)
