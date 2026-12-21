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
import errno
import hashlib
import os
import re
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
                    "GIT_CONFIG_GLOBAL": os.devnull, "GIT_CONFIG_NOSYSTEM": "1",
                    # Hermetic: the machine's own ~/.config/git/ignore must not reach any Git run.
                    "HOME": str(self.tmp / "fixture-home"),
                    "XDG_CONFIG_HOME": str(self.tmp / "fixture-xdg")})
        env.update({k: v for k, v in extra.items() if v is not None})
        for k, v in extra.items():
            if v is None:
                env.pop(k, None)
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


# The reason a foreign file gets: not "changed while it was read" (a race) or "writing failed".
FOREIGN = "is not the tool's file or was edited since the last write"
# The reason a foreign file gets when its text left: not "changed while it was read", "tracks" or "a link".
GONE_FOREIGN = "its text left, but %s is not the tool's file or was edited since; left alone" % NAME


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
    out = failed(e.run(), str(c), "Git tracks", "the repository commits %s (HEAD holds it)" % NAME)
    assert len(out.splitlines()) == 1
    assert (c / NAME).read_text() == "tracked\n"


def test_a_tracked_file_that_an_ignore_line_names_is_still_left(e):
    c = e.clone(ignore=None)
    (c / NAME).write_text("tracked\n")
    e.git(c, "add", NAME)
    e.git(c, "commit", "-q", "-m", "one")
    (c / ".gitignore").write_text(f"{NAME}\n")
    e.text()
    failed(e.run(), str(c), "Git tracks", "the repository commits %s (HEAD holds it)" % NAME)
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
    out = failed(e.run(), str(c), FOREIGN)
    assert len(out.splitlines()) == 1
    assert (c / NAME).read_text() == "mine\n"


def test_the_tools_file_edited_in_place_is_left_with_a_failure(e):
    c = e.clone()
    e.text(body="one\n")
    assert e.run().returncode == 0
    (c / NAME).write_text("one\nand mine\n")
    e.text(body="two\n")
    out = failed(e.run(), str(c), FOREIGN)
    assert len(out.splitlines()) == 1
    assert (c / NAME).read_text() == "one\nand mine\n"


def test_a_link_at_the_path_is_left_with_a_failure(e):
    c = e.clone()
    target = e.tmp / "elsewhere"
    target.write_text("untouched\n")
    (c / NAME).symlink_to(target)
    e.text()
    out = failed(e.run(), str(c), FOREIGN)
    assert len(out.splitlines()) == 1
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
    failed(e.run(), str(c), FOREIGN)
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
    out = failed(e.run(), str(c), GONE_FOREIGN)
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



# --- fault fixes: chezmoi source, links above the file, races, lock, record ---------------------

def tool_module(e, monkeypatch):
    """Import the tool as a module, with its environment (home, texts, state) pointed at the scratch."""
    import importlib.machinery
    import importlib.util
    monkeypatch.setattr(os, "environ", e.env())
    loader = importlib.machinery.SourceFileLoader("lcs_tool", str(TOOL))
    spec = importlib.util.spec_from_loader("lcs_tool", loader)
    mod = importlib.util.module_from_spec(spec)
    loader.exec_module(mod)
    return mod


def loaded_record(mod, e):
    rec = mod.Record(str(e.state))
    rec.load()
    return rec


def after_hash(mod, monkeypatch, body: bytes, nth, action):
    """Run `action()` right after the nth call of the tool's hash function on `body`."""
    real = mod.sha
    seen = []

    def fake(data):
        h = real(data)
        if data == body:
            seen.append(1)
            if len(seen) == nth:
                action()
        return h

    monkeypatch.setattr(mod, "sha", fake)


def replace_by_new_inode(path: Path, content: bytes):
    def go():
        tmp = path.with_name("swap.tmp")
        tmp.write_bytes(content)
        os.replace(tmp, path)
    return go


def test_a_chezmoi_source_checkout_gets_nothing_and_fails(e):
    c = e.clone()
    (c / ".chezmoiroot").write_text("home\n")
    e.text()
    out = failed(e.run(), str(c), "chezmoi")
    assert len(out.splitlines()) == 1
    assert not (c / NAME).exists()


@pytest.mark.parametrize("entry", [".chezmoiignore", ".chezmoidata", ".chezmoi.toml.tmpl", ".chezmoiscripts"])
def test_any_entry_named_dot_chezmoi_refuses_the_clone(e, entry):
    c = e.clone()
    p = c / entry
    p.mkdir() if entry in (".chezmoidata", ".chezmoiscripts") else p.write_text("")
    e.text()
    failed(e.run(), str(c), "chezmoi")
    assert not (c / NAME).exists()


def test_a_chezmoi_entry_that_appears_later_removes_the_tools_own_file(e):
    c = e.clone()
    e.text()
    assert e.run().returncode == 0
    (c / ".chezmoiignore").write_text("")
    out = failed(e.run(), str(c), "chezmoi")
    assert len(out.splitlines()) == 1
    assert not (c / NAME).exists()


def test_a_chezmoi_entry_leaves_an_edited_own_file(e):
    c = e.clone()
    e.text()
    assert e.run().returncode == 0
    (c / NAME).write_text("edited\n")
    (c / ".chezmoiignore").write_text("")
    failed(e.run(), str(c), "chezmoi")
    assert (c / NAME).read_text() == "edited\n"


def test_a_link_above_the_clone_is_refused_and_the_other_clone_untouched(e):
    real = e.clone("real/repo")
    (e.home / "w").symlink_to(e.home / "real")
    e.text("w/repo")
    out = failed(e.run(), "link")
    assert len(out.splitlines()) == 1
    assert not (real / NAME).exists()


def test_a_link_as_the_clone_folder_is_refused(e):
    real = e.clone("real/repo")
    (e.home / "w").mkdir()
    (e.home / "w" / "repo").symlink_to(real)
    e.text("w/repo")
    failed(e.run(), "link")
    assert not (real / NAME).exists()


def test_a_link_above_a_folder_with_no_git_entry_is_silent(e):
    (e.home / "real" / "repo").mkdir(parents=True)
    (e.home / "w").symlink_to(e.home / "real")
    e.text("w/repo")
    r = e.run()
    assert (r.returncode, r.stdout, r.stderr) == (0, "", "")


def test_a_link_above_a_text_that_left_leaves_its_file(e):
    c = e.clone("real/repo")
    t = e.text("real/repo")
    assert e.run().returncode == 0
    t.unlink()
    rec = e.state / "record.json"
    rec.write_text(rec.read_text().replace("real/repo", "w/repo"))
    (e.home / "w").symlink_to(e.home / "real")
    out = failed(e.run(), "link")
    assert len(out.splitlines()) == 1
    assert (c / NAME).read_text() == "rule one\n"


def test_create_never_overwrites_a_file_that_appears_after_the_check(e, monkeypatch):
    mod = tool_module(e, monkeypatch)
    c = e.clone()
    (c / NAME).write_text("mine, and longer than the text\n")
    monkeypatch.setattr(mod, "classify", lambda path, recorded: "none")
    rec = mod.Record(str(e.state))
    assert mod.sync_text(str(e.home), "w/repo/" + NAME, b"rule one\n", rec) is False
    assert (c / NAME).read_text() == "mine, and longer than the text\n"


def test_create_does_not_follow_a_link_at_the_path(e, monkeypatch):
    mod = tool_module(e, monkeypatch)
    target = e.tmp / "elsewhere"
    target.write_text("untouched\n")
    link = e.tmp / "lnk"
    link.symlink_to(target)
    with pytest.raises(OSError):
        mod.create(str(link), b"x\n")
    assert target.read_text() == "untouched\n"


def test_open_regular_refuses_a_link_to_a_regular_file(e, monkeypatch):
    mod = tool_module(e, monkeypatch)
    target = e.tmp / "real"
    target.write_text("x\n")
    link = e.tmp / "lnk"
    link.symlink_to(target)
    with pytest.raises(OSError):
        mod.open_regular(str(link), os.O_RDONLY)


def test_remove_own_checks_the_hash_on_the_open_descriptor(e, monkeypatch):
    mod = tool_module(e, monkeypatch)
    c = e.clone()
    t = e.text()
    assert e.run().returncode == 0
    t.unlink()
    rec = loaded_record(mod, e)
    (c / NAME).write_text("edited after the check\n")
    monkeypatch.setattr(mod, "classify", lambda path, recorded: "own")
    assert mod.sync_gone(str(e.home), "w/repo/" + NAME, rec) is False
    assert (c / NAME).read_text() == "edited after the check\n"


def test_remove_own_leaves_a_file_swapped_for_a_new_inode_after_the_read(e, monkeypatch):
    mod = tool_module(e, monkeypatch)
    c = e.clone()
    t = e.text()
    assert e.run().returncode == 0
    t.unlink()
    rec = loaded_record(mod, e)
    # call 1 is classify, call 2 is remove_own's read; swap in a same-content file after the read
    after_hash(mod, monkeypatch, b"rule one\n", 2, replace_by_new_inode(c / NAME, b"rule one\n"))
    assert mod.sync_gone(str(e.home), "w/repo/" + NAME, rec) is False
    assert (c / NAME).read_text() == "rule one\n"
    assert "w/repo/" + NAME in rec.files


def test_rewrite_checks_the_hash_on_the_open_descriptor(e, monkeypatch):
    mod = tool_module(e, monkeypatch)
    c = e.clone()
    e.text()
    assert e.run().returncode == 0
    rec = loaded_record(mod, e)
    (c / NAME).write_text("foreign now\n")
    monkeypatch.setattr(mod, "classify", lambda path, recorded: "own")
    assert mod.sync_text(str(e.home), "w/repo/" + NAME, b"rule two\n", rec) is False
    assert (c / NAME).read_text() == "foreign now\n"


def test_rewrite_leaves_a_file_edited_in_place_after_the_first_read(e, monkeypatch):
    mod = tool_module(e, monkeypatch)
    c = e.clone()
    e.text()
    assert e.run().returncode == 0
    rec = loaded_record(mod, e)
    # call 1 classify, call 2 first read in rewrite_own, call 3 the re-check before the rename
    after_hash(mod, monkeypatch, b"rule one\n", 2, lambda: (c / NAME).write_text("mine, edited\n"))
    assert mod.sync_text(str(e.home), "w/repo/" + NAME, b"rule two\n", rec) is False
    assert (c / NAME).read_text() == "mine, edited\n"
    assert [p.name for p in (c / ".git").iterdir() if p.name.endswith(".tmp")] == []


def test_rewrite_leaves_a_file_replaced_by_a_new_inode_before_the_rename(e, monkeypatch):
    mod = tool_module(e, monkeypatch)
    c = e.clone()
    e.text()
    assert e.run().returncode == 0
    rec = loaded_record(mod, e)
    after_hash(mod, monkeypatch, b"rule one\n", 3, replace_by_new_inode(c / NAME, b"mine, new inode\n"))
    assert mod.sync_text(str(e.home), "w/repo/" + NAME, b"rule two\n", rec) is False
    assert (c / NAME).read_text() == "mine, new inode\n"
    assert [p.name for p in (c / ".git").iterdir() if p.name.endswith(".tmp")] == []


def test_a_rewrite_goes_through_a_temporary_file_in_the_git_folder_of_a_worktree(e):
    main = e.clone("w/main")
    (main / "f").write_text("x")
    e.git(main, "add", "f", ".gitignore")
    e.git(main, "commit", "-q", "-m", "one")
    wt = e.home / "w" / "wt"
    e.git(main, "worktree", "add", "-q", str(wt))
    t = e.text("w/wt", body="one\n")
    assert e.run().returncode == 0
    ino = (wt / NAME).stat().st_ino
    t.write_text("two\n")
    r = e.run()
    assert r.returncode == 0, r.stderr
    assert (wt / NAME).read_text() == "two\n"
    assert (wt / NAME).stat().st_ino != ino           # a rename onto the path, not an in-place write
    assert list(main.rglob("*.tmp")) == []


def test_the_toplevel_comparison_catches_a_clone_whose_worktree_is_set_elsewhere(e):
    other = e.tmp / "other"
    other.mkdir()
    c = e.clone()
    e.git(c, "config", "core.worktree", str(other))
    e.text()
    out = failed(e.run(), str(c))
    assert "top level" in out
    assert not (c / NAME).exists() and not (other / NAME).exists()


def test_an_own_file_that_git_now_tracks_is_left(e):
    c = e.clone()
    e.text()
    assert e.run().returncode == 0
    e.git(c, "add", "-f", NAME)
    e.git(c, "commit", "-q", "-m", "one")
    failed(e.run(), str(c))
    assert (c / NAME).read_text() == "rule one\n"


def test_a_text_that_grows_past_ten_lines_leaves_its_file_in_place(e):
    c = e.clone()
    e.text(body="x\n" * 3)
    assert e.run().returncode == 0
    e.text(body="x\n" * 11)
    failed(e.run(), NAME)
    assert (c / NAME).read_text() == "x\n" * 3
    e.text(body="x\n" * 4)
    assert e.run().returncode == 0
    assert (c / NAME).read_text() == "x\n" * 4


def test_git_variables_of_the_caller_do_not_redirect_the_tool(e):
    other = e.tmp / "other"
    other.mkdir()
    e.git(other, "init", "-q")
    c = e.clone()
    e.text()
    r = e.run(GIT_DIR=str(other / ".git"), GIT_WORK_TREE=str(other))
    assert r.returncode == 0, r.stderr
    assert (c / NAME).read_text() == "rule one\n"
    assert not (other / NAME).exists()


@pytest.mark.skipif(os.geteuid() == 0, reason="root reads any folder")
def test_an_unreadable_texts_folder_removes_nothing(e):
    c = e.clone()
    e.text("w/repo")
    e.text("w/other")
    assert e.run().returncode == 0
    sub = e.texts / "w" / "other"
    sub.chmod(0)
    try:
        out = failed(e.run(), "nothing done")
        assert len(out.splitlines()) == 1
        assert (c / NAME).read_text() == "rule one\n"
    finally:
        sub.chmod(0o755)


def test_a_corrupt_record_writes_and_removes_nothing(e):
    c = e.clone()
    d = e.clone("w/second")
    t = e.text()
    assert e.run().returncode == 0
    rec = next(p for p in e.state.iterdir() if p.name == "record.json")
    rec.write_text("{not json")
    t.unlink()
    e.text("w/second")
    out = failed(e.run(), "record", "nothing done")
    assert len(out.splitlines()) == 1
    assert (c / NAME).exists()
    assert not (d / NAME).exists()
    assert rec.read_text() == "{not json"


def test_a_record_entry_stays_while_its_file_stands_and_the_git_entry_is_absent(e):
    c = e.clone()
    e.text(body="one\n")
    assert e.run().returncode == 0
    (c / ".git").rename(c / "git.off")
    r = e.run()
    assert (r.returncode, r.stdout, r.stderr) == (0, "", "")
    (c / "git.off").rename(c / ".git")
    e.text(body="two\n")
    r = e.run()
    assert r.returncode == 0, r.stderr
    assert (c / NAME).read_text() == "two\n"


def test_a_text_that_left_has_its_unchanged_file_removed_while_the_git_entry_is_absent(e):
    # Claude Code loads the file by walking up the folders, Git or not, so a withdrawn text must not
    # keep loading because the clone's Git entry went first.
    c = e.clone()
    t = e.text()
    assert e.run().returncode == 0
    t.unlink()
    (c / ".git").rename(c / "git.off")
    r = e.run()
    assert r.returncode == 0, r.stderr
    assert "removed" in r.stdout and str(c) in r.stdout, r.stdout
    assert not (c / NAME).exists()
    assert "w/repo/" + NAME not in (e.state / "record.json").read_text()


def test_a_text_that_left_leaves_an_edited_file_while_the_git_entry_is_absent(e):
    c = e.clone()
    t = e.text()
    assert e.run().returncode == 0
    t.unlink()
    (c / NAME).write_text("rule one\nand mine\n")
    (c / ".git").rename(c / "git.off")
    out = failed(e.run(), str(c), GONE_FOREIGN)
    assert len(out.splitlines()) == 1
    assert (c / NAME).read_text() == "rule one\nand mine\n"


def test_a_text_that_left_never_removes_a_file_an_enclosing_repository_tracks(e):
    # The folder lost its own Git entry and now sits inside another repository, which tracks the file.
    c = e.clone("w/outer/repo")
    t = e.text("w/outer/repo")
    assert e.run().returncode == 0
    t.unlink()
    import shutil
    shutil.rmtree(c / ".git")
    outer = e.home / "w" / "outer"
    e.git(outer, "init", "-q")
    e.git(outer, "add", "-f", "repo/" + NAME)
    out = failed(e.run(), str(c), ABOVE, str(outer / ".git"))
    assert len(out.splitlines()) == 1
    assert (c / NAME).read_text() == "rule one\n"


# The line for a withdrawn text's file kept because a `.git` entry stands in a folder above.
ABOVE = "its text left, but a .git entry stands above this folder"


def corrupt_head_gone(g):
    (g / "HEAD").unlink()


def corrupt_head_garbage(g):
    (g / "HEAD").write_text("garbage\n")


def corrupt_objects_gone(g):
    import shutil
    shutil.rmtree(g / "objects")


def corrupt_refs_gone(g):
    import shutil
    shutil.rmtree(g / "refs")


def corrupt_mode_0(g):
    g.chmod(0)


@pytest.mark.parametrize("corrupt", [corrupt_head_gone, corrupt_head_garbage, corrupt_objects_gone,
                                     corrupt_refs_gone, pytest.param(corrupt_mode_0, marks=pytest.mark.skipif(
                                         os.geteuid() == 0, reason="root reads any folder"))])
def test_a_corrupt_enclosing_repository_never_has_its_tracked_file_removed(e, corrupt):
    # Git skips a `.git` it judges invalid and walks on, so asking Git would read this as no
    # repository above; the tool looks for the entry itself.
    c = e.clone("w/outer/repo")
    t = e.text("w/outer/repo")
    assert e.run().returncode == 0
    t.unlink()
    import shutil
    shutil.rmtree(c / ".git")
    outer = e.home / "w" / "outer"
    e.git(outer, "init", "-q")
    e.git(outer, "add", "-f", "repo/" + NAME)
    corrupt(outer / ".git")
    try:
        out = failed(e.run(), str(c), ABOVE, NAME, "by hand")
        assert len(out.splitlines()) == 1
        assert (c / NAME).read_text() == "rule one\n"
        assert "w/outer/repo/" + NAME in (e.state / "record.json").read_text()
    finally:
        (outer / ".git").chmod(0o755)


def test_a_git_entry_above_keeps_a_withdrawn_file_even_where_nothing_tracks_it(e):
    # The cost of not asking Git: an untracked stale file inside a clone stays, with one line.
    c = e.clone("w/outer/repo")
    t = e.text("w/outer/repo")
    assert e.run().returncode == 0
    t.unlink()
    import shutil
    shutil.rmtree(c / ".git")
    outer = e.home / "w" / "outer"
    e.git(outer, "init", "-q")
    out = failed(e.run(), str(c), ABOVE, str(outer / ".git"))
    assert len(out.splitlines()) == 1
    assert (c / NAME).exists()


def test_a_git_file_above_counts_as_a_git_entry(e):
    # A linked worktree's `.git` is a file; one above the folder keeps the file too.
    c = e.clone("w/outer/repo")
    t = e.text("w/outer/repo")
    assert e.run().returncode == 0
    t.unlink()
    import shutil
    shutil.rmtree(c / ".git")
    (e.home / "w" / "outer" / ".git").write_text("gitdir: /nowhere\n")
    failed(e.run(), str(c), ABOVE)
    assert (c / NAME).exists()


def test_a_git_entry_two_folders_up_keeps_the_file(e):
    c = e.clone("w/outer/mid/repo")
    t = e.text("w/outer/mid/repo")
    assert e.run().returncode == 0
    t.unlink()
    import shutil
    shutil.rmtree(c / ".git")
    outer = e.home / "w" / "outer"
    e.git(outer, "init", "-q")
    e.git(outer, "add", "-f", "mid/repo/" + NAME)
    failed(e.run(), str(c), ABOVE, str(outer / ".git"))
    assert (c / NAME).exists()


def test_a_git_entry_above_the_home_folder_keeps_the_file(e):
    # The walk goes on past home, up to `/`: here the entry is seven folders above the clone.
    c = e.clone("a/b/c/d/e/repo")
    t = e.text("a/b/c/d/e/repo")
    assert e.run().returncode == 0
    t.unlink()
    import shutil
    shutil.rmtree(c / ".git")
    (e.tmp / ".git").write_text("gitdir: /nowhere\n")
    failed(e.run(), str(c), ABOVE, str(e.tmp / ".git"))
    assert (c / NAME).exists()


def test_a_home_reached_through_a_link_is_walked_where_it_really_is(e):
    # The path's own folders hold no `.git`; the folders above where the home really lies do, and
    # that repository tracks the file.
    real = e.tmp / "y" / "data" / "home"
    real.parent.mkdir(parents=True)
    e.home.rmdir()
    real.mkdir()
    e.home.symlink_to(real)
    c = e.clone()
    t = e.text()
    assert e.run().returncode == 0
    t.unlink()
    import shutil
    shutil.rmtree(c / ".git")
    data = e.tmp / "y" / "data"
    e.git(data, "init", "-q")
    e.git(data, "add", "-f", "home/w/repo/" + NAME)
    failed(e.run(), str(c), ABOVE, str(data / ".git"))
    assert (c / NAME).read_text() == "rule one\n"


def test_a_git_entry_that_cannot_be_looked_at_counts_as_one(e, monkeypatch):
    mod = tool_module(e, monkeypatch)
    folder = e.home / "w" / "repo"
    real = os.lstat

    def eio_on_git(p, *a, **k):
        if os.path.basename(str(p)) == ".git" and os.path.dirname(str(p)) == str(e.home / "w"):
            raise OSError(errno.EIO, "injected")
        return real(p, *a, **k)

    monkeypatch.setattr(mod.os, "lstat", eio_on_git)
    assert mod.git_entry_above(str(folder)) == str(e.home / "w" / ".git")


def test_no_git_entry_anywhere_above_the_fixture(e):
    # The removal tests with no `.git` rely on this: the tool looks up to `/`.
    d = e.home
    while True:
        assert not os.path.lexists(d / ".git"), "a .git entry stands at %s, above the fixture" % d
        if d.parent == d:
            break
        d = d.parent


def test_the_run_holds_a_lock_and_a_second_run_waits_then_fails(e):
    import fcntl
    c = e.clone()
    e.text()
    e.state.mkdir()
    with open(e.state / "record.lock", "w") as lk:
        fcntl.flock(lk, fcntl.LOCK_EX)
        out = failed(e.run(LOCAL_CONTEXT_SYNC_LOCK_WAIT="1"), "lock")
        assert len(out.splitlines()) == 1
    assert not (c / NAME).exists()


def test_a_second_run_proceeds_when_the_lock_is_released_in_time(e):
    import fcntl
    import threading
    c = e.clone()
    e.text()
    e.state.mkdir()
    lk = open(e.state / "record.lock", "w")
    fcntl.flock(lk, fcntl.LOCK_EX)
    threading.Timer(0.7, lambda: (fcntl.flock(lk, fcntl.LOCK_UN), lk.close())).start()
    r = e.run(LOCAL_CONTEXT_SYNC_LOCK_WAIT="20")
    assert r.returncode == 0, r.stderr
    assert (c / NAME).read_text() == "rule one\n"


@pytest.mark.skipif(os.geteuid() == 0, reason="root writes anywhere")
def test_a_read_only_state_folder_means_no_clone_gets_a_file(e):
    a = e.clone("a/first")
    b = e.clone("b/second")
    e.text("a/first")
    e.text("b/second")
    e.state.mkdir()
    e.state.chmod(0o555)
    try:
        out = failed(e.run(), "nothing done")
        assert len(out.splitlines()) == 1
    finally:
        e.state.chmod(0o755)
    assert not (a / NAME).exists() and not (b / NAME).exists()



# --- the ignore check counts only the clone's own ignore files -----------------------------------

def outside_global(e):
    """A global config whose core.excludesFile lists the name; returns its path."""
    ex = e.tmp / "global-excludes"
    ex.write_text(f"{NAME}\n")
    cfg = e.tmp / "global-config"
    cfg.write_text(f"[core]\n\texcludesFile = {ex}\n")
    return cfg


def outside_xdg(e):
    """The default per-user ignore file, under HOME with XDG_CONFIG_HOME unset; returns the env."""
    d = e.home / ".config" / "git"
    d.mkdir(parents=True)
    (d / "ignore").write_text(f"{NAME}\n")
    return {"HOME": str(e.home), "XDG_CONFIG_HOME": None}


def test_a_name_listed_only_in_a_global_excludes_file_gets_nothing(e):
    c = e.clone(ignore=None)
    e.text()
    out = failed(e.run(GIT_CONFIG_GLOBAL=str(outside_global(e))), str(c), "does not ignore", ".git/info/exclude")
    assert len(out.splitlines()) == 1
    assert not (c / NAME).exists()


def test_a_name_listed_only_in_the_default_xdg_ignore_gets_nothing(e):
    c = e.clone(ignore=None)
    env = outside_xdg(e)
    e.text()
    out = failed(e.run(**env), str(c), "does not ignore", ".git/info/exclude")
    assert len(out.splitlines()) == 1
    assert not (c / NAME).exists()


def test_the_tools_own_file_is_removed_when_only_outside_files_ignore_the_name(e):
    c = e.clone()
    e.text()
    assert e.run().returncode == 0
    (c / ".gitignore").unlink()
    out = failed(e.run(GIT_CONFIG_GLOBAL=str(outside_global(e))), str(c), "removed")
    assert len(out.splitlines()) == 1
    assert not (c / NAME).exists()


def test_a_name_listed_only_in_the_clones_info_exclude_is_written(e):
    c = e.clone(ignore=None)
    (c / ".git" / "info").mkdir(exist_ok=True)
    (c / ".git" / "info" / "exclude").write_text(f"{NAME}\n")
    e.text()
    r = e.run()
    assert r.returncode == 0, r.stderr
    assert (c / NAME).read_text() == "rule one\n"



# --- a tracked file that is the tool's own -------------------------------------------------------

def test_a_tracked_own_file_is_left_and_the_line_names_the_index(e):
    c = e.clone()
    e.text()
    assert e.run().returncode == 0
    e.git(c, "add", "-f", NAME)
    e.git(c, "commit", "-q", "-m", "one")
    out = failed(e.run(), str(c), "index", "private text")
    assert len(out.splitlines()) == 1
    assert (c / NAME).read_text() == "rule one\n"
    assert "w/repo/" + NAME in (e.state / "record.json").read_text()


def test_a_text_that_left_with_a_tracked_own_file_names_the_index_and_keeps_the_entry(e):
    c = e.clone()
    t = e.text()
    assert e.run().returncode == 0
    e.git(c, "add", "-f", NAME)
    e.git(c, "commit", "-q", "-m", "one")
    t.unlink()
    out = failed(e.run(), str(c), "index", "private text")
    assert (c / NAME).read_text() == "rule one\n"
    assert "w/repo/" + NAME in (e.state / "record.json").read_text()


def test_a_tracked_foreign_file_does_not_claim_the_index_holds_the_tools_text(e):
    c = e.clone(ignore=None)
    (c / NAME).write_text("tracked\n")
    e.git(c, "add", NAME)
    e.git(c, "commit", "-q", "-m", "one")
    e.text()
    out = failed(e.run(), str(c))
    assert "private text" not in out



# --- a refusal never removes a tracked file -------------------------------------------------------

def test_a_chezmoi_entry_never_removes_a_tracked_own_file(e):
    c = e.clone()
    e.text()
    assert e.run().returncode == 0
    e.git(c, "add", "-f", NAME)
    e.git(c, "commit", "-q", "-m", "one")
    (c / ".chezmoiignore").write_text("")
    out = failed(e.run(), str(c), "index")
    assert len(out.splitlines()) == 1
    assert (c / NAME).read_text() == "rule one\n"
    assert "w/repo/" + NAME in (e.state / "record.json").read_text()



# --- the record's folder is proved writable; a failed save stops the run --------------------------

@pytest.mark.skipif(os.geteuid() == 0, reason="root writes anywhere")
def test_a_read_only_state_folder_that_holds_the_lock_and_record_gets_no_clone_a_file(e):
    a = e.clone("a/first")
    b = e.clone("b/second")
    e.text("a/first")
    e.text("b/second")
    e.state.mkdir()
    (e.state / "record.lock").write_text("")
    (e.state / "record.json").write_text('{"version": 1, "files": {}}\n')
    e.state.chmod(0o555)
    try:
        out = failed(e.run(), "nothing done")
        assert len(out.splitlines()) == 1
    finally:
        e.state.chmod(0o755)
    assert not (a / NAME).exists() and not (b / NAME).exists()


def test_a_failed_record_save_stops_writing_further_clones(e, monkeypatch, capsys):
    mod = tool_module(e, monkeypatch)
    a = e.clone("a/first")
    b = e.clone("b/second")
    e.text("a/first")
    e.text("b/second")

    def broken(self):
        raise OSError(errno.EIO, "injected")

    monkeypatch.setattr(mod.Record, "save", broken)
    assert mod.sync() == 1
    err = capsys.readouterr().err
    assert len(err.strip().splitlines()) == 1 and "record" in err
    assert not (b / NAME).exists()



# --- a clone's own config never runs code; a wrongly shaped record is refused -----------------------

def test_a_clones_fsmonitor_command_is_never_run(e):
    c = e.clone()
    marker = e.tmp / "fsmonitor-ran"
    e.git(c, "config", "core.fsmonitor", f"touch {marker} #")
    e.text()
    r = e.run()
    assert r.returncode == 0, r.stderr
    assert (c / NAME).read_text() == "rule one\n"
    assert not marker.exists()


@pytest.mark.parametrize("doc", ['[]', '{"files": []}', '{"files": {"w/repo/CLAUDE.local.md": 5}}',
                                 '{"version": 1}', '"text"', '{"files": {"w/repo/CLAUDE.local.md": null}}'])
def test_a_wrongly_shaped_record_is_refused_and_not_treated_as_empty(e, doc):
    c = e.clone()
    e.text()
    e.state.mkdir()
    (e.state / "record.json").write_text(doc)
    out = failed(e.run(), "record", "nothing done")
    assert len(out.splitlines()) == 1
    assert not (c / NAME).exists()
    assert (e.state / "record.json").read_text() == doc



# --- record keys, the worktree exclude path, the lock wait ----------------------------------------

@pytest.mark.parametrize("key", ["/abs/repo/CLAUDE.local.md", "w/../x/CLAUDE.local.md", "w/repo/other.md",
                                 "../x/CLAUDE.local.md", "./CLAUDE.local.md", "w/./repo/CLAUDE.local.md",
                                 "w//repo/CLAUDE.local.md", "w/repo/./CLAUDE.local.md", "/CLAUDE.local.md",
                                 ".DS_Store", "w/repo/.DS_Store"])
def test_a_record_key_that_is_not_a_relative_text_path_is_refused(e, key):
    c = e.clone()
    e.text()
    e.state.mkdir()
    doc = '{"version": 1, "files": {"%s": "abc"}}' % key
    (e.state / "record.json").write_text(doc)
    out = failed(e.run(), "record", "nothing done")
    assert len(out.splitlines()) == 1
    assert not (c / NAME).exists()
    assert (e.state / "record.json").read_text() == doc


def test_the_failure_line_names_the_real_exclude_file_of_a_worktree(e):
    main = e.clone("w/main", ignore=None)
    (main / "f").write_text("x")
    e.git(main, "add", "f")
    e.git(main, "commit", "-q", "-m", "one")
    wt = e.home / "w" / "wt"
    e.git(main, "worktree", "add", "-q", str(wt))
    assert (wt / ".git").is_file()
    e.text("w/wt")
    out = failed(e.run(), str(wt))
    real = os.path.realpath(main / ".git" / "info" / "exclude")
    assert real in out or str(main / ".git" / "info" / "exclude") in out
    assert str(wt / ".git" / "info" / "exclude") not in out
    assert not (wt / NAME).exists()


# --- review faults: negated names, a root text, hermetic fixture, linked folders, a failed save ----

def test_the_fixture_gives_git_no_home_of_the_machine(e):
    env = e.env()
    for k in ("HOME", "XDG_CONFIG_HOME"):
        assert Path(env[k]).is_relative_to(e.tmp), (k, env[k])


@pytest.mark.parametrize("extra", [False, True])
def test_a_gitignore_that_negates_the_name_is_named_not_an_exclude_line(e, extra):
    c = e.clone(ignore=f"*.md\n!{NAME}\n")
    if extra:      # an info/exclude line cannot outrank the .gitignore line
        (c / ".git" / "info").mkdir(exist_ok=True)
        (c / ".git" / "info" / "exclude").write_text(f"{NAME}\n")
    e.text()
    out = failed(e.run(), str(c), ".gitignore:2", "remove or change")
    assert "add the line" not in out and len(out.splitlines()) == 1
    assert not (c / NAME).exists()


def test_a_text_at_the_root_of_the_texts_folder_is_refused_and_nothing_is_written(e):
    e.git(e.home, "init", "-q")
    (e.home / ".gitignore").write_text(f"{NAME}\n")
    other = e.clone()
    e.text("")
    e.text()
    out = failed(e.run(), NAME, "every session")
    assert not (e.home / NAME).exists()
    assert (other / NAME).read_text() == "rule one\n"
    rec = (e.state / "record.json").read_text()
    assert '"%s"' % NAME not in rec
    assert e.run().returncode == 1          # the record still loads: the same refusal, not a stuck record
    r = e.run("--check")
    assert r.returncode == 1 and "every session" in r.stderr


def test_a_record_that_holds_a_home_root_key_is_refused_with_its_key_and_a_next_step(e):
    c = e.clone()
    e.text()
    (e.home / NAME).write_text("old\n")
    e.state.mkdir()
    doc = '{"version": 1, "files": {"%s": "abc"}}' % NAME
    (e.state / "record.json").write_text(doc)
    out = failed(e.run(), "record.json", repr(NAME), "run again")
    assert len(out.splitlines()) == 1
    assert not (c / NAME).exists()
    assert (e.home / NAME).read_text() == "old\n"
    assert (e.state / "record.json").read_text() == doc


def test_a_record_key_through_dot_never_removes_the_home_root_file(e):
    # A tampered record whose key is `./CLAUDE.local.md` names ~/CLAUDE.local.md; the folder has no
    # `.git`, so without the refusal a withdrawn text's removal would reach it.
    (e.home / NAME).write_text("old\n")
    e.state.mkdir()
    doc = '{"version": 1, "files": {"./%s": "%s"}}' % (NAME, sha("old\n"))
    (e.state / "record.json").write_text(doc)
    out = failed(e.run(), "record.json", repr("./" + NAME), "run again")
    assert len(out.splitlines()) == 1
    assert (e.home / NAME).read_text() == "old\n"


def test_a_linked_folder_of_texts_is_refused_and_its_file_is_not_removed(e):
    c = e.clone()
    e.text()
    assert e.run().returncode == 0
    real = e.tmp / "elsewhere" / "repo"
    real.mkdir(parents=True)
    (real / NAME).write_text("rule one\n")
    for item in (e.texts / "w" / "repo" / NAME,):
        item.unlink()
    (e.texts / "w" / "repo").rmdir()
    (e.texts / "w" / "repo").symlink_to(real)
    out = failed(e.run(), "w/repo", "link")
    assert len(out.splitlines()) == 1
    assert (c / NAME).read_text() == "rule one\n"
    assert "w/repo/" + NAME in (e.state / "record.json").read_text()
    r = e.run("--check")
    assert r.returncode == 1 and "w/repo" in r.stderr


def failing_save(mod, monkeypatch):
    def broken(self):
        raise OSError(errno.EIO, "injected")
    monkeypatch.setattr(mod.Record, "save", broken)


def test_a_failed_record_save_after_a_create_removes_the_file_just_made(e, monkeypatch, capsys):
    mod = tool_module(e, monkeypatch)
    c = e.clone()
    e.text()
    failing_save(mod, monkeypatch)
    assert mod.sync() == 1
    assert not (c / NAME).exists()
    assert len(capsys.readouterr().err.strip().splitlines()) == 1


def test_a_failed_record_save_after_a_rewrite_removes_the_file_and_the_next_run_recreates_it(e, monkeypatch):
    c = e.clone()
    e.text(body="old\n")
    assert e.run().returncode == 0
    e.text(body="new\n")
    mod = tool_module(e, monkeypatch)
    failing_save(mod, monkeypatch)
    assert mod.sync() == 1
    assert not (c / NAME).exists()
    monkeypatch.undo()
    r = e.run()
    assert r.returncode == 0, r.stderr
    assert (c / NAME).read_text() == "new\n"



# --- third read: surviving mutants, modes, next steps ---------------------------------------------

def test_prove_writable_replaces_record_json_and_fails_when_that_replace_fails(e, monkeypatch):
    mod = tool_module(e, monkeypatch)
    e.state.mkdir()
    (e.state / "record.json").write_text('{"version": 1, "files": {}}\n')

    def refuse(src, dst):
        raise OSError(errno.EACCES, "injected")

    monkeypatch.setattr(os, "replace", refuse)
    with pytest.raises(OSError):
        mod.Record(str(e.state)).prove_writable()
    assert [p.name for p in e.state.iterdir() if ".probe." in p.name] == []


def test_the_negation_check_ignores_a_global_ignore_file(e):
    c = e.clone(ignore=None)
    ex = e.tmp / "global-excludes"
    ex.write_text(f"!{NAME}\n")
    cfg = e.tmp / "global-config"
    cfg.write_text(f"[core]\n\texcludesFile = {ex}\n")
    e.text()
    out = failed(e.run(GIT_CONFIG_GLOBAL=str(cfg)), str(c), "add the line")
    assert "remove or change" not in out and "global-excludes" not in out


def test_a_record_entry_whose_file_was_deleted_and_whose_clone_is_gone_is_pruned(e):
    import shutil
    c = e.clone()
    e.text()
    assert e.run().returncode == 0
    (c / NAME).unlink()
    shutil.rmtree(c / ".git")           # the text stays, the clone is gone, so only prune can drop the entry
    r = e.run()
    assert r.returncode == 0, r.stderr
    assert "w/repo/" + NAME not in (e.state / "record.json").read_text()


def test_open_regular_does_not_block_on_a_pipe(e, monkeypatch):
    import signal
    mod = tool_module(e, monkeypatch)
    fifo = e.tmp / "pipe"
    os.mkfifo(fifo)

    def timed_out(*a):
        raise AssertionError("open blocked on a pipe with no writer")

    old = signal.signal(signal.SIGALRM, timed_out)
    signal.alarm(5)
    try:
        with pytest.raises(OSError):
            mod.open_regular(str(fifo), os.O_RDONLY)
    finally:
        signal.alarm(0)
        signal.signal(signal.SIGALRM, old)


def test_the_file_is_created_with_mode_0600_and_a_rewrite_keeps_it(e):
    c = e.clone()
    e.text(body="one\n")
    assert e.run().returncode == 0
    assert (c / NAME).stat().st_mode & 0o777 == 0o600
    e.text(body="two\n")
    assert e.run().returncode == 0
    assert (c / NAME).read_text() == "two\n"
    assert (c / NAME).stat().st_mode & 0o777 == 0o600


def test_a_failed_record_save_never_removes_a_file_that_git_now_tracks(e, monkeypatch):
    mod = tool_module(e, monkeypatch)
    c = e.clone()
    e.text()

    def track_then_fail(self):
        e.git(c, "add", "-f", NAME)
        raise OSError(errno.EIO, "injected")

    monkeypatch.setattr(mod.Record, "save", track_then_fail)
    assert mod.sync() == 1
    assert (c / NAME).read_text() == "rule one\n"


def test_a_tracked_file_is_never_written_or_removed_when_the_save_would_fail(e, monkeypatch):
    mod = tool_module(e, monkeypatch)
    c = e.clone(ignore=None)
    (c / NAME).write_text("tracked\n")
    e.git(c, "add", NAME)
    e.git(c, "commit", "-q", "-m", "one")
    e.text()
    failing_save(mod, monkeypatch)
    assert mod.sync() == 1
    assert (c / NAME).read_text() == "tracked\n"


def test_each_failure_line_names_a_next_step(e):
    # a foreign file
    c = e.clone("a/foreign")
    (c / NAME).write_text("mine\n")
    e.text("a/foreign")
    out = failed(e.run(), str(c), "run again")
    assert len(out.splitlines()) == 1
    # a link above the clone
    real = e.clone("real/repo")
    (e.home / "b").symlink_to(e.home / "real")
    e.text("b/repo")
    # a chezmoi entry
    z = e.clone("c/chez")
    (z / ".chezmoiignore").write_text("")
    e.text("c/chez")
    # a Git failure
    g = e.clone("d/broken")
    (g / ".git" / "HEAD").write_text("garbage\n")
    e.text("d/broken")
    # a tracked foreign file
    t = e.clone("f/tracked", ignore=None)
    (t / NAME).write_text("tracked\n")
    e.git(t, "add", NAME)
    e.git(t, "commit", "-q", "-m", "one")
    e.text("f/tracked")
    r = e.run()
    lines = (r.stdout + r.stderr).splitlines()
    for where in (str(e.home / "b" / "repo"), str(z), str(g), str(t)):
        mine = [x for x in lines if where in x]
        assert len(mine) == 1 and "run again" in mine[0], (where, mine)



# --- fourth read: lock, default path, mode, lock-then-read, next steps, the stop ---------------------

def test_a_shared_lock_held_by_another_process_blocks_the_run(e):
    import fcntl
    c = e.clone()
    e.text()
    e.state.mkdir()
    with open(e.state / "record.lock", "w") as lk:
        fcntl.flock(lk, fcntl.LOCK_SH)
        out = failed(e.run(LOCAL_CONTEXT_SYNC_LOCK_WAIT="0.3"), "lock")
        assert len(out.splitlines()) == 1
    assert not (c / NAME).exists()


def test_the_default_record_path_is_under_the_state_home_or_under_home(e):
    c = e.clone()
    e.text()
    r = e.run(LOCAL_CONTEXT_SYNC_STATE=None, XDG_STATE_HOME=None)
    assert r.returncode == 0, r.stderr
    assert (e.home / ".local" / "state" / "local-context-sync" / "record.json").is_file()
    (c / NAME).unlink()
    xdg = e.tmp / "xdg-state"
    r = e.run(LOCAL_CONTEXT_SYNC_STATE=None, XDG_STATE_HOME=str(xdg))
    assert r.returncode == 0, r.stderr
    assert (xdg / "local-context-sync" / "record.json").is_file()


def test_an_own_file_with_a_looser_mode_is_reset_to_0600_when_the_text_is_unchanged(e):
    c = e.clone()
    e.text()
    assert e.run().returncode == 0
    (c / NAME).chmod(0o644)
    r = e.run()
    assert r.returncode == 0, r.stderr
    assert (c / NAME).stat().st_mode & 0o777 == 0o600
    assert (c / NAME).read_text() == "rule one\n"


def test_a_foreign_file_keeps_its_mode(e):
    c = e.clone()
    (c / NAME).write_text("mine\n")
    (c / NAME).chmod(0o644)
    e.text()
    failed(e.run(), str(c))
    assert (c / NAME).stat().st_mode & 0o777 == 0o644


def test_the_texts_are_read_after_the_lock_is_taken(e, monkeypatch):
    mod = tool_module(e, monkeypatch)
    c = e.clone()
    e.text(body="before\n")
    real = mod.take_lock

    def take_then_change(folder):
        f = real(folder)
        e.text(body="after\n")          # a text changed while this run waited for the lock
        return f

    monkeypatch.setattr(mod, "take_lock", take_then_change)
    assert mod.sync() == 0
    assert (c / NAME).read_text() == "after\n"


def test_every_failure_line_and_refusal_in_the_tool_names_a_next_step():
    import ast
    tree = ast.parse(TOOL.read_text())
    missing = []
    for node in ast.walk(tree):
        if isinstance(node, ast.Call):
            f = node.func
            name = f.id if isinstance(f, ast.Name) else f.attr if isinstance(f, ast.Attribute) else ""
            if name == "fail_line":
                texts = [n.value for a in node.args for n in ast.walk(a) if isinstance(n, ast.Constant) and isinstance(n.value, str)]
            elif name == "append" and node.args and isinstance(node.args[0], ast.Tuple) and len(node.args[0].elts) == 2:
                texts = [n.value for n in ast.walk(node.args[0].elts[1]) if isinstance(n, ast.Constant) and isinstance(n.value, str)]
            else:
                continue
            if not texts:
                continue           # a refusal passed on whole: its own text is checked where it is made
            if not any("run again" in t or "by hand" in t or "rename" in t for t in texts):
                missing.append((node.lineno, texts))
    assert not missing, missing


def test_a_failed_record_save_leaves_earlier_clones_written_and_recorded_and_writes_no_later_one(e, monkeypatch, capsys):
    mod = tool_module(e, monkeypatch)
    a = e.clone("a/first")
    b = e.clone("b/second")
    c = e.clone("c/third")
    for r in ("a/first", "b/second", "c/third"):
        e.text(r)
    real = mod.Record.save
    calls = []

    def second_fails(self):
        calls.append(1)
        if len(calls) == 2:
            raise OSError(errno.EIO, "injected")
        return real(self)

    monkeypatch.setattr(mod.Record, "save", second_fails)
    assert mod.sync() == 1
    err = capsys.readouterr().err
    assert len(err.strip().splitlines()) == 1 and "run again" in err and str(e.state) in err
    assert (a / NAME).read_text() == "rule one\n"
    assert "a/first/" + NAME in (e.state / "record.json").read_text()
    assert not (b / NAME).exists() and not (c / NAME).exists()


@pytest.mark.parametrize("wait", ["nan", "inf", "-1", "-0.5", "soon", "1e999"])
def test_a_bad_lock_wait_is_a_usage_error(e, wait):
    c = e.clone()
    e.text()
    r = e.run(LOCAL_CONTEXT_SYNC_LOCK_WAIT=wait)
    assert r.returncode == 2, (r.returncode, r.stderr)
    assert "LOCK_WAIT" in r.stderr and len(r.stderr.strip().splitlines()) == 1
    assert not (c / NAME).exists()


@pytest.mark.skipif(os.geteuid() == 0, reason="root reads any file")
def test_an_unreadable_text_is_refused_and_the_other_clones_are_written(e):
    a = e.clone("w/one")
    b = e.clone("w/two")
    ta = e.text("w/one", body="one\n")
    assert e.run().returncode == 0
    ta.write_text("one, changed\n")
    ta.chmod(0)
    e.text("w/two", body="two\n")
    try:
        r = e.run()
        failed(r, "w/one/" + NAME, "cannot read")
        assert len(r.stderr.strip().splitlines()) == 1, r.stderr
        assert (a / NAME).read_text() == "one\n"        # refused, so kept, never counted as left
        assert (b / NAME).read_text() == "two\n"
    finally:
        ta.chmod(0o644)


# --- the base's own ignore lines ----------------------------------------------------------------

@pytest.mark.parametrize("rel", [".chezmoiignore", "overlay-skeleton/dot-chezmoiignore.example"])
def test_the_base_and_the_skeleton_never_deploy_a_root_claude_local_md(rel):
    # A CLAUDE.local.md at a source checkout's root would deploy to ~/CLAUDE.local.md and load in
    # every session under home; the line keeps chezmoi from managing it.
    lines = [ln.strip() for ln in (HERE.parent / rel).read_text().splitlines()]
    assert NAME in lines, rel


# --- review follow-ups: lstat errors, the as-given walk, the edited file's line, `/`, .DS_Store -------

@pytest.mark.skipif(os.geteuid() == 0, reason="root reads any folder")
def test_a_withdrawn_file_in_a_clone_without_search_permission_keeps_its_entry_and_fails(e):
    # lexists() answers False for EACCES, which dropped the entry and left the file loading for good.
    c = e.clone()
    t = e.text()
    assert e.run().returncode == 0
    t.unlink()
    c.chmod(0)
    try:
        out = failed(e.run(), str(c), "Permission denied", "its text left")
        assert len(out.splitlines()) == 1
        assert "w/repo/" + NAME in (e.state / "record.json").read_text()
    finally:
        c.chmod(0o755)
    assert (c / NAME).read_text() == "rule one\n"


@pytest.mark.skipif(os.geteuid() == 0, reason="root reads any folder")
def test_prune_keeps_the_entry_of_a_file_in_a_clone_without_search_permission_and_fails(e):
    # The text stays; the clone cannot be looked into. The entry is kept and the run fails.
    c = e.clone()
    e.text()
    assert e.run().returncode == 0
    c.chmod(0)
    try:
        out = failed(e.run(), str(c), "Permission denied")
        assert len(out.splitlines()) == 1
        assert "w/repo/" + NAME in (e.state / "record.json").read_text()
    finally:
        c.chmod(0o755)
    assert e.run().returncode == 0
    assert (c / NAME).read_text() == "rule one\n"


def test_a_file_under_a_path_that_became_a_file_counts_as_gone(e):
    # ENOTDIR is "gone" like ENOENT: the entry is dropped and the run passes.
    c = e.clone()
    t = e.text()
    assert e.run().returncode == 0
    t.unlink()
    import shutil
    shutil.rmtree(c)
    c.write_text("now a file\n")
    r = e.run()
    assert r.returncode == 0, r.stderr
    assert "w/repo/" + NAME not in (e.state / "record.json").read_text()


def test_a_home_below_a_link_is_refused_for_a_git_entry_above_the_link_only(e):
    # The real path of home holds no `.git` above it; the as-given path crosses a folder that does.
    # Git cannot track a file beyond a link, but the entry is still refused, the cautious side.
    real = e.tmp / "z" / "home"
    real.parent.mkdir()
    e.home.rmdir()
    real.mkdir()
    (e.tmp / "a" / "b").mkdir(parents=True)
    e.home = e.tmp / "a" / "b" / "home"
    e.home.symlink_to(real)
    c = e.clone("w/outer/repo")
    t = e.text("w/outer/repo")
    assert e.run().returncode == 0
    t.unlink()
    import shutil
    shutil.rmtree(c / ".git")
    (e.tmp / "a" / ".git").write_text("gitdir: /nowhere\n")
    out = failed(e.run(), str(c), ABOVE, str(e.tmp / "a" / ".git"))
    assert len(out.splitlines()) == 1
    assert (c / NAME).exists()


def test_the_edited_file_of_a_withdrawn_text_under_a_git_entry_above_is_told_it_was_edited(e):
    c = e.clone("w/outer/repo")
    t = e.text("w/outer/repo")
    assert e.run().returncode == 0
    t.unlink()
    import shutil
    shutil.rmtree(c / ".git")
    (c / NAME).write_text("rule one\nand mine\n")
    (e.home / "w" / "outer" / ".git").write_text("gitdir: /nowhere\n")
    out = failed(e.run(), str(c), "was edited since the tool's last write", "move it out of the folder")
    assert "delete the file by hand" not in out and ABOVE not in out
    assert len(out.splitlines()) == 1
    assert (c / NAME).read_text() == "rule one\nand mine\n"


def test_the_own_file_of_a_withdrawn_text_under_a_git_entry_above_still_gets_the_tracking_line(e):
    c = e.clone("w/outer/repo")
    t = e.text("w/outer/repo")
    assert e.run().returncode == 0
    t.unlink()
    import shutil
    shutil.rmtree(c / ".git")
    (e.home / "w" / "outer" / ".git").write_text("gitdir: /nowhere\n")
    out = failed(e.run(), str(c), ABOVE, "if none tracks it, delete the file by hand")
    assert "edited" not in out


def test_a_git_entry_at_the_root_of_the_filesystem_is_found(e, monkeypatch):
    # No fixture can plant /.git: stub the lookup of that one path.
    mod = tool_module(e, monkeypatch)
    real = os.lstat

    def root_git(p, *a, **k):
        if str(p) == "/.git":
            return real("/")
        return real(p, *a, **k)

    monkeypatch.setattr(mod.os, "lstat", root_git)
    assert mod.git_entry_above(str(e.home / "w" / "repo")) == "/.git"
    monkeypatch.setattr(mod.os, "lstat", real)
    assert mod.git_entry_above(str(e.home / "w" / "repo")) is None


def test_a_ds_store_file_in_the_texts_folder_is_skipped_silently_at_any_depth(e):
    c = e.clone()
    e.text()
    (e.texts / ".DS_Store").write_bytes(b"\0\0")
    (e.texts / "w" / ".DS_Store").write_bytes(b"\0\0")
    (e.texts / "w" / "repo" / ".DS_Store").write_bytes(b"\0\0")
    r = e.run()
    assert r.returncode == 0 and r.stderr == "", r.stderr
    assert (c / NAME).read_text() == "rule one\n"
    r = e.run("--check")
    assert (r.returncode, r.stdout, r.stderr) == (0, "", "")


@pytest.mark.parametrize("name", [".DS_Store.bak", ".ds_store", "DS_Store", "x.DS_Store", "._.DS_Store"])
def test_every_other_wrongly_named_file_is_still_refused(e, name):
    e.clone()
    e.text()
    (e.texts / "w" / "repo" / name).write_text("x\n")
    r = e.run()
    failed(r, name)
    assert len(r.stderr.splitlines()) == 1


# --- second review: the edited-file advice with .git, unusable record keys, EACCES at the fast paths ---

def test_the_edited_file_of_a_withdrawn_text_in_a_clone_with_git_is_told_to_move_it_out(e):
    c = e.clone()
    t = e.text()
    assert e.run().returncode == 0
    t.unlink()
    (c / NAME).write_text("rule one\nand mine\n")
    out = failed(e.run(), str(c), "its text left", "edited since", "move it out of the clone")
    assert "recurs" not in out and "delete the file by hand" not in out
    assert len(out.splitlines()) == 1
    assert (c / NAME).read_text() == "rule one\nand mine\n"
    assert "w/repo/" + NAME in (e.state / "record.json").read_text()


@pytest.mark.parametrize("key", ["w/re\\u0000po/CLAUDE.local.md", "w/re\\ud800po/CLAUDE.local.md"])
def test_a_record_key_with_a_nul_byte_or_a_lone_surrogate_is_refused_with_one_line(e, key):
    c = e.clone()
    e.text()
    e.state.mkdir()
    doc = '{"version": 1, "files": {"%s": "abc"}}' % key
    (e.state / "record.json").write_text(doc)
    r = e.run()
    out = failed(r, "record", "nothing done")
    assert "Traceback" not in out and len(out.splitlines()) == 1
    assert not (c / NAME).exists()
    assert (e.state / "record.json").read_text() == doc


@pytest.mark.skipif(os.geteuid() == 0, reason="root searches any folder")
def test_an_unsearchable_record_folder_fails_with_a_line_and_keeps_the_record(e):
    # lexists() answers False for EACCES, so the run took the "nothing to do" path and exited 0.
    c = e.clone()
    t = e.text()
    assert e.run().returncode == 0
    t.unlink()
    before = (e.state / "record.json").read_text()
    e.state.chmod(0)
    try:
        out = failed(e.run(), str(e.state), "Permission denied")
        assert "Traceback" not in out and len(out.splitlines()) == 1
    finally:
        e.state.chmod(0o755)
    assert (e.state / "record.json").read_text() == before
    assert (c / NAME).read_text() == "rule one\n"


@pytest.mark.skipif(os.geteuid() == 0, reason="root searches any folder")
def test_a_new_text_for_an_unsearchable_clone_fails_with_a_line(e):
    # has_git_entry() answered False for EACCES: a text for the clone wrote nothing and said nothing.
    c = e.clone()
    e.text()
    c.chmod(0)
    try:
        out = failed(e.run(), str(c), "Permission denied")
        assert "Traceback" not in out and len(out.splitlines()) == 1
    finally:
        c.chmod(0o755)
    assert not (c / NAME).exists()
    assert e.run().returncode == 0
    assert (c / NAME).read_text() == "rule one\n"


# --- advice that must not lead to lost edits ------------------------------------------------------

def test_a_withdrawn_tracked_file_with_an_unstaged_edit_is_not_advised_to_be_deleted(e):
    # The tool's file was force-added, then edited; the edit is unstaged. "Delete it by hand" would lose it.
    c = e.clone()
    t = e.text()
    assert e.run().returncode == 0
    e.git(c, "add", "-f", NAME)
    (c / NAME).write_text("rule one, and my own edit\n")
    t.unlink()
    out = failed(e.run(), str(c), "Git tracks", "git rm --cached")
    assert len(out.splitlines()) == 1
    assert "delete" not in out, out
    assert (c / NAME).read_text() == "rule one, and my own edit\n"


def test_a_withdrawn_file_below_a_link_with_an_edit_is_not_advised_to_be_deleted(e):
    c = e.clone("real/repo")
    t = e.text("real/repo")
    assert e.run().returncode == 0
    (c / NAME).write_text("rule one, and my own edit\n")
    t.unlink()
    rec = e.state / "record.json"
    rec.write_text(rec.read_text().replace("real/repo", "w/repo"))
    (e.home / "w").symlink_to(e.home / "real")
    out = failed(e.run(), str(e.home / "w" / "repo"), "link", "edit")
    assert len(out.splitlines()) == 1
    assert "delete" not in out, out
    assert (c / NAME).read_text() == "rule one, and my own edit\n"


def test_the_own_unchanged_file_of_a_withdrawn_text_below_a_link_is_left_with_the_delete_advice(e):
    # The tool's own write, unchanged: nothing in it is anyone's, so the line may say to delete it.
    c = e.clone("real/repo")
    t = e.text("real/repo")
    assert e.run().returncode == 0
    t.unlink()
    rec = e.state / "record.json"
    rec.write_text(rec.read_text().replace("real/repo", "w/repo"))
    (e.home / "w").symlink_to(e.home / "real")
    out = failed(e.run(), str(e.home / "w" / "repo"), "link", "delete the file by hand")
    assert "edited" not in out and len(out.splitlines()) == 1
    assert (c / NAME).read_text() == "rule one\n"


# --- the edited-file lines: never "delete", and the step they name makes the next run pass --------

EDIT = "rule one, and my own edit\n"
# The line for a file the repository commits, and the step it names for the tool's record.
COMMITS = "the repository commits %s (HEAD holds it), so the file is its own" % NAME
RECORD_STEP = 'remove the entry "w/repo/%s" from the record ' % NAME


def commit_own_file(e, c):
    """The repository commits a CLAUDE.local.md of its own at the path (force-added past the ignore line)."""
    (c / NAME).write_text(EDIT)
    e.git(c, "add", "-f", NAME)
    e.git(c, "commit", "-q", "-m", "the repository's own file")


def drop_record_entry(e, rel="w/repo/" + NAME):
    """Remove one entry from the record by hand, as the committed-file line says."""
    import json
    rec = e.state / "record.json"
    doc = json.loads(rec.read_text())
    del doc["files"][rel]
    rec.write_text(json.dumps(doc))


def edited_case(e, case):
    """Set up one way an edited or hand-made file meets a failure line. Returns (clone, words the line
    holds, the step the line names, as a function of the folder the file is moved to)."""
    if case in ("present", "present-tracked"):
        c = e.clone()
        e.text()
        if case == "present":
            assert e.run().returncode == 0
        (c / NAME).write_text(EDIT)
        if case == "present-tracked":
            e.git(c, "add", "-f", NAME)
            # One phrase, so the order is pinned: move it out first, then untrack it.
            return c, ("Git tracks", "move the file out of the clone to keep it, then untrack it (git rm --cached)"), \
                lambda kept: ((c / NAME).rename(kept / NAME), e.git(c, "rm", "-q", "--cached", NAME))
        return c, (FOREIGN, "move it out of the clone"), lambda kept: (c / NAME).rename(kept / NAME)
    if case in ("committed", "committed-withdrawn"):
        # The repository commits a CLAUDE.local.md of its own over the tool's earlier write: the
        # file is the repository's, so the step is to drop the text and the record entry, never to
        # untrack the file or move it out.
        c = e.clone()
        t = e.text()
        assert e.run().returncode == 0
        commit_own_file(e, c)
        if case == "committed-withdrawn":
            t.unlink()
            return c, ("its text left", COMMITS, RECORD_STEP), lambda kept: (drop_record_entry(e), c / NAME)[1]
        return c, (COMMITS, "remove the text for this clone", RECORD_STEP), \
            lambda kept: (t.unlink(), drop_record_entry(e), c / NAME)[2]
    if case == "link":
        real = e.clone("real/repo")
        t = e.text("real/repo")
        assert e.run().returncode == 0
        (real / NAME).write_text(EDIT)
        t.unlink()
        rec = e.state / "record.json"
        rec.write_text(rec.read_text().replace("real/repo", "w/repo"))
        (e.home / "w").symlink_to(e.home / "real")
        return real, ("is a link", "move it out of the clone"), lambda kept: (real / NAME).rename(kept / NAME)
    c = e.clone("w/outer/repo") if case == "above" else e.clone()
    t = e.text("w/outer/repo") if case == "above" else e.text()
    assert e.run().returncode == 0
    if case == "tracked":
        e.git(c, "add", "-f", NAME)
    (c / NAME).write_text(EDIT)
    t.unlink()
    if case == "above":
        import shutil
        shutil.rmtree(c / ".git")
        (e.home / "w" / "outer" / ".git").write_text("gitdir: /nowhere\n")
        return c, ("was edited since", "move it out of the folder"), lambda kept: (c / NAME).rename(kept / NAME)
    if case == "tracked":
        # The order matters: `git rm --cached` refuses a force-added, edited file that still stands.
        return c, ("Git tracks", "move the file out of the clone, then", "git rm --cached"), \
            lambda kept: ((c / NAME).rename(kept / NAME), e.git(c, "rm", "-q", "--cached", NAME))
    return c, (GONE_FOREIGN, "move it out of the clone"), lambda kept: (c / NAME).rename(kept / NAME)


CASES = ["present", "present-tracked", "withdrawn", "tracked", "link", "above", "committed", "committed-withdrawn"]


@pytest.mark.parametrize("case", CASES)
def test_no_line_for_an_edited_file_says_to_delete_it(e, case):
    c, words, _ = edited_case(e, case)
    out = failed(e.run(), *words)
    assert len(out.splitlines()) == 1
    assert "delete" not in out and "keep it or" not in out, out
    assert (c / NAME).read_text() == EDIT


@pytest.mark.parametrize("case", CASES)
def test_the_step_an_edited_file_line_names_makes_the_next_run_pass_and_keeps_the_edit(e, case):
    _, words, follow = edited_case(e, case)
    failed(e.run(), *words)
    kept = e.tmp / "kept"
    kept.mkdir()
    got = follow(kept)
    r = e.run()
    assert r.returncode == 0, r.stderr
    # A step that leaves the file where it stands returns its path; every other moves it to `kept`.
    assert (got if isinstance(got, Path) else kept / NAME).read_text() == EDIT


def test_the_own_file_under_a_git_entry_above_says_what_to_do_where_a_repository_tracks_it(e):
    c = e.clone("w/outer/repo")
    t = e.text("w/outer/repo")
    assert e.run().returncode == 0
    t.unlink()
    import shutil
    shutil.rmtree(c / ".git")
    (e.home / "w" / "outer" / ".git").write_text("gitdir: /nowhere\n")
    failed(e.run(), str(c), ABOVE, "if none tracks it, delete the file by hand",
           "if one does, remove it from that repository's index first (git rm --cached)")


def test_the_not_ignored_line_offers_both_routes_alike(e):
    c = e.clone(ignore=None)
    e.text()
    failed(e.run(), str(c), "add the line %s to the clone's .gitignore or to " % NAME,
                 str(c / ".git" / "info" / "exclude"), "uses only the second")


def test_a_file_edited_after_a_failed_record_save_is_not_told_to_be_removed(e, monkeypatch, capsys):
    mod = tool_module(e, monkeypatch)
    c = e.clone()
    e.text()

    def edit_then_fail(self):
        (c / NAME).write_text(EDIT)
        raise OSError(errno.EIO, "injected")

    monkeypatch.setattr(mod.Record, "save", edit_then_fail)
    assert mod.sync() == 1
    err = capsys.readouterr().err
    assert len(err.strip().splitlines()) == 1, err
    assert "by hand" not in err and "move it out of the clone" in err and "edited" in err, err
    assert (c / NAME).read_text() == EDIT


# --- the folder at fault is named: no search (x) permission, or a link loop --------------------------

def advice_for(e, where):
    """One run with the folder `where` lacking every permission; returns its output."""
    where.chmod(0)
    try:
        return failed(e.run())
    finally:
        where.chmod(0o755)


@pytest.mark.skipif(os.geteuid() == 0, reason="root searches any folder")
@pytest.mark.parametrize("which", ["clone", "parent"])
def test_a_withdrawn_text_names_the_folder_that_lacks_search_permission(e, which):
    c = e.clone()
    t = e.text()
    assert e.run().returncode == 0
    t.unlink()
    where = c if which == "clone" else c.parent
    out = advice_for(e, where)
    assert "its text left" in out and "give the folder %s its search (x) permission" % where in out, out
    assert len(out.splitlines()) == 1


@pytest.mark.skipif(os.geteuid() == 0, reason="root searches any folder")
@pytest.mark.parametrize("which", ["clone", "parent"])
def test_a_present_text_names_the_folder_that_lacks_search_permission(e, which):
    c = e.clone()
    e.text()
    where = c if which == "clone" else c.parent
    out = advice_for(e, where)
    assert "give the folder %s its search (x) permission" % where in out, out
    assert len(out.splitlines()) == 1
    assert e.run().returncode == 0


@pytest.mark.skipif(os.geteuid() == 0, reason="root searches any folder")
def test_prune_names_the_folder_that_lacks_search_permission(e):
    # A refused text is not a text that left, so only prune looks at its entry.
    c = e.clone()
    e.text()
    assert e.run().returncode == 0
    e.text(body="x\n" * 11)
    out = advice_for(e, c.parent)
    assert "cannot look at" in out and "give the folder %s its search (x) permission" % c.parent in out, out
    assert len(out.splitlines()) == 2


@pytest.mark.skipif(os.geteuid() == 0, reason="root searches any folder")
def test_the_record_folders_parent_that_lacks_search_permission_is_named(e):
    e.state = e.tmp / "s" / "state"
    c = e.clone()
    t = e.text()
    assert e.run().returncode == 0
    t.unlink()
    out = advice_for(e, e.tmp / "s")
    assert "cannot look at the record" in out, out
    assert "give the folder %s its search (x) permission" % (e.tmp / "s") in out, out
    assert len(out.splitlines()) == 1
    assert (c / NAME).exists()


@pytest.mark.parametrize("text", ["present", "withdrawn"])
def test_a_link_loop_on_the_way_is_named_as_a_loop_not_as_lacking_permission(e, text):
    c = e.clone()
    t = e.text()
    assert e.run().returncode == 0
    if text == "withdrawn":
        t.unlink()
    import shutil
    shutil.rmtree(e.home / "w")
    (e.home / "w").symlink_to("w")
    out = failed(e.run(), "the link %s leads round in a loop or too long a chain of links" % (e.home / "w"))
    assert "search (x)" not in out and "permission" not in out, out
    assert len(out.splitlines()) == 1
    (e.home / "w").unlink()
    r = e.run()
    assert r.returncode == 0, r.stderr


# --- a file the repository commits, the order of the steps, the other choices ---------------------

MOVE = re.compile(r"\bmove\b")    # "move", not the "move" inside "remove"


def git_out(e, c, *args):
    return subprocess.run(["git", "-C", str(c), *args], env=e.env(), check=True,
                          capture_output=True, text=True).stdout


@pytest.mark.parametrize("case", ["committed", "committed-withdrawn"])
def test_a_file_the_repository_commits_is_never_told_to_be_untracked_or_moved(e, case):
    c, words, follow = edited_case(e, case)
    out = failed(e.run(), str(c), *words)
    assert len(out.splitlines()) == 1
    assert "git rm" not in out and not MOVE.search(out) and "index" not in out, out
    follow(e.tmp)
    r = e.run()
    assert r.returncode == 0, r.stderr
    # The repository's file stands as committed, and nothing is staged against it.
    assert (c / NAME).read_text() == EDIT
    assert git_out(e, c, "status", "--porcelain", "--", NAME) == ""
    assert git_out(e, c, "ls-tree", "--name-only", "HEAD", "--", NAME).strip() == NAME
    assert "w/repo/" + NAME not in (e.state / "record.json").read_text()
    assert e.run().returncode == 0


def test_a_committed_file_with_no_record_entry_is_told_only_to_remove_the_text(e):
    c = e.clone()
    commit_own_file(e, c)
    t = e.text()
    out = failed(e.run(), str(c), COMMITS, "remove the text for this clone")
    assert "record" not in out and "git rm" not in out and not MOVE.search(out), out
    t.unlink()
    assert e.run().returncode == 0


def test_a_file_tracked_only_in_the_index_and_gone_from_the_folder_is_not_told_to_be_moved(e):
    c = e.clone()
    e.text()
    (c / NAME).write_text(EDIT)
    e.git(c, "add", "-f", NAME)
    (c / NAME).unlink()
    out = failed(e.run(), str(c), "Git tracks", "untrack it (git rm --cached)")
    assert not MOVE.search(out), out
    e.git(c, "rm", "-q", "--cached", NAME)
    r = e.run()
    assert r.returncode == 0, r.stderr
    assert (c / NAME).read_text() == "rule one\n"


def test_a_hand_made_file_under_a_present_text_names_both_choices(e):
    c = e.clone()
    (c / NAME).write_text(EDIT)
    t = e.text()
    out = failed(e.run(), str(c), FOREIGN, "to keep it, move it out of the clone, or remove the text for this clone")
    assert len(out.splitlines()) == 1
    t.unlink()
    r = e.run()
    assert r.returncode == 0, r.stderr
    assert (c / NAME).read_text() == EDIT


def test_an_edited_own_file_under_a_present_text_is_not_offered_removing_the_text(e):
    # Its record entry stays, so once its text left the same file would meet the same line again.
    c, words, _ = edited_case(e, "present")
    out = failed(e.run(), str(c), *words)
    assert "remove the text" not in out, out


def test_a_file_git_tracks_after_a_failed_record_save_is_told_to_be_moved_out_first(e, monkeypatch, capsys):
    mod = tool_module(e, monkeypatch)
    c = e.clone()
    e.text()

    def track_then_fail(self):
        e.git(c, "add", "-f", NAME)
        raise OSError(errno.EIO, "injected")

    monkeypatch.setattr(mod.Record, "save", track_then_fail)
    assert mod.sync() == 1
    err = capsys.readouterr().err
    assert len(err.strip().splitlines()) == 1, err
    # The order matters: `git rm --cached` refuses a force-added file whose text differs from the
    # index while it still stands.
    assert "move it out of the clone, then remove it from the index (git rm --cached)" in err, err


if __name__ == "__main__":
    sys.exit(pytest.main([__file__, "-q", *sys.argv[1:]]))
