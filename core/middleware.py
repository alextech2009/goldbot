"""Idle session timeout (NFR-SEC-03, default 30 minutes, configurable)."""

import time

from django.contrib.auth import logout

from core.settings_store import get_setting


class IdleTimeoutMiddleware:
    def __init__(self, get_response):
        self.get_response = get_response

    def __call__(self, request):
        if request.user.is_authenticated:
            timeout_seconds = get_setting("session_idle_timeout_minutes") * 60
            last_activity = request.session.get("last_activity")
            now = time.time()
            if last_activity is not None and now - last_activity > timeout_seconds:
                logout(request)
            else:
                request.session["last_activity"] = now
        return self.get_response(request)
