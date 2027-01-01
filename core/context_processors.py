"""Template context available on every page (FR-SET-02 banner, FR-DASH-19
notification prefs, NFR-REL-05 clock-drift display).
"""

from django.utils import timezone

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
    return context
