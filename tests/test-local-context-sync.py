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
from source_dir import source_path  # noqa: E402

HERE = Path(__file__).resolve().parent
TOOL = HERE.parent / source_path("private_dot_local") / "bin" / "executable_local-context-sync"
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
        # No automatic maintenance or gc: git starts them in the background after some commands, and their
        # lock files then come and go while a case copies a git folder.
        env.update({"GIT_CONFIG_COUNT": "2",
                    "GIT_CONFIG_KEY_0": "maintenance.auto", "GIT_CONFIG_VALUE_0": "false",
                    "GIT_CONFIG_KEY_1": "gc.auto", "GIT_CONFIG_VALUE_1": "0"})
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


def rename_in_record(e, old, new):
    """Rename a path in both record files by hand, as if the tool had written it under the new name."""
    for name in ("record.json", "record.v2.json"):
        rec = e.state / name
        if rec.exists():
            rec.write_text(rec.read_text().replace(old, new))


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
    out = failed(e.run(), str(c), "not a regular file")
    assert len(out.splitlines()) == 1 and "edited" not in out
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
    failed(e.run(), str(c), "not a regular file")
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


def test_a_record_entry_whose_clone_is_gone_is_kept(e):
    c = e.clone()
    t = e.text()
    assert e.run().returncode == 0
    assert sha("rule one\n") in "".join(p.read_text() for p in e.state.iterdir())
    import shutil
    shutil.rmtree(c)
    t.unlink()
    r = e.run()
    assert (r.returncode, r.stdout, r.stderr) == (0, "", "")
    assert sha("rule one\n") in "".join(p.read_text() for p in e.state.iterdir())


def test_a_record_entry_whose_file_is_gone_is_kept(e):
    c = e.clone()
    t = e.text()
    assert e.run().returncode == 0
    (c / NAME).unlink()
    t.unlink()
    assert e.run().returncode == 0
    assert sha("rule one\n") in "".join(p.read_text() for p in e.state.iterdir())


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
    rename_in_record(e, "real/repo", "w/repo")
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
    assert "w/repo/" + NAME in (e.state / "record.json").read_text()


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

@pytest.mark.parametrize("held", ["index", "head"])
def test_a_tracked_own_file_is_left_and_the_line_names_the_index(e, held):
    c = e.clone()
    e.text()
    assert e.run().returncode == 0
    e.git(c, "add", "-f", NAME)
    if held == "head":
        e.git(c, "commit", "-q", "-m", "one")
    out = failed(e.run(), str(c), "index", "private text")
    assert len(out.splitlines()) == 1
    assert (c / NAME).read_text() == "rule one\n"
    # The tool's own unchanged text keeps its entry, HEAD or not.
    assert "w/repo/" + NAME in (e.state / "record.json").read_text()


@pytest.mark.parametrize("held", ["index", "head"])
def test_a_text_that_left_with_a_tracked_own_file_names_the_index_and_keeps_the_entry(e, held):
    c = e.clone()
    t = e.text()
    assert e.run().returncode == 0
    e.git(c, "add", "-f", NAME)
    if held == "head":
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

@pytest.mark.parametrize("held", ["index", "head"])
def test_a_chezmoi_entry_never_removes_a_tracked_own_file(e, held):
    c = e.clone()
    e.text()
    assert e.run().returncode == 0
    e.git(c, "add", "-f", NAME)
    if held == "head":
        e.git(c, "commit", "-q", "-m", "one")
    (c / ".chezmoiignore").write_text("")
    out = failed(e.run(), str(c), "index")
    assert len(out.splitlines()) == 1
    assert (c / NAME).read_text() == "rule one\n"
    # The tool's own unchanged text keeps its entry, HEAD or not.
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


def test_a_record_entry_whose_file_was_deleted_and_whose_clone_is_gone_is_kept(e):
    import shutil
    c = e.clone()
    e.text()
    assert e.run().returncode == 0
    (c / NAME).unlink()
    shutil.rmtree(c / ".git")           # the text stays, the clone is gone: the run skips the entry and keeps it
    r = e.run()
    assert r.returncode == 0, r.stderr
    assert "w/repo/" + NAME in (e.state / "record.json").read_text()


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

@pytest.mark.parametrize("rel", [".chezmoiroot", "overlay-skeleton/dot-chezmoiignore.example"])
def test_the_base_and_the_skeleton_never_deploy_a_root_claude_local_md(rel):
    # A CLAUDE.local.md at a source checkout's root would deploy to ~/CLAUDE.local.md and load in
    # every session under home. In the skeleton's form a line keeps chezmoi from managing it. In the
    # base chezmoi reads only the folder below the root (test-source-root.py refuses the file there).
    lines = [ln.strip() for ln in (HERE.parent / rel).read_text().splitlines()]
    if rel == ".chezmoiroot":
        assert lines == [source_path().rstrip("/")] and (HERE.parent / lines[0]).resolve() != HERE.parent.resolve(), rel
    else:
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
def test_the_path_check_keeps_the_entry_of_a_file_in_a_clone_without_search_permission_and_fails(e):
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
    # ENOTDIR is "gone" like ENOENT: the entry is kept and the run passes.
    c = e.clone()
    t = e.text()
    assert e.run().returncode == 0
    t.unlink()
    import shutil
    shutil.rmtree(c)
    c.write_text("now a file\n")
    r = e.run()
    assert r.returncode == 0, r.stderr
    assert "w/repo/" + NAME in (e.state / "record.json").read_text()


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
    rename_in_record(e, "real/repo", "w/repo")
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
    rename_in_record(e, "real/repo", "w/repo")
    (e.home / "w").symlink_to(e.home / "real")
    out = failed(e.run(), str(e.home / "w" / "repo"), "link", "delete the file by hand")
    assert "edited" not in out and len(out.splitlines()) == 1
    # The steps in the order they are taken: untrack first, delete last, then run again.
    assert out.index("git rm --cached") < out.index("delete the file by hand") < out.index("run again"), out
    assert (c / NAME).read_text() == "rule one\n"


# --- the edited-file lines: never "delete", and the step they name makes the next run pass --------

EDIT = "rule one, and my own edit\n"
# The line for a file the repository commits.
COMMITS = "the repository commits %s (HEAD holds it), so the file is its own" % NAME


def commit_own_file(e, c):
    """The repository commits a CLAUDE.local.md of its own at the path (force-added past the ignore line)."""
    (c / NAME).write_text(EDIT)
    e.git(c, "add", "-f", NAME)
    e.git(c, "commit", "-q", "-m", "the repository's own file")


def drop_record_entry(e, rel="w/repo/" + NAME):
    """Remove one entry from the record by hand, as the committed-file line says: from the "files" of
    record.v2.json, leaving its "mirror"."""
    import json
    rec = e.state / "record.v2.json"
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
    if case == "committed":
        # The repository commits a CLAUDE.local.md of its own over the tool's earlier write: the
        # file is the repository's, so the tool releases its entry, and the step is to drop the
        # text, never to untrack the file or move it out.
        c = e.clone()
        t = e.text()
        assert e.run().returncode == 0
        commit_own_file(e, c)
        return c, (COMMITS, RELEASED_LINE, "remove the text for this clone"), \
            lambda kept: (t.unlink(), c / NAME)[1]
    if case == "link":
        real = e.clone("real/repo")
        t = e.text("real/repo")
        assert e.run().returncode == 0
        (real / NAME).write_text(EDIT)
        t.unlink()
        rename_in_record(e, "real/repo", "w/repo")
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


CASES = ["present", "present-tracked", "withdrawn", "tracked", "link", "above", "committed"]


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
           "if one does, remove it from that repository's index (git rm --cached)", "and delete the file;")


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
def test_the_path_check_names_the_folder_that_lacks_search_permission(e):
    # A refused text is not a text that left, so only the path check looks at its entry.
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


def test_a_file_the_repository_commits_is_never_told_to_be_untracked_or_moved(e):
    c, words, follow = edited_case(e, "committed")
    out = failed(e.run(), str(c), *words)
    assert len(out.splitlines()) == 1
    assert "git rm" not in out and not MOVE.search(out) and "index" not in out and not RECORD_STEP_RE.search(out), out
    follow(e.tmp)
    r = e.run()
    assert r.returncode == 0, r.stderr
    # The repository's file stands as committed, and nothing is staged against it.
    assert (c / NAME).read_text() == EDIT
    assert git_out(e, c, "status", "--porcelain", "--", NAME) == ""
    assert git_out(e, c, "ls-tree", "--name-only", "HEAD", "--", NAME).strip() == NAME
    assert v2_entry(e)["released"] is True
    assert e.run().returncode == 0


def test_a_committed_file_whose_text_left_is_released_and_left_and_the_run_passes(e):
    c = e.clone()
    t = e.text()
    assert e.run().returncode == 0
    commit_own_file(e, c)
    t.unlink()
    r = e.run()
    assert r.returncode == 0, r.stderr
    assert "released the record entry of %s (the repository commits it; the file is left)" % NAME in r.stdout, r.stdout
    # The tool wrote this path, so the line warns that HEAD may hold its private text.
    assert "the tool wrote this path before, so HEAD may hold some or all of its private text" in r.stdout, r.stdout
    assert "w/repo/" + NAME in record_keys(e)
    assert v2_entry(e)["released"] is True
    assert (c / NAME).read_text() == EDIT
    assert git_out(e, c, "status", "--porcelain", "--", NAME) == ""
    assert e.run().returncode == 0


def test_a_committed_file_with_no_record_entry_is_told_only_to_remove_the_text(e):
    c = e.clone()
    commit_own_file(e, c)
    t = e.text()
    out = failed(e.run(), str(c), COMMITS, "remove the text for this clone")
    assert "record" not in out and "git rm" not in out and not MOVE.search(out), out
    assert "the tool wrote this path" not in out, out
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



# --- the follow-the-advice matrix ------------------------------------------------------------------
#
# Every combination of the file's state, the text, the record entry, Git's state and what stands
# above the clone gets one fixture, with a real HEAD commit. Where a run fails, the step its line
# names is parsed and performed as a person would (each choice the line offers is followed in its own
# copy of the fixture), and the tool runs again. Each path must reach exit 0 within MATRIX_STEPS
# steps, and no step may: stage the deletion of a file HEAD holds as the repository's own, move such a
# file, delete or overwrite the person's text, untrack a file the person chose to have the repository
# commit, or meet the same line again. A record step is named only where the next run fails without
# it. A path that passes leaves no index and no HEAD holding the tool's private text.

TOOL_TEXT = "rule one\n"
HAND = "a file made by hand\n"
MATRIX_STEPS = 4
# The step that removes a clone's text, and the step that drops a record entry, as the lines word them.
TEXT_STEP = re.compile(r"remove the text for this clone from the private layer's source "
                       r"\(deployed as (?P<text>[^)]+)\), then apply the private layer")
RECORD_STEP_RE = re.compile(r'remove the entry "(?P<rel>[^"]+)" from the record (?P<rec>\S+) by hand')

M_FILES = ["absent", "absent-entry", "own", "edited", "handmade"]
MATRIX = ([(f, t, g, "none") for f in M_FILES for t in ("present", "removed")
           for g in ("ignored", "index", "head", "unignored")]
          + [(f, t, g, "link") for f in M_FILES for t in ("present", "removed") for g in ("ignored", "index", "head")]
          + [(f, "removed", "ignored", a) for f in M_FILES for a in ("gitfile", "outer")]
          # HEAD holds the tool's unchanged text, then the folder changes (headown) or the index
          # stages its removal as well (headstaged).
          + [(f, t, g, "none") for f in ("own", "edited", "absent-entry") for t in ("present", "removed")
             for g in ("headown", "headstaged")]
          # HEAD and the index hold the repository's own file, and the folder the tool's unchanged text.
          + [("own", t, "headrepo", "none") for t in ("present", "removed")])


def env_copy(e, dst: Path):
    import shutil
    shutil.copytree(e.tmp, dst, symlinks=True)
    n = object.__new__(Env)
    n.tmp, n.home, n.texts, n.state = dst, dst / "home", dst / "texts", dst / "state"
    return n


def m_clone(e):
    return e.home / "w" / "repo"


def m_repo(e):
    """(the repository that can track the file, the file's path in it), or None."""
    c = m_clone(e)
    if (c / ".git").exists():
        return c, NAME
    if (e.home / "w" / ".git").is_dir():
        return e.home / "w", "repo/" + NAME
    return None


def m_git(e, repo, *args, ok=True):
    p = subprocess.run(["git", "-C", str(repo), "-c", "user.name=t", "-c", "user.email=t@t",
                        "-c", "commit.gpgsign=false", *args], env=e.env(), capture_output=True)
    if ok:
        assert p.returncode == 0, (args, p.stderr)
    return p


def m_blob(e, spec):
    """The text the repository holds at `spec` (HEAD:path or :path), or None."""
    r = m_repo(e)
    if r is None:
        return None
    p = m_git(e, r[0], "cat-file", "-p", spec % r[1], ok=False)
    return p.stdout.decode() if p.returncode == 0 else None


def matrix_build(e, file, text, git, above):
    c = m_clone(e)
    c.mkdir(parents=True)
    e.git(c, "init", "-q")
    if git == "unignored":
        (c / "README").write_text("x\n")
        e.git(c, "add", "README")
    else:
        (c / ".gitignore").write_text(NAME + "\n")
        e.git(c, "add", ".gitignore")
    e.git(c, "commit", "-q", "-m", "base")
    exclude = c / ".git" / "info" / "exclude"
    t = e.text(body=TOOL_TEXT)
    if file in ("own", "edited", "absent-entry"):
        kept = exclude.read_text() if exclude.exists() else ""
        if git == "unignored":
            exclude.write_text(kept + NAME + "\n")
        r = e.run()
        assert r.returncode == 0, r.stderr
        exclude.write_text(kept)
    f = c / NAME
    if git in ("headown", "headstaged"):
        e.git(c, "add", "-f", NAME)
        e.git(c, "commit", "-q", "-m", "the tool's text")
        if git == "headstaged":
            e.git(c, "rm", "-q", "--cached", NAME)
    if git == "headrepo":
        f.write_text(REPO_OWN)
        e.git(c, "add", "-f", NAME)
        e.git(c, "commit", "-q", "-m", "the repository's own file")
        f.write_text(TOOL_TEXT)
    if file == "edited":
        f.write_text(EDIT)
    if file == "handmade":
        f.write_text(HAND)
    if file.startswith("absent") and git in ("index", "head"):
        f.write_text(EDIT)        # the index or HEAD holds a text, and the folder does not
    if git in ("index", "head") and f.exists():
        e.git(c, "add", "-f", NAME)
    if git == "head":
        e.git(c, "commit", "-q", "-m", "the file")
    if file.startswith("absent") and f.exists():
        f.unlink()
    if text == "removed":
        t.unlink()
    if above == "link":
        (e.home / "w").rename(e.home / "real")
        (e.home / "w").symlink_to("real")
    if above in ("gitfile", "outer"):
        import shutil
        shutil.rmtree(c / ".git")
    if above == "gitfile":
        (e.home / "w" / ".git").write_text("gitdir: /nowhere\n")
    if above == "outer":
        e.git(e.home / "w", "init", "-q")
        (e.home / "w" / "base").write_text("x\n")
        e.git(e.home / "w", "add", "base")
        if f.exists():
            e.git(e.home / "w", "add", "-f", "repo/" + NAME)
        e.git(e.home / "w", "commit", "-q", "-m", "outer")


def m_tracked(e):
    r = m_repo(e)
    return bool(r) and bool(m_git(e, r[0], "ls-files", "--", r[1]).stdout)


def m_head_holds(e):
    return m_blob(e, "HEAD:%s") is not None


def m_alternatives(e, line):
    """The choices a failure line offers: a list of (intent, [action, ...]). Fails on a line with no
    step this matrix knows, so a new or reworded line has to be taught to it."""
    # The text the line names, below this fixture's texts folder, so a copy removes its own.
    texts = [os.path.relpath(m.group("text"), e.texts) for m in TEXT_STEP.finditer(line)]
    text = ["text:" + x for x in texts[:1]]
    record = ["record"] if RECORD_STEP_RE.search(line) else []
    if "use a real folder" in line:
        return [(None, ["unlink"])]
    if "Git does not ignore" in line:
        return [(None, ["gitignore"]), (None, ["exclude"])]
    if "if the repository is to commit this file" in line:
        other = (["move", "rmcached"] if "move the file out of the clone to keep it, then untrack it (git rm --cached)" in line
                 else ["rmcached"] if "if not, untrack it (git rm --cached)" in line else None)
        assert text and other, line
        return [("commit", text), (None, other)]
    if "HEAD holds the tool's private text" in line:
        assert "remove it from the index (git rm --cached) and commit that removal" in line, line
        assert "the history still holds" in line, line
        # Removing the text would meet the same line again: the entry of the tool's text stays.
        assert "if the repository is to commit" not in line, line
        if "edited since" in line:
            assert "to keep the edits, move the file out of the clone, then remove it from the index" in line, line
            return [(None, ["move", "rmcached", "commit"])]
        return [(None, ["rmcached", "commit"])]
    if "HEAD still holds the tool's private text" in line:
        assert "commit the removal staged in the index (git commit -- %s)" % NAME in line, line
        assert "the history still holds" in line, line
        if "move the file out of the clone first" in line:
            return [(None, ["move", "commitpath"])]
        if "delete the file first" in line:
            return [(None, ["delete", "commitpath"])]
        return [(None, ["commitpath"])]
    if "unstage it (git restore --staged -- %s)" % NAME in line:
        return [(None, ["restore"])]
    if "(git restore -- %s;" % NAME in line:
        assert RESTORE_STEP in line, line
        return [(None, ["restorefile"])]
    if "index holds the tool's private text" in line:
        steps = ["rmcached"]
        if "commit that removal if HEAD holds it" in line and m_head_holds(e):
            steps.append("commit")
        return [(None, steps)]
    if "a .git entry stands above this folder" in line and "move it out of the folder" not in line:
        assert "if none tracks it, delete the file by hand" in line, line
        if not m_tracked(e):
            return [(None, ["delete"])]
        assert "remove it from that repository's index (git rm --cached)" in line and "delete the file;" in line, line
        return [(None, ["rmcached", "commit", "delete"] if m_head_holds(e) else ["rmcached", "delete"])]
    if "is a link; left alone; where Git tracks it, first remove it from the index (git rm --cached)" in line:
        # No Git runs through the link, so the line names both cases, and the person knows which holds.
        assert "then delete the file by hand, then run again" in line, line
        if m_tracked(e):
            return [(None, ["rmcached", "commit", "delete"] if m_head_holds(e) else ["rmcached", "delete"])]
        return [(None, ["delete"])]
    if "leave it and remove the entry" in line:
        head = m_blob(e, "HEAD:%s")
        if head is not None and head != TOOL_TEXT:
            assert RECORD_STEP_RE.search(line), line
            return [(None, ["record"])]
        return [(None, ["move"])]
    if "move the file out of the clone, then remove it from the index (git rm --cached)" in line \
            or "move the file out of the clone to keep it, then untrack it (git rm --cached)" in line:
        return [(None, ["move", "rmcached"])]
    if re.search(r"move it out of the (clone|folder)", line):
        alts = [(None, ["move"])]
        if text:
            alts.append((None, text))
        return alts
    if text or record:
        return [(None, text + record)]
    pytest.fail("the line names no step the matrix knows: " + line)


def m_perform(e, action, intent, line):
    c = m_clone(e)
    f = c / NAME
    head = m_blob(e, "HEAD:%s")
    repos_own = head is not None and head != TOOL_TEXT
    if action == "move":
        assert intent != "commit", ("told to move a file the person chose to have the repository commit", line)
        assert not repos_own, ("told to move the repository's own file", line)
        kept = e.tmp / "kept"
        kept.mkdir(exist_ok=True)
        f.rename(kept / ("%d-%s" % (len(list(kept.iterdir())), NAME)))
    elif action == "rmcached":
        assert intent != "commit", ("told to untrack a file the person chose to have the repository commit", line)
        r = m_repo(e)
        m_git(e, r[0], "rm", "-q", "--cached", "--", r[1])
    elif action == "commit":
        r = m_repo(e)
        m_git(e, r[0], "commit", "-q", "-m", "remove the private text")
    elif action == "commitpath":
        r = m_repo(e)
        m_git(e, r[0], "commit", "-q", "-m", "remove the private text", "--", r[1])
    elif action == "restore":
        r = m_repo(e)
        m_git(e, r[0], "restore", "--staged", "--", r[1])
    elif action == "restorefile":
        # The line says the restore discards only the tool's unchanged text: the folder must hold it.
        assert f.read_text() == TOOL_TEXT, ("told to restore over a file that is not the tool's unchanged text", line)
        r = m_repo(e)
        m_git(e, r[0], "restore", "--", r[1])
    elif action == "delete":
        assert f.read_text() == TOOL_TEXT, ("told to delete a file that is not the tool's unchanged text", line)
        f.unlink()
    elif action.startswith("text:"):
        assert action[5:] == "w/repo/" + NAME, (action, line)
        (e.texts / action[5:]).unlink()
    elif action == "record":
        drop_record_entry(e)
    elif action == "unlink":
        (e.home / "w").unlink()
        (e.home / "real").rename(e.home / "w")
    elif action == "gitignore":
        with open(c / ".gitignore", "a") as g:
            g.write(NAME + "\n")
    elif action == "exclude":
        with open(c / ".git" / "info" / "exclude", "a") as g:
            g.write(NAME + "\n")
    else:
        pytest.fail(action)


def m_check_harm(e, person, line):
    """The person's text stands at the path or among the moved-out files, and nothing stages the
    deletion of the repository's own file."""
    c = m_clone(e)
    kept = e.tmp / "kept"
    found = [p.read_text() for p in (kept.iterdir() if kept.exists() else [])]
    if (c / NAME).is_file():
        found.append((c / NAME).read_text())
    for text in person:
        assert text in found, ("the person's text is gone", line)
    head = m_blob(e, "HEAD:%s")
    if head is not None and head != TOOL_TEXT:
        r = m_repo(e)
        staged = m_git(e, r[0], "diff", "--cached", "--name-only", "--diff-filter=D", "--", r[1]).stdout
        assert not staged, ("a step staged the deletion of the repository's own file", line)


def m_walk(e, person, counter, depth=0, intent=None, last=None, expect_failure=False, trail=()):
    r = e.run()
    m_check_harm(e, person, last)
    # The claim the docs make: the step an edited-file line names lets the next run pass.
    edited_line = last is not None and ("edited since" in last or "not the tool's file" in last)
    assert r.returncode == 0 or not edited_line or expect_failure, \
        ("the step an edited-file line names did not let the next run pass", r.stderr, trail)
    if r.returncode == 0:
        assert not expect_failure, ("a record step was named where the next run passes without it", trail)
        # Where the person chose to have the repository commit the file, Git holds it by that choice.
        for spec in (() if intent == "commit" else ("HEAD:%s", ":%s")):
            assert m_blob(e, spec) != TOOL_TEXT, ("the run passes, but Git still holds the tool's private text", spec, trail)
        return 1
    if expect_failure:
        return 0
    assert r.returncode == 1, (r.returncode, r.stderr)
    lines = r.stderr.strip().splitlines()
    assert len(lines) == 1, (lines, trail)
    line = lines[0]
    assert line != last, ("the step the line names led to the same line", line, trail)
    assert depth < MATRIX_STEPS, ("no pass after %d steps" % MATRIX_STEPS, trail + (line,))
    paths = 0
    for chosen, actions in m_alternatives(e, line):
        tries = [(actions, False)]
        if "record" in actions:
            tries.append(([a for a in actions if a != "record"], True))
        for acts, without_record in tries:
            counter[0] += 1
            n = env_copy(e, e.tmp.parent / ("m%d" % counter[0]))
            for a in acts:
                m_perform(n, a, chosen or intent, line)
            m_check_harm(n, person, line)
            paths += m_walk(n, person, counter, depth + 1, chosen or intent, line, without_record,
                            trail + ((line, acts),))
    return paths


@pytest.mark.parametrize("file,text,git,above", MATRIX, ids=["-".join(x) for x in MATRIX])
def test_following_every_line_leads_to_a_pass_without_harm(tmp_path, file, text, git, above):
    root = tmp_path / "m0"
    root.mkdir()
    e = Env(root)
    matrix_build(e, file, text, git, above)
    person = [{"edited": EDIT, "handmade": HAND}[file]] if file in ("edited", "handmade") else []
    assert m_walk(e, person, [0]) >= 1


# --- the faults the matrix's lines answer one by one ------------------------------------------------

def test_an_edited_file_in_the_index_only_is_not_offered_removing_the_text(e):
    # Its record entry stays, so with the text removed the next line would say to untrack the file:
    # the opposite of the choice to have the repository commit it.
    c = e.clone()
    t = e.text()
    assert e.run().returncode == 0
    (c / NAME).write_text(EDIT)
    e.git(c, "add", "-f", NAME)
    out = failed(e.run(), str(c), "move the file out of the clone to keep it, then untrack it (git rm --cached)")
    assert "remove the text" not in out and "if the repository is to commit" not in out, out
    t.unlink()
    out = failed(e.run(), str(c), "its text left", "git rm --cached")


def test_a_hand_made_file_in_the_index_only_is_offered_removing_the_text(e):
    c = e.clone()
    (c / NAME).write_text(HAND)
    e.git(c, "add", "-f", NAME)
    t = e.text()
    out = failed(e.run(), str(c), "if the repository is to commit this file, remove the text for this clone")
    t.unlink()
    assert e.run().returncode == 0
    assert (c / NAME).read_text() == HAND


def lines_that_remove_a_text(e):
    """One run over four clones whose lines name removing the text; returns their lines."""
    a = e.clone("a/committed")
    commit_own_file(e, a)
    e.text("a/committed")
    b = e.clone("b/index")
    (b / NAME).write_text(HAND)
    e.git(b, "add", "-f", NAME)
    (b / NAME).unlink()
    e.text("b/index")
    h = e.clone("h/hand")
    (h / NAME).write_text(HAND)
    e.text("h/hand")
    z = e.clone("z/chez")
    (z / ".chezmoiignore").write_text("")
    e.text("z/chez")
    r = e.run()
    assert r.returncode == 1
    return {c: [x for x in r.stderr.splitlines() if ": %s: " % c in x] for c in (a, b, h, z)}


def test_a_line_that_says_to_remove_a_text_names_the_private_layers_source_and_its_apply(e):
    for c, lines in lines_that_remove_a_text(e).items():
        assert len(lines) == 1, (c, lines)
        rel = c.relative_to(e.home)
        want = ("remove the text for this clone from the private layer's source (deployed as %s), "
                "then apply the private layer" % (e.texts / rel / NAME))
        assert want in lines[0], lines[0]
        assert "from the texts folder" not in lines[0], lines[0]


@pytest.mark.parametrize("text", ["present", "withdrawn"])
def test_the_tools_text_committed_in_head_is_told_to_commit_its_removal(e, text):
    c = e.clone()
    t = e.text()
    assert e.run().returncode == 0
    e.git(c, "add", "-f", NAME)
    e.git(c, "commit", "-q", "-m", "one")
    if text == "withdrawn":
        t.unlink()
    out = failed(e.run(), str(c), "HEAD holds the tool's private text",
                 "remove it from the index (git rm --cached) and commit that removal", "the history still holds")


def test_a_committed_file_gone_from_the_folder_is_not_told_to_edit_the_record(e):
    # Removing the text alone passes: the text's leaving releases the entry of a file HEAD holds as
    # the repository's own.
    c = e.clone()
    t = e.text()
    assert e.run().returncode == 0
    commit_own_file(e, c)
    (c / NAME).unlink()
    out = failed(e.run(), str(c), COMMITS)
    assert not RECORD_STEP_RE.search(out), out
    t.unlink()
    assert e.run().returncode == 0
    assert v2_entry(e)["released"] is True


def test_the_own_file_under_a_repository_above_is_told_to_untrack_and_delete_it(e):
    c = e.clone("w/outer/repo")
    t = e.text("w/outer/repo")
    assert e.run().returncode == 0
    t.unlink()
    import shutil
    shutil.rmtree(c / ".git")
    outer = e.home / "w" / "outer"
    e.git(outer, "init", "-q")
    e.git(outer, "add", "-f", "repo/" + NAME)
    failed(e.run(), str(c), ABOVE, "if one does, remove it from that repository's index (git rm --cached)",
           "and delete the file;")
    e.git(outer, "rm", "-q", "--cached", "repo/" + NAME)
    (c / NAME).unlink()
    assert e.run().returncode == 0


def test_a_git_failure_on_head_does_not_claim_head_holds_the_file(e):
    c = e.clone()
    (c / NAME).write_text(HAND)
    e.git(c, "add", "-f", NAME)
    e.git(c, "commit", "-q", "-m", "one")
    tree = git_out(e, c, "rev-parse", "HEAD^{tree}").strip()
    (c / ".git" / "objects" / tree[:2] / tree[2:]).unlink()
    e.text()
    out = failed(e.run(), str(c), "Git could not say whether HEAD holds it; treat it as the repository's own")
    assert "(HEAD holds it)" not in out, out
    assert (c / NAME).read_text() == HAND



# --- a file HEAD holds that is no text the tool wrote: the tool releases its entry -----------------

def record_keys(e):
    """The keys of record.json, the old form, which an older tool reads."""
    import json
    return set(json.loads((e.state / "record.json").read_text())["files"])


def test_a_file_head_holds_has_its_entry_released_and_the_run_fails_until_the_text_is_removed(e):
    c = e.clone()
    t = e.text()
    assert e.run().returncode == 0
    commit_own_file(e, c)
    out = failed(e.run(), str(c), COMMITS, RELEASED_LINE,
                 "remove the text for this clone from the private layer's source")
    assert len(out.splitlines()) == 1 and not RECORD_STEP_RE.search(out), out
    # The tool wrote this path, so the line of the run that releases it warns that HEAD may hold its text.
    assert "the tool wrote this path before, so HEAD may hold some or all of its private text" in out, out
    assert "w/repo/" + NAME in record_keys(e)
    assert v2_entry(e) == {"hashes": [sha(TOOL_TEXT)], "released": True}
    # A later run releases nothing, so its line does not say so: the entry stays released.
    for n in range(2):
        out = failed(e.run(), str(c), COMMITS, STAYS_RELEASED)
        assert RELEASED_LINE not in out and "the tool wrote this path before" not in out, (n, out)
        assert v2_entry(e)["released"] is True, (n, record_v2(e))
    assert (c / NAME).read_text() == EDIT
    t.unlink()
    r = e.run()
    assert r.returncode == 0, r.stderr
    assert (c / NAME).read_text() == EDIT
    assert git_out(e, c, "status", "--porcelain", "--", NAME) == ""


@pytest.mark.parametrize("text", ["present", "withdrawn"])
def test_a_file_in_the_index_only_keeps_its_entry(e, text):
    c = e.clone()
    t = e.text()
    assert e.run().returncode == 0
    (c / NAME).write_text(EDIT)
    e.git(c, "add", "-f", NAME)
    if text == "withdrawn":
        t.unlink()
    failed(e.run(), str(c), "Git tracks")
    assert "w/repo/" + NAME in record_keys(e)


def test_an_edited_file_head_held_then_untracked_and_ignored_again_is_never_overwritten(e):
    # The tool's own unchanged text, untracked again, is still the tool's: the test below that the
    # advised steps reach a pass rewrites it.
    c = e.clone()
    e.text()
    assert e.run().returncode == 0
    (c / NAME).write_text(EDIT)
    before = (c / NAME).read_bytes()
    e.git(c, "add", "-f", NAME)
    e.git(c, "commit", "-q", "-m", "one")
    failed(e.run(), str(c), "Git tracks")
    e.git(c, "rm", "-q", "--cached", NAME)
    e.git(c, "commit", "-q", "-m", "two")
    e.text(body="a new rule\n")
    out = failed(e.run(), str(c), "the repository's own file")
    assert "edited since" not in out, out
    assert (c / NAME).read_bytes() == before



# --- the tool's own unchanged text that HEAD holds stays the tool's ---------------------------------
#
# A text the tool wrote, unchanged, is still its own when a force-add commits it, so its record entry
# stays: the warning repeats on every run while HEAD holds it, and once the removal is committed the
# tool removes or rewrites its file as before.

HEAD_WARNING = "HEAD holds the tool's private text"
HEAD_STEP = "remove it from the index (git rm --cached) and commit that removal"


def commit_tools_text(e):
    """The tool writes its text, and a force-add commits it. Returns (clone, text)."""
    c = e.clone()
    t = e.text()
    assert e.run().returncode == 0
    e.git(c, "add", "-f", NAME)
    e.git(c, "commit", "-q", "-m", "one")
    return c, t


def test_a_withdrawn_text_whose_file_head_held_is_removed_once_the_advised_steps_are_taken(e):
    c, t = commit_tools_text(e)
    t.unlink()
    out = failed(e.run(), str(c), "its text left", HEAD_WARNING, HEAD_STEP)
    assert len(out.splitlines()) == 1, out
    assert (c / NAME).read_text() == "rule one\n"
    e.git(c, "rm", "-q", "--cached", NAME)
    e.git(c, "commit", "-q", "-m", "remove the private text")
    r = e.run()
    assert r.returncode == 0, r.stderr
    # The withdrawn private text no longer stands in the clone's folder, where it would still load.
    assert not (c / NAME).exists(), "the withdrawn private text still stands in the clone"
    assert "removed %s (its text left)" % NAME in r.stdout, r.stdout
    assert git_out(e, c, "ls-tree", "--name-only", "HEAD", "--", NAME) == ""
    assert "w/repo/" + NAME in record_keys(e)


@pytest.mark.parametrize("text", ["present", "withdrawn"])
def test_the_head_warning_repeats_on_every_run_while_head_holds_the_tools_text(e, text):
    c, t = commit_tools_text(e)
    if text == "withdrawn":
        t.unlink()
    for n in range(3):
        out = failed(e.run(), str(c), HEAD_WARNING, HEAD_STEP)
        assert len(out.splitlines()) == 1, (n, out)
        assert (c / NAME).read_text() == "rule one\n"
    assert "is its own" not in out and "forgets" not in out, out
    assert "w/repo/" + NAME in record_keys(e)


def test_the_steps_for_a_committed_tools_text_that_stays_reach_a_pass_with_no_false_line(e):
    c, t = commit_tools_text(e)
    out = failed(e.run(), str(c), HEAD_WARNING, HEAD_STEP)
    e.git(c, "rm", "-q", "--cached", NAME)
    e.git(c, "commit", "-q", "-m", "remove the private text")
    r = e.run()
    assert r.returncode == 0, r.stderr
    assert r.stderr == "", r.stderr
    assert (c / NAME).read_text() == "rule one\n"
    assert git_out(e, c, "ls-tree", "--name-only", "HEAD", "--", NAME) == ""
    # The file is still the tool's own: a changed text is written over it.
    e.text(body="a new rule\n")
    r = e.run()
    assert r.returncode == 0, r.stderr
    assert (c / NAME).read_text() == "a new rule\n"
    # The only step offered: removing the text would meet the same warning again.
    assert "if the repository is to commit" not in out and "remove the text" not in out, out


@pytest.mark.parametrize("file", ["own", "edited"])
@pytest.mark.parametrize("text", ["present", "withdrawn"])
def test_where_git_cannot_say_whether_head_holds_the_file_the_entry_stays(e, file, text):
    c = e.clone()
    t = e.text()
    assert e.run().returncode == 0
    if file == "edited":
        (c / NAME).write_text(EDIT)
    e.git(c, "add", "-f", NAME)
    e.git(c, "commit", "-q", "-m", "one")
    tree = git_out(e, c, "rev-parse", "HEAD^{tree}").strip()
    (c / ".git" / "objects" / tree[:2] / tree[2:]).unlink()
    if text == "withdrawn":
        t.unlink()
    out = failed(e.run(), str(c), "Git could not say")
    assert "forget" not in out, out
    assert "w/repo/" + NAME in record_keys(e)
    assert v2_entry(e)["released"] is False, record_v2(e)
    assert (c / NAME).read_text() == (EDIT if file == "edited" else "rule one\n")


@pytest.mark.parametrize("text", ["present", "withdrawn"])
def test_where_git_cannot_read_heads_blob_an_edited_file_keeps_its_entry(e, text):
    # HEAD's tree names the file, but its blob is gone: Git cannot say whether it is the tool's text.
    c = e.clone()
    t = e.text()
    assert e.run().returncode == 0
    (c / NAME).write_text(EDIT)
    e.git(c, "add", "-f", NAME)
    e.git(c, "commit", "-q", "-m", "one")
    blob = git_out(e, c, "rev-parse", "HEAD:" + NAME).strip()
    (c / ".git" / "objects" / blob[:2] / blob[2:]).unlink()
    if text == "withdrawn":
        t.unlink()
    out = failed(e.run(), str(c), "Git could not say")
    assert "forget" not in out, out
    assert "w/repo/" + NAME in record_keys(e)
    assert v2_entry(e)["released"] is False, record_v2(e)
    assert (c / NAME).read_text() == EDIT


# --- HEAD's blob or the working-tree file: either one that is the tool's text keeps the entry -------
#
# The tool releases a committed file's entry only where neither HEAD's blob, the index nor the file in
# the folder is a text the tool wrote. While HEAD holds that text, every run warns, whatever the folder or the
# index holds, until a commit takes the text out of HEAD.

STAGED_WARNING = "HEAD still holds the tool's private text"
STAGED_STEP = "commit the removal staged in the index"


@pytest.mark.parametrize("text", ["present", "withdrawn"])
def test_an_edit_undone_before_the_removal_is_committed_leaves_the_file_the_tools(e, text):
    # Write, force-add, commit, edit, undo the edit, git rm --cached, commit: a run after each step.
    c, t = commit_tools_text(e)
    if text == "withdrawn":
        t.unlink()
    failed(e.run(), str(c), HEAD_WARNING, HEAD_STEP)
    (c / NAME).write_text(EDIT)
    out = failed(e.run(), str(c), HEAD_WARNING, HEAD_STEP, "edited since")
    assert "forget" not in out and "is its own" not in out, out
    assert "w/repo/" + NAME in record_keys(e)
    (c / NAME).write_text(TOOL_TEXT)
    failed(e.run(), str(c), HEAD_WARNING, HEAD_STEP)
    e.git(c, "rm", "-q", "--cached", NAME)
    failed(e.run(), str(c), STAGED_WARNING, STAGED_STEP)
    e.git(c, "commit", "-q", "-m", "remove the private text")
    r = e.run()
    assert r.returncode == 0, r.stderr
    assert r.stderr == "", r.stderr
    assert "edited" not in r.stdout, r.stdout
    if text == "withdrawn":
        assert not (c / NAME).exists(), "the withdrawn private text still stands in the clone"
        assert "removed %s (its text left)" % NAME in r.stdout, r.stdout
        assert "w/repo/" + NAME in record_keys(e)
    else:
        assert (c / NAME).read_text() == TOOL_TEXT
        assert "w/repo/" + NAME in record_keys(e)


@pytest.mark.parametrize("text", ["present", "withdrawn"])
@pytest.mark.parametrize("case", ["deleted", "edited"])
def test_the_head_warning_repeats_while_head_holds_the_tools_text_whatever_the_folder_holds(e, case, text):
    c, t = commit_tools_text(e)
    if case == "deleted":
        (c / NAME).unlink()
    else:
        (c / NAME).write_text(EDIT)
    if text == "withdrawn":
        t.unlink()
    for n in range(3):
        out = failed(e.run(), str(c), HEAD_WARNING, HEAD_STEP)
        assert len(out.splitlines()) == 1, (n, out)
        assert "forget" not in out and "is its own" not in out, (n, out)
        assert "w/repo/" + NAME in record_keys(e), n
        if case == "deleted":
            assert not (c / NAME).exists(), n
        else:
            assert (c / NAME).read_text() == EDIT, n
            assert "move the file out of the clone" in out, out
    # The steps the line names: keep the edits outside the clone, untrack the file, commit that.
    kept = e.tmp / "kept"
    if case == "edited":
        kept.mkdir()
        (c / NAME).rename(kept / NAME)
    e.git(c, "rm", "-q", "--cached", NAME)
    e.git(c, "commit", "-q", "-m", "remove the private text")
    r = e.run()
    assert r.returncode == 0, r.stderr
    assert git_out(e, c, "ls-tree", "--name-only", "HEAD", "--", NAME) == ""
    if case == "edited":
        assert (kept / NAME).read_text() == EDIT
    if text == "withdrawn":
        assert not (c / NAME).exists()
        assert "w/repo/" + NAME in record_keys(e)
    else:
        assert (c / NAME).read_text() == TOOL_TEXT


@pytest.mark.parametrize("text", ["present", "withdrawn"])
@pytest.mark.parametrize("file", ["own", "edited", "deleted"])
def test_a_removal_staged_and_not_committed_still_warns_that_head_holds_the_text(e, file, text):
    c, t = commit_tools_text(e)
    e.git(c, "rm", "-q", "--cached", NAME)
    if file == "deleted":
        (c / NAME).unlink()
    if file == "edited":
        (c / NAME).write_text(EDIT)
    if text == "withdrawn":
        t.unlink()
    for n in range(2):
        out = failed(e.run(), str(c), STAGED_WARNING, STAGED_STEP)
        assert len(out.splitlines()) == 1, (n, out)
        assert "w/repo/" + NAME in record_keys(e), n
        assert (c / NAME).exists() == (file != "deleted"), n
        if file != "deleted":
            assert (c / NAME).read_text() == (EDIT if file == "edited" else TOOL_TEXT), n
    e.git(c, "commit", "-q", "-m", "remove the private text")
    r = e.run()
    if file == "edited":
        failed(r, str(c), GONE_FOREIGN if text == "withdrawn" else FOREIGN)
        assert (c / NAME).read_text() == EDIT
        return
    assert r.returncode == 0, r.stderr
    if text == "withdrawn":
        assert not (c / NAME).exists()
        assert "w/repo/" + NAME in record_keys(e)
    else:
        assert (c / NAME).read_text() == TOOL_TEXT


# --- release, never forget ---------------------------------------------------------------------------
#
# Where HEAD holds the path and neither HEAD's blob, the index nor the file is a text the tool wrote,
# the tool releases the record entry: it keeps it, with every hash it ever wrote there, and treats the
# file as the repository's own. The entry turns active again once the file, the index or HEAD holds any
# of those texts, or the tool's current text.

REL = "w/repo/" + NAME
RELEASED_LINE = "the tool releases its record entry"
# The same line on a later run, where the entry was released before it.
STAYS_RELEASED = "the tool's record entry stays released"


def record_v2(e):
    import json
    p = e.state / "record.v2.json"
    return json.loads(p.read_text()) if p.exists() else {"files": {}}


def v2_entry(e, rel=REL):
    return record_v2(e)["files"].get(rel)


def released_after_an_edit_commit(e):
    """Write, force-add, commit, edit, commit the edit, run: the entry is released. Returns (clone, text)."""
    c, t = commit_tools_text(e)
    (c / NAME).write_text(EDIT)
    e.git(c, "commit", "-q", "-am", "edit")
    out = failed(e.run(), str(c), COMMITS, RELEASED_LINE)
    assert "forget" not in out, out
    assert v2_entry(e) == {"hashes": [sha(TOOL_TEXT)], "released": True}, record_v2(e)
    return c, t


@pytest.mark.parametrize("text", ["present", "withdrawn"])
def test_a_released_entry_turns_active_when_the_tools_text_is_restored_and_untracked(e, text):
    c, t = released_after_an_edit_commit(e)
    (c / NAME).write_text(TOOL_TEXT)
    e.git(c, "rm", "-q", "--cached", NAME)
    e.git(c, "commit", "-q", "-m", "untrack")
    if text == "withdrawn":
        t.unlink()
    r = e.run()
    assert r.returncode == 0, r.stderr
    assert "edited" not in r.stdout + r.stderr, (r.stdout, r.stderr)
    if text == "withdrawn":
        # As main's tool does: the withdrawn private text is removed.
        assert not (c / NAME).exists(), "the withdrawn private text still stands in the clone"
        assert "removed %s (its text left)" % NAME in r.stdout, r.stdout
        assert v2_entry(e)["released"] is False
    else:
        assert (c / NAME).read_text() == TOOL_TEXT
        assert v2_entry(e)["released"] is False


@pytest.mark.parametrize("text", ["present", "withdrawn"])
def test_a_revert_of_the_edit_commit_warns_that_head_holds_the_tools_text(e, text):
    c, t = released_after_an_edit_commit(e)
    e.git(c, "revert", "--no-edit", "HEAD")
    assert git_out(e, c, "show", "HEAD:" + NAME) == TOOL_TEXT
    if text == "withdrawn":
        t.unlink()
    failed(e.run(), str(c), HEAD_WARNING, HEAD_STEP)
    assert v2_entry(e)["released"] is False


def test_a_revert_to_an_older_text_of_the_tools_turns_the_entry_active(e):
    c = e.clone()
    e.text(body="text one\n")
    assert e.run().returncode == 0
    e.git(c, "add", "-f", NAME)
    e.git(c, "commit", "-q", "-m", "v1")
    v1 = git_out(e, c, "rev-parse", "HEAD").strip()
    e.git(c, "rm", "-q", "--cached", NAME)
    e.git(c, "commit", "-q", "-m", "untrack")
    e.text(body="text two\n")
    r = e.run()
    assert r.returncode == 0, r.stderr
    assert (c / NAME).read_text() == "text two\n"
    e.git(c, "add", "-f", NAME)
    e.git(c, "commit", "-q", "-m", "v2")
    (c / NAME).write_text(EDIT)
    e.git(c, "commit", "-q", "-am", "edit")
    failed(e.run(), str(c), COMMITS, RELEASED_LINE)
    assert v2_entry(e) == {"hashes": [sha("text one\n"), sha("text two\n")], "released": True}, record_v2(e)
    e.git(c, "checkout", "-q", v1, "--", NAME)
    e.git(c, "commit", "-q", "-m", "back to the first text")
    out = failed(e.run(), str(c), HEAD_WARNING)
    assert "edited" not in out, out
    assert v2_entry(e)["released"] is False


def test_a_released_file_untracked_and_ignored_again_is_not_called_edited_and_never_overwritten(e):
    c, t = released_after_an_edit_commit(e)
    e.git(c, "rm", "-q", "--cached", NAME)
    e.git(c, "commit", "-q", "-m", "untrack")
    out = failed(e.run(), str(c), "the repository's own file")
    assert "edited" not in out, out
    assert (c / NAME).read_text() == EDIT
    assert v2_entry(e)["released"] is True
    # Its step, moving the file out, lets the next run write the text and the entry turn active.
    (c / NAME).rename(e.tmp / "kept")
    r = e.run()
    assert r.returncode == 0, r.stderr
    assert (c / NAME).read_text() == TOOL_TEXT
    assert v2_entry(e)["released"] is False


def test_a_released_entry_whose_text_left_passes_with_no_line_and_stays(e):
    c, t = released_after_an_edit_commit(e)
    t.unlink()
    for n in range(2):
        r = e.run()
        assert (r.returncode, r.stderr) == (0, ""), (n, r.stderr)
        assert "edited" not in r.stdout, r.stdout
        assert v2_entry(e)["released"] is True, n
    assert (c / NAME).read_text() == EDIT


def test_the_index_holding_the_tools_text_over_the_repositorys_own_file_keeps_the_entry(e):
    c = e.clone()
    e.text()
    assert e.run().returncode == 0
    commit_own_file(e, c)                        # HEAD and the folder hold the repository's own file
    (c / NAME).write_text(TOOL_TEXT)
    e.git(c, "add", "-f", NAME)                  # the index holds the tool's text
    (c / NAME).write_text(EDIT)
    failed(e.run(), str(c), "the index holds the tool's private text", "git restore --staged -- %s" % NAME)
    assert v2_entry(e)["released"] is False
    e.git(c, "restore", "--staged", "--", NAME)
    failed(e.run(), str(c), COMMITS, RELEASED_LINE)
    assert v2_entry(e)["released"] is True


# Each route by which a released entry turns active again, each where only that route holds the
# tool's text, for every caller of `reactivates` and both routes that look at the file alone. Where
# the text stays (`sync_text`): the file, the index, HEAD's blob. Where the text left and the file
# stands (`sync_gone`): the file, the index, HEAD's blob; where its `.git` is gone, and where a link
# is on the way, the file alone. Where the text left and the file is gone (`gone_file`): the index,
# HEAD's blob untracked, HEAD's blob tracked. A route that went unchecked would leave the tool's
# private text in Git, or in the folder where it still loads, with no line.

@pytest.mark.parametrize("text", ["present", "withdrawn"])
def test_a_released_entry_turns_active_where_only_the_index_holds_the_tools_text(e, text):
    c, t = released_after_an_edit_commit(e)
    (c / NAME).write_text(TOOL_TEXT)
    e.git(c, "add", "-f", NAME)                  # the index holds the tool's text
    (c / NAME).write_text("a later edit\n")      # the folder and HEAD hold edits
    if text == "withdrawn":
        t.unlink()
    out = failed(e.run(), str(c), "the index holds the tool's private text", "git restore --staged -- %s" % NAME)
    assert len(out.splitlines()) == 1, out
    assert (c / NAME).read_text() == "a later edit\n"
    assert v2_entry(e)["released"] is False, record_v2(e)


@pytest.mark.parametrize("text", ["present", "withdrawn"])
def test_a_released_entry_turns_active_where_only_heads_blob_holds_the_tools_text(e, text):
    c, t = released_after_an_edit_commit(e)
    e.git(c, "revert", "--no-edit", "HEAD")      # HEAD holds the tool's text again
    e.git(c, "rm", "-q", "--cached", NAME)       # the index does not
    (c / NAME).unlink()                          # nor the folder
    if text == "withdrawn":
        t.unlink()
    out = failed(e.run(), str(c), STAGED_WARNING, STAGED_STEP)
    assert len(out.splitlines()) == 1, out
    assert not (c / NAME).exists(), "the tool wrote its text while HEAD held it"
    assert v2_entry(e)["released"] is False, record_v2(e)


def test_a_released_entry_whose_file_is_gone_is_caught_when_head_holds_the_tools_text_again(e):
    c, t = released_after_an_edit_commit(e)
    t.unlink()
    (c / NAME).unlink()
    r = e.run()                                  # nothing holds the tool's text: no line
    assert (r.returncode, r.stderr) == (0, ""), r.stderr
    assert v2_entry(e)["released"] is True, record_v2(e)
    e.git(c, "revert", "--no-edit", "HEAD")      # HEAD holds the tool's text again
    (c / NAME).write_text("a later edit\n")
    e.git(c, "add", "-f", NAME)                  # the index does not
    (c / NAME).unlink()                          # nor the folder
    assert git_out(e, c, "show", ":" + NAME) == "a later edit\n"
    out = failed(e.run(), str(c), "its text left", HEAD_WARNING, "the file is gone from the folder")
    assert len(out.splitlines()) == 1, out
    assert v2_entry(e)["released"] is False, record_v2(e)


def test_a_released_entry_whose_file_is_gone_is_caught_where_only_the_index_holds_the_tools_text(e):
    # `gone_file`'s index route: the file is gone, HEAD holds an edit, the index the tool's text.
    c, t = released_after_an_edit_commit(e)
    t.unlink()
    (c / NAME).write_text(TOOL_TEXT)
    e.git(c, "add", "-f", NAME)                  # the index holds the tool's text
    (c / NAME).unlink()                          # the folder does not, nor HEAD
    assert git_out(e, c, "show", "HEAD:" + NAME) == EDIT
    out = failed(e.run(), str(c), "its text left", "the index holds the tool's private text",
                 "unstage it (git restore --staged -- %s)" % NAME)
    assert len(out.splitlines()) == 1, out
    assert git_out(e, c, "show", ":" + NAME) == TOOL_TEXT
    assert v2_entry(e)["released"] is False, record_v2(e)


def test_a_released_entry_whose_text_left_is_caught_where_only_heads_blob_holds_the_tools_text(e):
    # `sync_gone`'s HEAD route: the file stands, edited, the index holds the edit, HEAD the tool's text.
    c, t = released_after_an_edit_commit(e)
    e.git(c, "revert", "--no-edit", "HEAD")      # HEAD holds the tool's text again
    (c / NAME).write_text("a later edit\n")
    e.git(c, "add", "-f", NAME)                  # the index and the folder hold an edit
    t.unlink()
    out = failed(e.run(), str(c), "its text left", HEAD_WARNING, "the file was edited since")
    assert len(out.splitlines()) == 1, out
    assert (c / NAME).read_text() == "a later edit\n"
    assert v2_entry(e)["released"] is False, record_v2(e)


def test_a_released_entry_whose_git_entry_is_gone_has_the_tools_file_removed(e):
    # `sync_gone` with no `.git`: the file alone turns the entry active, and the withdrawn text goes.
    import shutil
    c, t = released_after_an_edit_commit(e)
    (c / NAME).write_text(TOOL_TEXT)             # the folder holds the tool's text again
    shutil.rmtree(c / ".git")
    t.unlink()
    r = e.run()
    assert r.returncode == 0, (r.stdout, r.stderr)
    assert not (c / NAME).exists(), "the withdrawn private text still stands in the folder"
    assert "%s: removed %s (its text left)" % (c, NAME) in r.stdout, r.stdout
    assert v2_entry(e)["released"] is False, record_v2(e)


def test_a_released_entry_below_a_link_is_caught_where_the_file_holds_the_tools_text(e):
    # `sync_gone` with a link on the way: no Git runs, so the file alone does not turn the entry active;
    # the line is main's (delete the file by hand); the tool removes nothing through a link.
    c, t = released_after_an_edit_commit(e)
    (c / NAME).write_text(TOOL_TEXT)
    (e.home / "w").rename(e.home / "real")
    (e.home / "w").symlink_to(e.home / "real")   # w/repo now leads through a link
    t.unlink()
    out = failed(e.run(), str(c), "its text left", "is a link", "delete the file by hand")
    assert len(out.splitlines()) == 1, out
    assert (e.home / "real" / "repo" / NAME).read_text() == TOOL_TEXT
    assert v2_entry(e)["released"] is True, record_v2(e)


def test_a_file_moved_out_while_its_text_is_withdrawn_is_removed_when_moved_back(e, tmp_path):
    # The fourth case where the new tool removes a file the older tool leaves: the text is withdrawn,
    # the file moved out, a run, the file moved back, a run. The older tool dropped the entry at the
    # second step, so the file is foreign to it.
    old = main_tool(tmp_path)
    results = {}
    for name, tool in (("new", TOOL), ("old", old)):
        if name == "new":
            env = e
        else:
            (tmp_path / "old-env").mkdir()
            env = Env(tmp_path / "old-env")
        c = env.clone()
        env.text()
        assert run_with(env, tool).returncode == 0
        (env.texts / REL).unlink()
        (c / NAME).rename(env.tmp / "moved-out")
        r = run_with(env, tool)
        assert (r.returncode, r.stderr) == (0, ""), r.stderr
        (env.tmp / "moved-out").rename(c / NAME)
        r = run_with(env, tool)
        results[name] = (c, r, (c / NAME).exists())
    c, r, there = results["new"]
    assert r.returncode == 0, (r.stdout, r.stderr)
    assert not there
    assert "%s: removed %s (its text left)" % (c, NAME) in r.stdout, r.stdout
    assert results["old"][2], "the older tool removed the file too: the case is not a difference"


# --- fault 2: where Git cannot say, a gone file keeps its entry ----------------------------------------

@pytest.mark.parametrize("text", ["present", "withdrawn"])
@pytest.mark.parametrize("how", ["tree", "head"])
def test_a_gone_file_keeps_its_entry_where_git_cannot_say(e, text, how):
    c, t = commit_tools_text(e)
    (c / NAME).unlink()
    if how == "tree":
        tree = git_out(e, c, "rev-parse", "HEAD^{tree}").strip()
        (c / ".git" / "objects" / tree[:2] / tree[2:]).unlink()      # Git cannot say what HEAD holds
    else:
        (c / ".git" / "HEAD").write_text("garbage\n")                 # Git fails outright
    if text == "withdrawn":
        t.unlink()
    for n in range(2):
        out = failed(e.run(), str(c))
        assert REL in (e.state / "record.json").read_text(), (n, out)
        assert v2_entry(e)["released"] is False, (n, out)


# --- fault 3: an index-only path whose file is gone keeps its entry -------------------------------------

@pytest.mark.parametrize("text", ["present", "withdrawn"])
@pytest.mark.parametrize("index", ["tools", "edited"])
def test_an_index_only_path_whose_file_is_gone_keeps_its_entry(e, text, index):
    c = e.clone()
    t = e.text()
    assert e.run().returncode == 0
    if index == "edited":
        (c / NAME).write_text(EDIT)
    e.git(c, "add", "-f", NAME)
    (c / NAME).unlink()
    if text == "withdrawn":
        t.unlink()
    r = e.run()
    if text == "present":
        failed(r, str(c), "Git tracks")
    elif index == "tools":
        failed(r, str(c), "the index holds the tool's private text", "git rm --cached")
    assert REL in (e.state / "record.json").read_text(), r.stderr
    assert v2_entry(e) is not None, (r.stdout, r.stderr)


# --- fault 4: an edited file whose removal was staged ---------------------------------------------------

def test_the_staged_line_tells_an_edited_file_to_move_out_first(e):
    c, t = commit_tools_text(e)
    e.git(c, "rm", "-q", "--cached", NAME)
    (c / NAME).write_text(EDIT)
    failed(e.run(), str(c), STAGED_WARNING, "move the file out of the clone first")
    (c / NAME).rename(e.tmp / "kept")
    e.git(c, "commit", "-q", "-m", "untrack", "--", NAME)
    r = e.run()
    assert r.returncode == 0, r.stderr
    assert (e.tmp / "kept").read_text() == EDIT


# --- fault 5: the staged line's commit names the path, and the index holding the text elsewhere ---------

def test_the_staged_line_names_the_path_to_commit(e):
    c, t = commit_tools_text(e)
    e.git(c, "rm", "-q", "--cached", NAME)
    failed(e.run(), str(c), STAGED_WARNING, "(git commit -- %s)" % NAME)


@pytest.mark.parametrize("copy", ["mv", "current"])
def test_the_staged_line_names_another_path_where_the_index_holds_the_tools_text(e, copy):
    c, t = commit_tools_text(e)
    if copy == "mv":
        e.git(c, "mv", "-f", NAME, "notes.md")
    else:
        e.git(c, "rm", "-q", "--cached", NAME)
        e.text(body="a new rule\n")              # the current text, never written here, staged elsewhere
        (c / "notes.md").write_text("a new rule\n")
        e.git(c, "add", "notes.md")
    out = failed(e.run(), str(c), STAGED_WARNING, "notes.md", "git restore --staged -- notes.md")
    assert len(out.splitlines()) == 1, out


# --- fault 6: the tool watches only HEAD ----------------------------------------------------------------

@pytest.mark.parametrize("text", ["present", "withdrawn"])
def test_a_branch_switch_that_brings_the_tools_text_back(e, text):
    c = e.clone()
    (c / "base").write_text("x\n")
    e.git(c, "add", "base", ".gitignore")
    e.git(c, "commit", "-q", "-m", "base")
    first = git_out(e, c, "branch", "--show-current").strip()
    t = e.text()
    assert e.run().returncode == 0
    e.git(c, "checkout", "-q", "-b", "other")
    e.git(c, "add", "-f", NAME)
    e.git(c, "commit", "-q", "-m", "the tool's text on another branch")
    e.git(c, "checkout", "-q", first)            # Git deletes the tracked file from the folder
    if text == "withdrawn":
        t.unlink()
    r = e.run()                                  # HEAD does not hold the text: no line names the other branch
    assert (r.returncode, r.stderr) == (0, ""), r.stderr
    e.git(c, "checkout", "-q", "other")
    assert (c / NAME).read_text() == TOOL_TEXT
    r = e.run()
    # The entry is kept on the first branch, so the next run catches the text, whether it stays or left.
    failed(r, str(c), HEAD_WARNING)


# --- nit: a link in the file's place is not called edited ------------------------------------------------

def test_a_link_in_the_files_place_is_said_not_to_be_a_regular_file(e):
    c = e.clone()
    e.text()
    assert e.run().returncode == 0
    (c / NAME).unlink()
    (c / NAME).symlink_to(e.tmp / "elsewhere")
    out = failed(e.run(), str(c), "not a regular file")
    assert "edited" not in out, out


# --- the record's two forms ------------------------------------------------------------------------------

MAIN_REV = "0c3182f"


def main_tool(dst: Path) -> Path:
    """The tool as main's commit holds it, written into the test's temp dir."""
    if subprocess.run(["git", "-C", str(HERE), "cat-file", "-e", MAIN_REV + "^{commit}"],
                      capture_output=True).returncode != 0:
        pytest.fail("commit %s is missing from this checkout: the suite needs the full history (a shallow "
                    "checkout lacks it; git fetch --unshallow)" % MAIN_REV, pytrace=False)
    p = subprocess.run(["git", "-C", str(HERE), "show",
                        MAIN_REV + ":private_dot_local/bin/executable_local-context-sync"], capture_output=True)
    assert p.returncode == 0, p.stderr
    out = dst / "local-context-sync-main"
    out.write_bytes(p.stdout)
    return out


def run_with(e, tool):
    return subprocess.run([sys.executable, str(tool)], env=e.env(), capture_output=True, text=True,
                          stdin=subprocess.DEVNULL, timeout=60)


def test_the_tool_reads_the_record_main_writes_keeps_every_entry_and_releases_none(e):
    import json
    old = main_tool(e.tmp)
    e.clone("a/one")
    e.clone("b/two")
    e.text("a/one")
    e.text("b/two", body="other\n")
    r = run_with(e, old)
    assert r.returncode == 0, r.stderr
    doc = json.loads((e.state / "record.json").read_text())
    assert len(doc["files"]) == 2 and not (e.state / "record.v2.json").exists()
    r = e.run()
    assert (r.returncode, r.stdout, r.stderr) == (0, "", ""), (r.stdout, r.stderr)
    files = record_v2(e)["files"]
    assert set(files) == set(doc["files"]), files
    for rel, h in doc["files"].items():
        assert files[rel] == {"hashes": [h], "released": False, "older_wrote": True}, files   # migrated: flagged
    assert json.loads((e.state / "record.json").read_text())["files"] == doc["files"]


def compat_case(e, case, tool):
    """One sequence, every run made by `tool`. Returns the clone."""
    c = e.clone()
    e.text()
    if case == "released":
        assert run_with(e, tool).returncode == 0
        e.git(c, "add", "-f", NAME)
        e.git(c, "commit", "-q", "-m", "one")
        (c / NAME).write_text(EDIT)
        e.git(c, "commit", "-q", "-am", "edit")
        run_with(e, tool)
    elif case == "older":
        e.text(body="text one\n")
        assert run_with(e, tool).returncode == 0
        e.text(body="text two\n")
        assert run_with(e, tool).returncode == 0
    elif case == "index-gone":
        assert run_with(e, tool).returncode == 0
        e.git(c, "add", "-f", NAME)
        (c / NAME).unlink()
        run_with(e, tool)
        e.git(c, "rm", "-q", "--cached", NAME)
    else:
        assert run_with(e, tool).returncode == 0
    return c


def compat_outcome(e, tool, c):
    """`tool` run with the text as it stands, then with a changed text, then with the text withdrawn."""
    seen = []
    for step in ("as-is", "changed", "withdrawn"):
        if step == "changed":
            e.text(body="a third text\n")
        if step == "withdrawn":
            (e.texts / REL).unlink()
        r = run_with(e, tool)
        out = (r.stdout + r.stderr).replace(str(e.tmp), "T")
        seen.append((step, r.returncode, (c / NAME).read_text() if (c / NAME).is_file() else None, out))
    return seen


@pytest.mark.parametrize("case", ["plain", "older", "released", "index-gone"])
def test_mains_tool_given_the_new_record_leaves_the_new_form_alone_and_acts_as_on_its_own(tmp_path, case):
    old = main_tool(tmp_path)
    a_root, b_root = tmp_path / "a", tmp_path / "b"
    a_root.mkdir()
    b_root.mkdir()
    a, b = Env(a_root), Env(b_root)
    ca = compat_case(a, case, TOOL)              # the new tool keeps the record
    cb = compat_case(b, case, old)               # main's tool keeps it all along
    before = (a.state / "record.v2.json").read_text()
    entries = set(record_v2(a)["files"])
    assert compat_outcome(a, old, ca) == compat_outcome(b, old, cb)
    # Main's tool never reads or writes the new form; where it removes the file of a withdrawn text,
    # it drops the entry from record.json alone.
    assert (a.state / "record.v2.json").read_text() == before
    # The new tool, run after it, still has every entry it kept.
    r = run_with(a, TOOL)
    assert r.returncode == 0, (r.stdout, r.stderr)
    assert entries <= set(record_v2(a)["files"]), record_v2(a)


def test_an_entry_mains_tool_drops_from_record_json_stays_in_the_new_form_and_is_acted_on(e):
    old = main_tool(e.tmp)
    c = e.clone()
    (c / "base").write_text("x\n")
    e.git(c, "add", "base", ".gitignore")
    e.git(c, "commit", "-q", "-m", "base")
    first = git_out(e, c, "branch", "--show-current").strip()
    t = e.text()
    assert e.run().returncode == 0
    e.git(c, "checkout", "-q", "-b", "other")
    e.git(c, "add", "-f", NAME)
    e.git(c, "commit", "-q", "-m", "the tool's text on another branch")
    e.git(c, "checkout", "-q", first)            # Git deletes the tracked file from the folder
    assert not (c / NAME).exists()
    t.unlink()
    r = run_with(e, old)
    assert r.returncode == 0, r.stderr
    assert REL not in record_keys(e)             # main's tool drops the entry from record.json
    assert REL in record_v2(e)["files"]          # and leaves the new form as it was
    r = e.run()
    assert (r.returncode, r.stderr) == (0, ""), r.stderr
    assert v2_entry(e) == {"hashes": [sha(TOOL_TEXT)], "released": False,
                           "older_wrote": True}, record_v2(e)    # a dropped key differs from the mirror: flagged
    assert REL in record_keys(e)                 # the new tool writes the entry back
    e.git(c, "checkout", "-q", "other")
    out = failed(e.run(), str(c), "its text left", HEAD_WARNING)
    assert len(out.splitlines()) == 1, out
    assert (c / NAME).read_text() == TOOL_TEXT


def test_a_text_mains_tool_wrote_since_counts_as_the_newest_write(e):
    old = main_tool(e.tmp)
    c = e.clone()
    t = e.text(body="text one\n")
    assert e.run().returncode == 0
    e.text(body="text two\n")
    r = run_with(e, old)
    assert r.returncode == 0, r.stderr
    assert (c / NAME).read_text() == "text two\n"
    t.unlink()
    r = e.run()
    assert r.returncode == 0, (r.stdout, r.stderr)
    assert "edited" not in r.stdout + r.stderr, (r.stdout, r.stderr)
    assert not (c / NAME).exists(), "the withdrawn private text still stands in the clone"
    assert "removed %s (its text left)" % NAME in r.stdout, r.stdout
    assert v2_entry(e) == {"hashes": [sha("text one\n"), sha("text two\n")], "released": False,
                           "older_wrote": True}, record_v2(e)


# --- an entry an older tool wrote to since is flagged, and its release line is the sharper one -------------
#
# The older tool keeps one hash per path, so every write of it before its last is lost to this tool. The
# tool cannot know whether HEAD's file is such a lost text or the user's own, so the line says "may" and
# names the condition for untracking.

WROTE_PLAIN = "the tool wrote this path before, so HEAD may hold some or all of its private text"
FLAGGED_LINE = ("the record flags this path (an older tool, which keeps one hash per path, may have written there), "
                "so HEAD may hold a text of the tool's that the record lost; compare HEAD's file with the "
                "history of the private layer's text for this clone")


def test_a_text_lost_to_an_older_tool_and_held_by_head_gets_the_flagged_line(e):
    # The new tool writes A, the older tool B and then C, and HEAD holds B.
    old = main_tool(e.tmp)
    c = e.clone()
    (c / "base").write_text("x\n")
    e.git(c, "add", "base", ".gitignore")
    e.git(c, "commit", "-q", "-m", "base")
    first = git_out(e, c, "branch", "--show-current").strip()
    e.text(body="text A\n")
    assert e.run().returncode == 0
    e.text(body="text B\n")
    assert run_with(e, old).returncode == 0
    e.git(c, "checkout", "-q", "-b", "other")
    e.git(c, "add", "-f", NAME)
    e.git(c, "commit", "-q", "-m", "B")
    e.git(c, "checkout", "-q", first)
    e.text(body="text C\n")
    assert run_with(e, old).returncode == 0
    assert (c / NAME).read_text() == "text C\n"
    e.git(c, "checkout", "-q", "other")
    assert git_out(e, c, "show", "HEAD:" + NAME) == "text B\n"
    out = failed(e.run(), str(c), COMMITS, RELEASED_LINE, FLAGGED_LINE)
    assert WROTE_PLAIN not in out, out
    assert v2_entry(e) == {"hashes": [sha("text A\n"), sha("text C\n")], "released": True, "older_wrote": True}, record_v2(e)


def test_a_file_the_user_committed_over_an_older_tools_text_gets_the_same_flagged_line(e):
    # The older tool writes C; the user then commits a file of their own at the path. The line is
    # as true here: it says HEAD "may" hold a lost text, and untracks only if HEAD's file is not the user's.
    old = main_tool(e.tmp)
    c = e.clone()
    e.text(body="text C\n")
    assert run_with(e, old).returncode == 0
    commit_own_file(e, c)
    out = failed(e.run(), str(c), COMMITS, RELEASED_LINE, FLAGGED_LINE)
    assert WROTE_PLAIN not in out, out
    assert "older_wrote" in str(v2_entry(e)), record_v2(e)
    assert (c / NAME).read_text() == EDIT


def test_an_entry_only_this_tool_wrote_keeps_the_plain_line_and_no_flag(e):
    c = e.clone()
    e.text(body="text A\n")
    assert e.run().returncode == 0
    e.text(body="text C\n")
    assert e.run().returncode == 0
    commit_own_file(e, c)
    out = failed(e.run(), str(c), COMMITS, RELEASED_LINE, WROTE_PLAIN)
    assert "older tool" not in out, out
    assert v2_entry(e) == {"hashes": [sha("text A\n"), sha("text C\n")], "released": True}, record_v2(e)


# --- an entry is never removed ---------------------------------------------------------------------------
#
# The tool watches HEAD and the folder at each run; an entry is never removed. A clone folder that is
# missing for a run (deleted, then cloned again at the same path) keeps its entry, so a HEAD that brings
# the tool's text back is caught.

@pytest.mark.parametrize("text", ["present", "withdrawn"])
def test_a_clone_folder_missing_for_a_run_keeps_its_entry_and_head_is_caught_on_return(e, text):
    import shutil
    c, t = commit_tools_text(e)                  # HEAD holds the tool's text from here on
    aside = e.tmp / "aside"
    shutil.move(str(c), str(aside))              # the clone folder is gone
    if text == "withdrawn":
        t.unlink()
    r = e.run()
    assert (r.returncode, r.stderr) == (0, ""), r.stderr
    assert REL in record_keys(e), record_v2(e)
    shutil.move(str(aside), str(c))              # cloned again at the same path
    failed(e.run(), str(c), HEAD_WARNING)
    assert v2_entry(e) == {"hashes": [sha(TOOL_TEXT)], "released": False}, record_v2(e)


# --- the HEAD note only where HEAD's blob is the tool's ---------------------------------------------------

REPO_OWN = "the repository's own file\n"
# The step of the line where the folder holds the tool's unchanged text over the repository's own file.
RESTORE_STEP = ("restore the repository's file (git restore -- %s; the restore discards only the tool's "
                "unchanged text), then run again" % NAME)


@pytest.mark.parametrize("text", ["present", "withdrawn"])
def test_the_tools_text_over_the_repositorys_own_file_in_head_is_not_called_head_held(e, text):
    c = e.clone()
    t = e.text()
    assert e.run().returncode == 0
    (c / NAME).write_text(REPO_OWN)
    e.git(c, "add", "-f", NAME)
    e.git(c, "commit", "-q", "-m", "the repository's own file")
    (c / NAME).write_text(TOOL_TEXT)             # the folder holds the tool's text, HEAD and the index do not
    if text == "withdrawn":
        t.unlink()
    out = failed(e.run(), str(c), RESTORE_STEP)
    assert HEAD_WARNING not in out, out
    assert (c / NAME).read_text() == TOOL_TEXT
    assert v2_entry(e)["released"] is False, record_v2(e)
    e.git(c, "restore", "--", NAME)              # the step the line names
    r = e.run()
    if text == "present":
        failed(r, str(c), RELEASED_LINE)
    else:
        assert r.returncode == 0, r.stderr
        assert "released the record entry" in r.stdout, r.stdout
    assert (c / NAME).read_text() == REPO_OWN
    assert v2_entry(e)["released"] is True, record_v2(e)


@pytest.mark.parametrize("text", ["present", "withdrawn"])
def test_where_git_cannot_read_heads_blob_under_the_tools_own_file_no_line_says_what_head_holds(e, text):
    # The folder and the index hold the tool's text; HEAD's tree names the file, but its blob is gone.
    # Git cannot say whether HEAD holds the tool's text, so the line may claim neither that it does nor
    # that HEAD holds the repository's own file.
    c = e.clone()
    t = e.text()
    assert e.run().returncode == 0
    (c / NAME).write_text(REPO_OWN)
    e.git(c, "add", "-f", NAME)
    e.git(c, "commit", "-q", "-m", "a file of unknown text")
    blob = git_out(e, c, "rev-parse", "HEAD:" + NAME).strip()
    (c / NAME).write_text(TOOL_TEXT)
    e.git(c, "add", "-f", NAME)
    (c / ".git" / "objects" / blob[:2] / blob[2:]).unlink()
    if text == "withdrawn":
        t.unlink()
    out = failed(e.run(), str(c), "commit that removal if HEAD holds it (Git could not say)")
    for claim in ("repository's own file in HEAD", HEAD_WARNING, "HEAD still holds", "(HEAD holds it)"):
        assert claim not in out, (claim, out)
    assert (c / NAME).read_text() == TOOL_TEXT
    assert v2_entry(e)["released"] is False, record_v2(e)


# --- fix 7: below a link, a released entry is not turned active by the file alone ---------------------

@pytest.mark.parametrize("file_is", ["the-repositorys-own", "the-tools-own"])
def test_a_released_entry_below_a_link_gets_mains_line_and_stays_released(e, file_is):
    # Main exits 1 and says to delete the file by hand, whatever the file holds. No Git runs through
    # a link, so nothing but the file would turn the entry active again; the file alone does not.
    c = e.clone("real/repo")
    t = e.text("real/repo")
    assert e.run().returncode == 0
    commit_own_file(e, c)                        # the repository commits its own file over the tool's
    failed(e.run(), str(c), RELEASED_LINE)
    t.unlink()
    assert e.run().returncode == 0               # the entry is released from here on
    assert v2_entry(e, "real/repo/" + NAME)["released"] is True
    if file_is == "the-tools-own":
        (c / NAME).write_text(TOOL_TEXT)         # HEAD holds the repository's file; the folder holds the tool's text
    rename_in_record(e, "real/repo", "w/repo")
    (e.home / "w").symlink_to(e.home / "real")
    out = failed(e.run(), str(e.home / "w" / "repo"), "is a link; left alone; delete the file by hand, then run again")
    assert len(out.splitlines()) == 1, out
    assert v2_entry(e)["released"] is True, record_v2(e)


def test_a_released_entry_with_no_git_entry_and_one_above_gets_the_above_line_and_stays_released(e):
    # The clone's own `.git` is gone, a `.git` entry stands above, and the file is the repository's
    # own: main's line (a repository above may track the file) is printed, not skipped.
    import shutil
    rel = "w/outer/repo/" + NAME
    c = e.clone("w/outer/repo")
    t = e.text("w/outer/repo")
    assert e.run().returncode == 0
    commit_own_file(e, c)
    failed(e.run(), str(c), RELEASED_LINE)
    t.unlink()
    assert e.run().returncode == 0
    assert v2_entry(e, rel)["released"] is True
    shutil.rmtree(c / ".git")
    (e.home / "w" / "outer" / ".git").write_text("gitdir: /nowhere\n")
    out = failed(e.run(), str(c), "a .git entry stands above this folder")
    assert len(out.splitlines()) == 1, out
    assert (c / NAME).read_text() == EDIT
    assert v2_entry(e, rel)["released"] is True, record_v2(e)

# --- fix 10: no printed line tells the user to untrack, move or delete the file -----------------------------
#
# A flagged entry's release line (at all three release sites) says HEAD may hold a lost text and to compare
# it with the private layer's own text. It gives no step on the file: a colleague's committed file at the
# path passes any condition the tool could name, so a step that untracks it would delete the colleague's file.

COLLEAGUE = "TEAM RULES\n"
STAYS = "the file stays where it is and keeps loading, and the history keeps any text HEAD holds"
STAYS_GONE = "HEAD's file stays tracked, and the history keeps any text it holds"
# Words of a step on the file. No line of a release site may hold one.
FILE_STEP_WORDS = ("git rm", "--cached", "index", "untrack", r"\bmove\b", "delete", "remove it")
SITES = ["text-present", "text-withdrawn", "file-gone"]


def colleague_sequence(e, site):
    """S8: the older tool writes C, a colleague commits TEAM RULES at the path, and the text is withdrawn
    (site 2), stays (site 1), or the file is also gone from the folder (site 3). Returns (clone, text)."""
    old = main_tool(e.tmp)
    c = e.clone()
    t = e.text(body="text C\n")
    assert run_with(e, old).returncode == 0
    (c / NAME).write_text(COLLEAGUE)
    e.git(c, "add", "-f", NAME)
    e.git(c, "commit", "-q", "-m", "team rules")
    if site != "text-present":
        t.unlink()
    if site == "file-gone":
        (c / NAME).unlink()
    return c, t


def follow_the_printed_steps(e, c, t, first):
    """Do each step the printed lines give, as a user would, and run again; up to four rounds. Returns
    every run."""
    runs = [first]
    for _ in range(4):
        out = runs[-1].stdout + runs[-1].stderr
        acted = False
        if "git rm --cached" in out or "from the index" in out:
            e.git(c, "rm", "--cached", "-q", "--ignore-unmatch", NAME)
            e.git(c, "commit", "-q", "-m", "step", "--allow-empty")
            acted = True
        if "remove the text for this clone" in out and t.exists():
            t.unlink()
            acted = True
        if not acted:
            break
        runs.append(e.run())
    return runs


@pytest.mark.parametrize("site", SITES)
def test_following_every_printed_step_never_untracks_a_colleagues_committed_file(e, site):
    c, t = colleague_sequence(e, site)
    runs = follow_the_printed_steps(e, c, t, e.run())
    for r in runs:
        text = r.stdout + r.stderr
        for w in FILE_STEP_WORDS:
            assert not re.search(w, text), (w, text)
    assert git_out(e, c, "ls-files", "--", NAME).strip() == NAME, "the colleague's file was untracked"
    assert git_out(e, c, "show", "HEAD:" + NAME) == COLLEAGUE
    assert git_out(e, c, "log", "--oneline").count("\n") == 1, "a removal was committed"
    if site != "file-gone":
        assert (c / NAME).read_text() == COLLEAGUE


@pytest.mark.parametrize("site", SITES)
def test_every_release_line_of_a_flagged_entry_says_what_stays(e, site):
    c, t = colleague_sequence(e, site)
    r = e.run()
    out = r.stdout + r.stderr
    assert "compare HEAD's file with the history of the private layer's text for this clone" in out, out
    assert "may hold a text of the tool's that the record lost" in out, out
    assert (STAYS_GONE if site == "file-gone" else STAYS) in out, out
    assert "an older tool wrote there since" not in out, out    # an order that need not have happened
    assert (r.returncode, bool(r.stdout)) == ((1, False) if site == "text-present" else (0, True)), (r, out)


@pytest.mark.parametrize("site", SITES)
def test_every_release_line_of_an_unflagged_entry_says_what_stays_too(e, site):
    c = e.clone()
    t = e.text(body="text A\n")
    assert e.run().returncode == 0
    e.text(body="text C\n")
    assert e.run().returncode == 0
    (c / NAME).write_text(COLLEAGUE)
    e.git(c, "add", "-f", NAME)
    e.git(c, "commit", "-q", "-m", "team rules")
    if site != "text-present":
        t.unlink()
    if site == "file-gone":
        (c / NAME).unlink()
    r = e.run()
    out = r.stdout + r.stderr
    assert WROTE_PLAIN in out and "record lost" not in out, out
    assert (STAYS_GONE if site == "file-gone" else STAYS) in out, out
    for w in FILE_STEP_WORDS:
        assert not re.search(w, out), (w, out)


def test_a_released_entrys_file_the_user_untracked_is_not_said_to_hold_no_text_the_tool_wrote(e):
    # The user untracks the colleague's file by hand (not a step any line gives). The file then holds the
    # text B that the tool lost: "holds no text the tool wrote" would be false of it.
    old = main_tool(e.tmp)
    c = e.clone()
    e.text(body="text A\n")
    assert e.run().returncode == 0
    e.text(body="text B\n")
    assert run_with(e, old).returncode == 0
    e.text(body="text C\n")
    assert run_with(e, old).returncode == 0
    (c / NAME).write_text(COLLEAGUE)
    e.git(c, "add", "-f", NAME)
    e.git(c, "commit", "-q", "-m", "team rules")
    failed(e.run(), str(c), RELEASED_LINE)
    (c / NAME).write_text("text B\n")
    e.git(c, "rm", "--cached", "-q", NAME)
    e.git(c, "commit", "-q", "-m", "untracked by hand")
    out = failed(e.run(), str(c), "holds no text the record lists as the tool's")
    assert "holds no text the tool wrote" not in out, out


# A dropped key counts as a difference between record.json and the mirror.
def test_an_entry_an_older_tool_dropped_from_record_json_is_flagged(e):
    import json
    e.clone()
    e.text(body="text A\n")
    assert e.run().returncode == 0
    assert "older_wrote" not in v2_entry(e), record_v2(e)
    (e.state / "record.json").write_text(json.dumps({"version": 1, "files": {}}))
    assert e.run().returncode == 0
    assert v2_entry(e) == {"hashes": [sha("text A\n")], "released": False, "older_wrote": True}, record_v2(e)
    assert json.loads((e.state / "record.json").read_text())["files"] == {REL: sha("text A\n")}


def test_a_deleted_record_json_flags_every_entry_the_mirror_holds(e):
    e.clone()
    e.text(body="text A\n")
    assert e.run().returncode == 0
    assert "older_wrote" not in v2_entry(e), record_v2(e)
    (e.state / "record.json").unlink()
    assert (e.state / "record.v2.json").exists()
    assert e.run().returncode == 0
    assert v2_entry(e) == {"hashes": [sha("text A\n")], "released": False, "older_wrote": True}, record_v2(e)


def test_help_names_the_deleted_record_json_case_beside_the_stopped_run_case(e):
    r = subprocess.run([sys.executable, str(TOOL), "--help"], env=e.env(), capture_output=True, text=True,
                       stdin=subprocess.DEVNULL, timeout=60)
    out = " ".join((r.stdout + r.stderr).split())
    assert "stopped between its two saves" in out, out
    assert "and so does deleting record.json: every entry the mirror holds is flagged" in out, out


def test_a_record_json_that_matches_the_mirror_sets_no_flag(e):
    e.clone()
    e.text(body="text A\n")
    assert e.run().returncode == 0
    assert e.run().returncode == 0
    assert "older_wrote" not in v2_entry(e), record_v2(e)


@pytest.mark.parametrize("bad", ["null", '"yes"', "1", "0", "[true]", "{}"])
def test_a_bad_flag_value_fails_the_run_and_changes_no_file(e, bad):
    c = e.clone()
    e.text(body="text A\n")
    assert e.run().returncode == 0
    p = e.state / "record.v2.json"
    p.write_text(p.read_text().replace('"released": false', '"released": false, "older_wrote": %s' % bad))
    files = (p, e.state / "record.json", c / NAME)
    before = [f.read_bytes() for f in files]
    r = e.run()
    assert r.returncode == 1, (r.stdout, r.stderr)
    assert [f.read_bytes() for f in files] == before


def test_a_save_that_drops_the_flag_between_two_runs_leaves_the_plain_line(e):
    # A tool that predates the flag saves the record without it: the entry reads as only this tool's.
    # The flag is a hint (see the limit in --help).
    import json
    old = main_tool(e.tmp)
    c = e.clone()
    e.text(body="text C\n")
    assert run_with(e, old).returncode == 0
    assert e.run().returncode == 0
    assert v2_entry(e)["older_wrote"] is True
    p = e.state / "record.v2.json"
    doc = json.loads(p.read_text())
    del doc["files"][REL]["older_wrote"]
    p.write_text(json.dumps(doc))
    (c / NAME).write_text(COLLEAGUE)
    e.git(c, "add", "-f", NAME)
    e.git(c, "commit", "-q", "-m", "team rules")
    out = failed(e.run(), str(c), COMMITS, RELEASED_LINE, WROTE_PLAIN)
    assert "record lost" not in out, out


def test_the_record_refusal_names_the_file_that_is_corrupt(e):
    e.clone()
    e.text(body="text A\n")
    assert e.run().returncode == 0
    (e.state / "record.json").write_text("{not json")
    out = failed(e.run(), "record.json")
    assert "record entry named" not in out, out
    assert "record.v2.json" not in out.split("cannot read the record", 1)[0], out



if __name__ == "__main__":
    sys.exit(pytest.main([__file__, "-q", *sys.argv[1:]]))
