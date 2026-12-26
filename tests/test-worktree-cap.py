#!/usr/bin/env -S uv run --script
# /// script
# requires-python = ">=3.15"
# dependencies = ["pytest==8.4.2"]
# ///
"""Tests for worktree-cap, which refuses a new worktree once a limit is reached.

Run: python3 tests/apply-suites.py run suite-worktree-cap
 or: uv run --script tests/test-worktree-cap.py

Every case drives the REAL worktrunk with the SHIPPED worktrunk config (dot_config/worktrunk/
base.toml.tmpl, rendered by chezmoi) against a throwaway repository, so the hook's wiring is held
with the tool. Needs wt and chezmoi; a skip without.

Claude Code's own way in, through worktrunk's plugin, is held in tests/test-wt-fetch-base.sh.
"""
import fcntl
import os
import shutil
import signal
import subprocess
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import pytest

from source_copy import chezmoi_source  # noqa: E402  (a placeholder-free copy for chezmoi's --source)

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent
BIN = ROOT / "private_dot_local" / "bin"
TEMPLATE = ROOT / "dot_config" / "worktrunk" / "base.toml.tmpl"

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


@pytest.fixture
def w(tmp_path, config):
    return World(tmp_path, config)


def packages(tree, folder="node_modules"):
    (tree / folder).mkdir()
    (tree / folder / "a").write_text("x")


def days_old(world, name, days):
    then = time.time() - days * 86400
    os.utime(world.admin(name) / "commondir", (then, then))


# ---- the three limits ----------------------------------------------------------------------------

def test_the_sixth_worktree_with_packages_is_refused_and_the_list_is_oldest_first(w):
    for i, folder in enumerate(("node_modules", ".venv", "venv", "node_modules", ".venv")):
        packages(w.made("p%d" % i), folder)
        days_old(w, "p%d" % i, 10 - i if i != 3 else 20)
    w.limits("packages=5")
    done = w.create("six")
    w.nothing_made(done, "six", "worktrees with installed packages: 5")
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
    w.limits("packages=1")
    done = w.create("goes")
    assert done.returncode == 0, done.stderr
    packages(w.tree("goes"))
    w.nothing_made(w.create("stops"), "stops", "worktrees with installed packages: 1")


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
    assert not list((w.repo / ".git").glob("worktree-cap*"))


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
    return world.repo / ".git" / "worktree-cap.claims"


def test_a_claim_counts_until_it_is_ten_minutes_old(w):
    w.limits("new-per-day=1")
    assert w.wt("ghost").returncode != 0  # no such branch: the hook ran, and nothing was made
    w.nothing_made(w.create("next"), "next", "1 being made now")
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
    assert "being made now" not in w.create("e").stderr


def test_the_lock_has_a_time_limit(w):
    w.limits("new-per-day=5")
    with open(w.repo / ".git" / "worktree-cap.lock", "w") as held:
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


# ---- beside the other entries of the table -------------------------------------------------------

def test_a_refusal_stops_the_creation_while_fetch_base_succeeds(w):
    forge = w.top / "forge.git"
    w.git(w.top, "clone", "-q", "--bare", str(w.repo), str(forge))
    w.git(w.repo, "remote", "add", "origin", str(forge))
    w.git(w.repo, "config", "fetch-base.enabled", "true")
    w.limits("new-per-day=0")
    w.nothing_made(w.create("x"), "x", "new-per-day=0")
    state = w.home / ".local" / "state" / "wt-fetch-base"
    assert list(state.iterdir()), "fetch-base did not succeed beside it"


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
