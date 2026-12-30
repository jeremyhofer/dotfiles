#!/usr/bin/env -S uv run --script
# /// script
# requires-python = ">=3.15"
# dependencies = ["pytest==8.4.2"]
# ///
"""Tests for tests/source_copy.py: the copy of the checkout that a suite gives chezmoi as its source,
so that a sandbox placeholder (which another session's command puts in the checkout and removes
again) can never be what chezmoi lists.

Run: python3 tests/apply-suites.py run suite-source-copy
 or: uv run --script tests/test-source-copy.py [-k <pattern>]

* The copy holds tracked files, untracked files that are not ignored, and the uncommitted edit of a
  tracked file; it leaves out an ignored file and .git.
* An empty read-only file at a protected name, an empty folder at one, and a device file are left
  out; a writable or non-empty file of the same name is work and is copied.
* A file that vanishes after the listing is skipped, a placeholder or not; an unreadable file that
  is not a placeholder is an error, not a silent gap.
* A suite whose chezmoi --source is the copy renders while a placeholder appears and disappears in
  the live checkout.
"""
import os
import shutil
import stat
import subprocess
import sys
import threading
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent))
import source_copy  # noqa: E402
from source_dir import source_path  # noqa: E402

CHEZMOI = shutil.which("chezmoi")
PLUGIN = Path(__file__).resolve().parent.parent / "tools" / "nx" / "suites.js"
ISOLATED = Path(__file__).resolve().parent / "git-isolated.gitconfig"


def git(repo, *args):
    env = dict(os.environ, GIT_CONFIG_GLOBAL=str(ISOLATED), GIT_CONFIG_SYSTEM="/dev/null")
    subprocess.run(["git", "-C", str(repo), *args], check=True, capture_output=True, env=env)


@pytest.fixture(autouse=True)
def isolated_git(monkeypatch):
    monkeypatch.setenv("GIT_CONFIG_GLOBAL", str(ISOLATED))
    monkeypatch.setenv("GIT_CONFIG_SYSTEM", "/dev/null")


@pytest.fixture
def checkout(tmp_path):
    """A small repository with a tracked file, an edited tracked file, an untracked file, an ignored one."""
    repo = tmp_path / "checkout"
    repo.mkdir()
    git(repo, "init", "-q")
    (repo / ".gitignore").write_text("node_modules/\n")
    (repo / "tracked.txt").write_text("one\n")
    (repo / "dir").mkdir()
    (repo / "dir" / "deep.txt").write_text("deep\n")
    (repo / "link").symlink_to("tracked.txt")
    git(repo, "add", ".gitignore", "tracked.txt", "dir/deep.txt", "link")
    git(repo, "-c", "user.name=t", "-c", "user.email=t@example.invalid", "commit", "-q", "--no-gpg-sign", "-m", "c")
    (repo / "tracked.txt").write_text("edited\n")
    (repo / "untracked.txt").write_text("new\n")
    (repo / "node_modules").mkdir()
    (repo / "node_modules" / "x.js").write_text("x\n")
    return repo


def readonly_empty(path):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text("")
    path.chmod(0o444)


def copied(checkout, tmp_path):
    out = source_copy.copy_source(checkout, tmp_path / "copy")
    return {p.relative_to(out).as_posix() for p in out.rglob("*") if not p.is_dir()}


def test_the_copy_holds_the_working_tree_and_leaves_out_what_git_ignores(checkout, tmp_path):
    got = copied(checkout, tmp_path)
    assert got == {".gitignore", "tracked.txt", "dir/deep.txt", "link", "untracked.txt"}
    assert (tmp_path / "copy" / "tracked.txt").read_text() == "edited\n", "an uncommitted edit is tested"
    assert (tmp_path / "copy" / "link").is_symlink()


@pytest.mark.parametrize("name", [".bashrc", ".gitconfig", ".mcp.json", ".claude/settings.json", "dir/.zshrc"])
def test_an_empty_read_only_file_at_a_protected_name_is_not_copied(checkout, tmp_path, name):
    readonly_empty(checkout / name)
    assert name not in copied(checkout, tmp_path)


def test_a_file_at_a_protected_name_that_is_work_is_copied(checkout, tmp_path):
    (checkout / ".bashrc").write_text("export A=1\n")  # not empty
    (checkout / ".zshrc").write_text("")  # empty but writable
    readonly_empty(checkout / "not-protected.txt")  # empty and read-only but no protected name
    got = copied(checkout, tmp_path)
    assert {".bashrc", ".zshrc", "not-protected.txt"} <= got


def test_an_empty_folder_at_a_protected_name_is_not_in_the_copy(checkout, tmp_path):
    (checkout / ".vscode").mkdir()
    copied(checkout, tmp_path)
    assert not (tmp_path / "copy" / ".vscode").exists()


def test_a_device_file_is_not_copied(checkout, tmp_path):
    if not stat.S_ISCHR(os.stat("/dev/null").st_mode):
        pytest.skip("no character device at /dev/null")
    # The sandbox mounts /dev/null at a protected name: a bind mount needs root, so a symlink to the
    # device stands in for the listing, and `placeholder` is asked of the device itself.
    assert source_copy.placeholder("/dev", "null")
    assert not source_copy.placeholder("/dev", "nonexistent-name")


def test_a_file_that_vanishes_after_the_listing_is_skipped(checkout, tmp_path, monkeypatch):
    readonly_empty(checkout / ".gitconfig")
    real = source_copy.listed

    def listing_then_vanishing(root):
        names = real(root)
        (checkout / ".gitconfig").chmod(0o644)
        (checkout / ".gitconfig").unlink()  # what the sandbox does when its command ends
        (checkout / "untracked.txt").unlink()  # and a file that is not a placeholder at all
        return names

    monkeypatch.setattr(source_copy, "listed", listing_then_vanishing)
    got = copied(checkout, tmp_path)
    assert ".gitconfig" not in got and "untracked.txt" not in got and "tracked.txt" in got


def test_an_unreadable_file_that_is_no_placeholder_is_an_error(checkout, tmp_path):
    if os.geteuid() == 0:
        pytest.skip("root reads everything")
    (checkout / "secret.txt").write_text("s\n")
    (checkout / "secret.txt").chmod(0)
    with pytest.raises(OSError):
        source_copy.copy_source(checkout, tmp_path / "copy")


def test_the_copy_holds_only_what_the_calling_suite_declares(checkout, monkeypatch):
    """A file the suite does not declare is absent, so a suite that needs it fails at once instead of
    replaying a pass after an edit to it."""
    monkeypatch.setenv(source_copy.INPUTS_ENV, "test-x.py tracked.txt dir/**")
    source = source_copy.chezmoi_source(checkout, "/any/tests/test-x.py")
    got = {p.relative_to(source).as_posix() for p in source.rglob("*") if not p.is_dir()}
    assert got == {"tracked.txt", "dir/deep.txt"}


def test_a_copy_without_the_checkouts_chezmoiroot_is_refused(checkout, tmp_path):
    """chezmoi would read the copy's top, and the suite would pass on the wrong tree."""
    (checkout / ".chezmoiroot").write_text("home\n")
    with pytest.raises(RuntimeError, match="no .chezmoiroot"):
        source_copy.copy_source(checkout, tmp_path / "without", ["a"])
    assert (source_copy.copy_source(checkout, tmp_path / "with", ["a", ".chezmoiroot"]) / ".chezmoiroot").is_file()


@pytest.mark.parametrize("glob, names", [
    ("*.txt", {"tracked.txt", "untracked.txt"}),        # `*` does not cross `/`
    ("**", {".gitignore", "tracked.txt", "dir/deep.txt", "link", "untracked.txt"}),
    ("dir/dee?.txt", {"dir/deep.txt"}),
])
def test_the_globs_are_read_in_the_maps_dialect(checkout, tmp_path, glob, names):
    out = source_copy.copy_source(checkout, tmp_path / "copy", [glob])
    assert {p.relative_to(out).as_posix() for p in out.rglob("*") if not p.is_dir()} == names


@pytest.mark.skipif(shutil.which("node") is None, reason="node not on PATH")
@pytest.mark.parametrize("env", [None, "test-other.sh **"], ids=["unset", "another suite's"])
def test_a_suite_run_by_hand_takes_its_globs_from_the_map(checkout, monkeypatch, env):
    """Without the runner's variable for this suite, the Nx plugin reads the checkout's own map."""
    (checkout / "tools" / "nx").mkdir(parents=True)
    shutil.copy(PLUGIN, checkout / "tools" / "nx" / "suites.js")
    (checkout / "tests").mkdir()
    (checkout / "tests" / "test-x.sh").write_text("#!/bin/sh\n")
    (checkout / "tests" / "coverage.map").write_text("test-x.sh tracked.txt\ncore dir/**\n")
    git(checkout, "add", "tools", "tests")
    if env is None:
        monkeypatch.delenv(source_copy.INPUTS_ENV, raising=False)
    else:
        monkeypatch.setenv(source_copy.INPUTS_ENV, env)
    assert sorted(source_copy.declared(checkout, "test-x.sh")) == ["dir/**", "tests/test-x.sh", "tracked.txt"]


def test_one_copy_serves_the_whole_process(checkout, monkeypatch):
    monkeypatch.setenv(source_copy.INPUTS_ENV, "test-x.py tracked.txt")
    first = source_copy.chezmoi_source(checkout, "test-x.py")
    assert source_copy.chezmoi_source(checkout, "test-x.py") == first
    assert (first / "tracked.txt").read_text() == "edited\n"


@pytest.mark.skipif(CHEZMOI is None, reason="chezmoi not installed")
def test_chezmoi_renders_from_the_copy_while_a_placeholder_comes_and_goes(checkout, tmp_path):
    """The failure this guards: chezmoi lists the live checkout, sees a placeholder, and the sandbox
    removes it before chezmoi reads it. Here a thread makes and removes one in the live checkout the
    whole time; chezmoi's source is the copy, so it never meets it."""
    (checkout / ".chezmoitemplates").mkdir()
    (checkout / ".chezmoitemplates" / "greeting").write_text("hello\n")
    source = source_copy.copy_source(checkout, tmp_path / "copy")
    stop = threading.Event()

    def flicker():
        name = checkout / ".gitconfig"
        while not stop.is_set():
            try:
                name.write_text("")
                name.chmod(0o444)
                name.chmod(0o644)
                name.unlink()
            except OSError:
                pass

    thread = threading.Thread(target=flicker)
    thread.start()
    try:
        for i in range(8):
            cfg = tmp_path / "c.toml"
            cfg.write_text("[data]\n")
            done = subprocess.run([CHEZMOI, "--config", str(cfg), "--source", str(source),
                                   "--persistent-state", str(tmp_path / "s.db"), "managed",
                                   "--path-style", "source-relative"], capture_output=True, text=True)
            assert done.returncode == 0, done.stderr
    finally:
        stop.set()
        thread.join()


def test_the_command_line_copies_a_checkout_for_a_shell_suite(checkout, tmp_path):
    """`source_copy.py SUITE ROOT DEST` gives a shell suite the same copy a Python suite gets, in a
    folder the caller removes; it prints nothing, and a ROOT that is no directory is an error."""
    dest = tmp_path / "from-shell"
    env = dict(os.environ, **{source_copy.INPUTS_ENV: "test-x.sh tracked.txt node_modules/**"})
    command = [sys.executable, str(Path(source_copy.__file__)), "test-x.sh"]
    done = subprocess.run([*command, str(checkout), str(dest)], capture_output=True, text=True, env=env)
    assert (done.returncode, done.stdout) == (0, ""), done.stderr
    assert (dest / "tracked.txt").read_text() == "edited\n" and not (dest / "node_modules").exists()
    assert not (dest / "untracked.txt").exists(), "an undeclared file is left out"
    bad = subprocess.run([*command, str(tmp_path / "none"), str(dest)], capture_output=True, text=True,
                         env=env)
    assert bad.returncode == 2 and bad.stdout == ""
    assert "usage: source_copy.py SUITE ROOT DEST" in bad.stderr and "ROOT must be a directory" in bad.stderr


if __name__ == "__main__":
    sys.exit(pytest.main([__file__, *sys.argv[1:]]))


def test_the_placeholder_names_are_lands():
    """The copy leaves out what land passes as a placeholder, so the two lists must not drift."""
    import importlib.machinery
    import importlib.util
    path = Path(__file__).resolve().parent.parent / source_path("private_dot_local") / "bin" / "executable_land"
    loader = importlib.machinery.SourceFileLoader("land_names", str(path))
    land = importlib.util.module_from_spec(importlib.util.spec_from_loader(loader.name, loader))
    loader.exec_module(land)
    assert source_copy.PLACEHOLDER_NAMES == land.PLACEHOLDER_NAMES
