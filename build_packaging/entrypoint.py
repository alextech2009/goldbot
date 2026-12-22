"""Lives in `build_packaging/`, not `packaging/` — the spec's suggested
name collides with the very common third-party `packaging` library
(pulled in by pip/setuptools/pyinstaller itself), which Python resolves
*before* this project's own top-level directory on a real install. That
was confirmed directly on this machine before writing any of this
package: the pip-installed one wins even with the project root prepended
to sys.path. See the Phase 8 README section for the full story.

The ONE PyInstaller entry point (FR-PKG-01/09): everything the packaged
app does — showing the launcher window, running migrations, serving the
dashboard, running the bot — goes through this single frozen executable,
dispatched by argv, because a PyInstaller build has no separate `python`
or `manage.py` to shell out to the way dev mode does.

    GoldBot.exe                        -> the launcher window + tray icon
    GoldBot.exe --django <command> ...  -> exactly like `manage.py <command> ...`

launcher/process_manager.py is the other half of this: in a frozen build
it re-invokes `sys.executable` (which IS this exe) with `--django ...`
instead of pointing a real interpreter at manage.py. See its module
docstring for why.
"""

import os
import sys


def main() -> None:
    if len(sys.argv) > 1 and sys.argv[1] == "--django":
        os.environ.setdefault("DJANGO_SETTINGS_MODULE", "goldbot.settings")
        from django.core.management import execute_from_command_line

        # argv[0] stays the program name; everything after "--django" is
        # the real manage.py-style command and its arguments.
        execute_from_command_line([sys.argv[0], *sys.argv[2:]])
        return

    from launcher.main import main as launcher_main

    launcher_main()


if __name__ == "__main__":
    main()
