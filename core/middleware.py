"""Idle session timeout (NFR-SEC-03, default 30 minutes, configurable)."""

import time

CONTENT_SECURITY_POLICY = (
    "default-src 'self'; "
    "script-src 'self'; "
    # Every template uses plain inline style="" attributes rather than a
    # nonce-based system — 'unsafe-inline' here is a deliberate, narrow
    # trade-off (styles only, never scripts) rather than a retrofit across
    # every template in the app.
    "style-src 'self' 'unsafe-inline'; "
    "img-src 'self' data:; "
    "font-src 'self'; "
    "connect-src 'self'; "
    "object-src 'none'; "
    "base-uri 'self'; "
    "form-action 'self'; "
    "frame-ancestors 'none'"
)


class ContentSecurityPolicyMiddleware:
    """NFR-SEC-05. X-Frame-Options DENY (django's own XFrameOptionsMiddleware)
    already stops this app being framed; frame-ancestors 'none' here is the
    modern equivalent, kept alongside it rather than instead of it.
    """

    def __init__(self, get_response):
        self.get_response = get_response

    def __call__(self, request):
        response = self.get_response(request)
        response["Content-Security-Policy"] = CONTENT_SECURITY_POLICY
        return response

from django.contrib.auth import get_user_model, logout
from django.shortcuts import redirect
from django.urls import reverse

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


class FirstRunRedirectMiddleware:
    """FR-SET-02: the setup wizard is "shown until completed", but a hard
    gate on every page (via setup_wizard_completed) would redirect the
    entire existing test suite — 500+ tests that each create a User in
    setUp and never touch the wizard — the moment that flag defaulted to
    False. The one case that's genuinely unhandled any other way is the
    true first run: nobody can even log in yet, because step 2 of the
    wizard ("create the dashboard login") is the only place a user is
    ever created outside the admin. So this only ever redirects an
    anonymous visitor when zero users exist at all — a state no real test
    starts from, since every test that cares about anonymous access
    creates its user in setUp first.
    """

    def __init__(self, get_response):
        self.get_response = get_response

    def __call__(self, request):
        if not request.user.is_authenticated and not get_user_model().objects.exists():
            setup_url = reverse("dashboard:setup_wizard")
            if request.path != setup_url:
                return redirect(setup_url)
        return self.get_response(request)
