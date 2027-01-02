from unittest.mock import patch

from django.contrib.auth import get_user_model
from django.test import TestCase
from django.urls import reverse

from core.models import AuditLog


class BackupsViewTests(TestCase):
    def setUp(self):
        self.user = get_user_model().objects.create_user(
            username="trader", password="correct-horse-battery"
        )
        self.client.force_login(self.user)

    def test_page_renders(self):
        response = self.client.get(reverse("dashboard:backups"))
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "Backups")

    @patch("dashboard.views.create_backup")
    def test_backup_now_creates_audit_log(self, mock_create):
        from pathlib import Path
        mock_create.return_value = Path("goldbot-2026-01-01.sqlite3")
        self.client.post(reverse("dashboard:backups"), {"action": "backup_now"})
        self.assertTrue(AuditLog.objects.filter(action="backup_created").exists())

    @patch("dashboard.views.restore_backup")
    @patch("dashboard.views.list_backups")
    def test_restore_requires_password_confirmation(self, mock_list, mock_restore):
        from pathlib import Path
        mock_list.return_value = [Path("goldbot-2026-01-01.sqlite3")]

        self.client.post(reverse("dashboard:backups"), {
            "action": "restore", "filename": "goldbot-2026-01-01.sqlite3",
        })
        mock_restore.assert_not_called()

        self.client.post(reverse("dashboard:backups"), {
            "action": "restore", "filename": "goldbot-2026-01-01.sqlite3",
            "confirm_password": "correct-horse-battery",
        })
        mock_restore.assert_called_once()
        self.assertTrue(AuditLog.objects.filter(action="backup_restored").exists())

    def test_page_shows_the_mock_data_preview(self):
        response = self.client.get(reverse("dashboard:backups"))
        self.assertContains(response, "Data &amp; storage")
        self.assertIn("mock_data_preview", response.context)

    @patch("dashboard.views.purge_mock_data")
    def test_purge_requires_password_confirmation(self, mock_purge):
        self.client.post(reverse("dashboard:backups"), {"action": "purge_mock_data"})
        mock_purge.assert_not_called()

        mock_purge.return_value = {
            "backup_path": "/data/backups/goldbot-2026-01-01.sqlite3",
            "deleted": {"journal_trade": 12}, "total_deleted": 12,
        }
        self.client.post(reverse("dashboard:backups"), {
            "action": "purge_mock_data", "confirm_password": "correct-horse-battery",
        })
        mock_purge.assert_called_once()
        self.assertTrue(AuditLog.objects.filter(action="mock_data_purged").exists())

    @patch("dashboard.views.purge_mock_data")
    def test_purge_with_nothing_to_delete_does_not_log_an_audit_entry(self, mock_purge):
        mock_purge.return_value = {"backup_path": None, "deleted": {}, "total_deleted": 0}
        self.client.post(reverse("dashboard:backups"), {
            "action": "purge_mock_data", "confirm_password": "correct-horse-battery",
        })
        self.assertFalse(AuditLog.objects.filter(action="mock_data_purged").exists())
