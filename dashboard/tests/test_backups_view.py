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
