from unittest.mock import patch

from django.contrib.auth import get_user_model
from django.test import TestCase
from django.urls import reverse
from django.utils import timezone

import signals.card as card_module
from core.models import AccountSnapshot, Command, Tick
from marketdata.models import CandleBar, SymbolSpec
from signals.models import Signal, SignalEvent, Watch
from strategy.engine import CheckResult


def _make_signal(status="active", **overrides):
    base = {
        "symbol": "EURUSDm", "direction": "buy", "entry_price": 1.0500, "sl_price": 1.0490,
        "risk_status": "GREEN", "risk_reason": "ok", "suggested_volume": 0.1,
        "expires_at": timezone.now() + timezone.timedelta(hours=1), "mode": "signals_only",
        "status": status,
    }
    base.update(overrides)
    return Signal.objects.create(**base)


class SignalsViewTests(TestCase):
    def setUp(self):
        self.user = get_user_model().objects.create_user(username="trader", password="correct-horse-battery")
        self.url = reverse("dashboard:signals")

    def test_anonymous_user_is_redirected_to_login(self):
        response = self.client.get(self.url)
        self.assertEqual(response.status_code, 302)
        self.assertIn(reverse("login"), response.url)

    def test_lists_only_active_signals(self):
        active = _make_signal(status="active")
        _make_signal(status="expired")
        _make_signal(status="rejected")

        self.client.force_login(self.user)
        response = self.client.get(self.url)

        self.assertEqual(response.status_code, 200)
        self.assertEqual(list(response.context["active_signals"]), [active])

    def test_renders_without_error_with_no_signals(self):
        self.client.force_login(self.user)
        response = self.client.get(self.url)
        self.assertEqual(response.status_code, 200)

    def test_current_signal_card_renders_on_the_active_tab(self):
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
        passing_checklist = [CheckResult("STRAT-00", "Market hours", True, "ok", {})]
        self.client.force_login(self.user)
        with (
            patch.object(card_module, "check_strat_04_trend_agreement", return_value=(True, "ok", {"direction": "buy"})),
            patch.object(card_module, "evaluate_direction_verbose", return_value=passing_checklist),
            patch.object(card_module, "resolve_sl_tp", return_value=(1990.0, 2020.0, "")),
        ):
            response = self.client.get(self.url)
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "Current signal, every symbol")
        self.assertContains(response, "XAUUSDm")
        self.assertContains(response, "No active signals")

    def test_cancel_transitions_status_and_logs_an_event(self):
        sig = _make_signal(status="active")
        self.client.force_login(self.user)

        response = self.client.post(self.url, {"signal_id": sig.id})

        self.assertRedirects(response, self.url)
        sig.refresh_from_db()
        self.assertEqual(sig.status, "cancelled")
        self.assertTrue(SignalEvent.objects.filter(signal=sig, event_type="cancelled").exists())

    def test_cancel_only_affects_active_signals(self):
        sig = _make_signal(status="expired")
        self.client.force_login(self.user)

        response = self.client.post(self.url, {"signal_id": sig.id})

        self.assertEqual(response.status_code, 404)
        sig.refresh_from_db()
        self.assertEqual(sig.status, "expired")

    def test_take_action_queues_a_command_instead_of_acting_directly(self):
        # The dashboard process has no MT5 connection — only run_bot does
        # — so "Take this trade" must queue a Command, never call the
        # order path itself.
        sig = _make_signal(status="active", risk_status="AMBER")
        self.client.force_login(self.user)

        response = self.client.post(self.url, {"signal_id": sig.id, "action": "take", "confirm_amber": "1"})

        self.assertRedirects(response, self.url)
        command = Command.objects.get(action="take_signal")
        self.assertEqual(command.signal_id, sig.id)
        self.assertTrue(command.confirm_amber)
        sig.refresh_from_db()
        self.assertEqual(sig.status, "active")  # untouched — run_bot processes the Command

    def test_generate_action_queues_a_command_instead_of_acting_directly(self):
        self.client.force_login(self.user)

        response = self.client.post(self.url, {"action": "generate", "symbol": "EURUSDm", "direction": "buy"})

        self.assertRedirects(response, self.url)
        command = Command.objects.get(action="generate_signal")
        self.assertEqual(command.symbol, "EURUSDm")
        self.assertEqual(command.direction, "buy")

    def test_generate_action_rejects_a_symbol_outside_active_symbols(self):
        self.client.force_login(self.user)

        response = self.client.post(self.url, {"action": "generate", "symbol": "NOTREAL", "direction": "buy"}, follow=True)

        self.assertFalse(Command.objects.filter(action="generate_signal").exists())
        self.assertContains(response, "Pick one of the active symbols.")

    def test_generate_action_rejects_an_invalid_direction(self):
        self.client.force_login(self.user)

        response = self.client.post(self.url, {"action": "generate", "symbol": "EURUSDm", "direction": "sideways"}, follow=True)

        self.assertFalse(Command.objects.filter(action="generate_signal").exists())
        self.assertContains(response, "Pick Auto, Buy, Sell or Both.")

    def test_generate_action_both_queues_a_buy_and_a_sell_command(self):
        self.client.force_login(self.user)

        response = self.client.post(self.url, {"action": "generate", "symbol": "EURUSDm", "direction": "both"})

        self.assertRedirects(response, self.url)
        commands = Command.objects.filter(action="generate_signal").order_by("direction")
        self.assertEqual(commands.count(), 2)
        self.assertEqual([c.direction for c in commands], ["buy", "sell"])
        self.assertTrue(all(c.symbol == "EURUSDm" for c in commands))

    def test_generate_action_end_to_end_never_shows_the_old_stale_no_signal_message(self):
        """Regression test for a real bug: a since-fixed wording of this
        message ("...see the signal log for why.") was once shown here, and
        a stale build kept serving it from a frozen copy of the code long
        after the live source had already moved on to something better (a
        full why/fix breakdown under "Recent signals"). Clicks the exact
        "Generate signal" button's endpoint, processes the resulting queued
        Command the same way run_bot would, then checks the page a user
        would actually see next — so this fails the instant that wording,
        or anything like it, reappears anywhere on either page.
        """
        from execution.commands import process_pending_commands
        from execution.tests.test_commands import connected_client

        self.client.force_login(self.user)

        self.client.post(self.url, {"action": "generate", "symbol": "EURUSDm", "direction": "buy"})
        command = Command.objects.get(action="generate_signal")

        process_pending_commands(connected_client())  # no candles seeded -> ATR unavailable

        command.refresh_from_db()
        self.assertEqual(command.status, "done")
        self.assertNotIn("signal log", command.result_detail)

        trade_response = self.client.get(reverse("dashboard:trade"))
        self.assertNotContains(trade_response, "signal log")
        self.assertContains(trade_response, "Not enough ATR history to size a stop loss.")

    def test_active_tab_signals_carry_their_own_copy_text(self):
        _make_signal(status="active")
        self.client.force_login(self.user)

        response = self.client.get(self.url)

        sig = response.context["active_signals"][0]
        self.assertTrue(sig.copy_text.startswith("BUY EURUSDm @"))

    def test_active_watches_are_shown_on_the_active_tab(self):
        Watch.objects.create(symbol="XAUUSDm", direction="buy", expires_at=timezone.now())
        self.client.force_login(self.user)
        response = self.client.get(self.url)
        self.assertContains(response, "XAUUSDm")
        self.assertEqual(len(response.context["active_watches"]), 1)

    def test_check_both_sides_param_adds_the_breakdown_to_context(self):
        import dashboard.views as views_module

        self.client.force_login(self.user)
        fake_result = {"symbol": "XAUUSDm", "buy": {"all_passed": True}, "sell": {"all_passed": False}}
        with patch.object(views_module, "check_both_sides", return_value=fake_result) as mock_check:
            response = self.client.get(self.url, {"check_both_sides": "XAUUSDm"})
        mock_check.assert_called_once_with("XAUUSDm")
        self.assertEqual(response.context["check_both_sides_symbol"], "XAUUSDm")
        self.assertEqual(response.context["both_sides"], fake_result)

    def test_watch_action_creates_a_watch_and_redirects(self):
        self.client.force_login(self.user)
        response = self.client.post(self.url, {"action": "watch", "symbol": "XAUUSDm", "direction": "sell"})
        self.assertRedirects(response, self.url)
        watch = Watch.objects.get()
        self.assertEqual(watch.symbol, "XAUUSDm")
        self.assertEqual(watch.direction, "sell")

    def test_watch_action_without_a_symbol_is_rejected(self):
        self.client.force_login(self.user)
        self.client.post(self.url, {"action": "watch", "symbol": "", "direction": "buy"})
        self.assertFalse(Watch.objects.exists())

    def test_cancel_watch_action_cancels_an_active_watch(self):
        watch = Watch.objects.create(symbol="XAUUSDm", direction="buy", expires_at=timezone.now())
        self.client.force_login(self.user)
        response = self.client.post(self.url, {"action": "cancel_watch", "watch_id": str(watch.pk)})
        self.assertRedirects(response, self.url)
        watch.refresh_from_db()
        self.assertIsNotNone(watch.cancelled_at)

    def test_watch_and_cancel_watch_actions_never_fall_through_to_the_signal_lookup(self):
        # Regression guard: these two actions must be handled before the
        # fallback `get_object_or_404(SignalsSignal, ...)` logic, which
        # would otherwise 404 since no signal_id is posted with them.
        self.client.force_login(self.user)
        response = self.client.post(self.url, {"action": "watch", "symbol": "XAUUSDm", "direction": "buy"})
        self.assertEqual(response.status_code, 302)
        watch = Watch.objects.get()
        response = self.client.post(self.url, {"action": "cancel_watch", "watch_id": str(watch.pk)})
        self.assertEqual(response.status_code, 302)

    def test_place_anyway_from_a_signal_card_on_this_page_queues_a_command_not_a_404(self):
        """Regression test for a real bug: the always-show signal card
        (_signal_card.html) is rendered on this page's Active tab too,
        and its Place/Place anyway form has no form `action=` target, so
        it posts back here — this used to fall through to the
        `get_object_or_404(SignalsSignal, id=None, ...)` lookup below
        and 404.
        """
        self.client.force_login(self.user)
        response = self.client.post(
            self.url, {"action": "buy", "symbol": "XAUUSDm", "card_status": "AMBER", "confirm_amber": "1"},
        )
        self.assertEqual(response.status_code, 302)
        command = Command.objects.get(action="buy")
        self.assertEqual(command.symbol, "XAUUSDm")
        self.assertEqual(command.source, "manual_override")

    def test_refresh_signal_from_a_signal_card_on_this_page_works_not_a_404(self):
        from signals.models import SignalCardState

        self.client.force_login(self.user)
        SignalCardState.objects.create(
            symbol="XAUUSDm", direction="buy", entry_price=2000.0, sl_price=1990.0, tp_price=2020.0,
            volume=0.1, created_at=timezone.now(),
        )
        response = self.client.post(self.url, {"action": "refresh_signal", "symbol": "XAUUSDm"}, follow=True)
        self.assertContains(response, "Replaced the stale XAUUSDm signal")
        self.assertFalse(SignalCardState.objects.filter(symbol="XAUUSDm").exists())


class SignalsHistoryTabTests(TestCase):
    def setUp(self):
        self.user = get_user_model().objects.create_user(username="trader", password="correct-horse-battery")
        self.client.force_login(self.user)
        self.url = reverse("dashboard:signals")

    def test_history_excludes_rejected_but_includes_other_statuses(self):
        resolved = _make_signal(status="tp1_hit", result_r=1.5, resolved_at=timezone.now())
        _make_signal(status="rejected")

        response = self.client.get(self.url, {"tab": "history"})

        self.assertEqual(response.status_code, 200)
        self.assertIn(resolved, list(response.context["signals"]))
        self.assertEqual(len(response.context["signals"]), 1)

    def test_history_filters_by_symbol(self):
        _make_signal(status="tp1_hit", symbol="EURUSDm")
        _make_signal(status="tp1_hit", symbol="XAUUSDm")

        response = self.client.get(self.url, {"tab": "history", "symbol": "XAUUSDm"})

        symbols = {s.symbol for s in response.context["signals"]}
        self.assertEqual(symbols, {"XAUUSDm"})

    def test_history_csv_export(self):
        _make_signal(status="tp1_hit", result_r=1.5)

        response = self.client.get(self.url, {"tab": "history", "export": "csv"})

        self.assertEqual(response.status_code, 200)
        self.assertEqual(response["Content-Type"], "text/csv")
        body = response.content.decode()
        self.assertIn("created_at", body.splitlines()[0])


class SignalsRejectedTabTests(TestCase):
    def setUp(self):
        self.user = get_user_model().objects.create_user(username="trader", password="correct-horse-battery")
        self.client.force_login(self.user)
        self.url = reverse("dashboard:signals")

    def test_rejected_tab_lists_only_rejected_signals(self):
        rejected = _make_signal(status="rejected", risk_status="RED")
        _make_signal(status="active")

        response = self.client.get(self.url, {"tab": "rejected"})

        self.assertEqual(list(response.context["signals"]), [rejected])


class SignalsStatsTabTests(TestCase):
    def setUp(self):
        self.user = get_user_model().objects.create_user(username="trader", password="correct-horse-battery")
        self.client.force_login(self.user)
        self.url = reverse("dashboard:signals")

    def test_stats_tab_renders_with_no_resolved_signals(self):
        response = self.client.get(self.url, {"tab": "stats"})
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "Not enough resolved signals")

    def test_stats_tab_shows_computed_figures(self):
        _make_signal(status="tp1_hit", result_r=1.5, result_usd=15.0, resolved_at=timezone.now())

        response = self.client.get(self.url, {"tab": "stats"})

        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.context["stats"]["resolved_count"], 1)
