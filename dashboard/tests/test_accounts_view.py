from django.contrib.auth import get_user_model
from django.test import TestCase
from django.urls import reverse

from core.models import AuditLog, BrokerAccount, Command, OrderTestRun
from execution.accounts import get_account_password


class AccountsViewTests(TestCase):
    def setUp(self):
        self.user = get_user_model().objects.create_user(
            username="trader", password="correct-horse-battery"
        )
        self.client.force_login(self.user)

    def test_anonymous_user_is_redirected(self):
        self.client.logout()
        response = self.client.get(reverse("dashboard:accounts"))
        self.assertEqual(response.status_code, 302)

    def test_add_account_encrypts_password(self):
        response = self.client.post(reverse("dashboard:accounts"), {
            "action": "add", "nickname": "Demo", "login": "12345",
            "password": "brokerpass", "server": "GoldBot-Demo", "is_demo": "on",
        })
        self.assertRedirects(response, reverse("dashboard:accounts"))
        account = BrokerAccount.objects.get(nickname="Demo")
        self.assertNotEqual(account.password_encrypted, "brokerpass")
        self.assertEqual(get_account_password(account), "brokerpass")
        self.assertTrue(AuditLog.objects.filter(action="account_added").exists())

    def test_edit_account_without_new_password_keeps_old_one(self):
        account = BrokerAccount(nickname="Demo", login=1, server="S")
        from execution.accounts import set_account_password
        set_account_password(account, "original")
        account.save()

        self.client.post(reverse("dashboard:accounts"), {
            "action": "edit", "account_id": account.pk, "nickname": "Renamed",
            "login": "1", "server": "S", "password": "",
        })
        account.refresh_from_db()
        self.assertEqual(account.nickname, "Renamed")
        self.assertEqual(get_account_password(account), "original")

    def test_delete_requires_password_confirmation(self):
        account = BrokerAccount.objects.create(nickname="Demo", login=1, server="S")
        self.client.post(reverse("dashboard:accounts"), {
            "action": "delete", "account_id": account.pk,
        })
        self.assertTrue(BrokerAccount.objects.filter(pk=account.pk).exists())

        self.client.post(reverse("dashboard:accounts"), {
            "action": "delete", "account_id": account.pk,
            "confirm_password": "correct-horse-battery",
        })
        self.assertFalse(BrokerAccount.objects.filter(pk=account.pk).exists())
        self.assertTrue(AuditLog.objects.filter(action="account_deleted").exists())

    def test_test_action_queues_command(self):
        account = BrokerAccount.objects.create(nickname="Demo", login=1, server="S")
        self.client.post(reverse("dashboard:accounts"), {
            "action": "test", "account_id": account.pk,
        })
        self.assertTrue(Command.objects.filter(action="test_account", account=account).exists())

    def test_set_active_action_queues_command(self):
        account = BrokerAccount.objects.create(nickname="Demo", login=1, server="S")
        self.client.post(reverse("dashboard:accounts"), {
            "action": "set_active", "account_id": account.pk,
        })
        self.assertTrue(Command.objects.filter(action="switch_account", account=account).exists())

    def test_test_order_action_queues_an_order_test_run(self):
        self.client.post(reverse("dashboard:accounts"), {
            "action": "test_order", "symbol": "BTCUSDm",
        })
        self.assertTrue(OrderTestRun.objects.filter(symbol="BTCUSDm").exists())

    def test_test_order_action_requires_a_symbol(self):
        response = self.client.post(reverse("dashboard:accounts"), {"action": "test_order", "symbol": ""})
        self.assertRedirects(response, reverse("dashboard:accounts"))
        self.assertFalse(OrderTestRun.objects.exists())

    def test_test_order_on_a_live_account_requires_typed_confirmation(self):
        BrokerAccount.objects.create(nickname="Live", login=1, server="S", is_demo=False, is_active=True)

        response = self.client.post(reverse("dashboard:accounts"), {
            "action": "test_order", "symbol": "BTCUSDm",
        })
        self.assertRedirects(response, reverse("dashboard:accounts"))
        self.assertFalse(OrderTestRun.objects.exists())

        self.client.post(reverse("dashboard:accounts"), {
            "action": "test_order", "symbol": "BTCUSDm", "live_confirm": "I ACCEPT",
        })
        run = OrderTestRun.objects.get(symbol="BTCUSDm")
        self.assertTrue(run.live_confirmed)

    def test_test_order_runs_and_active_symbols_are_shown_on_the_page(self):
        OrderTestRun.objects.create(
            symbol="BTCUSDm", status="closed",
            steps=[{"label": "Account", "ok": True, "detail": "Demo account."}],
        )
        response = self.client.get(reverse("dashboard:accounts"))
        self.assertContains(response, "Test order (demo only)")
        self.assertContains(response, "BTCUSDm")
