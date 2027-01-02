from datetime import UTC, datetime
from unittest.mock import patch

from django.contrib.auth import get_user_model
from django.test import TestCase
from django.urls import reverse
from django.utils import timezone

import signals.card as card_module
from ai.models import RiskView
from core.models import AccountSnapshot, Command, PendingOrder, Tick
from journal.models import Trade
from marketdata.models import CandleBar, SymbolSpec
from signals.models import Watch
from strategy.engine import CheckResult
from strategy.models import Signal as StrategyDecisionLog

# A fixed, ordinary Wednesday — never near FR-RISK-16's Friday-close/weekend
# edge, so this doesn't flip RED depending on what day it's actually run.
_NOW = datetime(2025, 6, 4, 14, 0, tzinfo=UTC)


class TradeViewTests(TestCase):
    def setUp(self):
        self.user = get_user_model().objects.create_user(
            username="trader", password="correct-horse-battery"
        )
        self.url = reverse("dashboard:trade")

    def test_anonymous_user_is_redirected_to_login(self):
        response = self.client.get(self.url)
        self.assertEqual(response.status_code, 302)
        self.assertIn(reverse("login"), response.url)

    def test_authenticated_user_sees_trade_page(self):
        self.client.force_login(self.user)
        response = self.client.get(self.url)
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "Manual trade")

    def test_override_summary_is_not_shown_with_no_override_trades(self):
        self.client.force_login(self.user)
        response = self.client.get(self.url)
        self.assertNotContains(response, "Your overrides:")

    def test_override_summary_shows_count_and_win_rate(self):
        Trade.objects.create(
            ticket=1, symbol="EURUSDm", direction="buy", volume=0.1, open_price=1.05,
            close_price=1.06, sl=1.04, tp=1.06, opened_at=_NOW, closed_at=_NOW, pnl=10.0,
            source="manual_override",
        )
        Trade.objects.create(
            ticket=2, symbol="EURUSDm", direction="buy", volume=0.1, open_price=1.05,
            close_price=1.04, sl=1.04, tp=1.06, opened_at=_NOW, closed_at=_NOW, pnl=-10.0,
            source="manual_override",
        )
        # A plain bot trade (blank source) must never count toward this.
        Trade.objects.create(
            ticket=3, symbol="EURUSDm", direction="buy", volume=0.1, open_price=1.05,
            close_price=1.06, sl=1.04, tp=1.06, opened_at=_NOW, closed_at=_NOW, pnl=10.0,
        )
        self.client.force_login(self.user)
        response = self.client.get(self.url)
        self.assertContains(response, "Your overrides: 2 trades")
        self.assertContains(response, "50% win rate.")

    def test_recent_signal_with_explanation_renders_a_breakdown_disclosure(self):
        self.client.force_login(self.user)
        StrategyDecisionLog.objects.create(
            symbol="XAUUSDm", reason="REJECTED by risk engine — FR-RISK-01", direction="buy",
            explanation={
                "mine": {
                    "direction": "buy",
                    "near_miss": None,
                    "checks": [
                        {"rule_id": "STRAT-03", "label": "Market regime (ADX/ATR)", "passed": False,
                         "reason": "ADX 16.5 is below the 20.0 minimum.", "fix": "Wait for ADX above 20.0."},
                        {"rule_id": "STRAT-07", "label": "Spread", "passed": True, "reason": "Spread is normal.",
                         "fix": None},
                    ],
                },
                "opposite": {"direction": "sell", "one_line": None, "reason": "WAIT: no trend."},
            },
        )
        response = self.client.get(self.url)
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "Why, and what would fix it")
        self.assertContains(response, "ADX 16.5 is below the 20.0 minimum.")
        self.assertContains(response, "WAIT: no trend.")

    def test_current_signal_card_renders_for_a_symbol_with_enough_cached_data(self):
        AccountSnapshot.objects.create(
            balance=1000.0, equity=1000.0, currency="USD", peak_equity=1000.0,
            margin_used=0.0, margin_free=1000.0, margin_level_pct=0.0, leverage=100,
        )
        SymbolSpec.objects.create(
            symbol="XAUUSDm", point=0.01, contract_size=100.0, tick_value=1.0, trade_stops_level=50,
            volume_min=0.01, volume_max=100.0, volume_step=0.01,
        )
        Tick.objects.create(symbol="XAUUSDm", bid=2000.0, ask=2000.2)
        base_time = 1_700_000_000
        CandleBar.objects.bulk_create([
            CandleBar(
                symbol="XAUUSDm", timeframe="M15", time=base_time + i * 900,
                open=2000, high=2001, low=1999, close=2000.5, volume=10,
            )
            for i in range(30)
        ])
        passing_checklist = [
            CheckResult("STRAT-00", "Market hours", True, "ok", {}),
            CheckResult("STRAT-03", "Market regime (ADX/ATR)", True, "ADX is healthy.", {"adx": 25.0}),
        ]
        self.client.force_login(self.user)
        with (
            patch.object(card_module, "timezone") as mock_timezone,
            patch.object(card_module, "check_strat_04_trend_agreement", return_value=(True, "ok", {"direction": "buy"})),
            patch.object(card_module, "evaluate_direction_verbose", return_value=passing_checklist),
            patch.object(card_module, "resolve_sl_tp", return_value=(1998.0, 2006.0, "")),
        ):
            mock_timezone.now.return_value = _NOW
            response = self.client.get(self.url)
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "Current signal, every symbol")
        self.assertContains(response, "XAUUSDm")
        self.assertContains(response, 'verdict-badge verdict-green">GREEN<')

    def test_current_signal_card_shows_the_cached_ai_risk_view(self):
        AccountSnapshot.objects.create(
            balance=1000.0, equity=1000.0, currency="USD", peak_equity=1000.0,
            margin_used=0.0, margin_free=1000.0, margin_level_pct=0.0, leverage=100,
        )
        SymbolSpec.objects.create(
            symbol="XAUUSDm", point=0.01, contract_size=100.0, tick_value=1.0, trade_stops_level=50,
            volume_min=0.01, volume_max=100.0, volume_step=0.01,
        )
        Tick.objects.create(symbol="XAUUSDm", bid=2000.0, ask=2000.2)
        base_time = 1_700_000_000
        CandleBar.objects.bulk_create([
            CandleBar(
                symbol="XAUUSDm", timeframe="M15", time=base_time + i * 900,
                open=2000, high=2001, low=1999, close=2000.5, volume=10,
            )
            for i in range(30)
        ])
        RiskView.objects.create(
            symbol="XAUUSD", direction="buy", status="GREEN",
            text="This setup clears every check with healthy trend strength.",
        )
        passing_checklist = [
            CheckResult("STRAT-00", "Market hours", True, "ok", {}),
            CheckResult("STRAT-03", "Market regime (ADX/ATR)", True, "ADX is healthy.", {"adx": 25.0}),
        ]
        self.client.force_login(self.user)
        with (
            patch.object(card_module, "timezone") as mock_timezone,
            patch.object(card_module, "check_strat_04_trend_agreement", return_value=(True, "ok", {"direction": "buy"})),
            patch.object(card_module, "evaluate_direction_verbose", return_value=passing_checklist),
            patch.object(card_module, "resolve_sl_tp", return_value=(1998.0, 2006.0, "")),
        ):
            mock_timezone.now.return_value = _NOW
            response = self.client.get(self.url)
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "AI risk view")
        self.assertContains(response, "This setup clears every check with healthy trend strength.")

    def test_buy_queues_a_command(self):
        self.client.force_login(self.user)
        response = self.client.post(self.url, {"action": "buy", "symbol": "XAUUSDm"})
        self.assertRedirects(response, self.url)
        command = Command.objects.get()
        self.assertEqual(command.action, "buy")
        self.assertEqual(command.symbol, "XAUUSDm")
        self.assertEqual(command.created_by, self.user)
        self.assertEqual(command.status, "pending")

    def test_buy_preserves_the_symbol_suffix_case(self):
        # MT5 broker suffixes are case-sensitive (e.g. "XAUUSDm" vs "XAUUSDM"
        # is a different, unknown symbol), so the view must not upper() it.
        self.client.force_login(self.user)
        self.client.post(self.url, {"action": "buy", "symbol": "XAUUSDm"})
        self.assertEqual(Command.objects.get().symbol, "XAUUSDm")

    def test_sell_queues_a_command(self):
        self.client.force_login(self.user)
        self.client.post(self.url, {"action": "sell", "symbol": "EURUSD"})
        command = Command.objects.get()
        self.assertEqual(command.action, "sell")
        self.assertEqual(command.symbol, "EURUSD")

    def test_buy_without_a_symbol_is_rejected(self):
        self.client.force_login(self.user)
        self.client.post(self.url, {"action": "buy", "symbol": ""})
        self.assertEqual(Command.objects.count(), 0)

    def test_place_trade_from_a_green_card_is_untagged(self):
        self.client.force_login(self.user)
        self.client.post(self.url, {"action": "buy", "symbol": "XAUUSDm", "card_status": "GREEN"})
        command = Command.objects.get()
        self.assertEqual(command.source, "")

    def test_place_trade_from_a_red_card_is_rejected(self):
        self.client.force_login(self.user)
        self.client.post(self.url, {"action": "buy", "symbol": "XAUUSDm", "card_status": "RED"})
        self.assertEqual(Command.objects.count(), 0)

    def test_place_trade_from_a_wait_card_is_rejected(self):
        """A WAIT card has no real signal (no entry/SL/TP at all) — the
        template's "else" branch used to treat anything that wasn't
        RED/AMBER as GREEN, so a WAIT card's Place button silently queued
        a blind buy/sell with no price. Caught during the item-12
        consolidated pass; this is the backend's half of the fix.
        """
        self.client.force_login(self.user)
        self.client.post(self.url, {"action": "buy", "symbol": "XAUUSDm", "card_status": "WAIT"})
        self.assertEqual(Command.objects.count(), 0)

    def test_place_anyway_from_an_amber_card_without_confirmation_is_rejected(self):
        self.client.force_login(self.user)
        self.client.post(self.url, {"action": "buy", "symbol": "XAUUSDm", "card_status": "AMBER"})
        self.assertEqual(Command.objects.count(), 0)

    def test_place_anyway_from_an_amber_card_with_confirmation_is_tagged_manual_override(self):
        self.client.force_login(self.user)
        self.client.post(self.url, {
            "action": "buy", "symbol": "XAUUSDm", "card_status": "AMBER", "confirm_amber": "1",
        })
        command = Command.objects.get()
        self.assertEqual(command.source, "manual_override")

    def test_place_trade_is_rejected_when_price_has_moved_too_much_since_the_card_loaded(self):
        self.client.force_login(self.user)
        Tick.objects.create(symbol="XAUUSDm", bid=2000.0, ask=2000.2)
        base_time = 1_700_000_000
        CandleBar.objects.bulk_create([
            CandleBar(
                symbol="XAUUSDm", timeframe="M15", time=base_time + i * 900,
                open=2000, high=2002, low=1998, close=2000.5, volume=10,
            )
            for i in range(20)
        ])
        # ATR here is a few price units; an entry 50 away comfortably
        # exceeds sig_price_moved_atr_mult (0.3) x ATR regardless of its
        # exact value.
        self.client.post(self.url, {
            "action": "buy", "symbol": "XAUUSDm", "card_status": "GREEN", "entry_price": "1950.0",
        })
        self.assertEqual(Command.objects.count(), 0)

    def test_place_trade_is_not_rejected_when_price_has_barely_moved(self):
        self.client.force_login(self.user)
        Tick.objects.create(symbol="XAUUSDm", bid=2000.0, ask=2000.2)
        base_time = 1_700_000_000
        CandleBar.objects.bulk_create([
            CandleBar(
                symbol="XAUUSDm", timeframe="M15", time=base_time + i * 900,
                open=2000, high=2002, low=1998, close=2000.5, volume=10,
            )
            for i in range(20)
        ])
        self.client.post(self.url, {
            "action": "buy", "symbol": "XAUUSDm", "card_status": "GREEN", "entry_price": "2000.2",
        })
        self.assertEqual(Command.objects.count(), 1)

    def test_refresh_signal_action_replaces_the_frozen_card(self):
        from signals.models import SignalCardState

        self.client.force_login(self.user)
        SignalCardState.objects.create(
            symbol="XAUUSDm", direction="buy", entry_price=2000.0, sl_price=1990.0, tp_price=2020.0,
            volume=0.1, created_at=timezone.now(),
        )
        response = self.client.post(self.url, {"action": "refresh_signal", "symbol": "XAUUSDm"}, follow=True)
        self.assertContains(response, "Replaced the stale XAUUSDm signal")
        self.assertFalse(SignalCardState.objects.filter(symbol="XAUUSDm").exists())

    def test_refresh_signal_action_sets_replaced_at_not_resolved_at(self):
        # Never-overwrite-signals feature, point 1: a refreshed (stale)
        # card keeps being virtually tracked rather than getting a
        # blank, final-looking resolved_at with no result.
        from signals.models import Signal as SignalsSignal
        from signals.models import SignalCardState

        self.client.force_login(self.user)
        SignalCardState.objects.create(
            symbol="XAUUSDm", direction="buy", entry_price=2000.0, sl_price=1990.0, tp_price=2020.0,
            volume=0.1, created_at=timezone.now(),
        )
        self.client.post(self.url, {"action": "refresh_signal", "symbol": "XAUUSDm"})
        sig = SignalsSignal.objects.get(status="replaced_stale")
        self.assertIsNotNone(sig.replaced_at)
        self.assertIsNone(sig.resolved_at)
        self.assertIsNone(sig.result_r)

    def test_refresh_signal_action_with_nothing_frozen_is_reported(self):
        self.client.force_login(self.user)
        response = self.client.post(self.url, {"action": "refresh_signal", "symbol": "XAUUSDm"}, follow=True)
        self.assertContains(response, "no frozen signal to refresh")

    def test_close_all_queues_a_command(self):
        self.client.force_login(self.user)
        self.client.post(self.url, {"action": "close_all"})
        command = Command.objects.get()
        self.assertEqual(command.action, "close_all")
        self.assertEqual(command.symbol, "")

    def test_pause_queues_a_command(self):
        self.client.force_login(self.user)
        self.client.post(self.url, {"action": "pause"})
        self.assertEqual(Command.objects.get().action, "pause")

    def test_resume_queues_a_command(self):
        self.client.force_login(self.user)
        self.client.post(self.url, {"action": "resume"})
        self.assertEqual(Command.objects.get().action, "resume")

    def test_unknown_action_queues_nothing(self):
        self.client.force_login(self.user)
        self.client.post(self.url, {"action": "nonsense"})
        self.assertEqual(Command.objects.count(), 0)

    def test_page_shows_recent_activity(self):
        self.client.force_login(self.user)
        Command.objects.create(created_by=self.user, action="pause")
        response = self.client.get(self.url)
        self.assertContains(response, "Pause")

    def test_preview_without_cached_data_shows_a_graceful_message(self):
        self.client.force_login(self.user)
        response = self.client.get(self.url, {"preview_symbol": "XAUUSDm", "preview_direction": "buy"})
        self.assertIsNone(response.context["impact"])
        self.assertContains(response, "Not enough cached market data")

    def test_preview_with_cached_data_shows_the_impact_analysis(self):
        from django.utils import timezone

        from core.models import AccountSnapshot, Tick
        from marketdata.models import CandleBar, SymbolSpec

        AccountSnapshot.objects.update_or_create(
            pk=1, defaults={
                "balance": 1000.0, "equity": 1000.0, "currency": "USD", "peak_equity": 1000.0,
                "margin_used": 0.0, "margin_free": 1000.0, "margin_level_pct": 0.0, "leverage": 100,
            },
        )
        SymbolSpec.objects.update_or_create(
            symbol="XAUUSDm", defaults={
                "point": 0.01, "contract_size": 100.0, "tick_value": 1.0, "trade_stops_level": 50,
                "volume_min": 0.01, "volume_max": 100.0, "volume_step": 0.01,
            },
        )
        Tick.objects.create(symbol="XAUUSDm", bid=2650.0, ask=2650.3)
        now = timezone.now()
        for i in range(40):
            CandleBar.objects.create(
                symbol="XAUUSDm", timeframe="M15", time=int(now.timestamp()) - (40 - i) * 900,
                open=2630 + i * 0.5, high=2631 + i * 0.5, low=2629 + i * 0.5, close=2630 + i * 0.5,
            )

        self.client.force_login(self.user)
        response = self.client.get(self.url, {"preview_symbol": "XAUUSDm", "preview_direction": "buy"})
        self.assertIsNotNone(response.context["impact"])
        self.assertTrue(response.context["impact"].available)
        self.assertContains(response, "Trade impact analysis")
        self.assertContains(response, "verdict-badge")

    def test_no_preview_params_shows_no_impact_card(self):
        self.client.force_login(self.user)
        response = self.client.get(self.url)
        self.assertNotIn("impact", response.context)

    def test_check_both_sides_param_adds_the_breakdown_to_context(self):
        import dashboard.views as views_module

        self.client.force_login(self.user)
        fake_result = {"symbol": "XAUUSDm", "buy": {"all_passed": True}, "sell": {"all_passed": False}}
        with patch.object(views_module, "check_both_sides", return_value=fake_result) as mock_check:
            response = self.client.get(self.url, {"check_both_sides": "XAUUSDm"})
        mock_check.assert_called_once_with("XAUUSDm")
        self.assertEqual(response.context["check_both_sides_symbol"], "XAUUSDm")
        self.assertEqual(response.context["both_sides"], fake_result)

    def test_without_check_both_sides_param_nothing_is_added_to_context(self):
        self.client.force_login(self.user)
        response = self.client.get(self.url)
        self.assertNotIn("both_sides", response.context)

    def test_watch_action_creates_a_watch_and_shows_a_success_message(self):
        self.client.force_login(self.user)
        response = self.client.post(self.url, {"action": "watch", "symbol": "XAUUSDm", "direction": "buy"})
        self.assertRedirects(response, self.url)
        watch = Watch.objects.get()
        self.assertEqual(watch.symbol, "XAUUSDm")
        self.assertEqual(watch.direction, "buy")
        self.assertTrue(watch.is_active)

    def test_watch_action_without_a_symbol_is_rejected(self):
        self.client.force_login(self.user)
        self.client.post(self.url, {"action": "watch", "symbol": "", "direction": "buy"})
        self.assertFalse(Watch.objects.exists())

    def test_watch_action_without_a_direction_is_rejected(self):
        self.client.force_login(self.user)
        self.client.post(self.url, {"action": "watch", "symbol": "XAUUSDm", "direction": ""})
        self.assertFalse(Watch.objects.exists())

    def test_cancel_watch_action_cancels_an_active_watch(self):
        watch = Watch.objects.create(symbol="XAUUSDm", direction="buy", expires_at=timezone.now())
        self.client.force_login(self.user)
        response = self.client.post(self.url, {"action": "cancel_watch", "watch_id": str(watch.pk)})
        self.assertRedirects(response, self.url)
        watch.refresh_from_db()
        self.assertIsNotNone(watch.cancelled_at)
        self.assertFalse(watch.is_active)

    def test_cancel_watch_action_never_touches_an_already_fired_watch(self):
        watch = Watch.objects.create(
            symbol="XAUUSDm", direction="buy", expires_at=timezone.now(), fired_at=timezone.now(),
        )
        self.client.force_login(self.user)
        self.client.post(self.url, {"action": "cancel_watch", "watch_id": str(watch.pk)})
        watch.refresh_from_db()
        self.assertIsNone(watch.cancelled_at)

    def test_active_watches_are_shown_on_the_trade_page(self):
        Watch.objects.create(symbol="XAUUSDm", direction="buy", expires_at=timezone.now())
        self.client.force_login(self.user)
        response = self.client.get(self.url)
        self.assertContains(response, "XAUUSDm")
        self.assertEqual(len(response.context["active_watches"]), 1)

    def test_open_trade_without_cached_data_shows_no_risk_badge(self):
        self.client.force_login(self.user)
        Trade.objects.create(
            symbol="XAUUSDm", direction="buy", volume=0.1, open_price=2650.3,
            sl=2640.0, tp=2670.0, initial_sl_distance=10.3, opened_at=timezone.now(),
        )
        response = self.client.get(self.url)
        self.assertContains(response, "Open trades")
        open_trades = response.context["open_trades"]
        self.assertEqual(len(open_trades), 1)
        self.assertFalse(open_trades[0].risk.available)

    def test_open_trade_with_cached_data_shows_a_live_risk_badge_and_drilldown(self):
        AccountSnapshot.objects.update_or_create(
            pk=1, defaults={
                "balance": 1000.0, "equity": 1000.0, "currency": "USD", "peak_equity": 1000.0,
                "margin_used": 0.0, "margin_free": 1000.0, "margin_level_pct": 0.0, "leverage": 100,
            },
        )
        SymbolSpec.objects.update_or_create(
            symbol="XAUUSDm", defaults={
                "point": 0.01, "contract_size": 100.0, "tick_value": 1.0, "trade_stops_level": 50,
                "volume_min": 0.01, "volume_max": 100.0, "volume_step": 0.01,
            },
        )
        Tick.objects.create(symbol="XAUUSDm", bid=2650.0, ask=2650.3)
        now = timezone.now()
        for i in range(20):
            CandleBar.objects.create(
                symbol="XAUUSDm", timeframe="M15", time=int(now.timestamp()) - (20 - i) * 900,
                open=2640 + i, high=2641 + i, low=2639 + i, close=2640 + i,
            )
        Trade.objects.create(
            symbol="XAUUSDm", direction="buy", volume=0.1, open_price=2650.3,
            sl=2640.0, tp=2670.0, initial_sl_distance=10.3, opened_at=now,
        )

        self.client.force_login(self.user)
        response = self.client.get(self.url)
        open_trades = response.context["open_trades"]
        self.assertTrue(open_trades[0].risk.available)
        self.assertIn(open_trades[0].risk.level, ("normal", "fair", "risky"))
        self.assertContains(response, open_trades[0].risk.level.upper())
        self.assertContains(response, "News")
        self.assertContains(response, "AI view")

    def test_place_limit_order_action_queues_a_pending_order(self):
        Tick.objects.create(symbol="XAUUSDm", bid=2649.0, ask=2650.0)
        self.client.force_login(self.user)
        response = self.client.post(self.url, {
            "action": "place_limit_order", "symbol": "XAUUSDm", "direction": "buy",
            "entry_price": "2650.0", "sl_price": "2640.0", "tp_price": "2670.0", "volume": "0.1",
            "card_status": "GREEN", "limit_price": "2600.0",
        })
        self.assertRedirects(response, self.url)
        order = PendingOrder.objects.get()
        self.assertEqual(order.symbol, "XAUUSDm")
        self.assertEqual(order.direction, "buy")
        self.assertEqual(order.limit_price, 2600.0)
        # Same SL/TP *distance* from the market entry (10, 20) re-anchored
        # to the limit price (2600 - 10 = 2590, 2600 + 20 = 2620).
        self.assertEqual(order.sl, 2590.0)
        self.assertEqual(order.tp, 2620.0)

    def test_place_limit_order_action_links_a_pending_signal(self):
        # Never-overwrite-signals feature, point 2: without this link,
        # Generate/Refresh's cancel-or-keep prompt would have nothing to
        # find for a symbol with a limit order queued.
        from signals.models import Signal as SignalsSignal

        Tick.objects.create(symbol="XAUUSDm", bid=2649.0, ask=2650.0)
        self.client.force_login(self.user)
        self.client.post(self.url, {
            "action": "place_limit_order", "symbol": "XAUUSDm", "direction": "buy",
            "entry_price": "2650.0", "sl_price": "2640.0", "tp_price": "2670.0", "volume": "0.1",
            "card_status": "GREEN", "limit_price": "2600.0",
        })
        order = PendingOrder.objects.get()
        self.assertIsNotNone(order.signal_id)
        sig = SignalsSignal.objects.get(pk=order.signal_id)
        self.assertEqual(sig.status, "active")
        self.assertTrue(sig.order_pending)
        self.assertEqual(sig.source, "card_trade")
        self.assertEqual(sig.entry_price, 2600.0)
        self.assertEqual(sig.targets.get(target_index=1).price, 2620.0)

    def test_place_limit_order_rounds_prices_to_the_symbols_tick_size(self):
        # screenshot-fixes round item 3: BTC's tick is 0.01 — every price
        # landing on the order, including the user's own hand-typed
        # limit_price, is rounded to it.
        Tick.objects.create(symbol="BTCUSDm", bid=47214.0, ask=47215.0)
        SymbolSpec.objects.create(
            symbol="BTCUSDm", point=0.01, contract_size=1.0, tick_value=0.01,
            trade_stops_level=50, volume_min=0.01, volume_max=100.0, volume_step=0.01,
        )
        self.client.force_login(self.user)
        self.client.post(self.url, {
            "action": "place_limit_order", "symbol": "BTCUSDm", "direction": "sell",
            "entry_price": "47215.0", "sl_price": "47215.10294", "tp_price": "47190.0", "volume": "0.01",
            "card_status": "GREEN", "limit_price": "47220.10294",
        })
        order = PendingOrder.objects.get()
        self.assertEqual(order.limit_price, 47220.10)
        self.assertEqual(order.sl, 47220.21)

    def test_place_limit_order_rejects_a_buy_limit_above_the_current_price(self):
        Tick.objects.create(symbol="XAUUSDm", bid=2649.0, ask=2650.0)
        self.client.force_login(self.user)
        self.client.post(self.url, {
            "action": "place_limit_order", "symbol": "XAUUSDm", "direction": "buy",
            "entry_price": "2650.0", "sl_price": "2640.0", "tp_price": "2670.0", "volume": "0.1",
            "card_status": "GREEN", "limit_price": "2660.0",  # above the current ask — invalid for a BUY LIMIT
        })
        self.assertFalse(PendingOrder.objects.exists())

    def test_place_limit_order_red_card_is_refused(self):
        self.client.force_login(self.user)
        self.client.post(self.url, {
            "action": "place_limit_order", "symbol": "XAUUSDm", "direction": "buy",
            "entry_price": "2650.0", "sl_price": "2640.0", "tp_price": "2670.0", "volume": "0.1",
            "card_status": "RED", "limit_price": "2600.0",
        })
        self.assertFalse(PendingOrder.objects.exists())

    def test_place_limit_order_wait_card_is_refused(self):
        self.client.force_login(self.user)
        self.client.post(self.url, {
            "action": "place_limit_order", "symbol": "XAUUSDm", "direction": "buy",
            "entry_price": "2650.0", "sl_price": "2640.0", "tp_price": "2670.0", "volume": "0.1",
            "card_status": "WAIT", "limit_price": "2600.0",
        })
        self.assertFalse(PendingOrder.objects.exists())

    def test_place_limit_order_amber_without_confirmation_is_refused(self):
        self.client.force_login(self.user)
        self.client.post(self.url, {
            "action": "place_limit_order", "symbol": "XAUUSDm", "direction": "buy",
            "entry_price": "2650.0", "sl_price": "2640.0", "tp_price": "2670.0", "volume": "0.1",
            "card_status": "AMBER", "limit_price": "2600.0",
        })
        self.assertFalse(PendingOrder.objects.exists())

    def test_place_limit_order_amber_with_confirmation_is_queued(self):
        self.client.force_login(self.user)
        response = self.client.post(self.url, {
            "action": "place_limit_order", "symbol": "XAUUSDm", "direction": "buy",
            "entry_price": "2650.0", "sl_price": "2640.0", "tp_price": "2670.0", "volume": "0.1",
            "card_status": "AMBER", "confirm_amber": "1", "limit_price": "2600.0",
        })
        self.assertRedirects(response, self.url)
        self.assertTrue(PendingOrder.objects.exists())

    def test_cancel_limit_order_action_requests_a_cancel(self):
        order = PendingOrder.objects.create(
            symbol="XAUUSDm", direction="buy", volume=0.1, limit_price=2600.0,
            sl=2590.0, tp=2620.0, expires_at=timezone.now() + timezone.timedelta(minutes=60),
        )
        self.client.force_login(self.user)
        response = self.client.post(self.url, {"action": "cancel_limit_order", "pending_order_id": str(order.pk)})
        self.assertRedirects(response, self.url)
        order.refresh_from_db()
        self.assertEqual(order.status, "cancel_requested")

    def test_cancel_limit_order_action_ignores_an_already_resolved_order(self):
        order = PendingOrder.objects.create(
            symbol="XAUUSDm", direction="buy", volume=0.1, limit_price=2600.0,
            sl=2590.0, tp=2620.0, expires_at=timezone.now() + timezone.timedelta(minutes=60),
            status="filled",
        )
        self.client.force_login(self.user)
        self.client.post(self.url, {"action": "cancel_limit_order", "pending_order_id": str(order.pk)})
        order.refresh_from_db()
        self.assertEqual(order.status, "filled")

    def test_pending_orders_are_shown_on_the_trade_page(self):
        PendingOrder.objects.create(
            symbol="XAUUSDm", direction="buy", volume=0.1, limit_price=2600.0,
            sl=2590.0, tp=2620.0, expires_at=timezone.now() + timezone.timedelta(minutes=60),
        )
        self.client.force_login(self.user)
        response = self.client.get(self.url)
        self.assertContains(response, "Pending limit orders")
        self.assertContains(response, "2600")
