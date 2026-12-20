#!/usr/bin/env -S uv run --script
# /// script
# requires-python = ">=3.15"
# dependencies = ["pytest==8.4.2"]
# ///
"""Tests for local-context-sync, which writes CLAUDE.local.md into Git clones from a folder of texts.

Run: python3 tests/apply-suites.py run suite-local-context-sync
 or: uv run --script tests/test-local-context-sync.py [-k <pattern>]

What is held: a text at <texts>/<path below home>/CLAUDE.local.md is written to <home>/<that path>
only where the folder is the root of a Git clone, Git ignores the path, and nothing stands there but
the tool's own last write, unchanged (a content hash in the record, a regular file and not a link).
Where the clone is absent nothing is written, made or printed. A path Git does not ignore, a foreign
file, a link and a Git failure each leave the file and fail, and one failing clone does not stop the
next. A text that left the folder has the tool's file removed, a foreign file left. A text of more
than ten lines or with another name is refused; `--check` tests that and writes nothing.

Everything runs in scratch homes and scratch clones under the test's temp dir, with the texts folder,
the home and the record redirected by LOCAL_CONTEXT_SYNC_TEXTS, _HOME and _STATE.
"""
import hashlib
import os
import subprocess
import sys
from pathlib import Path

import pytest

HERE = Path(__file__).resolve().parent
TOOL = HERE.parent / "private_dot_local" / "bin" / "executable_local-context-sync"
NAME = "CLAUDE.local.md"


class Env:
    def __init__(self, tmp: Path):
        self.tmp = tmp
        self.home = tmp / "home"
        self.texts = tmp / "texts"
        self.state = tmp / "state"
        self.home.mkdir()
        self.texts.mkdir()

    def env(self, **extra):
        env = dict(os.environ)
        for k in [k for k in env if k.startswith("GIT_") or k.startswith("LOCAL_CONTEXT_SYNC")]:
            del env[k]
        env.update({"LOCAL_CONTEXT_SYNC_HOME": str(self.home),
                    "LOCAL_CONTEXT_SYNC_TEXTS": str(self.texts),
                    "LOCAL_CONTEXT_SYNC_STATE": str(self.state),
                    "GIT_CONFIG_GLOBAL": os.devnull, "GIT_CONFIG_NOSYSTEM": "1"})
        env.update(extra)
        return env

    def run(self, *args, **extra):
        return subprocess.run([sys.executable, str(TOOL), *args], env=self.env(**extra),
                              capture_output=True, text=True, stdin=subprocess.DEVNULL, timeout=60)

    def git(self, clone: Path, *args):
        subprocess.run(["git", "-C", str(clone), "-c", "user.name=t", "-c", "user.email=t@t",
                        "-c", "commit.gpgsign=false", *args], env=self.env(), check=True,
                       capture_output=True)

    def clone(self, rel="w/repo", ignore=f"{NAME}\n") -> Path:
        d = self.home / rel
        d.mkdir(parents=True)
        self.git(d, "init", "-q")
        if ignore is not None:
            (d / ".gitignore").write_text(ignore)
        return d

    def text(self, rel="w/repo", body="rule one\n", name=NAME) -> Path:
        p = self.texts / rel / name
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(body)
        return p


@pytest.fixture
def e(tmp_path):
    return Env(tmp_path)


def sha(s: str) -> str:
    return hashlib.sha256(s.encode()).hexdigest()


def failed(r, *words):
    """A failure: exit 1 and, on one line in the output, the clone and every word given."""
    out = (r.stdout + r.stderr).strip()
    assert r.returncode == 1, (r.returncode, out)
    for w in words:
        assert w in out, (w, out)
    return out


# --- point 3: the write -------------------------------------------------------------------------

def test_an_ignored_name_with_no_file_is_written(e):
    c = e.clone()
    e.text(body="rule one\n")
    r = e.run()
    assert r.returncode == 0, r.stderr
    assert (c / NAME).read_text() == "rule one\n"
    assert not (c / NAME).is_symlink()


def test_a_second_run_with_nothing_changed_writes_nothing_more(e):
    c = e.clone()
    e.text()
    assert e.run().returncode == 0
    before = (c / NAME).stat().st_mtime_ns
    r = e.run()
    assert (r.returncode, r.stdout, r.stderr) == (0, "", "")
    assert (c / NAME).stat().st_mtime_ns == before


def test_a_changed_text_is_written_again(e):
    c = e.clone()
    e.text(body="old\n")
    assert e.run().returncode == 0
    e.text(body="new\n")
    r = e.run()
    assert r.returncode == 0, r.stderr
    assert (c / NAME).read_text() == "new\n"


def test_a_clone_that_is_a_worktree_is_a_clone(e):
    main = e.clone("w/main")
    (main / "f").write_text("x")
    e.git(main, "add", "f", ".gitignore")
    e.git(main, "commit", "-q", "-m", "one")
    wt = e.home / "w" / "wt"
    e.git(main, "worktree", "add", "-q", str(wt))
    e.text("w/wt")
    r = e.run()
    assert r.returncode == 0, r.stderr
    assert (wt / NAME).read_text() == "rule one\n"


# --- point 4: no clone --------------------------------------------------------------------------

def test_no_clone_no_file_no_folder_no_output(e):
    e.text("w/absent")
    r = e.run()
    assert (r.returncode, r.stdout, r.stderr) == (0, "", "")
    assert not (e.home / "w").exists()
    assert not e.state.exists()


def test_a_folder_with_no_git_entry_is_no_clone(e):
    d = e.home / "w" / "plain"
    d.mkdir(parents=True)
    e.text("w/plain")
    r = e.run()
    assert (r.returncode, r.stdout, r.stderr) == (0, "", "")
    assert not (d / NAME).exists()


# --- point 5: Git does not ignore the path ------------------------------------------------------

def test_a_tracked_file_of_that_name_is_left_with_a_failure(e):
    c = e.clone(ignore=None)
    (c / NAME).write_text("tracked\n")
    e.git(c, "add", NAME)
    e.git(c, "commit", "-q", "-m", "one")
    e.text()
    out = failed(e.run(), str(c))
    assert len(out.splitlines()) == 1
    assert (c / NAME).read_text() == "tracked\n"


def test_a_tracked_file_that_an_ignore_line_names_is_still_left(e):
    c = e.clone(ignore=None)
    (c / NAME).write_text("tracked\n")
    e.git(c, "add", NAME)
    e.git(c, "commit", "-q", "-m", "one")
    (c / ".gitignore").write_text(f"{NAME}\n")
    e.text()
    failed(e.run(), str(c))
    assert (c / NAME).read_text() == "tracked\n"


def test_a_clone_that_does_not_ignore_the_path_gets_nothing(e):
    c = e.clone(ignore="other\n")
    e.text()
    out = failed(e.run(), str(c))
    assert len(out.splitlines()) == 1
    assert not (c / NAME).exists()


def test_a_negated_ignore_line_removes_the_tools_own_file_and_fails(e):
    c = e.clone()
    e.text()
    assert e.run().returncode == 0
    assert (c / NAME).exists()
    (c / ".gitignore").write_text(f"{NAME}\n!{NAME}\n")
    out = failed(e.run(), str(c))
    assert len(out.splitlines()) == 1
    assert not (c / NAME).exists()


def test_a_negated_ignore_line_leaves_an_edited_own_file(e):
    c = e.clone()
    e.text()
    assert e.run().returncode == 0
    (c / NAME).write_text("edited\n")
    (c / ".gitignore").write_text(f"{NAME}\n!{NAME}\n")
    failed(e.run(), str(c))
    assert (c / NAME).read_text() == "edited\n"


# --- point 6: a foreign file --------------------------------------------------------------------

def test_a_hand_made_file_is_left_with_a_failure(e):
    c = e.clone()
    (c / NAME).write_text("mine\n")
    e.text()
    out = failed(e.run(), str(c))
    assert len(out.splitlines()) == 1
    assert (c / NAME).read_text() == "mine\n"


def test_the_tools_file_edited_in_place_is_left_with_a_failure(e):
    c = e.clone()
    e.text(body="one\n")
    assert e.run().returncode == 0
    (c / NAME).write_text("one\nand mine\n")
    e.text(body="two\n")
    out = failed(e.run(), str(c))
    assert len(out.splitlines()) == 1
    assert (c / NAME).read_text() == "one\nand mine\n"


def test_a_link_at_the_path_is_left_with_a_failure(e):
    c = e.clone()
    target = e.tmp / "elsewhere"
    target.write_text("untouched\n")
    (c / NAME).symlink_to(target)
    e.text()
    failed(e.run(), str(c))
    assert (c / NAME).is_symlink()
    assert target.read_text() == "untouched\n"


def test_a_link_never_stands_in_for_the_tools_own_file(e):
    c = e.clone()
    e.text(body="one\n")
    assert e.run().returncode == 0
    body = (c / NAME).read_text()
    (c / NAME).unlink()
    target = e.tmp / "copy"
    target.write_text(body)          # same content, so only the lstat check can refuse it
    (c / NAME).symlink_to(target)
    e.text(body="two\n")
    failed(e.run(), str(c))
    assert (c / NAME).is_symlink()
    assert target.read_text() == body


def test_a_folder_at_the_path_is_left_with_a_failure(e):
    c = e.clone()
    (c / NAME).mkdir()
    e.text()
    failed(e.run(), str(c))
    assert (c / NAME).is_dir()


# --- point 7: Git fails -------------------------------------------------------------------------

def test_a_corrupt_git_entry_writes_nothing_and_fails(e):
    c = e.clone()
    (c / ".git" / "HEAD").write_text("garbage\n")
    e.text()
    failed(e.run(), str(c))
    assert not (c / NAME).exists()


def test_a_toplevel_that_differs_from_the_folder_fails(e):
    outer = e.clone("w/outer")
    inner = outer / "inner"
    inner.mkdir()
    (inner / ".git").write_text("")   # an empty entry: Git skips it and finds the outer clone
    e.text("w/outer/inner")
    failed(e.run(), str(inner))
    assert not (inner / NAME).exists() and not (outer / NAME).exists()


# --- point 8: a text left -----------------------------------------------------------------------

def test_a_text_that_left_has_the_unchanged_file_removed(e):
    c = e.clone()
    t = e.text()
    assert e.run().returncode == 0
    t.unlink()
    r = e.run()
    assert r.returncode == 0, r.stderr
    assert not (c / NAME).exists()
    r = e.run()
    assert (r.returncode, r.stdout, r.stderr) == (0, "", "")


def test_a_text_that_left_leaves_an_edited_file_with_a_failure(e):
    c = e.clone()
    t = e.text()
    assert e.run().returncode == 0
    (c / NAME).write_text("edited\n")
    t.unlink()
    out = failed(e.run(), str(c))
    assert len(out.splitlines()) == 1
    assert (c / NAME).read_text() == "edited\n"


def test_a_text_that_left_never_removes_a_tracked_file(e):
    c = e.clone()
    t = e.text()
    assert e.run().returncode == 0
    (c / ".gitignore").write_text("")
    e.git(c, "add", "-f", NAME)
    e.git(c, "commit", "-q", "-am", "one")
    t.unlink()
    failed(e.run(), str(c))
    assert (c / NAME).exists()


def test_a_record_entry_whose_clone_is_gone_is_dropped(e):
    c = e.clone()
    t = e.text()
    assert e.run().returncode == 0
    assert sha("rule one\n") in "".join(p.read_text() for p in e.state.iterdir())
    import shutil
    shutil.rmtree(c)
    t.unlink()
    r = e.run()
    assert (r.returncode, r.stdout, r.stderr) == (0, "", "")
    assert sha("rule one\n") not in "".join(p.read_text() for p in e.state.iterdir())


def test_a_record_entry_whose_file_is_gone_is_dropped(e):
    c = e.clone()
    t = e.text()
    assert e.run().returncode == 0
    (c / NAME).unlink()
    t.unlink()
    assert e.run().returncode == 0
    assert sha("rule one\n") not in "".join(p.read_text() for p in e.state.iterdir())


def test_a_file_made_by_hand_where_no_text_ever_was_is_not_touched(e):
    c = e.clone()
    (c / NAME).write_text("mine\n")
    r = e.run()
    assert (r.returncode, r.stdout, r.stderr) == (0, "", "")
    assert (c / NAME).read_text() == "mine\n"


# --- point 9: size and name ---------------------------------------------------------------------

def test_a_text_of_eleven_lines_is_refused_and_ten_is_accepted(e):
    c = e.clone("w/ten")
    d = e.clone("w/eleven")
    e.text("w/ten", body="x\n" * 10)
    e.text("w/eleven", body="x\n" * 11)
    r = e.run()
    failed(r, "eleven")
    assert len(r.stderr.splitlines()) == 1
    assert (c / NAME).read_text() == "x\n" * 10
    assert not (d / NAME).exists()


def test_a_text_with_another_name_is_refused_with_a_line(e):
    c = e.clone()
    e.text(name="notes.md")
    out = failed(e.run(), "notes.md")
    assert len(out.splitlines()) == 1
    assert not (c / "notes.md").exists() and not (c / NAME).exists()


def test_a_text_that_is_a_link_is_refused(e):
    c = e.clone()
    real = e.tmp / "real.md"
    real.write_text("x\n")
    p = e.texts / "w" / "repo" / NAME
    p.parent.mkdir(parents=True)
    p.symlink_to(real)
    failed(e.run(), NAME)
    assert not (c / NAME).exists()


def test_check_mode_writes_nothing_and_reports_both_refusals(e):
    c = e.clone()
    e.text("w/repo", body="x\n" * 11)
    e.text("w/other", name="other.md")
    r = e.run("--check")
    out = failed(r, "other.md", "11")
    assert len(out.splitlines()) == 2
    assert not (c / NAME).exists()
    assert not e.state.exists()


def test_check_mode_passes_good_texts_and_takes_a_folder(e):
    c = e.clone()
    e.text("w/repo", body="x\n" * 10)
    r = e.run("--check")
    assert (r.returncode, r.stdout, r.stderr) == (0, "", "")
    other = e.tmp / "other"
    (other / "a").mkdir(parents=True)
    (other / "a" / NAME).write_text("x\n" * 12)
    failed(e.run("--check", str(other)), "12")
    assert not (c / NAME).exists()


# --- point 10: where the record lives -----------------------------------------------------------

def test_the_record_defaults_under_the_state_home_and_not_under_a_clone(e, tmp_path):
    c = e.clone()
    e.text()
    xdg = tmp_path / "xdg"
    r = e.run(LOCAL_CONTEXT_SYNC_STATE="", XDG_STATE_HOME=str(xdg))
    assert r.returncode == 0, r.stderr
    assert any((xdg / "local-context-sync").iterdir())
    assert [p.name for p in c.iterdir() if p.name not in (".git", ".gitignore", NAME)] == []


# --- point 11: one clone's failure ---------------------------------------------------------------

def test_one_failing_clone_does_not_stop_the_others(e):
    a = e.clone("a/first")
    (a / NAME).write_text("mine\n")
    b = e.clone("b/second")
    e.text("a/first")
    e.text("b/second", body="two\n")
    failed(e.run(), str(a))
    assert (a / NAME).read_text() == "mine\n"
    assert (b / NAME).read_text() == "two\n"


if __name__ == "__main__":
    sys.exit(pytest.main([__file__, "-q", *sys.argv[1:]]))
