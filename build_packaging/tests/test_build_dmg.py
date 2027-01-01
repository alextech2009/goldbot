import sys
from unittest.mock import patch

import build


class TestBuildDmg:
    def test_skipped_on_non_macos(self):
        with patch.object(sys, "platform", "win32"):
            assert build.build_dmg() is None

    @patch("build.APP_BUNDLE")
    def test_skipped_when_app_bundle_is_missing(self, mock_bundle):
        mock_bundle.exists.return_value = False
        with patch.object(sys, "platform", "darwin"):
            assert build.build_dmg() is None

    @patch("build.shutil.which", return_value=None)
    @patch("build.APP_BUNDLE")
    def test_skipped_when_hdiutil_is_missing(self, mock_bundle, mock_which):
        mock_bundle.exists.return_value = True
        with patch.object(sys, "platform", "darwin"):
            assert build.build_dmg() is None

    @patch("build.subprocess.run")
    @patch("build.shutil.copytree")
    @patch("build.shutil.rmtree")
    @patch("build.shutil.which", return_value="/usr/bin/hdiutil")
    @patch("build.APP_BUNDLE")
    def test_builds_the_dmg_with_hdiutil(self, mock_bundle, mock_which, mock_rmtree, mock_copytree, mock_run):
        mock_bundle.exists.return_value = True
        with patch.object(sys, "platform", "darwin"), patch("pathlib.Path.mkdir"), \
             patch("pathlib.Path.symlink_to"), patch("pathlib.Path.unlink"), \
             patch("pathlib.Path.exists", return_value=False):
            result = build.build_dmg()

        assert result == build.DMG_PATH
        args = mock_run.call_args[0][0]
        assert args[0] == "/usr/bin/hdiutil"
        assert "create" in args
