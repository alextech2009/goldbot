"""FR-PKG-09: one build command producing both the Windows installer and
the portable ZIP, with the version number read from the single source of
truth (core/version.py) rather than typed twice.

Usage:
    python build.py

What it does, in order:
  1. Runs PyInstaller against build_packaging/goldbot.spec, producing the
     one-folder build at dist/GoldBot/ (FR-PKG-01).
  2. Copies that folder, drops a `portable.flag` inside its `_internal/`
     directory (that's where core/paths.py's BASE_DIR resolves to once
     frozen — confirmed by actually inspecting a real frozen build, not
     guessed), and zips it as dist/GoldBot-{version}-portable.zip
     (FR-PKG-06's portable mode).
  3. If Inno Setup's `iscc` is on PATH, compiles build_packaging/installer.iss
     against the *original* (non-portable) dist/GoldBot/ into
     installer_output/GoldBot-Setup-{version}.exe (FR-PKG-01/02).
     Inno Setup only runs on Windows, so step 3 is skipped with a clear
     message anywhere else — the exact kind of non-Windows limitation
     FR-PKG-07 asks the app itself to be upfront about.

Before any of that, if `pip-audit` is on PATH, it's run against
requirements.txt (NFR-SEC-09) and the result is printed — a known CVE in a
pinned dependency is a loud warning, not a silent build failure, since a
transitive constraint from another pin (see requirements.txt's own pillow
comment) can make a given finding currently unfixable without a much
bigger, separate change.

Both outputs come from the one PyInstaller build in step 1, so there is
never a version mismatch between the installer and the portable ZIP.
"""

import shutil
import subprocess
import sys
from pathlib import Path

BASE_DIR = Path(__file__).resolve().parent
sys.path.insert(0, str(BASE_DIR))

from core.version import __version__

DIST_DIR = BASE_DIR / "dist"
APP_DIR = DIST_DIR / "GoldBot"
PORTABLE_STAGE_DIR = DIST_DIR / "GoldBot-portable-stage"
PORTABLE_ZIP = DIST_DIR / f"GoldBot-{__version__}-portable"
INSTALLER_SCRIPT = BASE_DIR / "build_packaging" / "installer.iss"
INSTALLER_OUTPUT_DIR = BASE_DIR / "installer_output"


def run_pip_audit() -> None:
    pip_audit = shutil.which("pip-audit")
    if pip_audit is None:
        print("== Skipping pip-audit: not installed (`pip install pip-audit`). ==")
        return

    print("== Running pip-audit against requirements.txt (NFR-SEC-09) ==")
    result = subprocess.run(
        [pip_audit, "-r", "requirements.txt"], cwd=BASE_DIR, check=False,
    )
    if result.returncode != 0:
        print("   pip-audit found known vulnerabilities above — see requirements.txt")
        print("   for any that are a deliberate, documented exception; fix the rest")
        print("   before shipping if you can.")


def run_pyinstaller() -> None:
    print(f"== Building GoldBot {__version__} with PyInstaller ==")
    subprocess.run(
        [sys.executable, "-m", "PyInstaller", "build_packaging/goldbot.spec", "--noconfirm"],
        cwd=BASE_DIR, check=True,
    )


def build_portable_zip() -> Path:
    print("== Building the portable ZIP ==")
    if PORTABLE_STAGE_DIR.exists():
        shutil.rmtree(PORTABLE_STAGE_DIR)
    shutil.copytree(APP_DIR, PORTABLE_STAGE_DIR)
    (PORTABLE_STAGE_DIR / "_internal" / "portable.flag").touch()

    zip_path = shutil.make_archive(str(PORTABLE_ZIP), "zip", root_dir=PORTABLE_STAGE_DIR)
    shutil.rmtree(PORTABLE_STAGE_DIR)
    print(f"   -> {zip_path}")
    return Path(zip_path)


def build_installer() -> Path | None:
    iscc = shutil.which("iscc") or shutil.which("ISCC")
    if iscc is None:
        print("== Skipping the installer: Inno Setup (iscc) was not found on PATH. ==")
        print("   Build it on Windows with Inno Setup installed, or install Inno Setup")
        print("   from https://jrsoftware.org/isinfo.php and re-run this script there.")
        return None

    print("== Building the installer with Inno Setup ==")
    INSTALLER_OUTPUT_DIR.mkdir(exist_ok=True)
    subprocess.run(
        [
            iscc,
            f"/DMyAppVersion={__version__}",
            f"/DMyAppSourceDir={APP_DIR}",
            f"/O{INSTALLER_OUTPUT_DIR}",
            str(INSTALLER_SCRIPT),
        ],
        cwd=BASE_DIR, check=True,
    )
    output = INSTALLER_OUTPUT_DIR / f"GoldBot-Setup-{__version__}.exe"
    print(f"   -> {output}")
    return output


def main() -> None:
    run_pip_audit()
    run_pyinstaller()
    portable_zip = build_portable_zip()
    installer = build_installer()

    print()
    print(f"GoldBot {__version__} build finished.")
    print(f"  Portable ZIP: {portable_zip}")
    print(f"  Installer:    {installer or '(not built on this OS — see message above)'}")


if __name__ == "__main__":
    main()
