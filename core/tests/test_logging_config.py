"""The test suite and the live dev run_bot/runserver processes share the
same settings module and the same project directory — this guards against
the test suite's own log lines leaking into the real devdata/logs/
goldbot.log a developer might be watching (see goldbot/settings.py's
LOGGING comment for the full reasoning).
"""

from django.conf import settings


def test_root_logger_never_writes_to_the_shared_log_file_under_pytest():
    assert "file" not in settings.LOGGING["root"]["handlers"]
    assert "console" in settings.LOGGING["root"]["handlers"]
