"""Resolves where GoldBot stores its data (database, keys, backups, logs).

FR-PKG-06: Installed mode uses %LOCALAPPDATA%\\GoldBot\\. Portable mode (ZIP,
detected via a portable.flag file next to manage.py) keeps data alongside
the app. On non-Windows dev machines, data lives in a local ./devdata folder
so the Mac mock-mode setup (section 1.3) never touches a real install path.
"""

import logging
import os
import subprocess
import sys
from pathlib import Path

logger = logging.getLogger(__name__)

BASE_DIR = Path(__file__).resolve().parent.parent
PORTABLE_FLAG = BASE_DIR / "portable.flag"


def get_data_dir() -> Path:
    if sys.platform != "win32":
        data_dir = BASE_DIR / "devdata"
    elif PORTABLE_FLAG.exists():
        data_dir = BASE_DIR / "data"
    else:
        data_dir = Path(os.environ["LOCALAPPDATA"]) / "GoldBot"

    data_dir.mkdir(parents=True, exist_ok=True)
    _restrict_to_current_user(data_dir)
    return data_dir


def _restrict_to_current_user(data_dir: Path) -> None:
    """NFR-SEC-10: this folder holds the Fernet key and the encrypted
    SQLite database, so other accounts on the same machine must not be
    able to read it. On Windows, `icacls` strips inherited ACL entries and
    grants full control only to the current user — no pywin32 dependency
    needed, consistent with this project shelling out elsewhere (e.g.
    launcher/process_manager.py). Elsewhere a plain 0o700 does the same
    job. Best-effort: a failure here is logged, never fatal — the app
    still works, just without this extra hardening.
    """
    try:
        if sys.platform == "win32":
            result = subprocess.run(
                ["icacls", str(data_dir), "/inheritance:r", "/grant:r", f"{os.environ['USERNAME']}:(OI)(CI)F"],
                check=False, capture_output=True, text=True,
            )
            if result.returncode != 0:
                logger.warning("icacls could not restrict %s: %s", data_dir, result.stderr.strip())
        else:
            os.chmod(data_dir, 0o700)
    except OSError:
        logger.warning("Could not restrict permissions on the data folder at %s", data_dir, exc_info=True)


def get_logs_dir() -> Path:
    """Where goldbot.log lives (FR-PKG-08's diagnostics export reads this).

    The packaged launcher hides the console window (FR-PKG-03), so this
    file is the only record of what happened once that's true.
    """
    logs_dir = get_data_dir() / "logs"
    logs_dir.mkdir(parents=True, exist_ok=True)
    return logs_dir


def get_lan_access_flag_path() -> Path:
    """NFR-SEC-04: "allow access from other devices on my network" has to
    be readable from two places that can't touch the Django ORM — the
    launcher, which decides the runserver bind address *before* spawning
    the web process, and goldbot/settings.py, which computes ALLOWED_HOSTS
    while Django itself is still loading (too early for the ORM). A plain
    flag file sidesteps both, the same way portable.flag already does for
    FR-PKG-06 — and a bind-address change needs a restart to take effect
    either way, so a file instead of a DB row costs nothing extra here.
    """
    return get_data_dir() / "allow_lan_access.flag"


def is_lan_access_allowed() -> bool:
    return get_lan_access_flag_path().exists()


def get_claude_sandbox_dir() -> Path:
    """CC-04: a dedicated, empty working folder Claude Code runs from —
    holds only the market-analyst skill (ai/skill_manager.py). The model
    has no project files to read here even before --tools "" blocks tool
    use outright. Same restricted-permissions treatment as get_data_dir().
    """
    sandbox_dir = get_data_dir() / "claude_brain"
    sandbox_dir.mkdir(parents=True, exist_ok=True)
    _restrict_to_current_user(sandbox_dir)
    return sandbox_dir
