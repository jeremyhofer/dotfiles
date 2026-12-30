#!/usr/bin/env -S uv run --script
# /// script
# requires-python = ">=3.15"
# dependencies = ["pytest==8.4.2"]
# ///
"""Tests for worktrees-subvolume, which makes a repository's .claude/worktrees a btrfs subvolume so
snapshots of the directory holding the repository skip its worktrees.

Run: python3 tests/apply-suites.py run suite-worktrees-subvolume
 or: uv run --script tests/test-worktrees-subvolume.py

What is held, on a real btrfs filesystem:

* the point of the tool: a snapshot of the subvolume holding the repository keeps the repository's
  own files and holds .claude/worktrees EMPTY, while the live worktree keeps its file;
* absent: created as a subvolume (inode 256, its own device number), one line printed; .claude is
  made first when the repository has none;
* empty plain directory: converted in place;
* a directory holding anything: left as it is, byte for byte, with nothing printed; `--check`
  reports it and exits 1;
* already a subvolume: nothing printed, nothing changed, exit 0 (run twice);
* a symbolic link, a linked worktree's root (.git is a file) and a path that is no clone: untouched;
* `btrfs` not on PATH: exit 1, a warning naming btrfs-progs, and nothing left behind (not even the
  .claude it made);
* through worktrunk: the shipped worktrunk config (home/dot_config/worktrunk/base.toml.tmpl, rendered with
  .claude/worktrees chosen) and real `wt switch --create` leave the new worktree inside a subvolume,
  so its hook runs before the worktree's directory exists. Needs wt and chezmoi; a skip without.

Off btrfs (the suite's temporary directory, tmpfs on Linux and APFS on macOS) and with no mount table
at all (a WORKTREES_SUBVOLUME_MOUNTINFO naming no file, which is how macOS reads): nothing made,
nothing printed, exit 0. The mount table's octal escapes are decoded (a mount point with a space).

The btrfs cases need Linux, btrfs-progs and a writable btrfs directory: WORKTREES_SUBVOLUME_TEST_ROOT,
else $XDG_CACHE_HOME or ~/.cache. Each is a skip when absent, its reason printed (-rs). Their scratch is removed after
each case (`rmdir` removes an empty subvolume, so an ordinary recursive delete does).

So it asks the runner for WORKTREES_SUBVOLUME_TEST_ROOT (`env` line in tests/coverage.map), which
tests/small_env.py sets to the caller's XDG_CACHE_HOME or ~/.cache where the caller names no other:
the new HOME a suite gets is in the temporary directory, which is not btrfs. HOME itself is not
asked for, and every run, a direct one too, happens under a scratch HOME.
"""
import os
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

import pytest

from source_copy import chezmoi_source  # noqa: E402  (a placeholder-free copy for chezmoi's --source)
from source_dir import source_path  # noqa: E402

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent
TOOL = ROOT / source_path("private_dot_local") / "bin" / "executable_worktrees-subvolume"
WT_TEMPLATE = ROOT / source_path("dot_config") / "worktrunk" / "base.toml.tmpl"

# The suites' runner points git at this file already; a direct run needs it too, so the machine's own
# commit hooks and signing never reach a throwaway repository.
os.environ["GIT_CONFIG_GLOBAL"] = str(HERE / "git-isolated.gitconfig")
os.environ["GIT_CONFIG_NOSYSTEM"] = "1"

# Read before HOME is moved: a direct run finds ~/.cache under the caller's home.
TEST_ROOT = os.environ.get("WORKTREES_SUBVOLUME_TEST_ROOT") or os.environ.get("XDG_CACHE_HOME") or (
    os.path.expanduser("~/.cache"))


@pytest.fixture(scope="session", autouse=True)
def scratch_home(tmp_path_factory):
    with pytest.MonkeyPatch.context() as patch:
        patch.setenv("HOME", str(tmp_path_factory.mktemp("home")))
        for name in ("XDG_CACHE_HOME", "XDG_CONFIG_HOME", "XDG_DATA_HOME", "XDG_STATE_HOME"):
            patch.delenv(name, raising=False)
        yield


def run(*args, env=None):
    e = dict(os.environ)
    e.pop("WORKTREES_SUBVOLUME_MOUNTINFO", None)
    if env:
        e.update(env)
    return subprocess.run([sys.executable, str(TOOL), *map(str, args)], capture_output=True, text=True, env=e)


def is_subvolume(p):
    return p.is_dir() and not p.is_symlink() and p.stat().st_ino == 256


def make_clone(parent, name="repo"):
    r = Path(parent) / name
    r.mkdir(parents=True)
    subprocess.run(["git", "init", "-q", str(r)], check=True)
    return r


def btrfs_root():
    """A writable directory on btrfs, or a reason to skip."""
    if not sys.platform.startswith("linux"):
        return None, "btrfs cases need Linux"
    if not shutil.which("btrfs"):
        return None, "btrfs cases need btrfs-progs on PATH"
    base = TEST_ROOT
    if not os.path.isdir(base) or not os.access(base, os.W_OK):
        return None, "no writable directory at %s for the btrfs cases (WORKTREES_SUBVOLUME_TEST_ROOT)" % base
    t = subprocess.run(["stat", "-f", "-c", "%T", base], capture_output=True, text=True).stdout.strip()
    if t != "btrfs":
        return None, "%s is on %s, not btrfs (set WORKTREES_SUBVOLUME_TEST_ROOT)" % (base, t or "unknown")
    return base, ""


@pytest.fixture
def bt():
    base, why = btrfs_root()
    if base is None:
        pytest.skip(why)
    d = Path(tempfile.mkdtemp(prefix="worktrees-subvolume-test.", dir=base))
    yield d
    shutil.rmtree(d)


# ---- on btrfs ------------------------------------------------------------------------------------

def test_a_snapshot_of_the_parent_holds_the_worktrees_directory_empty(bt):
    parent = bt / "parent"
    subprocess.run(["btrfs", "subvolume", "create", str(parent)], check=True, capture_output=True)
    r = make_clone(parent)
    (r / "kept.txt").write_text("in the snapshot\n")
    res = run(r)
    assert res.returncode == 0, res.stderr
    wt = r / ".claude" / "worktrees" / "feature"
    wt.mkdir()
    (wt / "churn.bin").write_text("not in the snapshot\n")
    snap = bt / "snap"
    subprocess.run(["btrfs", "subvolume", "snapshot", str(parent), str(snap)], check=True, capture_output=True)
    assert (snap / "repo" / "kept.txt").read_text() == "in the snapshot\n"
    assert (snap / "repo" / ".claude" / "worktrees").is_dir()
    assert list((snap / "repo" / ".claude" / "worktrees").iterdir()) == []
    assert (wt / "churn.bin").exists()


def test_absent_is_created_as_a_subvolume_with_claude_made_first(bt):
    r = make_clone(bt)
    res = run(r)
    d = r / ".claude" / "worktrees"
    assert res.returncode == 0, res.stderr
    assert is_subvolume(d)
    assert d.stat().st_dev != r.stat().st_dev
    assert not is_subvolume(r / ".claude")
    assert res.stdout.strip() == "worktrees-subvolume: %s: created as a subvolume" % d
    assert res.stderr == ""


def test_an_empty_plain_directory_is_converted(bt):
    r = make_clone(bt)
    d = r / ".claude" / "worktrees"
    d.mkdir(parents=True)
    assert not is_subvolume(d)
    res = run(r)
    assert res.returncode == 0, res.stderr
    assert is_subvolume(d)
    assert "converted" in res.stdout


def test_a_directory_holding_a_worktree_is_left_as_it_is(bt):
    r = make_clone(bt)
    d = r / ".claude" / "worktrees"
    (d / "live").mkdir(parents=True)
    (d / "live" / "work.txt").write_text("uncommitted\n")
    ino = d.stat().st_ino
    res = run(r)
    assert res.returncode == 0, res.stderr
    assert (res.stdout, res.stderr) == ("", "")
    assert d.stat().st_ino == ino and not is_subvolume(d)
    assert (d / "live" / "work.txt").read_text() == "uncommitted\n"
    chk = run("--check", r)
    assert chk.returncode == 1
    assert "holding 1 entry; converts once it is empty" in chk.stdout


def test_an_existing_subvolume_is_left_alone_and_the_run_repeats_cleanly(bt):
    r = make_clone(bt)
    assert run(r).returncode == 0
    d = r / ".claude" / "worktrees"
    (d / "x").mkdir()
    for _ in range(2):
        res = run(r)
        assert (res.returncode, res.stdout, res.stderr) == (0, "", "")
    assert (d / "x").is_dir() and is_subvolume(d)
    chk = run("--check", r)
    assert chk.returncode == 0 and chk.stdout.strip().endswith(": a subvolume")


def test_a_symbolic_link_is_left_as_it_is(bt):
    r = make_clone(bt)
    (r / ".claude").mkdir()
    (bt / "elsewhere").mkdir()
    (r / ".claude" / "worktrees").symlink_to(bt / "elsewhere")
    res = run(r)
    assert (res.returncode, res.stdout, res.stderr) == (0, "", "")
    assert (r / ".claude" / "worktrees").is_symlink()
    assert run("--check", r).returncode == 1


def test_a_linked_worktree_and_a_non_clone_are_skipped(bt):
    linked = bt / "linked"
    linked.mkdir()
    (linked / ".git").write_text("gitdir: /nowhere\n")
    plain = bt / "plain"
    plain.mkdir()
    res = run(linked, plain)
    assert (res.returncode, res.stdout, res.stderr) == (0, "", "")
    assert not (linked / ".claude").exists() and not (plain / ".claude").exists()
    chk = run("--check", linked)
    assert chk.returncode == 0 and "not a standard clone" in chk.stdout


def test_without_btrfs_on_path_it_warns_and_leaves_nothing_behind(bt, tmp_path):
    r = make_clone(bt)
    nobin = tmp_path / "bin"
    nobin.mkdir()
    res = run(r, env={"PATH": str(nobin)})
    assert res.returncode == 1
    assert "btrfs-progs" in res.stderr
    assert not (r / ".claude").exists()


def test_without_btrfs_on_path_an_empty_directory_is_put_back(bt, tmp_path):
    r = make_clone(bt)
    d = r / ".claude" / "worktrees"
    d.mkdir(parents=True)
    nobin = tmp_path / "bin"
    nobin.mkdir()
    res = run(r, env={"PATH": str(nobin)})
    assert res.returncode == 1
    assert d.is_dir() and not is_subvolume(d)


# ---- through worktrunk, with the shipped config ---------------------------------------------------

def render_worktrunk_config(dest, claude_worktrees):
    """home/dot_config/worktrunk/base.toml.tmpl rendered against a scratch chezmoi config, never the
    machine's, with the per-machine flag that chooses .claude/worktrees set as asked."""
    cfg = dest.parent / "chezmoi.toml"
    cfg.write_text('sourceDir = "%s"\n[data]\nclaudeWorktrees = %s\n' % (chezmoi_source(ROOT, __file__), "true" if claude_worktrees else "false"))
    with open(WT_TEMPLATE) as src, open(dest, "w") as out:
        subprocess.run(["chezmoi", "--config", str(cfg), "--source", str(chezmoi_source(ROOT, __file__)), "--persistent-state",
                        str(dest.parent / "chezmoi.db"), "execute-template"], stdin=src, stdout=out, check=True)


def test_wt_switch_create_makes_the_new_worktree_inside_a_subvolume(bt, tmp_path):
    for exe in ("wt", "chezmoi"):
        if not shutil.which(exe):
            pytest.skip("%s not installed" % exe)
    conf = tmp_path / "base.toml"
    render_worktrunk_config(conf, True)
    bindir = tmp_path / "bin"
    bindir.mkdir()
    (bindir / "worktrees-subvolume").symlink_to(TOOL)
    # `wt` asks `claude plugin list`, which reaches the network; a failing stub reads as no plugin.
    (bindir / "claude").write_text("#!/bin/sh\nexit 1\n")
    (bindir / "claude").chmod(0o755)
    r = make_clone(bt)
    subprocess.run(["git", "-C", str(r), "commit", "-q", "--allow-empty", "-m", "c1"], check=True)
    env = dict(os.environ, PATH="%s:%s" % (bindir, os.environ["PATH"]))
    res = subprocess.run(["wt", "-y", "--config", str(conf), "switch", "--create", "feature", "--no-cd"],
                         cwd=r, env=env, capture_output=True, text=True)
    assert res.returncode == 0, res.stderr
    d = r / ".claude" / "worktrees"
    assert is_subvolume(d), res.stderr
    wt = d / "feature"
    assert subprocess.run(["git", "-C", str(wt), "branch", "--show-current"], capture_output=True,
                          text=True).stdout.strip() == "feature"
    assert wt.stat().st_dev == d.stat().st_dev != r.stat().st_dev


# ---- off btrfs -----------------------------------------------------------------------------------

def test_off_btrfs_nothing_is_made(tmp_path):
    if sys.platform.startswith("linux"):
        t = subprocess.run(["stat", "-f", "-c", "%T", str(tmp_path)], capture_output=True, text=True).stdout.strip()
        if t == "btrfs":
            pytest.skip("the temporary directory is on btrfs; set TMPDIR to one that is not")
    r = make_clone(tmp_path)
    res = run(r)
    assert (res.returncode, res.stdout, res.stderr) == (0, "", "")
    assert not (r / ".claude").exists()
    if sys.platform.startswith("linux"):
        assert "not on btrfs" in run("--check", r).stdout


def test_with_no_mount_table_nothing_is_made(tmp_path):
    r = make_clone(tmp_path)
    env = {"WORKTREES_SUBVOLUME_MOUNTINFO": str(tmp_path / "absent")}
    res = run(r, env=env)
    assert (res.returncode, res.stdout, res.stderr) == (0, "", "")
    assert not (r / ".claude").exists()
    chk = run("--check", r, env=env)
    assert chk.returncode == 0 and "not Linux" in chk.stdout


def test_a_mount_point_with_a_space_is_decoded(tmp_path):
    spaced = tmp_path / "a b"
    r = make_clone(spaced)
    table = tmp_path / "mountinfo"
    escaped = str(spaced).replace(" ", "\\040")
    table.write_text(
        "1 0 0:1 / / rw - tmpfs none rw\n"
        "2 1 0:2 / %s rw shared:1 - btrfs /dev/x rw,subvol=/x\n" % escaped)
    chk = run("--check", r, env={"WORKTREES_SUBVOLUME_MOUNTINFO": str(table)})
    assert chk.returncode == 1
    assert chk.stdout.strip().endswith(": absent; made a subvolume when it is next ensured")


def test_usage():
    assert run().returncode == 2
    assert run("--bogus", ".").returncode == 2
    h = run("--help")
    assert h.returncode == 0 and "worktrees-subvolume --check" in h.stdout


if __name__ == "__main__":
    sys.exit(pytest.main([__file__, "-q", "-rs", *sys.argv[1:]]))
