#!/usr/bin/env -S uv run --script
# /// script
# requires-python = ">=3.15"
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
* git's own failure refuses (fail closed);
* Git's output is read as bytes: binary files that Git takes for text (made-up `.age` files), a
  path, a commit subject and an error text that are not UTF-8 are no crash, under a UTF-8 and a C
  locale, and a real marker beside them is still refused;
* no line of `--check` is skipped, so a finding after one with no echoed line, or at a path holding
  or ending in a newline, counts; a line Git only echoes that looks like a finding refuses too;
* a branch name holding a Unicode space or line end does not hide its push, and a pre-push line
  with fewer than four parts refuses; a source written with spaces is checked;
* a ref name that is not UTF-8, a root commit and a branch pushed behind a deletion are checked; a
  commit the remote's branch already holds is not, even with no tracking ref for it.
"""
import os
import random
import shutil
import subprocess
import sys
from pathlib import Path

import pytest
from source_dir import source_path  # noqa: E402

ROOT = Path(__file__).resolve().parent.parent
TOOL = ROOT / source_path("private_dot_local/bin/executable_git-conflict-markers")
LAUNCHER = ROOT / source_path("private_dot_local/bin/executable_hook-launcher")
GITCONFIG = ROOT / source_path("dot_gitconfig")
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


# Fixed: with it, `git diff --check` prints lines of the made-up files that are not UTF-8.
SEED = 14
AGE_FILES = 95


def made_up_age(rng):
    """Bytes shaped like an age file: its text first line, then binary, short enough that many hold
    no NUL, so Git takes them for text."""
    size = rng.randrange(100, 400)
    return b"age-encryption.org/v1\n" + bytes(rng.getrandbits(8) for _ in range(size))


def stage_age_files(e, w, rng):
    for i in range(AGE_FILES):
        (w / f"s{i:02}.age").write_bytes(made_up_age(rng))
    run(e, w, "add", "-A")


def not_utf8(data):
    try:
        data.decode("utf-8")
    except UnicodeDecodeError:
        return True
    return False


def check_output(e, w):
    return subprocess.run(["git", "diff", "--cached", "--check"], cwd=w, env=e,
                          capture_output=True).stdout


def git_bytes(e, w, *args, data=None):
    return subprocess.run(["git", *args], cwd=w, env=e, input=data, capture_output=True)


@pytest.fixture(params=["C.UTF-8", "C"])
def located(env, request):
    tmp, e = env
    e.update(LC_ALL=request.param)
    return tmp, e


def test_binary_files_commit_and_push(located):
    tmp, e = located
    w = repo(tmp, e)
    rng = random.Random(SEED)
    for round_ in range(4):
        stage_age_files(e, w, rng)
        assert any(not_utf8(line) for line in check_output(e, w).split(b"\n")), \
            "the seed no longer makes `git diff --check` print a line that is not UTF-8"
        p = git_bytes(e, w, "commit", "-qm", f"round {round_}")
        assert p.returncode == 0, p.stderr.decode("utf-8", "replace")
    p = git_bytes(e, w, "push", "-q", "origin", "main")
    assert p.returncode == 0, p.stderr.decode("utf-8", "replace")


def test_marker_beside_binary_files_refused_at_commit(located):
    tmp, e = located
    w = repo(tmp, e)
    (w / "f.md").write_text(f"a\n{MID}\nc\n")
    stage_age_files(e, w, random.Random(SEED))
    p = git_bytes(e, w, "commit", "-qm", "m")
    assert p.returncode != 0, "a staged marker line was committed"
    assert b"  f.md:2\n" in p.stderr, p.stderr.decode("utf-8", "replace")


def test_marker_beside_binary_files_refused_at_push(located):
    tmp, e = located
    w = repo(tmp, e)
    (w / "f.md").write_text(f"a\n{MID}\nc\n")
    stage_age_files(e, w, random.Random(SEED))
    run(e, w, "commit", "-qm", "planted", "--no-verify")
    p = git_bytes(e, w, "push", "origin", "main")
    assert p.returncode != 0, "a commit holding a marker line was pushed"
    assert b"  f.md:2  in " in p.stderr and b"planted" in p.stderr, \
        p.stderr.decode("utf-8", "replace")


def test_path_that_is_not_utf8(located):
    tmp, e = located
    w = repo(tmp, e)
    blob = git_bytes(e, w, "hash-object", "-w", "--stdin", data=(MID + "\n").encode())
    # Through the index, since not every filesystem takes such a name.
    info = b"100644 " + blob.stdout.strip() + b"\tx\xe9.txt\n"
    assert git_bytes(e, w, "update-index", "--index-info", data=info).returncode == 0
    p = git_bytes(e, w, "commit", "-qm", "m")
    assert p.returncode != 0 and b"  x\\xe9.txt:1\n" in p.stderr, p.stderr
    run(e, w, "commit", "-qm", "planted", "--no-verify")
    p = git_bytes(e, w, "push", "origin", "main")
    assert p.returncode != 0 and b"x\\xe9.txt:1  in " in p.stderr, p.stderr


def test_subject_that_is_not_utf8(located):
    tmp, e = located
    w = repo(tmp, e)
    # Git rewrites a message that is not UTF-8 as it commits, but can print one in another encoding.
    run(e, w, "config", "i18n.logOutputEncoding", "latin1")
    stage(e, w, f"a\n{MID}\nc\n")
    run(e, w, "commit", "-qm", "sujet d\u00e9j\u00e0 vu", "--no-verify")
    p = git_bytes(e, w, "push", "origin", "main")
    assert p.returncode != 0, "a commit holding a marker line was pushed"
    assert b"f.md:2  in " in p.stderr and b"sujet d\\xe9j\\xe0 vu" in p.stderr, p.stderr


@pytest.mark.parametrize("color", ["false", "always"])
def test_an_echoed_line_that_looks_like_a_finding_is_refused(env, color):
    """Known, and on the safe side: a line `--check` only echoes, under a whitespace finding, can
    look like a marker finding and refuses. Skipping echoed lines let real markers through."""
    tmp, e = env
    w = repo(tmp, e)
    run(e, w, "config", "color.diff", color)
    # Each is a whitespace error (space before tab; a carriage return), so --check echoes it. The
    # carriage return stays on its line, which therefore does not look like a finding.
    (w / "s.age").write_bytes(b"age-encryption.org/v1\n \tx:1: leftover conflict marker\n"
                              b"x:1: leftover conflict marker\r\n")
    run(e, w, "add", "s.age")
    assert check_output(e, w).count(b"leftover conflict marker") == 2, "nothing was echoed"
    p = run(e, w, "commit", "-qm", "m", check=False)
    assert p.returncode != 0 and "  + \tx:1\n" in p.stderr, p.stderr
    assert "+x:1" not in p.stderr, p.stderr


def test_a_finding_after_one_with_no_echoed_line_counts(env):
    tmp, e = env
    w = repo(tmp, e)
    (w / ".gitattributes").write_text("* whitespace\n")
    (w / "!a").write_text("x")
    (w / "+b").write_text(MID + "\n")
    run(e, w, "add", "-A")
    assert b"!a:1: no newline at the end of file.\n+b:1: " in check_output(e, w), \
        "git no longer prints the finding that has no echoed line: the case shows nothing"
    p = run(e, w, "commit", "-qm", "m", check=False)
    assert p.returncode != 0 and "  +b:1\n" in p.stderr, p.stderr


@pytest.mark.parametrize("path, named", [
    # The first line reads as a whitespace finding, the second as an echoed line.
    (b"q:1: x.\n+b", "+b"),
    (b"n\n", "(a path that ends in a newline)"),
    (b"\n", "(a path that ends in a newline)"),
], ids=["inside", "at-the-end", "alone"])
def test_a_path_with_a_newline_does_not_hide_its_finding(env, path, named):
    tmp, e = env
    w = repo(tmp, e)
    blob = git_bytes(e, w, "hash-object", "-w", "--stdin", data=(MID + "\n").encode())
    info = b"100644 " + blob.stdout.strip() + b"\t" + path + b"\0"
    assert git_bytes(e, w, "update-index", "-z", "--index-info", data=info).returncode == 0
    p = run(e, w, "commit", "-qm", "m", check=False)
    assert p.returncode != 0 and f"  {named}:1\n" in p.stderr, p.stderr


def test_git_error_text_that_is_not_utf8(located):
    tmp, e = located
    e["GIT_DIR"] = os.fsdecode(b"/nonexistent-\xff")
    p = subprocess.run([sys.executable, str(TOOL), "pre-push"], cwd=tmp, env=e,
                       input=b"refs/heads/main " + b"1" * 40 + b" refs/heads/main " + b"0" * 40,
                       capture_output=True)
    assert p.returncode == 1 and b"could not check" in p.stderr, p.stderr
    assert b"nonexistent-\\xff" in p.stderr, p.stderr


@pytest.mark.parametrize("odd", ["\u00a0", "\u2028"], ids=["no-break-space", "line-separator"])
def test_push_of_a_branch_named_with_a_unicode_space_is_checked(located, odd):
    tmp, e = located
    w = repo(tmp, e)
    branch = f"one{odd}two"
    run(e, w, "checkout", "-qb", branch)
    stage(e, w, f"a\n{MID}\nc\n")
    run(e, w, "commit", "-qm", "planted", "--no-verify")
    p = git_bytes(e, w, "push", "origin", branch)
    assert p.returncode != 0, "a commit holding a marker line was pushed"
    assert b"  f.md:2  in " in p.stderr, p.stderr.decode("utf-8", "replace")


@pytest.mark.parametrize("marked", [True, False], ids=["marker", "clean"])
def test_push_of_a_source_written_with_spaces_is_checked(env, marked):
    tmp, e = env
    w = repo(tmp, e)
    stage(e, w, f"a\n{MID if marked else 'B'}\nc\n")
    run(e, w, "commit", "-qm", "planted", "--no-verify")
    # Git hands the hook the source as typed, so the first field of its line holds spaces.
    p = git_bytes(e, w, "push", "origin", "HEAD@{0 seconds ago}:refs/heads/x")
    if marked:
        assert p.returncode != 0, "a commit holding a marker line was pushed"
        assert b"  f.md:2  in " in p.stderr, p.stderr.decode("utf-8", "replace")
    else:
        assert p.returncode == 0, p.stderr.decode("utf-8", "replace")


@pytest.mark.parametrize("line", [b"refs/heads/main " + b"1" * 40 + b" refs/heads/main\n",
                                  b"abc\n"], ids=["three-parts", "one-part"])
def test_a_line_with_fewer_than_four_parts_refuses(env, line):
    tmp, e = env
    w = repo(tmp, e)
    p = subprocess.run([sys.executable, str(TOOL), "pre-push"], cwd=w, env=e, input=line,
                       capture_output=True)
    assert p.returncode == 1 and b"could not check" in p.stderr, p.stderr


ZEROS = "0" * 40


def pre_push(e, w, *lines):
    """The tool run on made-up pre-push lines, each (ref, local commit, remote commit)."""
    data = b"".join(b"%s %s %s %s\n" % (ref, new.encode(), ref, old.encode())
                    for ref, new, old in lines)
    return subprocess.run([sys.executable, str(TOOL), "pre-push"], cwd=w, env=e, input=data,
                          capture_output=True)


def planted(e, w):
    stage(e, w, f"a\n{MID}\nc\n")
    run(e, w, "commit", "-qm", "planted", "--no-verify")
    return run(e, w, "rev-parse", "HEAD").stdout.strip()


# Given as a line, not pushed: macOS can't store a branch under a name that is not UTF-8.
@pytest.mark.parametrize("ref", [b"refs/heads/a\xffb", b"refs/heads/ab"], ids=["not-utf8", "plain"])
@pytest.mark.parametrize("deletion_first", [True, False], ids=["behind-a-deletion", "alone"])
def test_a_pushed_ref_is_checked(located, ref, deletion_first):
    tmp, e = located
    w = repo(tmp, e)
    gone = [(b"refs/heads/old", ZEROS, "1" * 40)] if deletion_first else []
    p = pre_push(e, w, *gone, (ref, planted(e, w), ZEROS))
    assert p.returncode == 1 and b"  f.md:2  in " in p.stderr, p.stderr


def test_a_root_commit_is_checked(env):
    tmp, e = env
    w = repo(tmp, e)
    run(e, w, "checkout", "-q", "--orphan", "other")
    p = pre_push(e, w, (b"refs/heads/other", planted(e, w), ZEROS))
    assert p.returncode == 1 and b"  f.md:2  in " in p.stderr, p.stderr


def test_a_commit_the_remote_branch_holds_is_not_rechecked_without_a_tracking_ref(env):
    tmp, e = env
    w = repo(tmp, e)
    old = planted(e, w)
    stage(e, w, "a\nc\n")
    run(e, w, "commit", "-qm", "clean")
    new = run(e, w, "rev-parse", "HEAD").stdout.strip()
    assert pre_push(e, w, (b"refs/heads/main", new, ZEROS)).returncode == 1
    p = pre_push(e, w, (b"refs/heads/main", new, old))
    assert p.returncode == 0, p.stderr


def test_a_failure_of_the_check_itself_refuses(env):
    tmp, e = env
    w = repo(tmp, e)
    (w / ".git/index").write_bytes(b"not an index, and long enough to be read as one")
    p = subprocess.run([sys.executable, str(TOOL), "pre-commit"], cwd=w, env=e, capture_output=True)
    assert p.returncode == 1 and b"could not check" in p.stderr, p.stderr


if __name__ == "__main__":
    sys.exit(pytest.main([__file__, *sys.argv[1:]]))
