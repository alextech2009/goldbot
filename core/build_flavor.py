"""CC-14: Claude Code "personal" mode (a signed-in claude.ai login) is a
developer/personal-use feature only — customer builds must use only their
own Anthropic API key, never someone's personal login. One flag file next
to portable.flag (core/paths.py's existing pattern), not an env var, so it
survives however the app is launched.
"""

from core.paths import BASE_DIR

CUSTOMER_BUILD_FLAG = BASE_DIR / "customer_build.flag"


def is_customer_build() -> bool:
    return CUSTOMER_BUILD_FLAG.exists()
