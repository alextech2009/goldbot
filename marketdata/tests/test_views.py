from django.contrib.auth import get_user_model
from django.test import TestCase
from django.urls import reverse

from marketdata.models import CandleBar


class CandlesViewTests(TestCase):
    def setUp(self):
        self.user = get_user_model().objects.create_user(username="trader", password="correct-horse-battery")
        self.client.force_login(self.user)
        for i in range(5):
            CandleBar.objects.create(
                symbol="XAUUSDm", timeframe="M15", time=1000 + i * 900,
                open=2650 + i, high=2651 + i, low=2649 + i, close=2650.5 + i, volume=10,
            )

    def test_requires_login(self):
        self.client.logout()
        response = self.client.get(reverse("marketdata:candles"))
        self.assertEqual(response.status_code, 302)

    def test_returns_candles_oldest_first(self):
        response = self.client.get(reverse("marketdata:candles"), {"symbol": "XAUUSDm", "timeframe": "M15"})
        data = response.json()
        self.assertEqual(len(data["candles"]), 5)
        times = [c["time"] for c in data["candles"]]
        self.assertEqual(times, sorted(times))

    def test_rejects_unknown_timeframe(self):
        response = self.client.get(reverse("marketdata:candles"), {"symbol": "XAUUSDm", "timeframe": "M30"})
        self.assertEqual(response.status_code, 400)

    def test_unknown_symbol_returns_empty_list(self):
        response = self.client.get(reverse("marketdata:candles"), {"symbol": "BTCUSD", "timeframe": "M15"})
        self.assertEqual(response.json()["candles"], [])
