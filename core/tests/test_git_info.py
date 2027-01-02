import subprocess
from unittest.mock import patch

from core import git_info


def test_current_git_commit_matches_real_git_rev_parse():
    """Sanity-checks the plain-file-read implementation against git's own
    answer for this actual checkout — the one thing that must never
    silently drift, since everything else here is a unit test against a
    fabricated .git directory.
    """
    expected = subprocess.run(
        ["git", "rev-parse", "HEAD"], cwd=git_info.BASE_DIR, capture_output=True, text=True, check=True,
    ).stdout.strip()
    assert git_info.current_git_commit() == expected


def test_no_git_directory_returns_empty_string(tmp_path):
    with patch.object(git_info, "GIT_DIR", tmp_path / "not_a_real_git_dir"):
        assert git_info.current_git_commit() == ""


def test_detached_head_reads_the_hash_directly(tmp_path):
    git_dir = tmp_path / ".git"
    git_dir.mkdir()
    (git_dir / "HEAD").write_text("deadbeefcafe0000000000000000000000000000\n")
    with patch.object(git_info, "GIT_DIR", git_dir):
        assert git_info.current_git_commit() == "deadbeefcafe0000000000000000000000000000"


def test_branch_head_follows_the_ref_to_its_loose_file(tmp_path):
    git_dir = tmp_path / ".git"
    (git_dir / "refs" / "heads").mkdir(parents=True)
    (git_dir / "HEAD").write_text("ref: refs/heads/main\n")
    (git_dir / "refs" / "heads" / "main").write_text("1111111111111111111111111111111111111111\n")
    with patch.object(git_info, "GIT_DIR", git_dir):
        assert git_info.current_git_commit() == "1111111111111111111111111111111111111111"


def test_branch_head_falls_back_to_packed_refs(tmp_path):
    """After `git gc`, a branch's ref can live only in packed-refs, with
    no loose refs/heads/<branch> file of its own.
    """
    git_dir = tmp_path / ".git"
    git_dir.mkdir()
    (git_dir / "HEAD").write_text("ref: refs/heads/main\n")
    (git_dir / "packed-refs").write_text(
        "# pack-refs with: peeled fully-peeled sorted\n"
        "2222222222222222222222222222222222222222 refs/heads/main\n",
    )
    with patch.object(git_info, "GIT_DIR", git_dir):
        assert git_info.current_git_commit() == "2222222222222222222222222222222222222222"


def test_ref_with_no_loose_file_and_no_packed_refs_returns_empty_string(tmp_path):
    git_dir = tmp_path / ".git"
    git_dir.mkdir()
    (git_dir / "HEAD").write_text("ref: refs/heads/main\n")
    with patch.object(git_info, "GIT_DIR", git_dir):
        assert git_info.current_git_commit() == ""
