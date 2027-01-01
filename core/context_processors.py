"""Template context available on every page (FR-SET-02 banner, FR-DASH-19
notification prefs, NFR-REL-05 clock-drift display).
"""

from django.utils import timezone

from core import bot_process
from core.clock_sanity import check_clock_drift
from core.models import BotHeartbeat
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
    }
    heartbeat = BotHeartbeat.objects.filter(pk=1).first()
    if heartbeat and heartbeat.last_server_time:
        context["nav_server_time"] = heartbeat.last_server_time
        context["nav_clock_drift_is_off"] = check_clock_drift(heartbeat.last_server_time.timestamp())["is_off"]

    # Cheap (a couple of indexed DB lookups, no subprocess) so it's fine
    # to compute on every page for the nav bar's Start/Stop control. The
    # port-conflict check is NOT here on purpose — it shells out to
    # `lsof`, and this context processor runs on every single
    # authenticated page view; that lookup lives only on the Overview
    # page's own view instead (dashboard/views.py::OverviewView).
    context["nav_bot_online"] = bot_process.heartbeat_is_fresh()
    context["nav_bot_tracked_running"] = bot_process.is_tracked_as_running()
    return context
