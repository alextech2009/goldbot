import tempfile
import zipfile
from pathlib import Path

from django.test import TestCase

from core.diagnostics import export_diagnostics
from core.models import BrokerAccount
from core.secrets_store import set_secret
from core.settings_store import set_setting
from execution.accounts import set_account_password


class DiagnosticsExportTests(TestCase):
    def test_secrets_never_appear_in_the_export(self):
        set_secret("news_finnhub_api_key", "super-secret-finnhub-key")
        set_secret("ai_gemini_api_key", "super-secret-gemini-key")
        account = BrokerAccount(nickname="Demo", login=123456, server="S")
        set_account_password(account, "super-secret-broker-password")
        account.save()
        set_setting("display_currency", "usd")

        with tempfile.TemporaryDirectory() as tmp:
            destination = Path(tmp) / "diagnostics.zip"
            export_diagnostics(destination)
            with zipfile.ZipFile(destination) as zf:
                combined = "".join(zf.read(name).decode("utf-8", errors="replace") for name in zf.namelist())

        self.assertNotIn("super-secret-finnhub-key", combined)
        self.assertNotIn("super-secret-gemini-key", combined)
        self.assertNotIn("super-secret-broker-password", combined)
        self.assertNotIn(account.password_encrypted, combined)
        self.assertNotIn("123456", combined)  # the account login/number too
        self.assertIn("usd", combined)  # non-secret settings still included
        self.assertIn("Demo", combined)  # non-secret account fields still included

    def test_export_is_a_valid_zip_with_expected_members(self):
        with tempfile.TemporaryDirectory() as tmp:
            destination = Path(tmp) / "diagnostics.zip"
            export_diagnostics(destination)
            with zipfile.ZipFile(destination) as zf:
                names = set(zf.namelist())
        self.assertIn("system_summary.txt", names)
        self.assertIn("settings.json", names)
        self.assertIn("broker_accounts.json", names)
