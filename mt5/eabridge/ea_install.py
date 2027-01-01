"""SETUP-05 (the safe slice): copies the bridge EA's source into the Mac
Wine MT5 terminal's Experts folder, so the user only has to open
MetaEditor and press F7 — not also find and copy the file by hand.

Deliberately stops there. Compiling (.mq5 -> .ex5) needs MetaEditor's own
compiler; there's no confirmed headless way to drive it from inside the
Mac app's Wine wrapper without a real terminal to verify the attempt
against, so that step — and attaching the compiled EA to a chart, and
ticking "Allow Algo Trading" — stay manual, per mt5/eabridge/README.md.
"""

import shutil
from pathlib import Path

EA_SOURCE = Path(__file__).parent / "ea" / "GoldBotBridge.mq5"


def install_ea(data_folder: Path) -> Path:
    """Copies the EA source into `<data_folder>/MQL5/Experts/`. Returns
    the destination path. Raises FileNotFoundError if the bundled EA
    source is somehow missing (it ships with GoldBot, so that would be a
    packaging bug, not a user error).
    """
    if not EA_SOURCE.is_file():
        raise FileNotFoundError(f"Bundled EA source not found at {EA_SOURCE}")
    dest_dir = Path(data_folder) / "MQL5" / "Experts"
    dest_dir.mkdir(parents=True, exist_ok=True)
    dest = dest_dir / EA_SOURCE.name
    shutil.copy2(EA_SOURCE, dest)
    return dest
