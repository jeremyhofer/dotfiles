#!/usr/bin/env -S uv run --script
# /// script
# requires-python = ">=3.12"
# dependencies = ["pytest==8.4.2"]
# ///
"""Tests for git-conflict-markers, the global hook pair that refuses a commit or a push adding a
leftover conflict-marker line.

Run: python3 tests/apply-suites.py run suite-git-conflict-markers
 or: uv run --script tests/test-git-conflict-markers.py [-k <pattern>]

Every case makes real commits and pushes, in a scratch HOME whose only git config is the two hook
entries read from this repository's `dot_gitconfig`, run through the real hook-launcher, so what is
tested is the wiring a machine gets. No marker appears literally in this file (each is built from
its character), so the gate does not refuse its own suite.

What is held:

* pre-commit refuses each of the four markers staged alone, naming the file and line; a clean
  change, a whitespace-only finding, and a change that REMOVES a marker line all commit;
* a path given `conflict-marker-size=32` in .gitattributes commits its seven-character line, and a
  repository with the hook's `enabled` set false commits too;
* the measured case: `git rebase --continue` commits a resolution that kept a lone base marker
  WITHOUT running pre-commit, and the push of that branch is refused naming the commit; the same
  rebase resolved cleanly pushes;
* a merge resolved with a marker left in is refused at push; a merge that only brings in a
  marker-shaped line already pushed on the other side is not;
* a commit a remote already holds is not checked again, so an old one does not block every push;
* git's own failure refuses (fail closed).
"""
import os
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
TOOL = ROOT / "private_dot_local/bin/executable_git-conflict-markers"
LAUNCHER = ROOT / "private_dot_local/bin/executable_hook-launcher"
GITCONFIG = ROOT / "dot_gitconfig"
HOOKS = ("conflict-markers-pre-commit", "conflict-markers-pre-push")

LT, BASE, MID, GT = "<" * 7, "|" * 7, "=" * 7, ">" * 7


@pytest.fixture
def env(tmp_path):
    home = tmp_path / "home"
    bindir = home / ".local/bin"
    bindir.mkdir(parents=True)
    shutil.copy(TOOL, bindir / "git-conflict-markers")
    shutil.copy(LAUNCHER, bindir / "hook-launcher")
    for f in bindir.iterdir():
        f.chmod(0o755)
    cfg = tmp_path / "gitconfig"
    cfg.write_text("[user]\n\tname = T\n\temail = t@example.invalid\n[commit]\n\tgpgsign = false\n"
                   "[init]\n\tdefaultBranch = main\n[advice]\n\tdetachedHead = false\n")
    for name in HOOKS:
        for key in ("command", "event"):
            val = subprocess.run(["git", "config", "--file", str(GITCONFIG), "--get",
                                  f"hook.{name}.{key}"], capture_output=True, text=True)
            assert val.returncode == 0, f"dot_gitconfig declares no hook.{name}.{key}"
            subprocess.run(["git", "config", "--file", str(cfg), f"hook.{name}.{key}",
                            val.stdout.strip()], check=True)
    e = {k: v for k, v in os.environ.items() if not k.startswith("GIT_")}
    e.pop("DOTFILES_MISE_SHIMS", None)
    e.update(HOME=str(home), GIT_CONFIG_GLOBAL=str(cfg), GIT_CONFIG_NOSYSTEM="1",
             GIT_EDITOR="true", XDG_CONFIG_HOME=str(home / ".config"))
    return tmp_path, e


def run(e, cwd, *args, check=True):
    p = subprocess.run(["git", *args], cwd=cwd, env=e, capture_output=True, text=True)
    if check and p.returncode != 0:
        raise AssertionError(f"git {' '.join(args)} failed ({p.returncode}):\n{p.stderr}")
    return p


def repo(tmp, e):
    bare = tmp / "remote.git"
    run(e, tmp, "init", "-q", "--bare", str(bare))
    w = tmp / "work"
    run(e, tmp, "init", "-q", str(w))
    run(e, w, "remote", "add", "origin", str(bare))
    (w / "f.md").write_text("a\nb\nc\n")
    run(e, w, "add", "f.md")
    run(e, w, "commit", "-qm", "base")
    run(e, w, "push", "-q", "-u", "origin", "main")
    return w


def stage(e, w, text, name="f.md"):
    (w / name).write_text(text)
    run(e, w, "add", name)


@pytest.mark.parametrize("marker", [LT + " HEAD", BASE + " parent of 1234567 (x)", MID, GT + " topic"])
def test_pre_commit_refuses_each_marker(env, marker):
    tmp, e = env
    w = repo(tmp, e)
    stage(e, w, f"a\n{marker}\nc\n")
    p = run(e, w, "commit", "-qm", "m", check=False)
    assert p.returncode != 0, "a staged marker line was committed"
    assert "f.md:2" in p.stderr and "conflict-marker" in p.stderr, p.stderr


def test_pre_commit_passes_clean_whitespace_and_removal(env):
    tmp, e = env
    w = repo(tmp, e)
    stage(e, w, "a\nB\nc\n")
    run(e, w, "commit", "-qm", "clean")
    stage(e, w, "a\nB  \nc\n")
    run(e, w, "commit", "-qm", "trailing whitespace is not this gate's")
    stage(e, w, f"a\n{MID}\nc\n")
    run(e, w, "commit", "-qm", "plant", "--no-verify")
    stage(e, w, "a\nc\n")
    run(e, w, "commit", "-qm", "removing a marker line is allowed")


def test_attribute_and_enabled_switch(env):
    tmp, e = env
    w = repo(tmp, e)
    (w / ".gitattributes").write_text("fixture.txt conflict-marker-size=32\n")
    stage(e, w, f"{MID}\n", name="fixture.txt")
    run(e, w, "add", ".gitattributes")
    run(e, w, "commit", "-qm", "a fixture holds a marker-shaped line on purpose")
    run(e, w, "config", "hook.conflict-markers-pre-commit.enabled", "false")
    stage(e, w, f"a\n{MID}\nc\n")
    run(e, w, "commit", "-qm", "the repository turned the hook off")


def rebase_conflict(e, w, resolution):
    run(e, w, "checkout", "-qb", "topic")
    stage(e, w, "a\nTOPIC\nc\n")
    run(e, w, "commit", "-qm", "topic")
    run(e, w, "checkout", "-q", "main")
    stage(e, w, "a\nMAIN\nc\n")
    run(e, w, "commit", "-qm", "main")
    run(e, w, "push", "-q", "origin", "main")
    run(e, w, "checkout", "-q", "topic")
    p = run(e, w, "-c", "merge.conflictStyle=diff3", "rebase", "main", check=False)
    assert p.returncode != 0 and BASE in (w / "f.md").read_text(), "the rebase did not conflict"
    stage(e, w, resolution)
    run(e, w, "rebase", "--continue")


def test_rebase_skips_pre_commit_and_push_refuses(env):
    tmp, e = env
    w = repo(tmp, e)
    rebase_conflict(e, w, f"a\nMAIN\nTOPIC\n{BASE} parent of abc (topic)\nc\n")
    assert BASE in run(e, w, "show", "HEAD:f.md").stdout, \
        "the rebase did not keep the marker: the case no longer shows pre-commit being skipped"
    p = run(e, w, "push", "origin", "topic", check=False)
    assert p.returncode != 0, "a commit holding a marker line was pushed"
    assert "f.md:4" in p.stderr and "topic" in p.stderr, p.stderr


def test_rebase_resolved_clean_pushes(env):
    tmp, e = env
    w = repo(tmp, e)
    rebase_conflict(e, w, "a\nMAIN\nTOPIC\nc\n")
    run(e, w, "push", "-q", "origin", "topic")


def merge_conflict(e, w):
    run(e, w, "checkout", "-qb", "side")
    stage(e, w, "a\nSIDE\nc\n")
    run(e, w, "commit", "-qm", "side")
    run(e, w, "checkout", "-q", "main")
    stage(e, w, "a\nMAIN\nc\n")
    run(e, w, "commit", "-qm", "main")
    p = run(e, w, "merge", "side", check=False)
    assert p.returncode != 0, "the merge did not conflict"


def test_merge_resolved_with_marker_refused_at_push(env):
    tmp, e = env
    w = repo(tmp, e)
    merge_conflict(e, w)
    stage(e, w, f"a\nMAIN\n{MID}\nSIDE\nc\n")
    run(e, w, "commit", "-q", "--no-edit", "--no-verify")
    p = run(e, w, "push", "origin", "main", check=False)
    assert p.returncode != 0, "a merge whose resolution kept a marker line was pushed"
    assert "f.md:3" in p.stderr, p.stderr


def test_merge_bringing_in_a_pushed_line_passes(env):
    tmp, e = env
    w = repo(tmp, e)
    run(e, w, "checkout", "-qb", "side")
    stage(e, w, f"{MID}\n", name="g.md")
    run(e, w, "commit", "-qm", "side's own line", "--no-verify")
    run(e, w, "push", "-q", "--no-verify", "origin", "side")
    run(e, w, "checkout", "-q", "main")
    stage(e, w, "a\nb\nc\nd\n")
    run(e, w, "commit", "-qm", "main moves")
    run(e, w, "merge", "-q", "--no-ff", "side", "-m", "merge side")
    run(e, w, "push", "-q", "origin", "main")


def test_already_pushed_commit_not_rechecked(env):
    tmp, e = env
    w = repo(tmp, e)
    stage(e, w, f"a\n{MID}\nc\n")
    run(e, w, "commit", "-qm", "old plant", "--no-verify")
    run(e, w, "push", "-q", "--no-verify", "origin", "main")
    stage(e, w, f"a\n{MID}\nc\nd\n")
    run(e, w, "commit", "-qm", "clean on top")
    run(e, w, "push", "-q", "origin", "main")


def test_git_failure_refuses(env):
    tmp, e = env
    p = subprocess.run([sys.executable, str(TOOL), "pre-push"], cwd=tmp, env=e, text=True,
                       input="refs/heads/main " + "1" * 40 + " refs/heads/main " + "0" * 40 + "\n",
                       capture_output=True)
    assert p.returncode == 1 and "could not check" in p.stderr, p.stderr


if __name__ == "__main__":
    sys.exit(pytest.main([__file__, *sys.argv[1:]]))
