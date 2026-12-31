#!/usr/bin/env -S uv run --script
# /// script
# requires-python = ">=3.15"
# dependencies = ["pytest==8.4.2"]
# ///
"""Tests for worktree-cap, which refuses a new worktree once a limit is reached.

Run: python3 tests/apply-suites.py run suite-worktree-cap
 or: uv run --script tests/test-worktree-cap.py

Every case drives the REAL worktrunk with the SHIPPED worktrunk config (home/dot_config/worktrunk/
base.toml.tmpl, rendered by chezmoi) against a throwaway repository, so the hook's wiring is held
with the tool. Needs wt and chezmoi; a skip without.

Claude Code's own way in, through worktrunk's plugin, is held in tests/test-wt-fetch-base.sh.
"""
import fcntl
import hashlib
import importlib.util
import json
import os
import resource
import shutil
import signal
import subprocess
import sys
import time
import tomllib
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import pytest

from source_copy import chezmoi_source  # noqa: E402  (a placeholder-free copy for chezmoi's --source)
from source_dir import source_path  # noqa: E402

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent
BIN = ROOT / source_path("private_dot_local") / "bin"
TEMPLATE = ROOT / source_path("dot_config") / "worktrunk" / "base.toml.tmpl"
STILL = "  (still being set up)"
CLAIMED = "(claims of creations still running or failed: %d; each ends within 10 minutes)"

os.environ["GIT_CONFIG_GLOBAL"] = str(HERE / "git-isolated.gitconfig")
os.environ["GIT_CONFIG_NOSYSTEM"] = "1"

pytestmark = pytest.mark.skipif(not (shutil.which("wt") and shutil.which("chezmoi")),
                                reason="needs worktrunk (wt) and chezmoi")


@pytest.fixture(scope="module")
def config(tmp_path_factory):
    """The shipped base.toml, rendered against a scratch chezmoi config and state."""
    d = tmp_path_factory.mktemp("render")
    (d / "chezmoi.toml").write_text('sourceDir = "%s"\n[data]\n' % ROOT)
    done = subprocess.run(
        ["chezmoi", "--config", str(d / "chezmoi.toml"), "--source", str(chezmoi_source(ROOT, __file__)),
         "--persistent-state", str(d / "chezmoi.db"), "execute-template"],
        input=TEMPLATE.read_text(), capture_output=True, text=True, check=True)
    out = d / "base.toml"
    out.write_text(done.stdout)
    return out


class World:
    def __init__(self, top, config):
        self.top = top
        self.config = config
        self.home = top / "home"
        self.bin = top / "bin"
        (self.home / ".dotlocal").mkdir(parents=True)
        self.bin.mkdir()
        # `wt config show` asks `claude`, which would contact its API.
        (self.bin / "claude").write_text("#!/bin/sh\nexit 1\n")
        (self.bin / "claude").chmod(0o755)
        for tool in ("worktree-cap", "wt-fetch-base", "worktrees-subvolume"):
            (self.bin / tool).symlink_to(BIN / ("executable_" + tool))
        self.env = dict(os.environ, HOME=str(self.home), PATH="%s:%s" % (self.bin, os.environ["PATH"]))
        for name in ("XDG_CACHE_HOME", "XDG_CONFIG_HOME", "XDG_DATA_HOME", "XDG_STATE_HOME"):
            self.env.pop(name, None)
        self.repo = top / "repo"
        self.git(top, "init", "-q", "-b", "main", str(self.repo))
        self.git(self.repo, "commit", "-q", "--allow-empty", "-m", "c1")

    def git(self, cwd, *args):
        return subprocess.run(["git", *args], cwd=cwd, env=self.env, check=True, capture_output=True,
                              text=True).stdout

    def limits(self, line):
        (self.home / ".dotlocal" / "worktree-cap").write_text(line + "\n")

    def wt(self, *args, cwd=None, env=None):
        return subprocess.run(["wt", "-y", "--config", str(self.config), "switch", "--no-cd", *args],
                              cwd=cwd or self.repo, env=dict(self.env, **(env or {})), capture_output=True,
                              text=True, timeout=120)

    def create(self, name, **kw):
        return self.wt("--create", name, **kw)

    def made(self, name):
        done = self.create(name)
        assert done.returncode == 0, done.stderr
        return self.tree(name)

    def tree(self, name):
        return self.repo / ".worktrees" / name

    def has_branch(self, name):
        return bool(self.git(self.repo, "branch", "--list", name).strip())

    def refused(self, done, name, words):
        assert done.returncode != 0, "not refused: %s" % done.stderr
        assert "worktree-cap: " in done.stderr, done.stderr
        assert words in done.stderr, done.stderr
        assert not self.tree(name).exists()

    def nothing_made(self, done, name, words):
        self.refused(done, name, words)
        assert not self.has_branch(name)

    def admin(self, name):
        return self.repo / ".git" / "worktrees" / name

    def state_folder(self, tool="worktree-cap"):
        return self.home / ".local" / "state" / tool

    def state(self, tool="worktree-cap"):
        name = os.fsencode(os.path.realpath(self.repo / ".git"))
        return self.state_folder(tool) / hashlib.sha256(name).hexdigest()

    def in_git_folder(self):
        """What either tool could have left in the Git folder."""
        return sorted(p.name for p in (self.repo / ".git").iterdir()
                      if p.name.startswith(("worktree-cap", "wt-fetch-base")))


@pytest.fixture
def w(tmp_path, config):
    return World(tmp_path, config)


def packages(tree, folder="node_modules"):
    (tree / folder).mkdir()
    (tree / folder / "a").write_text("x")


def seconds_old(world, name, seconds):
    then = time.time() - seconds
    os.utime(world.admin(name) / "commondir", (then, then))


def days_old(world, name, days):
    seconds_old(world, name, days * 86400)


def set_up(world, *names):
    """Old enough that only their packages count."""
    for name in names:
        seconds_old(world, name, 601)


# ---- the three limits ----------------------------------------------------------------------------

def test_the_sixth_worktree_with_packages_is_refused_and_the_list_is_oldest_first(w):
    for i, folder in enumerate(("node_modules", ".venv", "venv", "node_modules", ".venv")):
        packages(w.made("p%d" % i), folder)
        days_old(w, "p%d" % i, 10 - i if i != 3 else 20)
    w.limits("packages=5")
    done = w.create("six")
    w.nothing_made(done, "six", "installed packages or still being set up: 5")
    assert "packages=5" in done.stderr
    order = [done.stderr.index(str(w.tree("p%d" % i))) for i in (3, 0, 1, 2, 4)]
    assert order == sorted(order), done.stderr
    assert "existing worktree" in done.stderr and "rebuildable" in done.stderr
    for word in ("wt remove", "worktree remove", "wt done", "worktree-clear", "--remove", "prune"):
        assert word not in done.stderr


def test_what_does_not_count_as_installed_packages(w):
    elsewhere = w.top / "elsewhere"
    elsewhere.mkdir()
    (elsewhere / "a").write_text("x")
    (w.made("link") / "node_modules").symlink_to(elsewhere)
    (w.made("empty") / "node_modules").mkdir()
    deep = w.made("deep") / "sub"
    deep.mkdir()
    packages(deep)
    (w.made("file") / "venv").write_text("x")
    packages(w.repo)  # the main checkout
    w.git(w.repo, "switch", "-q", "-c", "other")
    default = w.made("aside")  # becomes the default branch's own worktree
    w.git(default, "switch", "-q", "main")
    packages(default)
    set_up(w, "link", "empty", "deep", "file", "aside")
    w.limits("packages=1")
    done = w.create("goes")
    assert done.returncode == 0, done.stderr
    packages(w.tree("goes"))
    w.nothing_made(w.create("stops"), "stops", "installed packages or still being set up: 1")


def test_the_sixth_new_worktree_of_the_day_is_refused(w):
    for i in range(5):
        w.made("d%d" % i)
    w.limits("new-per-day=5")
    done = w.create("six")
    w.nothing_made(done, "six", "worktrees made since midnight: 5")
    assert "new-per-day=5" in done.stderr
    days_old(w, "d0", 2)
    assert w.create("six").returncode == 0


def test_a_worktree_removed_today_is_not_counted(w):
    w.limits("new-per-day=1")
    gone = w.made("gone")
    shutil.rmtree(gone)  # the folder is gone, Git's record of it stays
    assert w.create("next").returncode == 0


def test_too_little_free_space_is_refused(w):
    w.limits("free-gib=1000000000")
    done = w.create("full")
    w.nothing_made(done, "full", "GiB free")
    assert "free-gib=1000000000" in done.stderr
    w.limits("free-gib=0")
    assert w.create("full").returncode == 0


# ---- only a creation -----------------------------------------------------------------------------

def test_a_switch_to_an_existing_worktree_goes_through_over_every_limit(w):
    one = w.made("one")
    two = w.made("two")
    packages(one)
    packages(two)
    w.git(two, "checkout", "-q", "--detach")
    w.limits("packages=0 new-per-day=0 free-gib=1000000000")
    for args, cwd in ((("one",), None), (("^",), one), (("-",), one), (("@",), one), ((str(one),), None),
                      ((".worktrees/one",), None), ((str(two),), None), (("main",), one), (("^",), two)):
        done = w.wt(*args, cwd=cwd)
        assert done.returncode == 0, (args, done.stderr)
        assert "worktree-cap: " not in done.stderr


def test_a_new_worktree_for_an_existing_branch_counts_as_a_new_one(w):
    w.git(w.repo, "branch", "old")
    w.limits("new-per-day=0")
    w.refused(w.wt("old"), "old", "new-per-day=0")


def test_a_branch_name_reaches_the_tool_as_one_word_and_runs_nothing(w):
    w.limits("new-per-day=0")
    done = w.create("q;touch${IFS}pwned")
    assert done.returncode != 0 and "'q;touch${IFS}pwned'" in done.stderr, done.stderr
    assert not list(w.top.rglob("pwned"))


# ---- the settings file ---------------------------------------------------------------------------

def test_without_the_file_nothing_is_checked_or_printed(w):
    for i in range(6):
        done = w.create("n%d" % i)
        assert done.returncode == 0, done.stderr
        assert "worktree-cap: " not in done.stdout + done.stderr
    assert not w.state_folder().exists()


def test_a_key_left_out_sets_no_limit(w):
    for i in range(6):
        packages(w.made("k%d" % i))
    w.limits("# comment\nfree-gib=0")
    assert w.create("more").returncode == 0


@pytest.mark.parametrize("line", ["packages=five", "packages=-1", "packages = 5", "pakages=5",  # codespell:ignore pakages
                                  
                                  "packages=1 packages=2", "packages=5\nnew-per-day=5", "new-per-day"])
def test_a_line_that_cannot_be_read_refuses_and_names_the_file(w, line):
    w.limits(line)
    w.nothing_made(w.create("bad"), "bad", str(w.home / ".dotlocal" / "worktree-cap"))


def test_a_settings_path_that_cannot_be_opened_refuses(w):
    (w.home / ".dotlocal" / "worktree-cap").mkdir()
    w.nothing_made(w.create("bad"), "bad", str(w.home / ".dotlocal" / "worktree-cap"))


def test_a_missing_tool_refuses_where_the_file_is_there(w):
    (w.bin / "worktree-cap").unlink()
    path = ":".join(p for p in w.env["PATH"].split(":") if not (Path(p) / "worktree-cap").exists())
    done = w.create("free", env={"PATH": path})
    assert done.returncode == 0, done.stderr
    w.limits("packages=5")
    done = w.create("held", env={"PATH": path})
    assert done.returncode != 0 and "worktree-cap is not installed" in done.stderr, done.stderr
    assert not w.has_branch("held")


# ---- several at once -----------------------------------------------------------------------------

def test_creations_at_once_do_not_slip_through_together(w):
    packages(w.made("first"))
    w.limits("packages=3 new-per-day=3")
    with ThreadPoolExecutor(8) as pool:
        results = list(pool.map(lambda i: (i, w.create("b%d" % i)), range(8)))
    went = [i for i, done in results if done.returncode == 0]
    assert len(went) == 2, [done.stderr for _, done in results]
    for i, done in results:
        if i not in went:
            w.nothing_made(done, "b%d" % i, "made since midnight")


def claims(world):
    return world.state()


def test_a_claim_counts_until_it_is_ten_minutes_old(w):
    w.limits("new-per-day=1")
    assert w.wt("ghost").returncode != 0  # no such branch: the hook ran, and nothing was made
    w.nothing_made(w.create("next"), "next", CLAIMED % 1)
    text = claims(w).read_text()
    when = text.split("\t")[0]
    claims(w).write_text(text.replace(when, str(int(when) - 601)))
    assert w.create("next").returncode == 0


def test_a_claim_does_not_refuse_its_own_name(w):
    w.limits("new-per-day=1")
    assert w.wt("typo").returncode != 0
    assert w.create("typo").returncode == 0


def test_a_claim_ends_when_its_worktree_exists(w):
    w.limits("new-per-day=3")
    w.made("a")
    w.made("b")
    assert w.create("c").returncode == 0
    assert claims(w).read_text() == ""
    w.nothing_made(w.create("d"), "d", "worktrees made since midnight: 3")
    assert "still running or failed" not in w.create("e").stderr


def test_the_lock_has_a_time_limit(w):
    w.limits("new-per-day=5")
    w.state_folder().mkdir(parents=True, mode=0o700)
    with open(w.state(), "w") as held:
        fcntl.flock(held, fcntl.LOCK_EX)
        # In its own process group, so a tool that waits for ever is killed with wt, and the case
        # fails instead of waiting on the pipes of an orphan.
        running = subprocess.Popen(
            ["wt", "-y", "--config", str(w.config), "switch", "--no-cd", "--create", "waits"],
            cwd=w.repo, env=w.env, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True,
            start_new_session=True)
        try:
            out, err = running.communicate(timeout=60)
        except subprocess.TimeoutExpired:
            os.killpg(running.pid, signal.SIGKILL)
            running.communicate()
            pytest.fail("the wait for the lock did not end")
    w.nothing_made(subprocess.CompletedProcess(running.args, running.returncode, out, err), "waits", "lock")


# ---- set up: the packages arrive after the worktree ------------------------------------------------

def test_a_new_worktree_counts_against_packages_before_its_packages_are_there(w):
    w.limits("packages=2")
    w.made("one")
    w.made("two")
    done = w.create("three")
    w.nothing_made(done, "three", "installed packages or still being set up: 2")
    for name in ("one", "two"):
        assert any(ln.endswith(str(w.tree(name)) + STILL) for ln in done.stderr.splitlines()), done.stderr
    set_up(w, "one")
    done = w.create("three")
    assert done.returncode == 0, done.stderr


def test_after_ten_minutes_only_a_worktree_with_packages_counts(w):
    packages(w.made("full"))
    w.made("bare")
    set_up(w, "full", "bare")
    w.limits("packages=1")
    done = w.create("more")
    w.nothing_made(done, "more", "installed packages or still being set up: 1")
    assert str(w.tree("full")) in done.stderr and str(w.tree("bare")) not in done.stderr
    assert STILL not in done.stderr


def test_a_live_claim_counts_against_packages(w):
    w.limits("packages=1")
    assert w.wt("ghost").returncode != 0  # no such branch: the hook ran, left its claim, and made nothing
    done = w.create("next")
    w.nothing_made(done, "next", "installed packages or still being set up: 1")
    assert CLAIMED % 1 in done.stderr


def run_tool(w, branch, default="main"):
    return subprocess.run([str(w.bin / "worktree-cap"), branch, default], cwd=w.repo, env=w.env,
                          capture_output=True, text=True, timeout=60)


def record(w, name, head):
    """Git's record of a linked worktree, written by hand in the fixture, without HEAD when head is None."""
    tree = w.top / name
    tree.mkdir()
    admin = w.admin(name)
    admin.mkdir(parents=True)
    (tree / ".git").write_text("gitdir: %s\n" % admin)
    (admin / "gitdir").write_text("%s\n" % (tree / ".git"))
    (admin / "commondir").write_text("../..\n")
    if head is not None:
        (admin / "HEAD").write_text(head + "\n")


@pytest.mark.parametrize("head", [None, "ref: refs/heads/.invalid"])
def test_a_record_git_is_still_writing_is_not_counted_beside_its_claim(w, head):
    w.limits("new-per-day=2")
    assert run_tool(w, "ghost").returncode == 0  # leaves its claim
    record(w, "half", head)
    done = run_tool(w, "next")
    assert done.returncode == 0, done.stderr
    claims(w).write_text("")  # with no claim live, the record counts
    w.limits("new-per-day=1")
    done = run_tool(w, "last")
    assert done.returncode == 1 and "worktrees made since midnight: 1" in done.stderr, done.stderr


def test_a_creation_time_ahead_of_the_clock_is_old(w):
    w.made("later")
    seconds_old(w, "later", -3600)
    w.limits("packages=1 new-per-day=1")
    done = w.create("next")
    assert done.returncode == 0, done.stderr


def test_only_one_worktree_is_left_out_for_the_default_branch(w):
    for name in ("a", "b"):
        packages(w.made(name))
        (w.admin(name) / "HEAD").write_text("ref: refs/heads/main\n")
    set_up(w, "a", "b")
    w.limits("packages=1")
    done = run_tool(w, "next")
    assert done.returncode == 1 and "installed packages or still being set up: 1" in done.stderr, done.stderr


@pytest.mark.parametrize("name", ["HEAD", "gitdir"])
def test_a_fifo_in_a_record_does_not_hang_the_tool(w, name):
    record(w, "pipe", "ref: refs/heads/pipe")
    (w.admin("pipe") / name).unlink()
    os.mkfifo(w.admin("pipe") / name)
    w.limits("new-per-day=5")
    done = run_tool(w, "next")  # times out where the tool waits for a writer
    assert done.returncode == 0, done.stderr


# ---- where the state is -------------------------------------------------------------------------

def test_the_state_is_in_a_private_folder_of_its_own_and_not_in_the_git_folder(w):
    w.limits("new-per-day=5")
    w.made("a")
    assert w.state().is_file()
    assert w.state_folder().stat().st_mode & 0o777 == 0o700
    assert [p.name for p in w.state_folder().iterdir()] == [w.state().name]
    assert not w.in_git_folder()
    # One file for each repository, whichever of its worktrees the switch starts in.
    done = w.create("b", cwd=w.tree("a"))
    assert done.returncode == 0, done.stderr
    assert [p.name for p in w.state_folder().iterdir()] == [w.state().name]


def outside_file(w):
    path = w.top / "precious"
    path.write_text("keep me\n")
    return path


def test_a_link_at_an_old_place_is_not_written_through(w):
    outside = outside_file(w)
    for name in ("worktree-cap.claims", "worktree-cap.claims.new", "worktree-cap.lock"):
        (w.repo / ".git" / name).symlink_to(outside)
    w.limits("new-per-day=5")
    w.made("a")
    w.made("b")
    assert outside.read_text() == "keep me\n"


@pytest.mark.parametrize("dangling", [False, True])
def test_a_link_as_the_state_file_refuses_and_is_not_written_through(w, dangling):
    outside = w.top / "precious"
    if not dangling:
        outside_file(w)
    w.state_folder().mkdir(parents=True, mode=0o700)
    w.state().symlink_to(outside)
    w.limits("new-per-day=5")
    w.nothing_made(w.create("a"), "a", str(w.state_folder()))
    assert not outside.exists() if dangling else outside.read_text() == "keep me\n"
    assert not w.in_git_folder()


def test_a_link_as_the_state_folder_refuses_and_is_not_written_through(w):
    elsewhere = w.top / "elsewhere"
    elsewhere.mkdir()
    w.state_folder().parent.mkdir(parents=True)
    w.state_folder().symlink_to(elsewhere)
    (elsewhere / w.state().name).write_text("keep me\n")
    w.limits("new-per-day=5")
    w.nothing_made(w.create("a"), "a", str(w.state_folder()))
    assert [p.name for p in elsewhere.iterdir()] == [w.state().name]
    assert (elsewhere / w.state().name).read_text() == "keep me\n"


@pytest.mark.parametrize("make", [os.mkfifo, os.mkdir], ids=["fifo", "folder"])
def test_a_state_file_that_is_no_file_refuses(w, make):
    w.state_folder().mkdir(parents=True, mode=0o700)
    make(w.state())
    w.limits("new-per-day=5")
    w.nothing_made(w.create("a"), "a", str(w.state_folder()))


def load_tool(monkeypatch, w):
    """The tool as a module, for what only a clock or a call of its own can show."""
    spec = importlib.util.spec_from_loader(
        "worktree_cap", importlib.machinery.SourceFileLoader("worktree_cap", str(BIN / "executable_worktree-cap")))
    tool = importlib.util.module_from_spec(spec)
    monkeypatch.setattr(sys, "dont_write_bytecode", True)  # no cache folder in the source tree
    spec.loader.exec_module(tool)
    monkeypatch.setenv("HOME", str(w.home))
    return tool


def test_a_state_folder_of_another_user_is_refused(w, monkeypatch):
    tool = load_tool(monkeypatch, w)
    w.state_folder().mkdir(parents=True, mode=0o700)
    owner = os.getuid()
    monkeypatch.setattr(tool.os, "getuid", lambda: owner + 1)
    with pytest.raises(tool.Refuse, match=str(w.state_folder())):
        tool.open_state(str(w.repo / ".git"), create=True)
    assert not list(w.state_folder().iterdir())


@pytest.mark.skipif(os.getuid() == 0, reason="root writes through the mode")
@pytest.mark.parametrize("made_before", [False, True])
def test_where_the_state_cannot_be_written_a_creation_is_refused_and_a_switch_goes_through(w, made_before):
    w.made("one")  # without the limits file: nothing is checked or written
    top = w.state_folder().parent
    top.mkdir(parents=True)
    locked = top
    if made_before:
        locked = w.state_folder()
        locked.mkdir(mode=0o700)
    locked.chmod(0o500)
    try:
        w.limits("new-per-day=5")
        w.nothing_made(w.create("two"), "two", "cannot write")
        said = w.create("two").stderr
        assert str(w.state_folder()) in said
        assert "Claude Code's own worktree tool" in said and "do not grant the folder" in said, said
        done = w.wt("one")
        assert done.returncode == 0, done.stderr
        assert "worktree-cap: " not in done.stderr
        assert not w.in_git_folder()
    finally:
        locked.chmod(0o700)


# Folders a sandboxed session may write, as far as this repository says: every list it ships or
# generates. It cannot see a private layer's settings fragment, a seat's launch file and the folders
# the launcher takes from the record, managed settings, a repository's own settings, or what Claude
# Code itself lets a session write (the folder it was started in, its temporary folder).

def bash_json(script, env):
    done = subprocess.run(["bash", str(script)], input="{}", env=env, capture_output=True, text=True)
    assert done.returncode == 0, done.stderr
    return json.loads(done.stdout)


def written_by_the_base(tmp_path, grants_text):
    """[(where it is listed, entry)] for each list."""
    home = tmp_path / "lists-home"
    home.mkdir(exist_ok=True)
    env = dict(os.environ, HOME=str(home))
    # Every write row, in a session or not: a launcher grants some of those itself. Not the rows that
    # keep a folder out of every session.
    found = [("sandbox-grants.toml", row["value"]) for row in tomllib.loads(grants_text)["sandboxGrants"]
             if row["kind"] == "write" and not row.get("keptOut")]
    (tmp_path / "lists.toml").write_text('sourceDir = "%s"\n[data]\n' % ROOT)
    script = subprocess.run(
        ["chezmoi", "--config", str(tmp_path / "lists.toml"), "--source", str(chezmoi_source(ROOT, __file__)),
         "--persistent-state", str(tmp_path / "lists.db"), "execute-template"],
        input=(ROOT / source_path("dot_claude") / "modify_settings.json.tmpl").read_text(), env=env,
        capture_output=True, text=True, check=True).stdout
    (tmp_path / "merge.sh").write_text(script)
    example = ROOT / "overlay-skeleton" / "dot_dotlocal" / "claude" / "executable_settings-declared.example"
    # Both are bash scripts, and `sh` on macOS is not the bash that their first line starts.
    merged = bash_json(tmp_path / "merge.sh", env)
    declared = bash_json(example, env)["declared"]
    for where, settings in (("the merged settings", merged), ("the skeleton's example", declared)):
        found += [(where, v) for v in settings.get("sandbox", {}).get("filesystem", {}).get("allowWrite", [])]
        permissions = settings.get("permissions", {})
        found += [(where, v) for v in permissions.get("additionalDirectories", [])]
        for rule in permissions.get("allow", []):
            tool, _, rest = rule.partition("(")
            if tool in ("Edit", "Write", "MultiEdit", "NotebookEdit"):
                found.append((where, rest.rstrip(")")))
    return found


def reaches(entry, folder, home):
    """Whether a write entry holds the folder, a folder above it, or something inside it."""
    path = os.path.expanduser(entry) if not entry.startswith("~") else str(home) + entry[1:]
    path = path[1:] if path.startswith("//") else path
    parts = []
    for part in path.split("/"):
        if any(c in part for c in "*?[{"):
            break
        parts.append(part)
    prefix = Path("/".join(parts) or "/")
    return prefix == folder or prefix in folder.parents or folder in prefix.parents


STATE_TOOLS = ("worktree-cap", "wt-fetch-base")


@pytest.mark.parametrize("entry", ["~", "~/", "~/.local", "~/.local/state", "~/.local/state/**",
                                   "~/.local/state/w*", "~/.local/state/worktree-cap",
                                   "~/.local/state/wt-fetch-base/x", "//**"])
def test_an_entry_over_a_state_folder_is_found(entry):
    home = Path("/home/someone")
    assert any(reaches(entry, home / ".local" / "state" / t, home) for t in STATE_TOOLS)


def test_no_list_of_writable_folders_reaches_a_state_folder(tmp_path):
    home = tmp_path / "lists-home"
    grants = (ROOT / source_path(".chezmoidata") / "sandbox-grants.toml").read_text()

    def over(found):
        return [(where, entry, tool) for where, entry in found for tool in STATE_TOOLS
                if reaches(entry, home / ".local" / "state" / tool, home)]

    found = written_by_the_base(tmp_path, grants)
    assert {where for where, _ in found} == {"sandbox-grants.toml", "the merged settings",
                                             "the skeleton's example"}
    assert not over(found)
    added = grants + ('\n[[sandboxGrants]]\ntool = "x"\nkind = "write"\nvalue = "~/.local/state"\n'
                      'reason = "x"\ninSession = true\n')
    assert {w for w, _, _ in over(written_by_the_base(tmp_path, added))} == {"sandbox-grants.toml"}


def test_the_state_folders_are_kept_out_of_every_session():
    rows = tomllib.loads((ROOT / source_path(".chezmoidata") / "sandbox-grants.toml").read_text())["sandboxGrants"]
    kept = {row["value"] for row in rows if row.get("keptOut") and not row["inSession"]}
    assert {"~/.local/state/" + t for t in STATE_TOOLS} <= kept


# ---- a repository worktrunk cannot tell much about ------------------------------------------------

def test_a_switch_works_where_the_default_branch_is_unknown_and_nothing_is_excluded(w):
    w.env.update(GIT_CONFIG_GLOBAL="/dev/null", GIT_AUTHOR_NAME="t", GIT_AUTHOR_EMAIL="t@example.invalid",
                 GIT_COMMITTER_NAME="t", GIT_COMMITTER_EMAIL="t@example.invalid")
    shutil.rmtree(w.repo)
    w.git(w.top, "init", "-q", "-b", "aaa", str(w.repo))
    w.git(w.repo, "commit", "-q", "--allow-empty", "-m", "c1")
    w.git(w.repo, "branch", "bbb")
    w.limits("packages=1")
    done = w.wt("bbb")
    assert done.returncode == 0 and "usage" not in done.stderr, done.stderr
    packages(w.tree("bbb"))
    set_up(w, "bbb")
    w.nothing_made(w.create("x"), "x", "installed packages or still being set up: 1")
    w.git(w.repo, "checkout", "-q", "--detach")
    done = w.wt("@")
    assert done.returncode == 0 and "usage" not in done.stderr, done.stderr


@pytest.mark.parametrize("args", [[], ["a-branch"], ["--made"]])
def test_an_empty_value_that_is_not_passed_at_all_is_no_usage_error(w, args):
    done = subprocess.run([str(w.bin / "worktree-cap"), *args], cwd=w.repo, env=w.env, capture_output=True,
                          text=True)
    assert done.returncode == 0 and "usage" not in done.stderr, done.stderr


# ---- a reftable repository -----------------------------------------------------------------------

def test_in_a_reftable_repository_a_live_claim_drops_no_worktree_from_the_count(w):
    shutil.rmtree(w.repo)
    w.git(w.top, "init", "-q", "-b", "main", "--ref-format=reftable", str(w.repo))
    w.git(w.repo, "commit", "-q", "--allow-empty", "-m", "c1")
    for name in ("one", "two"):
        w.git(w.repo, "worktree", "add", "-q", "-b", name, str(w.top / name))
        packages(w.top / name)
        set_up(w, name)
        assert (w.admin(name) / "HEAD").read_text() == "ref: refs/heads/.invalid\n", "the fixture"
    w.limits("packages=3")
    assert run_tool(w, "ghost").returncode == 0  # leaves its claim
    done = run_tool(w, "next")
    assert done.returncode == 1 and "installed packages or still being set up: 3" in done.stderr, done.stderr


# ---- claims and the clock ------------------------------------------------------------------------

def write_state(w, text):
    w.state_folder().mkdir(parents=True, mode=0o700, exist_ok=True)
    w.state().write_text(text)


def test_a_claim_dated_ahead_of_the_clock_has_ended(w):
    write_state(w, "%d\tghost\n" % (time.time() + 3600))
    w.limits("new-per-day=1")
    done = run_tool(w, "next")
    assert done.returncode == 0, done.stderr


def test_a_claim_from_before_midnight_does_not_count_for_the_new_day(w, monkeypatch):
    tool = load_tool(monkeypatch, w)
    midnight = tool.midnight(int(time.time()))
    monkeypatch.setattr(tool.time, "time", lambda: midnight + 60)
    monkeypatch.chdir(w.repo)
    write_state(w, "%d\tghost\n" % (midnight - 60))
    w.limits("new-per-day=1")
    tool.check("next", "main")
    assert w.state().read_text().endswith("\tnext\n")


def test_a_claim_whose_branch_has_a_worktree_is_not_counted_beside_it(w):
    w.limits("new-per-day=2")
    assert run_tool(w, "half").returncode == 0  # leaves its claim
    record(w, "half", "ref: refs/heads/half")  # and pre-start has not ended it
    done = run_tool(w, "next")
    assert done.returncode == 0, done.stderr


def test_a_worktree_finished_while_the_records_are_read_is_counted(w, monkeypatch):
    tool = load_tool(monkeypatch, w)
    monkeypatch.chdir(w.repo)
    clock = [time.time()]
    monkeypatch.setattr(tool.time, "time", lambda: clock[0])
    read = tool.linked_worktrees

    def slow(common):
        clock[0] += 5
        record(w, "late", "ref: refs/heads/late")
        os.utime(w.admin("late") / "commondir", (clock[0], clock[0]))
        return read(common)

    monkeypatch.setattr(tool, "linked_worktrees", slow)
    w.limits("new-per-day=1")
    with pytest.raises(tool.Refuse, match="made since midnight: 1"):
        tool.check("next", "main")


def test_a_write_that_fails_loses_no_claim(w):
    text = "".join("%d\t%s\n" % (time.time(), name) for name in ("a", "b"))
    write_state(w, text)
    w.limits("new-per-day=5")

    # Every write to a file fails. The limit is set inside the tool's own Python, which ignores SIGXFSZ. A
    # program that runs before it, as macOS's /usr/bin/python3 can, would be killed by its own first write.
    full = ("import resource, runpy, sys; sys.argv = sys.argv[1:]; "
            "resource.setrlimit(resource.RLIMIT_FSIZE, (0, resource.getrlimit(resource.RLIMIT_FSIZE)[1])); "
            "runpy.run_path(sys.argv[0], run_name='__main__')")
    done = subprocess.run(["/usr/bin/python3", "-I", "-c", full, str(w.bin / "worktree-cap"), "c", "main"],
                          cwd=w.repo, env=w.env, capture_output=True, text=True, timeout=60)
    assert done.returncode == 1 and "worktree-cap: " in done.stderr, done.stderr
    assert w.state().read_text() == text


# ---- what a refusal says -------------------------------------------------------------------------

def test_a_refusal_for_the_day_names_midnight_and_no_folders_to_delete(w):
    packages(w.made("one"))
    w.limits("new-per-day=2 packages=9")
    assert run_tool(w, "ghost").returncode == 0
    said = run_tool(w, "next").stderr
    assert CLAIMED % 1 in said and "new-per-day resets at midnight." in said, said
    assert "existing worktree" in said, said
    for word in ("rebuildable", "node_modules", "counted against packages", str(w.tree("one")),
                 "still being set up counts"):
        assert word not in said, said


@pytest.mark.parametrize("line", ["packages=1", "free-gib=1000000000"])
def test_a_refusal_for_packages_or_space_lists_them_and_says_what_to_delete(w, line):
    packages(w.made("one"))
    set_up(w, "one")
    w.limits(line)
    said = run_tool(w, "next").stderr
    assert str(w.tree("one")) in said and "rebuildable" in said, said
    assert "resets at midnight" not in said and "still running or failed" not in said, said


# ---- what holds a guard --------------------------------------------------------------------------

def test_a_detached_worktree_counts_where_the_default_branch_is_unknown(w):
    record(w, "loose", "0" * 40)
    packages(w.top / "loose")
    set_up(w, "loose")
    w.limits("packages=1")
    done = run_tool(w, "next", default="")
    assert done.returncode == 1 and "installed packages or still being set up: 1" in done.stderr, done.stderr


def test_a_worktree_dated_ahead_of_the_clock_is_not_listed_as_being_set_up(w):
    packages(w.made("later"))
    seconds_old(w, "later", -3600)
    w.limits("packages=1")
    said = run_tool(w, "next").stderr
    assert str(w.tree("later")) in said and STILL not in said, said


def test_a_dangling_link_as_the_limits_file_refuses(w):
    path = w.home / ".dotlocal" / "worktree-cap"
    path.symlink_to(w.top / "nowhere")
    w.nothing_made(w.create("bad"), "bad", str(path))


def test_a_limits_file_that_is_too_long_refuses(w):
    w.limits("#" * 5000 + "\npackages=0")
    w.nothing_made(w.create("bad"), "bad", "longer than 4096 characters")


# ---- beside the other entries of the table -------------------------------------------------------

def test_a_refusal_stops_the_creation_while_fetch_base_succeeds(w):
    forge = w.top / "forge.git"
    w.git(w.top, "clone", "-q", "--bare", str(w.repo), str(forge))
    w.git(w.repo, "remote", "add", "origin", str(forge))
    w.git(w.repo, "config", "fetch-base.enabled", "true")
    w.limits("new-per-day=0")
    w.nothing_made(w.create("x"), "x", "new-per-day=0")
    assert w.state("wt-fetch-base").exists(), "fetch-base did not succeed beside it"


@pytest.mark.skipif(not sys.platform.startswith("linux"), reason="the hook runs the tool only on Linux")
def test_worktrees_subvolume_beside_it_does_no_harm(w):
    # The tool told that this is btrfs, with a stand-in for `btrfs` that makes a plain folder, which the
    # tool sees is no subvolume, warns about and takes back.
    table = w.top / "mountinfo"
    table.write_text("1 0 0:1 / / rw - btrfs /dev/x rw\n")
    (w.bin / "btrfs").write_text('#!/bin/sh\nmkdir "$3"\n')
    (w.bin / "btrfs").chmod(0o755)
    env = {"WORKTREES_SUBVOLUME_MOUNTINFO": str(table)}
    w.limits("new-per-day=0")
    done = w.create("x", env=env)
    w.nothing_made(done, "x", "new-per-day=0")
    assert "worktrees-subvolume: WARNING" in done.stderr, "it did not run beside the refusal"
    assert not (w.repo / ".claude" / "worktrees").exists()
    w.limits("new-per-day=1")
    assert w.create("y", env=env).returncode == 0


if __name__ == "__main__":
    raise SystemExit(pytest.main([__file__, "-q", "-rs", "-p", "no:cacheprovider", "--tb=short"]))
