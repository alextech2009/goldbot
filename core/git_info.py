"""Answers "what commit is actually on disk right now" — read directly
from .git, never by shelling out to the `git` binary, since this gets
called on (almost) every request from core.context_processors and that
module deliberately avoids subprocess calls there (see its own docstring
on the `lsof` port check it keeps out for exactly that reason). A plain
checkout's `.git/HEAD` plus at most one more small file read is all this
ever costs.

A packaged build ships no `.git` directory at all (README's MAC-08
packaging step only freezes the application code) — current_git_commit()
simply returns "" there, same as any other non-git checkout.
"""

from core.paths import BASE_DIR

GIT_DIR = BASE_DIR / ".git"


def current_git_commit() -> str:
    """The repo's current HEAD commit hash, or "" if there's no git
    checkout to read (a packaged build, or .git missing/corrupt). Never
    raises.
    """
    head_file = GIT_DIR / "HEAD"
    if not head_file.exists():
        return ""
    try:
        head = head_file.read_text().strip()
        if not head.startswith("ref:"):
            return head  # detached HEAD: the hash is right there

        ref_name = head.split(" ", 1)[1].strip()
        ref_file = GIT_DIR / ref_name
        if ref_file.exists():
            return ref_file.read_text().strip()

        # The ref has no loose file of its own — normal after `git gc`
        # packs it into packed-refs instead.
        packed_refs = GIT_DIR / "packed-refs"
        if packed_refs.exists():
            for line in packed_refs.read_text().splitlines():
                if line.endswith(f" {ref_name}"):
                    return line.split(" ", 1)[0]
        return ""
    except OSError:
        return ""
