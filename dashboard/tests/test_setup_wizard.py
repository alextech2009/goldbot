from django.contrib.auth import get_user_model
from django.test import TestCase
from django.urls import reverse

from core.models import AuditLog, BrokerAccount, Command, RecoveryCode
from core.settings_store import get_setting


class SetupWizardAnonymousTests(TestCase):
    """No User exists yet — the true first-run path."""

    def test_wizard_shows_create_login_form(self):
        response = self.client.get(reverse("dashboard:setup_wizard"))
        self.assertEqual(response.status_code, 200)
        self.assertTrue(response.context["needs_login"])

    def test_any_other_page_redirects_here(self):
        response = self.client.get(reverse("dashboard:overview"))
        self.assertRedirects(response, reverse("dashboard:setup_wizard"))

    def test_create_login_creates_user_and_recovery_code(self):
        response = self.client.post(reverse("dashboard:setup_wizard"), {
            "step": "create_login", "username": "owner",
            "password1": "a-very-strong-passphrase-99",
            "password2": "a-very-strong-passphrase-99",
        }, follow=True)
        self.assertTrue(get_user_model().objects.filter(username="owner").exists())
        self.assertTrue(response.context["user"].is_authenticated)
        self.assertTrue(RecoveryCode.objects.exists())
        self.assertTrue(AuditLog.objects.filter(action="account_created").exists())
        # The recovery code is shown exactly once, right after creation.
        self.assertIsNotNone(response.context["recovery_code"])

    def test_recovery_code_is_not_shown_again_on_a_second_load(self):
        self.client.post(reverse("dashboard:setup_wizard"), {
            "step": "create_login", "username": "owner",
            "password1": "a-very-strong-passphrase-99",
            "password2": "a-very-strong-passphrase-99",
        })
        first_load = self.client.get(reverse("dashboard:setup_wizard"))
        self.assertIsNotNone(first_load.context["recovery_code"])

        second_load = self.client.get(reverse("dashboard:setup_wizard"))
        self.assertIsNone(second_load.context["recovery_code"])

    def test_mismatched_passwords_rejected(self):
        self.client.post(reverse("dashboard:setup_wizard"), {
            "step": "create_login", "username": "owner",
            "password1": "a-very-strong-passphrase-99",
            "password2": "something-else-entirely-99",
        })
        self.assertFalse(get_user_model().objects.filter(username="owner").exists())

    def test_weak_password_rejected(self):
        self.client.post(reverse("dashboard:setup_wizard"), {
            "step": "create_login", "username": "owner",
            "password1": "12345", "password2": "12345",
        })
        self.assertFalse(get_user_model().objects.filter(username="owner").exists())


class SetupWizardAuthenticatedTests(TestCase):
    def setUp(self):
        self.user = get_user_model().objects.create_user(
            username="trader", password="correct-horse-battery"
        )
        self.client.force_login(self.user)

    def test_wizard_shows_remaining_sections(self):
        response = self.client.get(reverse("dashboard:setup_wizard"))
        self.assertEqual(response.status_code, 200)
        self.assertFalse(response.context["needs_login"])

    def test_detected_terminal_is_shown_and_prefilled(self):
        from unittest.mock import patch

        with patch("dashboard.views.mt5_detect.find_installed_terminals", return_value=["/fake/terminal64.exe"]):
            response = self.client.get(reverse("dashboard:setup_wizard"))
        self.assertEqual(response.context["detected_terminal"], "/fake/terminal64.exe")
        self.assertContains(response, "/fake/terminal64.exe")

    def test_no_terminal_found_shows_the_download_prompt(self):
        from unittest.mock import patch

        with patch("dashboard.views.mt5_detect.find_installed_terminals", return_value=[]):
            response = self.client.get(reverse("dashboard:setup_wizard"))
        self.assertEqual(response.context["detected_terminal"], "")
        self.assertContains(response, "Download MT5")

    def test_completed_wizard_redirects_to_overview(self):
        from core.settings_store import set_setting
        set_setting("setup_wizard_completed", True, user=self.user)
        response = self.client.get(reverse("dashboard:setup_wizard"))
        self.assertRedirects(response, reverse("dashboard:overview"))

    def test_add_mt5_account_queues_switch_command(self):
        self.client.post(reverse("dashboard:setup_wizard"), {
            "step": "add_mt5_account", "nickname": "Demo", "login": "1",
            "password": "p", "server": "S",
        })
        account = BrokerAccount.objects.get(nickname="Demo")
        self.assertTrue(Command.objects.filter(action="switch_account", account=account).exists())

    def test_preferences_conservative_profile_sets_risk_settings(self):
        self.client.post(reverse("dashboard:setup_wizard"), {
            "step": "preferences", "display_currency": "usd",
            "fx_usd_ngn_rate": "1600", "active_symbols": "XAUUSDm,EURUSDm",
            "risk_profile": "conservative",
        })
        self.assertEqual(get_setting("display_currency"), "usd")
        self.assertEqual(get_setting("active_symbols"), ["XAUUSDm", "EURUSDm"])
        self.assertEqual(get_setting("risk_max_risk_pct"), 1.0)

    def test_finish_marks_wizard_completed(self):
        response = self.client.post(reverse("dashboard:setup_wizard"), {"step": "finish"})
        self.assertRedirects(response, reverse("dashboard:overview"))
        self.assertTrue(get_setting("setup_wizard_completed"))
        self.assertTrue(AuditLog.objects.filter(action="setup_wizard_completed").exists())
