import socket
import sys
from pathlib import Path

from core.paths import get_data_dir, get_logs_dir, is_lan_access_allowed
from core.secret_key import get_or_create_secret_key

BASE_DIR = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(BASE_DIR))

DEBUG = sys.platform != "win32"
SECRET_KEY = get_or_create_secret_key()


def _lan_ip_addresses() -> list:
    """The machine's own LAN-reachable IPs — never a wildcard (NFR-SEC-04's
    "restricted ALLOWED_HOSTS"), just whatever a device on the same network
    would actually put in its Host header to reach this one.
    """
    try:
        return list(set(socket.gethostbyname_ex(socket.gethostname())[2]))
    except OSError:
        return []


# NFR-SEC-04: 127.0.0.1-only unless "Allow access from other devices on my
# network" (Settings page) is explicitly turned on — see
# core.paths.is_lan_access_allowed's docstring for why this is a flag file
# rather than a DB setting.
ALLOWED_HOSTS = ["127.0.0.1", "localhost"] + (_lan_ip_addresses() if is_lan_access_allowed() else [])

INSTALLED_APPS = [
    "daphne",  # must be first so `runserver` serves ASGI/WebSockets, not WSGI-only
    "django.contrib.admin",
    "django.contrib.auth",
    "django.contrib.contenttypes",
    "django.contrib.sessions",
    "django.contrib.messages",
    "django.contrib.staticfiles",
    "django_htmx",
    "channels",
    "core",
    "mt5",
    "marketdata",
    "journal",
    "risk",
    "strategy",
    "execution",
    "signals",
    "news",
    "ai",
    "analysis",
    "priceaction",
    "backtest",
    "dashboard",
]

MIDDLEWARE = [
    "django.middleware.security.SecurityMiddleware",
    "django.contrib.sessions.middleware.SessionMiddleware",
    "django.middleware.common.CommonMiddleware",
    "django.middleware.csrf.CsrfViewMiddleware",
    "django.contrib.auth.middleware.AuthenticationMiddleware",
    "django.contrib.messages.middleware.MessageMiddleware",
    "django.middleware.clickjacking.XFrameOptionsMiddleware",
    "django_htmx.middleware.HtmxMiddleware",
    "core.middleware.ContentSecurityPolicyMiddleware",
    "core.middleware.IdleTimeoutMiddleware",
    "core.middleware.FirstRunRedirectMiddleware",
]

ROOT_URLCONF = "goldbot.urls"

TEMPLATES = [
    {
        "BACKEND": "django.template.backends.django.DjangoTemplates",
        "DIRS": [],
        "APP_DIRS": True,
        "OPTIONS": {
            "context_processors": [
                "django.template.context_processors.debug",
                "django.template.context_processors.request",
                "django.contrib.auth.context_processors.auth",
                "django.contrib.messages.context_processors.messages",
                "core.context_processors.dashboard_globals",
            ],
        },
    },
]

WSGI_APPLICATION = "goldbot.wsgi.application"
ASGI_APPLICATION = "goldbot.asgi.application"

CHANNEL_LAYERS = {
    "default": {"BACKEND": "channels.layers.InMemoryChannelLayer"},
}

DATABASES = {
    "default": {
        "ENGINE": "django.db.backends.sqlite3",
        "NAME": get_data_dir() / "db.sqlite3",
        "OPTIONS": {
            # The dashboard and run_bot are two separate processes sharing
            # one SQLite file (README architecture). SQLite's default
            # DELETE journal mode lets a writer block (or fail with
            # "database is locked") any other connection touching the
            # file at the same moment — WAL mode lets readers and a
            # writer coexist, and the timeout is how long a write waits
            # on a lock before raising, instead of failing immediately.
            "timeout": 20,
            "init_command": "PRAGMA journal_mode=wal;",
        },
    }
}

AUTH_PASSWORD_HASHERS = [
    "django.contrib.auth.hashers.Argon2PasswordHasher",
    "django.contrib.auth.hashers.PBKDF2PasswordHasher",
]

AUTH_PASSWORD_VALIDATORS = [
    {"NAME": "django.contrib.auth.password_validation.UserAttributeSimilarityValidator"},
    {"NAME": "django.contrib.auth.password_validation.MinimumLengthValidator", "OPTIONS": {"min_length": 10}},
    {"NAME": "django.contrib.auth.password_validation.CommonPasswordValidator"},
    {"NAME": "django.contrib.auth.password_validation.NumericPasswordValidator"},
]

LOGIN_URL = "login"
LOGIN_REDIRECT_URL = "dashboard:overview"
LOGOUT_REDIRECT_URL = "login"

SESSION_COOKIE_HTTPONLY = True
SESSION_COOKIE_SAMESITE = "Lax"
CSRF_COOKIE_SAMESITE = "Lax"
X_FRAME_OPTIONS = "DENY"

LANGUAGE_CODE = "en-us"
TIME_ZONE = "Africa/Lagos"
USE_I18N = True
USE_TZ = True

STATIC_URL = "static/"
STATIC_ROOT = BASE_DIR / "staticfiles"

DEFAULT_AUTO_FIELD = "django.db.models.BigAutoField"

# FR-PKG-03/08: the packaged launcher hides console windows, so a rotating
# log file is the only record of what happened — and what "Export
# diagnostics" bundles up. 5 x 2MB files is plenty for a desktop app that
# isn't under heavy load.
#
# Tests run with this same settings module, in the same project directory,
# as the live dev run_bot/runserver processes — without this guard, running
# the test suite would interleave its own log lines into the real
# devdata/logs/goldbot.log that a developer is watching for actual bot
# activity. Tests still exercise every logger call (via caplog); they just
# don't need a persistent shared file to do it.
_RUNNING_UNDER_PYTEST = "pytest" in sys.modules
_LOG_HANDLERS = ["console"] if _RUNNING_UNDER_PYTEST else ["file", "console"]
LOGGING = {
    "version": 1,
    "disable_existing_loggers": False,
    "formatters": {
        "default": {"format": "{asctime} {levelname} {name}: {message}", "style": "{"},
    },
    "handlers": {
        "file": {
            "class": "logging.handlers.RotatingFileHandler",
            "filename": str(get_logs_dir() / "goldbot.log"),
            "maxBytes": 2 * 1024 * 1024,
            "backupCount": 5,
            "formatter": "default",
        },
        "console": {
            "class": "logging.StreamHandler",
            "formatter": "default",
        },
    },
    "root": {
        "handlers": _LOG_HANDLERS,
        "level": "INFO",
    },
    "loggers": {
        "django.server": {"handlers": _LOG_HANDLERS, "level": "INFO", "propagate": False},
    },
}
