#!/usr/bin/env -S uv run --script
# /// script
# requires-python = ">=3.15"
# dependencies = ["pytest==8.4.2"]
# ///
"""Does chezmoi's state database still stop an apply where it cannot be written?

Run: python3 tests/apply-suites.py run suite-apply-database-stop

Only a person applies the dotfiles. The deny rule on the command reads its text, so another spelling
of it gets past. A sandboxed session cannot write ~/.config/chezmoi, where chezmoi keeps its state
database, and an apply opens that database for writing before it reads the source. That is chezmoi's
behavior and no promise of its, so this suite holds it.

Each case applies a source of its own (one file, one run_before_ script) with a home, configuration,
state database and cache under its own temporary folder. The database is not named on the command
line: chezmoi puts it beside the configuration file, which is where the sandbox's rule expects it.

The suite stands in for the sandbox with file modes. A sandbox mounts the folder read-only, so there
the open fails as "read-only file system" and here as "permission denied".
"""
import os
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

CHEZMOI = shutil.which("chezmoi")
pytestmark = [
    pytest.mark.skipif(CHEZMOI is None, reason="chezmoi is not installed"),
    pytest.mark.skipif(os.geteuid() == 0, reason="root writes a read-only file, so no mode stops it"),
]

OLD, NEW = "on the machine\n", "from the source\n"


class Tree:
    """One source and one made-up machine, all below ROOT."""

    def __init__(self, root: Path):
        self.root = root
        self.home = root / "home"
        self.source = root / "source"
        self.cache = root / "cache"
        self.tmpdir = root / "tmp"
        self.config = root / "config" / "chezmoi" / "chezmoi.toml"
        self.database = self.config.parent / "chezmoistate.boltdb"
        self.target = self.home / ".example"
        self.ran = root / "ran"
        for folder in (self.home, self.source, self.cache, self.tmpdir, self.config.parent):
            folder.mkdir(parents=True)
        self.config.touch()
        self.target.write_text(OLD)
        (self.source / "dot_example").write_text(NEW)
        (self.source / "run_before_mark.sh").write_text("#!/bin/sh\necho ran >>'%s'\n" % self.ran)

    def chezmoi(self, *args: str) -> subprocess.CompletedProcess:
        # Nothing of the caller's environment: a variable of theirs could name a path of the real home.
        folders = {"HOME": self.home, "TMPDIR": self.tmpdir,
                   **{name: self.root / name.lower() for name in
                      ("XDG_CONFIG_HOME", "XDG_CONFIG_DIRS", "XDG_DATA_HOME", "XDG_DATA_DIRS",
                       "XDG_STATE_HOME", "XDG_CACHE_HOME", "XDG_RUNTIME_DIR")}}
        options = {"--config": self.config, "--source": self.source, "--destination": self.home,
                   "--cache": self.cache}
        for path in [*folders.values(), *options.values(), self.database, self.ran]:
            assert path.resolve().is_relative_to(self.root), "%s is not below %s" % (path, self.root)
        return subprocess.run(
            [CHEZMOI, *(str(part) for option in options.items() for part in option),
             "--no-tty", "--no-pager", "--color=false", *args],
            env={"PATH": "/usr/bin:/bin", **{name: str(path) for name, path in folders.items()}},
            cwd=self.root, stdin=subprocess.DEVNULL, capture_output=True, text=True, timeout=60)

    def make_database(self) -> None:
        done = self.chezmoi("state", "set", "--bucket=suite", "--key=made", "--value=yes")
        assert done.returncode == 0 and self.database.is_file(), done.stderr


@pytest.fixture
def tree(tmp_path):
    made = Tree(tmp_path.resolve())
    yield made
    # A case leaves these read-only, and pytest removes its old folders later.
    made.config.parent.chmod(0o700)
    if made.database.exists():
        made.database.chmod(0o600)


def test_a_read_only_database_stops_the_apply_before_it_changes_anything(tree):
    tree.make_database()
    before = tree.database.read_bytes()
    tree.database.chmod(0o400)
    tree.config.parent.chmod(0o500)
    done = tree.chezmoi("apply")
    assert done.returncode != 0, done.stderr
    assert str(tree.database) in done.stderr and "permission denied" in done.stderr, done.stderr
    assert tree.target.read_text() == OLD
    assert not tree.ran.exists()
    assert tree.database.read_bytes() == before


def test_the_same_apply_with_a_writable_database_changes_the_file_and_runs_the_script(tree):
    """The control: without it the case above would pass for an apply that could never do anything."""
    tree.make_database()
    done = tree.chezmoi("apply")
    assert done.returncode == 0, done.stderr
    assert tree.target.read_text() == NEW
    assert tree.ran.read_text() == "ran\n"


@pytest.mark.parametrize("options, content", [((), OLD), (("--keep-going",), NEW)],
                         ids=["plain", "keep-going"])
def test_known_gap_with_no_database_the_apply_acts_before_it_fails(tree, options, content):
    """KNOWN GAP, held as it is today and not as anyone wants it. With no database chezmoi reads it as
    empty and goes on. It fails only where it records what it has done: the first script has run by
    then, and --keep-going goes on through every script and file. So the database stops an apply only
    on a machine that already has one. A change that fails here may have closed the gap: then update
    this case, and the text at the rule on ~/.config/chezmoi."""
    tree.config.parent.chmod(0o500)
    done = tree.chezmoi("apply", *options)
    assert done.returncode != 0, done.stderr
    assert str(tree.database) in done.stderr, done.stderr
    assert tree.ran.read_text() == "ran\n"
    assert tree.target.read_text() == content
    assert not tree.database.exists()


if __name__ == "__main__":
    sys.exit(pytest.main([__file__, "-q", *sys.argv[1:]]))
