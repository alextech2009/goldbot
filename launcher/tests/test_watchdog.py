from unittest.mock import Mock

from launcher.watchdog import MAX_AUTO_RESTARTS_PER_HOUR, Watchdog


def _pm(running: bool):
    pm = Mock()
    pm.is_bot_running.return_value = running
    return pm


class TestWatchdog:
    def test_never_started_reports_stopped(self):
        wd = Watchdog(_pm(running=False))
        assert wd.poll() == "stopped"

    def test_running_reports_running(self):
        wd = Watchdog(_pm(running=True))
        assert wd.poll() == "running"

    def test_dying_after_running_reports_crashed_without_auto_restart(self):
        pm = _pm(running=True)
        wd = Watchdog(pm, auto_restart=False)
        assert wd.poll() == "running"
        pm.is_bot_running.return_value = False
        assert wd.poll() == "crashed"
        pm.start_bot.assert_not_called()

    def test_deliberate_stop_does_not_count_as_a_crash(self):
        pm = _pm(running=True)
        wd = Watchdog(pm)
        assert wd.poll() == "running"
        pm.is_bot_running.return_value = False
        wd.note_stopped()
        assert wd.poll() == "stopped"

    def test_auto_restart_restarts_up_to_the_hourly_cap(self):
        pm = _pm(running=True)
        wd = Watchdog(pm, auto_restart=True)
        wd.poll()  # establish "was running"

        for _ in range(MAX_AUTO_RESTARTS_PER_HOUR):
            pm.is_bot_running.return_value = False
            status = wd.poll()
            assert status == "running"
            pm.is_bot_running.return_value = True  # restarted successfully

        # One more crash past the cap is reported, not silently restarted.
        pm.is_bot_running.return_value = False
        assert wd.poll() == "crashed"
        assert pm.start_bot.call_count == MAX_AUTO_RESTARTS_PER_HOUR
