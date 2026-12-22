"""Template context available on every page (FR-SET-02 banner, FR-DASH-19 notification prefs)."""

from core.settings_store import get_setting


def dashboard_globals(request):
    if not request.user.is_authenticated:
        return {}
    return {
        "setup_wizard_completed": get_setting("setup_wizard_completed"),
        "notifications_sound_enabled": get_setting("notifications_sound_enabled"),
        "notifications_desktop_enabled": get_setting("notifications_desktop_enabled"),
    }
