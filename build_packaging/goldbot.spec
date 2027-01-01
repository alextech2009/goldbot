# -*- mode: python ; coding: utf-8 -*-
"""PyInstaller spec (FR-PKG-01, MAC-08): one-folder build of the single
frozen entry point (build_packaging/entrypoint.py — see its docstring for
why there's only one, and why this directory isn't named `packaging/`).

Built and run with:
    pyinstaller build_packaging/goldbot.spec --noconfirm

On Windows this produces `dist/GoldBot/GoldBot.exe` (a plain folder — the
existing Inno Setup installer, build_packaging/installer.iss, wraps it
into Setup.exe). On macOS, PyInstaller's `BUNDLE()` step turns the same
COLLECT output into `dist/GoldBot.app` — a real app bundle a user can
drag into Applications — instead of a bare Unix executable in a folder,
which is all COLLECT alone produces there.

On Linux this still exercises PyInstaller's import analysis against the
full Django app — which is how the Django-specific `hiddenimports` below
were actually worked out — but the frozen result won't run for real there
(mt5/real_client.py needs Windows, and MAC-01's EABridgeAdapter needs a
running MT5 terminal); that's expected, since this project only ships
Windows and macOS builds (MAC-09).
"""

import sys
from pathlib import Path

BASE_DIR = Path(SPECPATH).resolve().parent
sys.path.insert(0, str(BASE_DIR))


def _app_data_dirs() -> list:
    """Walks every INSTALLED_APPS entry for templates/static/migrations,
    rather than hardcoding a list that would silently go stale the next
    time an app gains (or loses) one of these.
    """
    import os

    os.environ.setdefault("DJANGO_SETTINGS_MODULE", "goldbot.settings")
    import django as _django
    from django.apps import apps
    from django.utils import log as _django_log

    # django.setup() always calls configure_logging(), which would attach
    # goldbot.log's rotating file handler to the *building* machine's own
    # Python process — i.e. whoever runs `pyinstaller`/`build.py` would see
    # their own dev devdata/logs/goldbot.log filled with PyInstaller's build
    # chatter instead of real app activity. This build step only wants the
    # app registry, never the logging side effect, so it's disabled here.
    _django_log.configure_logging = lambda *args, **kwargs: None
    _django.setup()
    datas = []
    for config in apps.get_app_configs():
        app_dir = Path(config.path)
        for subdir in ("templates", "static", "migrations"):
            source = app_dir / subdir
            if source.is_dir():
                datas.append((str(source), f"{config.label}/{subdir}"))
    return datas


DATAS = _app_data_dirs() + [
    (str(BASE_DIR / "config.py"), "."),
]

from PyInstaller.utils.hooks import collect_submodules

# Every first-party app, in full — not just the modules anything else
# happens to `import` directly. Django resolves INSTALLED_APPS entries,
# urls.py's include("app.urls") and ASGI routing all by dotted STRING at
# runtime, which PyInstaller's static call-graph analysis can't see at
# all. Confirmed the hard way, twice, before writing this comment: a build
# without this ran, then died on "No module named 'marketdata.urls'" the
# first time a URL outside goldbot/urls.py's own direct includes was hit.
FIRST_PARTY_APPS = [
    "core", "mt5", "marketdata", "journal", "risk", "strategy",
    "execution", "news", "ai", "analysis", "backtest", "dashboard", "goldbot",
]

HIDDEN_IMPORTS = [
    # Django backends/engines loaded by dotted string, not a plain import
    # PyInstaller's static analysis can see.
    "django.template.backends.django",
    "django.contrib.auth.hashers",
    "django.contrib.auth.backends",
    "django.contrib.sessions.backends.db",
    "django.contrib.staticfiles.finders",
    "django.db.backends.sqlite3",
    # Channels/Daphne's ASGI stack, same reason.
    "daphne.server",
    "channels.layers",
    "channels.auth",
    # Every management command is imported by filename, not by code.
    "core.management.commands.run_bot",
    # cryptography's backend selection is also dynamic.
    "cryptography.hazmat.backends.openssl",
    # Third-party middleware referenced by dotted string in MIDDLEWARE —
    # same problem as above, but for a dependency with no PyInstaller hook
    # of its own. Confirmed the hard way: runserver got as far as actually
    # answering a request's WSGI setup before dying on this one.
    "django_htmx.middleware",
]

for _app in FIRST_PARTY_APPS:
    HIDDEN_IMPORTS.extend(collect_submodules(_app))

a = Analysis(
    [str(BASE_DIR / "build_packaging" / "entrypoint.py")],
    pathex=[str(BASE_DIR)],
    datas=DATAS,
    hiddenimports=HIDDEN_IMPORTS,
    hookspath=[],
    runtime_hooks=[],
    excludes=["pytest", "pytest_django", "pytest_cov"],
    noarchive=False,
)
pyz = PYZ(a.pure)

exe = EXE(
    pyz, a.scripts, [],
    exclude_binaries=True,
    name="GoldBot",
    icon=str(BASE_DIR / "build_packaging" / "goldbot.ico") if (BASE_DIR / "build_packaging" / "goldbot.ico").exists() else None,
    console=False,  # FR-PKG-03: no console windows
)

coll = COLLECT(
    exe, a.binaries, a.datas,
    name="GoldBot",
)

if sys.platform == "darwin":
    app = BUNDLE(
        coll,
        name="GoldBot.app",
        icon=str(BASE_DIR / "build_packaging" / "goldbot.icns") if (BASE_DIR / "build_packaging" / "goldbot.icns").exists() else None,
        bundle_identifier="com.goldbot.app",
        info_plist={
            # LSUIElement: no Dock icon and no menu bar at the top of the
            # screen for this app — MAC-08 asks for a menu-bar-only
            # launcher (launcher/main.py's `_run_darwin`), not a normal
            # Mac app window.
            "LSUIElement": True,
            "NSHighResolutionCapable": True,
        },
    )
