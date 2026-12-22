"""FR-PKG-08: Check for updates — reads a small JSON manifest from a URL
you configure (`update_check_url`), compares its version against
core.version.__version__, and reports whether a newer release exists.
Notify only: this never downloads or installs anything. If the setting is
blank, or the request fails for any reason (no internet, bad URL, broker's
not the only thing that can be offline — section 1.3's "external services
are optional, degrade safely" applies here too), it reports that plainly
instead of raising.
"""

import requests

from core.settings_store import get_setting
from core.version import __version__

REQUEST_TIMEOUT_SECONDS = 5


def _parse_version(text: str) -> tuple[int, ...]:
    parts = []
    for piece in text.strip().split("."):
        try:
            parts.append(int(piece))
        except ValueError:
            parts.append(0)
    return tuple(parts)


def check_for_updates() -> dict:
    url = get_setting("update_check_url")
    if not url:
        return {
            "checked": False, "update_available": False, "current_version": __version__,
            "reason": "No update check URL is configured.",
        }

    try:
        response = requests.get(url, timeout=REQUEST_TIMEOUT_SECONDS)
        response.raise_for_status()
        manifest = response.json()
    except Exception as exc:
        return {
            "checked": False, "update_available": False, "current_version": __version__,
            "reason": f"Couldn't check for updates: {exc}",
        }

    latest = str(manifest.get("version", "")).strip()
    if not latest:
        return {
            "checked": True, "update_available": False, "current_version": __version__,
            "reason": "The update manifest had no version field.",
        }

    return {
        "checked": True,
        "current_version": __version__,
        "latest_version": latest,
        "update_available": _parse_version(latest) > _parse_version(__version__),
        "notes": str(manifest.get("notes", "")),
        "download_url": str(manifest.get("url", "")),
        "reason": "",
    }
