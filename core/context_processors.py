"""Template context available on every page (FR-SET-02 banner, FR-DASH-19
notification prefs, NFR-REL-05 clock-drift display).
"""

from django.utils import timezone

from core import bot_process
from core.clock_sanity import check_clock_drift
from core.git_info import current_git_commit
from core.models import AccountSnapshot, BotHeartbeat
from core.settings_store import get_setting


def dashboard_globals(request):
    if not request.user.is_authenticated:
        return {}
    context = {
        "setup_wizard_completed": get_setting("setup_wizard_completed"),
        "notifications_sound_enabled": get_setting("notifications_sound_enabled"),
        "notifications_desktop_enabled": get_setting("notifications_desktop_enabled"),
        "nav_system_time": timezone.localtime(),
        "nav_server_time": None,
        "nav_clock_drift_is_off": False,
        "nav_bot_started_at": None,
        "nav_bot_commit_short": "",
        "nav_bot_commit_mismatch": False,
    }
    heartbeat = BotHeartbeat.objects.filter(pk=1).first()
    if heartbeat and heartbeat.last_server_time:
        context["nav_server_time"] = heartbeat.last_server_time
        context["nav_clock_drift_is_off"] = check_clock_drift(heartbeat.last_server_time.timestamp())["is_off"]
    if heartbeat and heartbeat.started_at:
        context["nav_bot_started_at"] = heartbeat.started_at
        context["nav_bot_commit_short"] = heartbeat.git_commit[:7]
        # No subprocess here, same reason the lsof check above stays off
        # this hot path — current_git_commit() only ever reads .git/HEAD
        # and (at most) one ref file, same order of cost as the DB lookup
        # just above. Blank on either side (a packaged build, or a
        # heartbeat from before this field existed) means "can't compare",
        # never a false mismatch warning.
        disk_commit = current_git_commit()
        context["nav_bot_commit_mismatch"] = bool(
            heartbeat.git_commit and disk_commit and heartbeat.git_commit != disk_commit,
        )

    # Cheap (a couple of indexed DB lookups, no subprocess) so it's fine
    # to compute on every page for the nav bar's Start/Stop control. The
    # port-conflict check is NOT here on purpose — it shells out to
    # `lsof`, and this context processor runs on every single
    # authenticated page view; that lookup lives only on the Overview
    # page's own view instead (dashboard/views.py::OverviewView).
    context["nav_bot_online"] = bot_process.heartbeat_is_fresh()
    context["nav_bot_tracked_running"] = bot_process.is_tracked_as_running()

    # Amendment: "The only difference on a live account is a clear red
    # 'LIVE ACCOUNT: real money' banner on every page and in every
    # confirm box." — one cheap lookup here puts it on every page at
    # once; individual views add it to their own confirm boxes too.
    # Sourced from AccountSnapshot.is_demo (set every tick from the
    # actually-connected broker's own account_info(), the same call the
    # risk engine's FR-RISK-20 gate uses) rather than the separate
    # BrokerAccount "saved credentials" table (FR-SET-03) — that table
    # can hold zero rows (no saved profile needed for an eabridge/file
    # connection already logged in on the MT5 terminal itself) while a
    # real connection is live, which would silently hide this banner.
    snapshot = AccountSnapshot.objects.filter(pk=1).first()
    context["nav_live_account"] = bool(snapshot and not snapshot.is_demo)
    return context
