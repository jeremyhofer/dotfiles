#!/usr/bin/env -S uv run --script
# /// script
# requires-python = ">=3.15"
# dependencies = ["pytest==8.4.2"]
# ///
"""Tests for `apply-suites.py nested-data [ROOT]`, the command line of the nested-data guard that
`pre` runs, which dotfiles-apply runs on each machine before an apply.

Held: a worktree whose `.chezmoidata` file differs from the root's is printed and the exit is 1; one
byte-identical to the root's prints nothing and exits 0, as does a tree with no nested data; a file
the root lacks is printed; ROOT that is not a directory exits 2. APPLY_SUITES_UNDER_TEST=<file>
tests a copy instead of this source tree's (how the old tool is shown to fail)."""
import os
import subprocess
import sys
from pathlib import Path

import pytest

HERE = Path(__file__).resolve().parent
TOOL = Path(os.environ.get("APPLY_SUITES_UNDER_TEST") or HERE / "apply-suites.py")


def nested(root: Path) -> subprocess.CompletedProcess:
    return subprocess.run([sys.executable, str(TOOL), "nested-data", str(root)],
                          capture_output=True, text=True, stdin=subprocess.DEVNULL)


@pytest.fixture
def src(tmp_path: Path) -> Path:
    (tmp_path / ".chezmoidata").mkdir()
    (tmp_path / ".chezmoidata" / "grants.yaml").write_text("grants: [a, b]\n")
    (tmp_path / ".chezmoidata.toml").write_text("x = 1\n")
    return tmp_path


def worktree(src: Path, name: str) -> Path:
    wt = src / ".claude" / "worktrees" / name
    (wt / ".chezmoidata").mkdir(parents=True)
    return wt


def test_a_differing_worktree_file_is_printed_and_exits_1(src: Path) -> None:
    wt = worktree(src, "old")
    (wt / ".chezmoidata" / "grants.yaml").write_text("grants: [a]\n")
    r = nested(src)
    assert r.returncode == 1, r.stderr
    assert r.stdout.splitlines() == [
        ".claude/worktrees/old/.chezmoidata/grants.yaml"
        " (differs from the checkout's .chezmoidata/grants.yaml)"]


def test_a_file_the_root_lacks_is_printed(src: Path) -> None:
    wt = worktree(src, "new")
    (wt / ".chezmoidata.yaml").write_text("y: 2\n")
    r = nested(src)
    assert r.returncode == 1, r.stderr
    assert r.stdout.splitlines() == [
        ".claude/worktrees/new/.chezmoidata.yaml (the checkout has no .chezmoidata.yaml)"]


def test_a_byte_identical_worktree_passes(src: Path) -> None:
    wt = worktree(src, "same")
    (wt / ".chezmoidata" / "grants.yaml").write_bytes((src / ".chezmoidata" / "grants.yaml").read_bytes())
    (wt / ".chezmoidata.toml").write_bytes((src / ".chezmoidata.toml").read_bytes())
    r = nested(src)
    assert (r.returncode, r.stdout) == (0, ""), r.stderr


def test_no_nested_data_passes(src: Path) -> None:
    r = nested(src)
    assert (r.returncode, r.stdout) == (0, ""), r.stderr


def test_a_root_that_is_not_a_directory_exits_2(tmp_path: Path) -> None:
    r = nested(tmp_path / "missing")
    assert r.returncode == 2
    assert r.stdout == ""


if __name__ == "__main__":
    sys.exit(pytest.main([__file__, "-q"]))
