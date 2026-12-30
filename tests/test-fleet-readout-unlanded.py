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
FLEET_READOUT_TOOL, FLEET_QUEUE_TOOL and FLEET_BRANCH_GONE_TOOL point the suite at modified copies."""
import datetime
import hashlib
import json
import os
import shutil
import subprocess
import sys
import time
from pathlib import Path

import pytest
from source_dir import source_path  # noqa: E402

HERE = Path(__file__).resolve().parent
BIN = HERE.parent / source_path("private_dot_local") / "bin"
TOOL = Path(os.environ.get("FLEET_READOUT_TOOL") or BIN / "executable_fleet-readout")
QUEUE_TOOL = Path(os.environ.get("FLEET_QUEUE_TOOL") or BIN / "executable_fleet-canonicals-queue")
GONE_TOOL = Path(os.environ.get("FLEET_BRANCH_GONE_TOOL") or BIN / "executable_git-branch-gone")
FETCH_BASE = BIN / "executable_wt-fetch-base"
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
                        FLEET_QUEUE_TOOL=str(QUEUE_TOOL), FLEET_BRANCH_GONE_TOOL=str(GONE_TOOL), GIT_CONFIG_GLOBAL="/dev/null", GIT_CONFIG_NOSYSTEM="1",
                        GIT_AUTHOR_NAME="t", GIT_AUTHOR_EMAIL="t@example.invalid",
                        GIT_COMMITTER_NAME="t", GIT_COMMITTER_EMAIL="t@example.invalid")
        # No automatic maintenance or gc: git starts them in the background after some commands, and their
        # lock files then come and go while a case copies a git folder.
        self.env.update({"GIT_CONFIG_COUNT": "2",
                         "GIT_CONFIG_KEY_0": "maintenance.auto", "GIT_CONFIG_VALUE_0": "false",
                         "GIT_CONFIG_KEY_1": "gc.auto", "GIT_CONFIG_VALUE_1": "0"})

    def project(self, name, **keys):
        self.projects[name] = keys
        return self.devel / name

    def git(self, repo, *args, at=T - DAY, stdin=None, **more):
        env = dict(self.env, GIT_AUTHOR_DATE="%d +0000" % at, GIT_COMMITTER_DATE="%d +0000" % at, **more)
        p = subprocess.run(["git", "-c", "commit.gpgsign=false", *args], cwd=repo, env=env,
                           capture_output=True, text=True, input=stdin)
        assert p.returncode == 0, p.stderr
        return p.stdout.strip()

    def repo(self, name, default="main", **keys):
        path = self.project(name, **keys)
        path.mkdir(parents=True)
        self.git(path, "init", "-q", "-b", default)
        self.git(path, "commit", "-qm", "base", "--allow-empty", at=T - 30 * DAY)
        self.git(path, "remote", "add", "origin", "https://someone@forge.example.invalid/%s.git" % name)
        self.git(path, "update-ref", "refs/remotes/origin/" + default, "HEAD")
        fetched(path, HOUR)
        return path

    def commit(self, repo, parents, files, at=T - DAY):
        """A commit on PARENTS: the first one's tree with FILES ({name: text}) written over it."""
        index = {"GIT_INDEX_FILE": str(self.tmp / "index")}
        self.git(repo, "read-tree", parents[0], **index)
        for name, text in files.items():
            blob = self.git(repo, "hash-object", "-w", "--stdin", stdin=text)
            self.git(repo, "update-index", "--add", "--cacheinfo", "100644,%s,%s" % (blob, name), **index)
        tree = self.git(repo, "write-tree", **index)
        return self.git(repo, "commit-tree", *(x for p in parents for x in ("-p", p)), "-m", "c", tree, at=at)

    def forge(self, repo, branch, sha):
        self.git(repo, "update-ref", "refs/remotes/origin/" + branch, sha)
        return sha

    def pushed(self, repo, branch, at=T - DAY, default="main"):
        """A commit on the default branch's tip, with a file of its own, that only origin/BRANCH holds."""
        sha = self.commit(repo, [default], {branch.replace("/", "-"): branch}, at=at)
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

    def run(self, *args, tool=TOOL):
        self.write_record()
        return subprocess.run([sys.executable, str(tool), "unlanded", "--now", NOW, *args], cwd=self.tmp,
                              env=self.env, capture_output=True, text=True)

    def out(self, *args):
        p = self.run(*args)
        assert p.returncode == 0, p.stderr
        return p.stdout


def fetched(repo, ago):
    """REPO's copy of its remote, as last fetched AGO seconds before the clock."""
    (repo / ".git" / "FETCH_HEAD").write_text("")
    os.utime(repo / ".git" / "FETCH_HEAD", (T - ago, T - ago))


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
        "alpha feat %s 3d alpha-canonical: NO REASON" % sha[:8],
        "1 branch; old copy: alpha, last fetched 2026-11-29T10:00Z"]
    assert "alpha: last fetch 2026-11-29T10:00Z" in out


def test_the_seat_is_the_one_that_writes_the_repository_and_the_default_branch_is_the_records(w):
    a = w.repo("alpha", default="trunk")
    w.projects["alpha"]["branch"] = "trunk"
    w.pushed(a, "feat", default="trunk", at=T - 5 * HOUR)
    w.repo("hub", canonical="hub-canonical", canonicalWrites="[alpha]")
    b = w.repo("beta")
    w.pushed(b, "lone", at=T - 90)
    (b / ".git" / "FETCH_HEAD").unlink()
    out = w.out()
    assert line(out, "feat").endswith("5h hub-canonical: NO REASON")
    assert line(out, "lone").endswith("1m no-seat: NO REASON")
    assert "beta: last fetch never" in out


def test_it_changes_nothing(w):
    a = w.repo("alpha", canonical="alpha-canonical")
    w.pushed(a, "feat")
    w.forge(a, "main", w.commit(a, ["main"], {"later": "main moved too"}))
    w.record("alpha-canonical", w.wait(a, "feat", "the review page"))
    w.write_record()

    def state():
        # Git renews the time of an object it was about to write and found, so an object's time is not compared.
        return {str(p): 0 if "objects" in p.parts else p.lstat().st_mtime_ns for p in w.tmp.rglob("*")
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


# -- 2b: what is already in the default branch ----------------------------------------------------

def squashed(w, repo, branch="squashed"):
    """origin/BRANCH holds two commits; origin/main holds both as one, and then more."""
    one = w.commit(repo, ["refs/remotes/origin/main"], {branch: "1\n"})
    two = w.forge(repo, branch, w.commit(repo, [one], {branch: "1\n2\n"}))
    main = w.commit(repo, ["refs/remotes/origin/main"], {branch: "1\n2\n"})
    w.forge(repo, "main", w.commit(repo, [main], {"after-" + branch: "later\n"}))
    return two


def picked(w, repo):
    """origin/picked holds one commit; origin/main holds the same patch, and then changed the same line."""
    w.forge(repo, "picked", w.commit(repo, ["refs/remotes/origin/main"], {"picked": "theirs\n"}))
    main = w.commit(repo, ["refs/remotes/origin/main"], {"picked": "theirs\n"}, at=T - HOUR)
    w.forge(repo, "main", w.commit(repo, [main], {"picked": "changed since\n"}))


def merged_with_an_edit(w, repo):
    """origin/merged holds a commit and then a merge of origin/main with an edit made in the merge itself;
    origin/main then took the commit as the same patch."""
    one = w.commit(repo, ["refs/remotes/origin/main"], {"merged": "work\n"})
    other = w.commit(repo, ["refs/remotes/origin/main"], {"other": "main moved\n"})
    w.forge(repo, "merged", w.commit(repo, [one, other], {"other": "main moved\n", "in-the-merge": "only here\n"}))
    w.forge(repo, "main", w.commit(repo, [other], {"merged": "work\n"}, at=T - HOUR))


def test_a_branch_with_content_only_in_a_merge_commit_is_listed(w):
    a = w.repo("alpha", canonical="alpha-canonical")
    merged_with_an_edit(w, a)
    out = w.out()
    assert line(out, "merged") and "left out, integrated" not in out


def test_a_branch_that_differs_from_the_default_in_whitespace_alone_is_listed(w):
    a = w.repo("alpha", canonical="alpha-canonical")
    w.forge(a, "indented", w.commit(a, ["refs/remotes/origin/main"], {"code": "if x:\n    y()\n    z()\n"}))
    w.forge(a, "main", w.commit(a, ["refs/remotes/origin/main"], {"code": "if x:\n    y()\nz()\n"},
                                at=T - HOUR))
    out = w.out()
    assert line(out, "indented") and "left out, integrated" not in out


def test_a_branch_the_default_branch_already_holds_is_left_out_and_counted(w):
    a = w.repo("alpha", canonical="alpha-canonical")
    squashed(w, a)
    picked(w, a)
    w.pushed(a, "feat")
    out = w.out()
    assert "squashed " not in out and " picked " not in out
    assert under(out, "alpha-canonical")[-1] == "1 branch"
    assert ("2 branches left out, integrated into the default branch by git-branch-gone's tests: "
            "cherry 1, merge-tree 1") in out, out


def test_a_squash_merged_branch_is_found_where_the_object_folder_is_read_only(w):
    a = w.repo("alpha", canonical="alpha-canonical")
    squashed(w, a)
    # Two merge bases, so that Git has to write an object of its own to merge: the branch and the default
    # branch each merged the same two commits, and the default branch then took the branch's work as one.
    root = w.commit(a, ["refs/remotes/origin/main"], {"a": "1", "b": "1"})
    left, right = w.commit(a, [root], {"a": "2"}), w.commit(a, [root], {"b": "2"})
    ours = w.commit(a, [left, right, "refs/remotes/origin/main"], {"b": "2", "ours": "x"})
    theirs = w.commit(a, [right, left], {"a": "2", "theirs": "x"})
    one = w.commit(a, [theirs], {"c": "1"})
    w.forge(a, "crossed", w.commit(a, [one], {"d": "2"}))
    main = w.commit(a, [ours], dict({"c": "1", "d": "2", "theirs": "x", "a": "2"}))
    w.forge(a, "main", main)
    objects = a / ".git" / "objects"
    folders = [objects, *(p for p in objects.rglob("*") if p.is_dir())]
    for d in folders:
        d.chmod(0o555)
    try:
        out = w.out()
    finally:
        for d in folders:
            d.chmod(0o755)
    assert "crossed " not in out and "squashed " not in out, out
    assert "2 branches left out" in out, out


def failing_git(w, word):
    """A `git` first on PATH that fails as Git does on a fatal error when an argument holds WORD."""
    real = shutil.which("git", path=w.env["PATH"])
    fake = w.bin / "git"
    fake.write_text("#!%s\nimport os, sys\nif any(%r in a for a in sys.argv[1:]):\n    sys.exit(128)\n"
                    "os.execv(%r, ['git', *sys.argv[1:]])\n" % (sys.executable, word, real))
    fake.chmod(0o755)


@pytest.mark.parametrize("word,make,branch", [
    ("cherry", picked, "picked"), ("--merges", picked, "picked"), ("merge-tree", squashed, "squashed"), ("^{tree}", squashed, "squashed"),
], ids=["cherry", "merges", "merge-tree", "tree"])
def test_a_git_error_in_a_test_never_counts_as_integrated(w, word, make, branch):
    a = w.repo("alpha", canonical="alpha-canonical")
    make(w, a)
    w.write_record()
    failing_git(w, word)
    out = w.out()
    assert line(out, branch) and "left out, integrated" not in out


def test_a_missing_object_is_not_fetched_and_the_branch_stays(w):
    a = w.repo("alpha", canonical="alpha-canonical")
    # Both sides changed one file, in lines far apart, so merging it takes the text of the branch's copy.
    start = w.forge(a, "main", w.commit(a, ["main"], {"f": "a\nb\nc\nd\ne\nf\ng\n"}))
    w.forge(a, "squashed", w.commit(a, [start], {"f": "A\nb\nc\nd\ne\nf\ng\n"}))
    w.forge(a, "main", w.commit(a, [start], {"f": "A\nb\nc\nd\ne\nf\nG\n"}))
    w.write_record()
    assert "1 branch left out" in w.out()
    copy = w.tmp / "promisor"
    shutil.copytree(a, copy)
    for key, value in (("core.repositoryformatversion", "1"), ("extensions.partialClone", "lazy"),
                       ("remote.lazy.url", str(copy)), ("remote.lazy.promisor", "true")):
        w.git(a, "config", key, value)
    blob = w.git(a, "rev-parse", "refs/remotes/origin/squashed:f")
    (a / ".git" / "objects" / blob[:2] / blob[2:]).unlink()
    w.git(copy, "config", "uploadpack.allowAnySHA1InWant", "true")
    assert line(w.out(), "squashed")


def test_without_git_branch_gones_code_it_says_so_and_lists_nothing(w):
    a = w.repo("alpha", canonical="alpha-canonical")
    w.pushed(a, "feat")
    (w.tmp / "alone").mkdir()
    shutil.copy(TOOL, w.tmp / "alone" / "fleet-readout")
    del w.env["FLEET_BRANCH_GONE_TOOL"]
    p = w.run(tool=w.tmp / "alone" / "fleet-readout")
    assert p.returncode == 2 and p.stdout == "" and "git-branch-gone is not installed" in p.stderr, p.stderr


def test_without_worktree_removables_code_it_says_so_and_lists_nothing(w):
    a = w.repo("alpha", canonical="alpha-canonical")
    w.pushed(a, "feat")
    (w.tmp / "alone").mkdir()
    shutil.copy(GONE_TOOL, w.tmp / "alone" / "git-branch-gone")
    w.env["FLEET_BRANCH_GONE_TOOL"] = str(w.tmp / "alone" / "git-branch-gone")
    p = w.run()
    assert p.returncode == 2 and p.stdout == "" and "worktree-removable is not installed" in p.stderr, p.stderr


@pytest.mark.parametrize("content", ["", "def picked(:\n", "def picked(run, ref, head):\n    return True\n"],
                         ids=["empty", "broken", "older"])
def test_with_a_half_applied_worktree_removable_it_says_so_and_lists_nothing(w, content):
    a = w.repo("alpha", canonical="alpha-canonical")
    w.pushed(a, "feat")
    (w.tmp / "alone").mkdir()
    shutil.copy(GONE_TOOL, w.tmp / "alone" / "git-branch-gone")
    (w.tmp / "alone" / "worktree-removable").write_text(content)
    w.env["FLEET_BRANCH_GONE_TOOL"] = str(w.tmp / "alone" / "git-branch-gone")
    p = w.run()
    assert p.returncode == 2 and p.stdout == "" and "worktree-removable" in p.stderr, p.stderr
    assert "Traceback" not in p.stderr, p.stderr


def test_a_missing_object_is_not_fetched_to_compare_a_picked_commit(w):
    a = w.repo("alpha", canonical="alpha-canonical")
    picked(w, a)
    w.write_record()
    assert "1 branch left out" in w.out()
    copy = w.tmp / "promisor"
    shutil.copytree(a, copy)
    for key, value in (("core.repositoryformatversion", "1"), ("extensions.partialClone", "lazy"),
                       ("remote.lazy.url", str(copy)), ("remote.lazy.promisor", "true")):
        w.git(a, "config", key, value)
    blob = w.git(a, "rev-parse", "refs/remotes/origin/picked:picked")
    (a / ".git" / "objects" / blob[:2] / blob[2:]).unlink()
    w.git(copy, "config", "uploadpack.allowAnySHA1InWant", "true")
    assert line(w.out(), "picked")


# -- 2c: a branch another waiting branch contains ------------------------------------------------

def stack(w, repo, *branches, on="refs/remotes/origin/main"):
    """Each branch one commit on the one before it."""
    for b in branches:
        on = w.forge(repo, b, w.commit(repo, [on], {b: b}))
    return on


def shape(out, seat):
    """SEAT's lines as (depth, branch), then its count line."""
    lines = out.splitlines()
    got = []
    for x in lines[lines.index(seat) + 1:]:
        if not x.startswith("  "):
            break
        words = x.split()
        if words[0] == "alpha":
            got.append(((len(x) - len(x.lstrip())) // 2, words[1]))
        else:
            got.append(x.strip())
    return got


def test_a_chain_prints_under_the_outermost_and_only_that_one_counts(w):
    a = w.repo("alpha", canonical="alpha-canonical")
    stack(w, a, "c-bottom", "a-middle", "b-top")      # the middle one is first by name
    w.config.write_text("unlanded-limit = 1\n")
    assert shape(w.out(), "alpha-canonical") == [
        (1, "b-top"), (2, "a-middle"), (2, "c-bottom"), "1 branch, 2 contained and not counted"]
    w.pushed(a, "other")
    assert shape(w.out(), "alpha-canonical")[-1] == "2 branches, 2 contained and not counted: MORE THAN 1"


def test_a_branch_two_waiting_branches_contain_prints_once(w):
    a = w.repo("alpha", canonical="alpha-canonical")
    base = stack(w, a, "base")
    stack(w, a, "right", on=base)
    stack(w, a, "left", on=base)
    assert shape(w.out(), "alpha-canonical") == [
        (1, "left"), (2, "base"), (1, "right"), "2 branches, 1 contained and not counted"]


def test_of_two_branches_at_one_commit_the_first_by_name_is_the_outer_one(w):
    a = w.repo("alpha", canonical="alpha-canonical")
    sha = stack(w, a, "zeta")
    w.forge(a, "eta", sha)
    assert shape(w.out(), "alpha-canonical") == [
        (1, "eta"), (2, "zeta"), "1 branch, 1 contained and not counted"]


def test_a_branch_left_out_is_never_the_one_another_prints_under(w):
    a = w.repo("alpha", canonical="alpha-canonical")
    done = stack(w, a, "inner-of-landed", "landed")
    (a / ".git" / "land").mkdir()
    (a / ".git" / "land" / "landed").write_text("%s %d landed\n" % (done, T - HOUR))
    inner = w.forge(a, "inner", w.commit(a, ["refs/remotes/origin/main"], {"f": "first"}))
    w.forge(a, "outer", w.commit(a, [inner], {"f": "second"}))
    main = w.commit(a, ["refs/remotes/origin/main"], {"f": "second"})
    w.forge(a, "main", main)
    out = w.out()
    assert shape(out, "alpha-canonical") == [(1, "inner"), (1, "inner-of-landed"), "2 branches"], out


def test_a_contained_branch_keeps_its_own_facts(w):
    a = w.repo("alpha", canonical="alpha-canonical")
    inner = w.forge(a, "inner", w.commit(a, ["main"], {"i": "i"}, at=T - 3 * DAY))
    w.forge(a, "outer", w.commit(a, [inner], {"o": "o"}, at=T - 5 * HOUR))
    w.record("alpha-canonical", w.wait(a, "inner", "the review page"))
    out = w.out()
    assert line(out, "inner") == ("    alpha inner %s 3d alpha-canonical: waits for the review page, look again "
                                  "Tue 2026-12-01 11:00 UTC" % inner[:8])
    assert line(out, "outer").endswith("5h alpha-canonical: NO REASON")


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


def clear(at, branch, written=T - 60, **extra):
    return dict({"kind": "clear", "repo": str(at / ".git"), "branch": branch, "written": written, "url": ""}, **extra)


def test_a_clear_ends_only_a_wait_from_the_same_folder(w):
    a = w.repo("alpha", canonical="alpha-canonical")
    w.pushed(a, "feat")
    w.record("alpha-canonical", w.wait(a, "feat", "the older page", written=T - 2 * HOUR))
    w.record("beta-canonical", clear(a, "feat"))
    got = line(w.out(), "feat")
    assert "waits for the older page" in got and "recorded by" not in got, got
    w.record("builder-a", w.wait(a, "feat", "the newer page", written=T - 30 * 60))
    assert "waits for the newer page" in line(w.out(), "feat")
    w.record("builder-a", clear(a, "feat", written=T - 20))
    assert "waits for the older page" in line(w.out(), "feat")
    w.record("alpha-canonical", clear(a, "feat", written=T - 10))
    assert line(w.out(), "feat").endswith("alpha-canonical: NO REASON")


def test_a_seats_count_says_when_a_copy_it_rests_on_is_old(w):
    a = w.repo("alpha", canonical="alpha-canonical")
    b = w.repo("beta", canonicalWrites="[]")
    w.repo("hub", canonical="hub-canonical", canonicalWrites="[beta]")
    n = w.repo("never", canonical="never-canonical")
    for repo in (a, b, n):
        w.pushed(repo, "feat")
    (n / ".git" / "FETCH_HEAD").unlink()
    fetched(a, DAY - 60)
    fetched(b, DAY + 60)
    out = w.out()
    assert under(out, "alpha-canonical")[-1] == "1 branch"
    assert under(out, "hub-canonical")[-1] == "1 branch; old copy: beta, last fetched 2026-11-30T09:59Z"
    assert under(out, "never-canonical")[-1] == "1 branch; old copy: never, never fetched"


def marker(w, repo):
    """The file `wt-fetch-base` keeps for REPO."""
    name = hashlib.sha256(os.fsencode(os.path.realpath(repo / ".git"))).hexdigest()
    return w.tmp / "home" / ".local" / "state" / "wt-fetch-base" / name


def test_a_fetch_by_wt_fetch_base_counts_as_the_last_fetch(w):
    a = w.repo("alpha")
    w.pushed(a, "topic")
    (a / ".git" / "FETCH_HEAD").unlink()
    w.git(w.tmp, "init", "-q", "--bare", str(w.tmp / "forge.git"))
    w.git(a, "remote", "set-url", "origin", str(w.tmp / "forge.git"))
    w.git(a, "config", "fetch-base.enabled", "true")
    before = int(time.time())
    done = subprocess.run([sys.executable, str(FETCH_BASE), "pre-switch", "new"], cwd=a, env=w.env,
                          capture_output=True, text=True)
    assert done.returncode == 0 and marker(w, a).is_file(), done.stderr
    assert not (a / ".git" / "FETCH_HEAD").exists(), "the fixture"
    w.git(a, "remote", "set-url", "origin", "https://someone@forge.example.invalid/alpha.git")
    out = w.out()
    stamp = out.split("alpha: last fetch ")[1].splitlines()[0]
    assert stamp != "never", out
    at = datetime.datetime.strptime(stamp, "%Y-%m-%dT%H:%MZ").replace(tzinfo=datetime.timezone.utc)
    assert before - 60 <= at.timestamp() <= time.time(), out


@pytest.mark.parametrize("record, head, want", [
    (HOUR, 2 * DAY, HOUR), (2 * DAY, HOUR, HOUR), (HOUR, None, HOUR)])
def test_the_last_fetch_is_the_newer_of_fetch_head_and_the_record(w, record, head, want):
    a = w.repo("alpha")
    w.pushed(a, "topic")
    if head is None:
        (a / ".git" / "FETCH_HEAD").unlink()
    else:
        fetched(a, head)
    marker(w, a).parent.mkdir(parents=True)
    marker(w, a).write_text("origin %d\n" % (T - record))
    stamp = datetime.datetime.fromtimestamp(T - want, datetime.timezone.utc).strftime("%Y-%m-%dT%H:%MZ")
    assert "alpha: last fetch " + stamp in w.out()


@pytest.mark.parametrize("plant", ["a link", "a linked folder", "a fifo", "another remote", "no number", "too large"])
def test_a_record_that_cannot_be_trusted_is_not_read(w, plant):
    a = w.repo("alpha")
    w.pushed(a, "topic")
    (a / ".git" / "FETCH_HEAD").unlink()
    f = marker(w, a)
    good = "origin %d\n" % (T - HOUR)
    other = w.tmp / "elsewhere"
    other.mkdir()
    if plant == "a linked folder":
        f.parent.parent.mkdir(parents=True)
        f.parent.symlink_to(other)
        (other / f.name).write_text(good)
    else:
        f.parent.mkdir(parents=True)
    if plant == "a link":
        (other / "record").write_text(good)
        f.symlink_to(other / "record")
    elif plant == "a fifo":
        os.mkfifo(f)
    elif plant != "a linked folder":
        f.write_text({"another remote": "mirror %d\n" % (T - HOUR), "no number": "origin soon\n",
                      "too large": "origin 999999999999\n"}[plant])
    assert "alpha: last fetch never" in w.out()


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
