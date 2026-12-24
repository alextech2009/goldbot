import stat
import sys

import pytest

from core.paths import (
    _restrict_to_current_user,
    get_data_dir,
    get_lan_access_flag_path,
    is_lan_access_allowed,
)


def test_get_data_dir_creates_and_returns_a_directory():
    data_dir = get_data_dir()
    assert data_dir.is_dir()


@pytest.mark.skipif(sys.platform == "win32", reason="POSIX permission bits only apply off Windows")
def test_get_data_dir_restricts_permissions_to_the_owner():
    data_dir = get_data_dir()
    assert stat.S_IMODE(data_dir.stat().st_mode) == 0o700


@pytest.mark.skipif(sys.platform == "win32", reason="POSIX permission bits only apply off Windows")
def test_restrict_to_current_user_sets_owner_only_permissions(tmp_path):
    target = tmp_path / "data"
    target.mkdir()
    _restrict_to_current_user(target)
    assert stat.S_IMODE(target.stat().st_mode) == 0o700


def test_is_lan_access_allowed_reflects_the_flag_file(tmp_path, monkeypatch):
    monkeypatch.setattr("core.paths.get_data_dir", lambda: tmp_path)
    assert is_lan_access_allowed() is False
    get_lan_access_flag_path().touch()
    assert is_lan_access_allowed() is True
