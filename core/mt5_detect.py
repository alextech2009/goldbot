"""SETUP-03: best-effort detection of an installed MT5 terminal, so the
setup wizard can offer to fill in `terminal_path` automatically instead of
asking the user to find it themselves, and can show a "Download MT5"
screen when nothing is found rather than a confusing blank field.

Detection here is necessarily best-effort and platform-specific: Windows
terminals mostly land in a few well-known places, but a Mac MT5 app is
itself a broker-branded bundle (many brokers ship their own-named copy,
e.g. "MetaTrader 5.app", "MetaTrader 5 - ExampleBroker.app") whose
*internal* bundled-Windows-environment data folder layout isn't something
this project has verified against a real install — SETUP-05's own EA
auto-install step has the same caveat. Finding nothing here is an
expected, designed-for outcome (the wizard's own fallback screen), not a
bug to chase further without a real terminal to test against.
"""

import os
import sys
from pathlib import Path

DOWNLOAD_URL = "https://www.metatrader5.com/en/download"


def find_windows_terminals() -> list[Path]:
    """Globs the common per-user and per-machine install roots. A
    broker-branded build usually keeps the same `terminal64.exe` name,
    just in its own folder under one of these roots.
    """
    candidates: list[Path] = []
    appdata = os.environ.get("APPDATA")
    if appdata:
        candidates.extend(Path(appdata).glob("MetaQuotes/Terminal/*/terminal64.exe"))
    for program_files in (os.environ.get("ProgramFiles"), os.environ.get("ProgramFiles(x86)")):
        if program_files:
            candidates.extend(Path(program_files).glob("*/terminal64.exe"))
    return sorted({p for p in candidates if p.is_file()})


def find_macos_terminals(applications_dir: Path | None = None) -> list[Path]:
    """Globs /Applications for any app bundle with "MetaTrader 5" in its
    name — does NOT look inside the bundle for its data folder (that's
    SETUP-05's job, and genuinely needs verifying against a real broker
    build first; see this module's own docstring).
    """
    root = applications_dir or Path("/Applications")
    if not root.is_dir():
        return []
    return sorted(p for p in root.glob("*MetaTrader*5*.app") if p.is_dir())


def find_installed_terminals() -> list[Path]:
    if sys.platform == "win32":
        return find_windows_terminals()
    if sys.platform == "darwin":
        return find_macos_terminals()
    return []
