from pathlib import Path
from unittest.mock import patch

from core import bot_autoreload


def test_is_packaged_build_reflects_sys_frozen():
    with patch("core.bot_autoreload.sys") as fake_sys:
        fake_sys.frozen = True
        assert bot_autoreload.is_packaged_build() is True

    with patch("core.bot_autoreload.sys") as fake_sys:
        del fake_sys.frozen  # a real, unpackaged sys module has no .frozen at all
        assert bot_autoreload.is_packaged_build() is False


def test_is_autoreload_child_reads_its_own_env_flag(monkeypatch):
    monkeypatch.delenv(bot_autoreload.CHILD_ENV_FLAG, raising=False)
    assert bot_autoreload.is_autoreload_child() is False

    monkeypatch.setenv(bot_autoreload.CHILD_ENV_FLAG, "1")
    assert bot_autoreload.is_autoreload_child() is True


class _FakeCompletedProcess:
    def __init__(self, returncode):
        self.returncode = returncode


def test_run_supervised_respawns_while_the_child_asks_to_reload():
    returncodes = iter([bot_autoreload.RELOAD_EXIT_CODE, bot_autoreload.RELOAD_EXIT_CODE, 0])
    calls = []

    def fake_run(argv, cwd, env, check):
        calls.append((argv, cwd, env, check))
        return _FakeCompletedProcess(next(returncodes))

    with patch("core.bot_autoreload.subprocess.run", side_effect=fake_run):
        exit_code = bot_autoreload.run_supervised(["manage.py", "run_bot", "--autoreload"], cwd=Path("/tmp"))

    assert exit_code == 0
    assert len(calls) == 3
    # Every respawn is told it's the child, so it never tries to spawn
    # a second supervisor of its own.
    assert all(env[bot_autoreload.CHILD_ENV_FLAG] == "1" for _argv, _cwd, env, _check in calls)


def test_run_supervised_returns_immediately_on_a_real_exit_code():
    with patch("core.bot_autoreload.subprocess.run", return_value=_FakeCompletedProcess(1)):
        exit_code = bot_autoreload.run_supervised(["manage.py", "run_bot", "--autoreload"], cwd=Path("/tmp"))
    assert exit_code == 1


def test_watch_for_changes_calls_on_change_at_most_once():
    """Connects to Django's real file_changed signal and fires it twice —
    the second call must be a no-op, since the respawned process (not
    this one) is what should react to whatever changed next.
    """
    from django.utils.autoreload import file_changed

    calls = []
    try:
        with patch("django.utils.autoreload.get_reloader") as fake_get_reloader:
            fake_reloader = fake_get_reloader.return_value
            bot_autoreload.watch_for_changes(calls.append)

            file_changed.send(sender=None, file_path=Path("execution/commands.py"))
            file_changed.send(sender=None, file_path=Path("execution/pipeline.py"))

        assert calls == [Path("execution/commands.py")]
        fake_reloader.stop.assert_called_once()
    finally:
        file_changed.disconnect(dispatch_uid="goldbot-run-bot-autoreload")
