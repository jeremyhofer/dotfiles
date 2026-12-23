#!/usr/bin/env -S uv run --script
# /// script
# requires-python = ">=3.15"
# dependencies = ["pytest==8.4.2", "pytest-xdist==3.8.0"]
# ///
"""Tests for `fleet-readout unlanded`, the list of the branches on each repository's forge remote that wait
to land.

Run: python3 tests/apply-suites.py run test-fleet-readout-unlanded.py
 or: uv run --script tests/test-fleet-readout-unlanded.py [-k <pattern>]

The fleet is a fixture: a made-up record, repositories whose `refs/remotes/origin/*` are written by hand
(nothing is fetched), a request folder of its own and a clock of its own (--now, FLEET_IDLE_NOW).
FLEET_READOUT_TOOL and FLEET_QUEUE_TOOL point the suite at modified copies."""
import datetime
import json
import os
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

HERE = Path(__file__).resolve().parent
BIN = HERE.parent / "private_dot_local" / "bin"
TOOL = Path(os.environ.get("FLEET_READOUT_TOOL") or BIN / "executable_fleet-readout")
QUEUE_TOOL = Path(os.environ.get("FLEET_QUEUE_TOOL") or BIN / "executable_fleet-canonicals-queue")
NOW = "2026-12-01T10:00:00Z"
T = int(datetime.datetime(2026, 12, 1, 10, tzinfo=datetime.timezone.utc).timestamp())
HOUR, DAY = 3600, 86400
pytestmark = pytest.mark.skipif(shutil.which("yq") is None, reason="fleet-decl needs yq")


class World:
    def __init__(self, tmp):
        self.tmp = Path(os.path.realpath(tmp))
        self.devel, self.bin, self.requests = self.tmp / "devel", self.tmp / "bin", self.tmp / "requests"
        for d in (self.devel, self.bin, self.requests, self.tmp / "home"):
            d.mkdir()
        (self.bin / "fleet-decl").symlink_to(BIN / "executable_fleet-decl")
        (self.bin / "python3").symlink_to(sys.executable)
        self.config = self.tmp / "config"
        self.projects = {}
        env = {k: v for k, v in os.environ.items() if not k.startswith(("GIT_", "FLEET_", "CLAUDE"))}
        self.env = dict(env, HOME=str(self.tmp / "home"), TZ="UTC", PATH=str(self.bin) + os.pathsep + env["PATH"],
                        FLEET_RECORD=str(self.tmp / "mani.yaml"), FLEET_DEVEL_ROOT=str(self.devel),
                        FLEET_REQUESTS=str(self.requests), FLEET_CANONICALS_CONFIG=str(self.config),
                        FLEET_QUEUE_TOOL=str(QUEUE_TOOL), GIT_CONFIG_GLOBAL="/dev/null", GIT_CONFIG_NOSYSTEM="1",
                        GIT_AUTHOR_NAME="t", GIT_AUTHOR_EMAIL="t@example.invalid",
                        GIT_COMMITTER_NAME="t", GIT_COMMITTER_EMAIL="t@example.invalid")

    def project(self, name, **keys):
        self.projects[name] = keys
        return self.devel / name

    def git(self, repo, *args, at=T - DAY):
        env = dict(self.env, GIT_AUTHOR_DATE="%d +0000" % at, GIT_COMMITTER_DATE="%d +0000" % at)
        p = subprocess.run(["git", "-c", "commit.gpgsign=false", *args], cwd=repo, env=env,
                           capture_output=True, text=True)
        assert p.returncode == 0, p.stderr
        return p.stdout.strip()

    def repo(self, name, default="main", **keys):
        path = self.project(name, **keys)
        path.mkdir(parents=True)
        self.git(path, "init", "-q", "-b", default)
        self.git(path, "commit", "-qm", "base", "--allow-empty", at=T - 30 * DAY)
        self.git(path, "remote", "add", "origin", "https://someone@forge.example.invalid/%s.git" % name)
        self.git(path, "update-ref", "refs/remotes/origin/" + default, "HEAD")
        return path

    def pushed(self, repo, branch, at=T - DAY, default="main"):
        """A commit on the default branch's tip that only origin/BRANCH holds."""
        sha = self.git(repo, "commit-tree", "-p", default, "-m", branch, default + "^{tree}", at=at)
        self.git(repo, "update-ref", "refs/remotes/origin/" + branch, sha)
        return sha

    def record(self, seat, *records, name="waits.jsonl"):
        folder = self.requests / seat
        folder.mkdir(exist_ok=True)
        with open(folder / name, "a") as fh:
            for r in records:
                fh.write((r if isinstance(r, str) else json.dumps(r)) + "\n")

    def wait(self, at, branch, what, written=T - HOUR, look=T + HOUR, **extra):
        return dict({"kind": "wait", "repo": str(at / ".git"), "branch": branch, "for": what,
                     "written": written, "lookAgain": look, "url": ""}, **extra)

    def write_record(self):
        lines = ["projects:"]
        for name, keys in self.projects.items():
            lines += ["  %s:" % name, "    path: %s" % name]
            lines += ["    %s: %s" % (k, v) for k, v in keys.items()]
        (self.tmp / "mani.yaml").write_text("\n".join(lines) + "\n")

    def run(self, *args):
        self.write_record()
        return subprocess.run([sys.executable, str(TOOL), "unlanded", "--now", NOW, *args], cwd=self.tmp,
                              env=self.env, capture_output=True, text=True)

    def out(self, *args):
        p = self.run(*args)
        assert p.returncode == 0, p.stderr
        return p.stdout


@pytest.fixture
def w(tmp_path):
    return World(tmp_path)


def line(out, branch):
    found = [x for x in out.splitlines() if x.split()[1:2] == [branch]]
    assert len(found) == 1, "want one line for %s in:\n%s" % (branch, out)
    return found[0]


def under(out, seat):
    """The indented lines under SEAT's heading."""
    lines = out.splitlines()
    got = []
    for x in lines[lines.index(seat) + 1:]:
        if not x.startswith("  "):
            break
        got.append(x.strip())
    return got


# -- 1: the list ----------------------------------------------------------------------------------

def test_lists_each_forge_branch_off_the_default_with_commit_age_seat_and_no_reason(w):
    a = w.repo("alpha", canonical="alpha-canonical")
    sha = w.pushed(a, "feat", at=T - 3 * DAY)
    w.git(a, "update-ref", "refs/remotes/origin/merged", "main")          # on the default branch
    w.git(a, "symbolic-ref", "refs/remotes/origin/HEAD", "refs/remotes/origin/main")
    w.git(a, "branch", "local-only", sha)                                 # not on the forge
    w.git(a, "update-ref", "refs/heads/main", sha)          # landed here, not yet on the forge's main
    (a / ".git" / "FETCH_HEAD").write_text("")
    os.utime(a / ".git" / "FETCH_HEAD", (T - 2 * DAY, T - 2 * DAY))
    out = w.out()
    assert under(out, "alpha-canonical") == [
        "alpha feat %s 3d alpha-canonical: NO REASON" % sha[:8], "1 branch"]
    assert "alpha: last fetch 2026-11-29T10:00Z" in out


def test_the_seat_is_the_one_that_writes_the_repository_and_the_default_branch_is_the_records(w):
    a = w.repo("alpha", default="trunk")
    w.projects["alpha"]["branch"] = "trunk"
    w.pushed(a, "feat", default="trunk", at=T - 5 * HOUR)
    w.repo("hub", canonical="hub-canonical", canonicalWrites="[alpha]")
    b = w.repo("beta")
    w.pushed(b, "lone", at=T - 90)
    out = w.out()
    assert line(out, "feat").endswith("5h hub-canonical: NO REASON")
    assert line(out, "lone").endswith("1m no-seat: NO REASON")
    assert "beta: last fetch never" in out


def test_it_changes_nothing(w):
    a = w.repo("alpha", canonical="alpha-canonical")
    w.pushed(a, "feat")
    w.record("alpha-canonical", w.wait(a, "feat", "the review page"))
    w.write_record()

    def state():
        return {str(p): p.lstat().st_mtime_ns for p in w.tmp.rglob("*")
                if p.name not in ("mani.yaml",)}
    before = state()
    w.out()
    assert state() == before


# -- 2: what is left out --------------------------------------------------------------------------

def test_a_branch_land_recorded_at_that_commit_is_left_out(w):
    a = w.repo("alpha", canonical="alpha-canonical")
    done = w.pushed(a, "done")
    moved = w.pushed(a, "moved")
    (a / ".git" / "land").mkdir()
    (a / ".git" / "land" / "landed").write_text(
        "%s %d done\n%s %d moved\n" % (done, T - HOUR, "0" * 40, T - HOUR))
    out = w.out()
    assert " done " not in out and line(out, "moved") and moved[:8] in out


def test_an_upstream_clone_is_left_out_and_said(w):
    a = w.repo("alpha", canonical="alpha-canonical")
    b = w.repo("vendored", tags="[upstream]")
    w.pushed(a, "feat")
    w.pushed(b, "theirs")
    out = w.out()
    assert "theirs" not in out and "1 repository left out, tagged upstream" in out
    assert "theirs" in w.out("--skip-tag", "nothing")


# -- 3: the count ---------------------------------------------------------------------------------

def test_each_seat_has_a_count_and_more_than_the_limit_is_marked(w):
    a = w.repo("alpha", canonical="alpha-canonical")
    b = w.repo("beta", canonical="beta-canonical")
    for n in ("one", "two", "three"):
        w.pushed(a, n)
    for n in ("four", "five"):
        w.pushed(b, n)
    out = w.out()
    assert under(out, "alpha-canonical")[-1] == "3 branches: MORE THAN 2"
    assert under(out, "beta-canonical")[-1] == "2 branches"
    w.config.write_text("unlanded-limit = 1\n")
    assert under(w.out(), "beta-canonical")[-1] == "2 branches: MORE THAN 1"
    w.config.write_text("unlanded-limit = 3\n")
    assert under(w.out(), "alpha-canonical")[-1] == "3 branches"


def test_a_limit_that_is_no_number_is_refused(w):
    w.config.write_text("unlanded-limit = two\n")
    p = w.run()
    assert p.returncode == 2 and "unlanded-limit" in p.stderr and p.stdout == ""


# -- 4: what a branch waits for -------------------------------------------------------------------

def test_what_land_waits_wrote_is_shown_and_the_last_record_counts(w):
    a = w.repo("alpha", canonical="alpha-canonical")
    w.pushed(a, "feat")

    def land_waits(*args, at):
        p = subprocess.run([sys.executable, str(BIN / "executable_land"), "waits", "feat", "--as", "alpha-canonical", *args],
                           cwd=a, env=dict(w.env, FLEET_IDLE_NOW=str(at)), capture_output=True, text=True)
        assert p.returncode == 0, p.stderr
    land_waits("--for", "the first page", "--look-again", "11:00", at=T - 2 * HOUR)
    land_waits("--for", "the word to land", "--look-again", "12:00", at=T - HOUR)
    assert line(w.out(), "feat").endswith(
        "alpha-canonical: waits for the word to land, look again Tue 2026-12-01 12:00 UTC")
    land_waits("--clear", at=T - 60)
    assert line(w.out(), "feat").endswith("alpha-canonical: NO REASON")


def test_the_latest_record_counts_across_folders_and_names_another_writer(w):
    a = w.repo("alpha", canonical="alpha-canonical")
    w.pushed(a, "feat")
    w.record("alpha-canonical", w.wait(a, "feat", "the older page", written=T - 2 * HOUR))
    # another clone of the same forge repository: matched by origin's address without its user part
    w.record("builder-a", w.wait(a, "feat", "the newer page", written=T - HOUR, repo="/elsewhere/.git",
                                 url="https://forge.example.invalid/alpha.git"))
    got = line(w.out(), "feat")
    assert "waits for the newer page" in got and got.endswith("(recorded by builder-a)")


def test_a_wait_of_another_repository_or_branch_is_not_this_ones(w):
    a = w.repo("alpha", canonical="alpha-canonical")
    w.pushed(a, "feat")
    w.record("alpha-canonical", w.wait(a, "other", "a page"),
             w.wait(a, "feat", "a page", repo="/elsewhere/.git", url="https://forge.example.invalid/beta.git"))
    assert line(w.out(), "feat").endswith("NO REASON")


def test_a_wait_past_its_time_is_shown_as_passed_and_is_no_reason(w):
    a = w.repo("alpha", canonical="alpha-canonical")
    w.pushed(a, "feat")
    w.record("alpha-canonical", w.wait(a, "feat", "the word to land", written=T - 3 * HOUR, look=T - HOUR))
    assert line(w.out(), "feat").endswith(
        "alpha-canonical: NO REASON, the time to look again passed (Tue 2026-12-01 09:00 UTC); "
        "it waited for the word to land")


@pytest.mark.parametrize("bad", [
    "not json", "[1]", {"kind": "wait"}, {"for": ""}, {"for": "waits on Alex"}, {"lookAgain": "soon"},
    {"lookAgain": T + 3 * DAY}, {"written": T + HOUR, "lookAgain": T + 2 * HOUR}, {"kind": "clear", "written": None},
], ids=["text", "list", "bare", "empty", "person-only", "no-time", "too-far", "future", "clear-undated"])
def test_a_malformed_record_counts_for_nothing(w, bad):
    a = w.repo("alpha", canonical="alpha-canonical")
    w.pushed(a, "feat")
    w.config.write_text("person-name = Alex\n")
    good = w.wait(a, "feat", "the review page", written=T - 2 * HOUR)
    if not isinstance(bad, str) and bad != {"kind": "wait"}:
        bad = dict(w.wait(a, "feat", "a bad page"), **bad)       # later than the good one, but for its fault
    w.record("alpha-canonical", good, bad)
    assert "waits for the review page" in line(w.out(), "feat")


@pytest.mark.parametrize("plant", ["file-link", "folder-link", "hard-link"])
def test_a_planted_record_counts_for_nothing(w, plant):
    a = w.repo("alpha", canonical="alpha-canonical")
    w.pushed(a, "feat")
    (w.tmp / "away").mkdir()
    planted = w.tmp / "away" / "waits.jsonl"
    planted.write_text(json.dumps(w.wait(a, "feat", "a planted page")) + "\n")
    if plant == "folder-link":
        (w.requests / "alpha-canonical").symlink_to(w.tmp / "away")
    else:
        (w.requests / "alpha-canonical").mkdir()
        target = w.requests / "alpha-canonical" / "waits.jsonl"
        target.symlink_to(planted) if plant == "file-link" else os.link(planted, target)
    assert line(w.out(), "feat").endswith("NO REASON")


def test_text_from_a_record_is_one_printable_line(w):
    a = w.repo("alpha", canonical="alpha-canonical")
    w.pushed(a, "feat")
    w.record("alpha-canonical", w.wait(a, "feat", "a page\n  alpha forged \x1b[31mline"))
    out = w.out()
    assert "\x1b" not in out and "waits for a page alpha forged [31mline" in line(out, "feat")


# -- 5: what cannot be read -----------------------------------------------------------------------

def test_a_repository_that_cannot_be_read_is_named_and_the_rest_print(w):
    a = w.repo("alpha", canonical="alpha-canonical")
    w.pushed(a, "feat")
    w.project("absent")
    w.project("plain").mkdir(parents=True)
    n = w.repo("no-main")
    w.git(n, "update-ref", "-d", "refs/remotes/origin/main")
    b = w.repo("broken-ledger", canonical="beta-canonical")
    w.pushed(b, "kept")
    (b / ".git" / "land").mkdir()
    (b / ".git" / "land" / "landed").symlink_to(w.tmp / "nowhere")
    out = w.out()
    assert line(out, "feat") and line(out, "kept")
    assert "absent: not read: there is no folder " in out
    assert "plain: not read: " in out and "not a git repository" in out, out
    assert "no-main: not read: " in out and "origin/main" in out
    assert "broken-ledger: its record of landed branches is not read" in out


if __name__ == "__main__":
    sys.exit(pytest.main([__file__, "-q", "-p", "no:cacheprovider", *sys.argv[1:]]))
