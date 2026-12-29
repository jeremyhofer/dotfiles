#!/usr/bin/env -S uv run --script
# /// script
# requires-python = ">=3.15"
# dependencies = ["pytest==8.4.2"]
# ///
"""Tests for the order of a seat's start in `fleet-canonicals`: the checkout is updated first, the handoff
is checked after it, and nothing updates it a second time. That is `up`, `resume-at` and `init --up`.
`refresh` checks, stops, then updates and launches; its cases here hold it to that. Where its launch
folder is missing, it updates first, before the check and the stop.

Run: python3 tests/apply-suites.py run test-fleet-canonicals-update-order.py
 or: uv run --script tests/test-fleet-canonicals-update-order.py [-k <pattern>]

Every case drives the real tool as a process, in the fixtures of tests/test-fleet-canonicals.py (its `fx`
fixture is used here as it is). The seat is `delta-canonical`, whose launch directory `proj` is a real
repository that also holds the handoffs. The `fleet-repo` stand-in runs a real `git merge --ff-only`, and
the `claude` stand-in records each call beside the updates, so a case can assert their order.
"""
import importlib.machinery
import importlib.util
import json
import os
import subprocess
import sys
import time
from pathlib import Path

import pytest
from source_dir import source_path  # noqa: E402

HERE = Path(__file__).resolve().parent


def _load():
    spec = importlib.util.spec_from_file_location("tests_fleet_canonicals", HERE / "test-fleet-canonicals.py")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


T = _load()
world, fx = T.world, T.fx

SEAT = "delta-canonical"
SID = "delta-session"
FORMS = HERE.parent / source_path("dot_config") / "handing-over-work" / "forms.json"
DRAFT = ("## What follows\n\n**What follows this park: (1) refresh now.**\n\n## Read first\n\n%s\n\n"
         "## Next step\n\nGo on.\n\n## Not written elsewhere\n\nNothing.\n")
# Every call of either stand-in adds one line, in order: "update <directory>", "claude <arguments>".
# The update runs Git only inside the fixture. The folder the tool was started in is the checkout under test:
# Git there would fetch and merge for real, should the tool ever run the update in it again.
UPDATE = """#!%s
import os, subprocess, sys
if "--from" in sys.argv:
    os.chdir(sys.argv[sys.argv.index("--from") + 1])
with open(%%r, "a") as fh:
    fh.write("update %%%%s\\n" %%%% os.path.basename(os.getcwd()))
here, fixture = os.path.realpath("."), os.path.realpath(%%r)
inside = os.path.commonpath([here, fixture]) == fixture
if inside and os.path.isdir(".git") and subprocess.run(["git", "remote", "get-url", "origin"], capture_output=True).returncode == 0:
    subprocess.run(["git", "fetch", "-q", "origin"], check=True)
    subprocess.run(["git", "merge", "-q", "--ff-only", "origin/main"], check=True)
""" % sys.executable
CLAUDE = """#!%s
import glob, os, sys
args = sys.argv[1:]
with open(%%r, "a") as fh:
    fh.write("claude %%%%s\\n" %%%% " ".join(args).replace("\\n", " "))
if args[:1] == ["rm"]:
    with open(%%r, "w") as fh:
        fh.write("[]")
    for record in glob.glob(%%r):
        os.unlink(record)
""" % sys.executable


class World:
    """The seat's checkout, its handoffs, its earlier session and the two stand-ins."""

    def __init__(self, fx):
        self.fx = fx
        self.proj = fx.T / "proj"
        self.handoffs = self.proj / "handoffs"
        self.events = fx.T / "events.log"
        self.agents = fx.T / "order-agents.json"
        self.events.write_text("")
        self.agents.write_text("[]")
        self.handoffs.mkdir(parents=True, exist_ok=True)
        (fx.state / (SEAT + ".handoff")).unlink()
        self.update = self.script("update-stub", UPDATE % (str(self.events), str(fx.T)))
        self.claude = self.script("claude-order-stub", CLAUDE % (str(self.events), str(self.agents), str(fx.pids / "*.json")))

    def script(self, name, text):
        p = self.fx.T / name
        p.write_text(text)
        p.chmod(0o755)
        return p

    def run(self, *args, env=None):
        e = {"FLEET_REPO_CMD": self.update, "FLEET_CLAUDE_CMD": self.claude, "FLEET_HANDOFFS_DIR": self.handoffs,
             "FLEET_HANDOFFS_SEARCH": self.handoffs, "FLEET_PLACE_COMMIT": "true", "HANDING_OVER_WORK_FORMS": FORMS,
             "FLEET_AGENTS_JSON_CMD": self.fx.cat(self.agents)}
        e.update(env or {})
        return self.fx.run(*args, env=e)

    def git(self, d, *args):
        return subprocess.run(["git", "-C", str(d), *args], check=True, env=self.fx.env, capture_output=True, text=True)

    def park(self, text, stamped):
        """One park as a seat makes it: a draft some minutes old, `stage`, then `place`, which commits it.
        Returns the staged copy's path and bytes."""
        draft = self.fx.T / "draft.md"
        draft.write_text(DRAFT % text)
        os.utime(draft, (stamped - 180, stamped - 180))
        stamp = time.strftime("%Y-%m-%d-%H%M", time.localtime(stamped))
        r = self.run("stage", SEAT, draft, env={"FLEET_STAGE_STAMP": stamp})
        assert r.rc == 0, r.out
        staged = self.fx.state / "handoff-staging" / ("%s-%s-park.md" % (stamp, SEAT))
        data = staged.read_bytes()
        r = self.run("place")
        assert r.rc == 0, r.out
        return staged, data

    def history(self):
        """An old park, the seat's session an hour ago, and that session's own park ten minutes ago. The old
        park's staging copy is still there, which is how the check can date its text when it comes back."""
        self.git(self.fx.T, "init", "-q", "-b", "main", str(self.proj))
        old = self.park("OLD ORIENTATION", self.fx.now - 7200)
        self.session(self.fx.now - 3600)
        self.park("NEW ORIENTATION", self.fx.now - 600)
        old[0].parent.mkdir(parents=True, exist_ok=True)
        old[0].write_bytes(old[1])

    def session(self, start):
        d = self.fx.ftd / "".join(c if c.isascii() and c.isalnum() else "-" for c in os.path.realpath(self.proj))
        d.mkdir(parents=True, exist_ok=True)
        (d / (SID + ".jsonl")).write_text(json.dumps(
            {"type": "user", "isSidechain": False, "timestamp": T.iso(start), "agentName": SEAT},
            separators=(",", ":")) + "\n")

    def running(self):
        """The seat's session is listed as running."""
        self.agents.write_text(json.dumps([{"pid": T.P1, "id": "ddd1", "name": SEAT, "sessionId": SID,
                                            "startedAt": self.fx.now - 3600, "kind": "background", "cwd": "/x",
                                            "status": "idle", "state": "done"}]))

    def upstream(self, rev):
        """The other copy of the repository reverts REV; the next update brings that in."""
        origin = self.fx.T / "origin"
        self.git(self.fx.T, "clone", "-q", str(self.proj), str(origin))
        self.git(origin, "revert", "--no-edit", rev)
        self.git(self.proj, "remote", "add", "origin", str(origin))

    def text(self):
        return (self.handoffs / (SEAT + ".md")).read_text()

    def lines(self):
        return self.events.read_text().splitlines()

    def kinds(self):
        """The events as words: update, launch, rm."""
        words = []
        for line in self.lines():
            if line.startswith("update "):
                words.append("update")
            elif line.startswith("claude rm "):
                words.append("rm")
            elif " --bg " in line + " " or line.startswith("claude --bg"):
                words.append("launch")
        return words


@pytest.fixture
def w(fx):
    return World(fx)


# ---- a revert of the handoff that the update brings in ----

def test_a_revert_that_the_update_brings_in_is_checked_and_refused_by_up(w):
    w.history()
    w.upstream("HEAD")
    assert "NEW ORIENTATION" in w.text()
    r = w.run("up", SEAT)
    assert "OLD ORIENTATION" in w.text(), "the update did not bring the revert in: %s" % r.out
    assert r.rc != 0 and "written BEFORE the session started" in r.out, "the old text passed: %s\n%s" % (r.out, w.lines())
    assert w.kinds() == ["update"], "a refused start launches nothing: %s\n%s" % (w.lines(), r.out)


def test_down_then_up_checks_what_the_update_brings_in(w):
    """The way round the hole of `refresh` that `--help` names."""
    w.history()
    w.upstream("HEAD")
    w.running()
    r = w.run("down", SEAT)
    assert r.rc == 0 and w.kinds() == ["rm"], "%s\n%s" % (r.out, w.lines())
    r = w.run("up", SEAT)
    assert r.rc != 0 and "written BEFORE the session started" in r.out, r.out
    assert w.kinds() == ["rm", "update"], "%s\n%s" % (w.lines(), r.out)


# ---- one update for each start, in one order ----

def test_up_gets_one_update_before_its_check(w):
    w.history()
    r = w.run("up", SEAT)
    assert r.rc == 0, r.out
    assert w.kinds() == ["update", "launch"], "%s\n%s" % (w.lines(), r.out)
    assert r.out.index("handoff  ") < r.out.index("starting "), r.out
    assert "launched %-23s checks " % SEAT in r.out and ", checkout " in r.out, r.out


def test_up_of_several_seats_updates_each_once(w):
    r = w.run("up", "theta-canonical", "zeta-canonical")
    assert r.rc == 0, r.out
    assert [l.split()[1] for l in w.lines() if l.startswith("update ")] == ["theta", "zeta"], w.lines()
    assert w.kinds() == ["update", "launch", "update", "launch"], w.lines()


def test_resume_at_updates_once_before_each_start(w):
    (w.fx.T / "rec.yaml").write_text(T.record_text([s for s in T.RECORD_SEATS if s[0] in ("theta", "zeta")],
                                                  elsewhere=False))
    past = time.strftime("%Y-%m-%d %H:%M:%S", time.localtime(time.time() - 3600))
    r = w.run("resume-at", "--at", past)
    assert w.kinds() == ["update", "launch", "update", "launch"], "%s\n%s" % (w.lines(), r.out)


def unpoint(w, name):
    (w.fx.state / (name + ".handoff")).unlink()


def test_init_up_updates_once_before_the_start(w):
    unpoint(w, "theta-canonical")
    r = w.run("init", "--up", "theta-canonical")
    assert r.rc == 0, r.out
    assert w.kinds() == ["update", "launch"], "%s\n%s" % (w.lines(), r.out)


def test_init_up_checks_the_kickoff_after_the_update(w):
    unpoint(w, "theta-canonical")
    theta = w.fx.T / "theta"
    handoffs = theta / "handoffs"
    w.git(w.fx.T, "init", "-q", "-b", "main", str(theta))
    handoffs.mkdir()
    (handoffs / "kickoff.md").write_text("kickoff\n")
    w.git(theta, "add", ".")
    w.git(theta, "commit", "-q", "-m", "the kickoff")
    w.git(w.fx.T, "clone", "-q", str(theta), str(w.fx.T / "origin"))
    w.git(w.fx.T / "origin", "rm", "-q", "handoffs/kickoff.md")
    w.git(w.fx.T / "origin", "commit", "-q", "-m", "withdraw the kickoff")
    w.git(theta, "remote", "add", "origin", str(w.fx.T / "origin"))
    r = w.run("init", "--up", "--handoff", handoffs / "kickoff.md", "theta-canonical",
              env={"FLEET_HANDOFFS_DIR": handoffs, "FLEET_HANDOFFS_SEARCH": handoffs})
    assert r.rc != 0 and "no such file" in r.out, r.out
    assert w.kinds() == ["update"] and not (w.fx.state / "theta-canonical.handoff").exists(), "%s\n%s" % (w.lines(), r.out)


# ---- no update ----

def test_a_dry_run_of_up_updates_nothing_and_says_what_it_checked(w):
    w.history()
    r = w.run("up", SEAT, "--dry-run")
    assert r.rc == 0 and "as it is before an update" in r.out, r.out
    assert w.lines() == [], w.lines()


def test_init_up_dry_run_updates_nothing_and_says_so(w):
    unpoint(w, "theta-canonical")
    r = w.run("init", "--up", "--dry-run", "theta-canonical")
    assert r.rc == 0 and "as it is before an update" in r.out and w.lines() == [], "%s\n%s" % (r.out, w.lines())


def queue_up(w):
    d = w.fx.T / "requests" / "director-canonical"
    d.mkdir(parents=True)
    (d / "q-1.request.json").write_text(json.dumps({"id": "q-1", "time": w.fx.now, "verb": "up", "name": SEAT,
                                                     "reason": "test", "requester": "director-canonical"}))


def snapshot_unknown(w):
    (w.fx.T / "sessions.json").write_text(json.dumps(
        {"version": 1, "takenAt": w.fx.now, "seats": {SEAT: {"state": "unknown", "why": "x"}}}) + "\n")


def on_demand(w):
    rec = w.fx.T / "rec.yaml"
    rec.write_text(rec.read_text().replace("    canonical: %s\n" % SEAT,
                                           "    canonical: %s\n    canonicalAutostart: false\n" % SEAT))


SKIPS = {
    "running": (lambda w: w.running(), ("up", SEAT), "started 0"),
    "on demand": (on_demand, ("up",), "skipped %-24s on demand" % SEAT),
    "unknown in the snapshot": (snapshot_unknown, ("up", SEAT), "UNKNOWN in the session snapshot"),
    "held by a process": (lambda w: w.fx.live_holder(T.P2, SEAT, SID), ("up", SEAT), "live process"),
    "queued": (queue_up, ("up", SEAT), "the request queue is about to start it"),
    "refresh of a queued seat": (queue_up, ("refresh", SEAT), "the request queue is about to start"),
}


@pytest.mark.parametrize("setup,args,said", list(SKIPS.values()), ids=list(SKIPS))
def test_a_seat_that_is_skipped_or_refused_for_another_reason_gets_no_update(w, setup, args, said):
    w.history()
    setup(w)
    r = w.run(*args)
    assert said in r.out, r.out
    assert "update proj" not in w.lines(), "%s\n%s" % (w.lines(), r.out)


def test_a_refresh_of_its_own_session_moves_nothing(w):
    w.history()
    w.running()
    rows = json.loads(w.agents.read_text())
    rows[0]["pid"] = os.getpid()
    w.agents.write_text(json.dumps(rows))
    r = w.run("refresh", SEAT)
    assert r.rc != 0 and "running inside" in r.out and w.lines() == [], "%s\n%s" % (r.out, w.lines())


def test_a_refresh_refused_for_a_doubted_process_moves_nothing(w):
    w.history()
    w.running()
    rows = json.loads(w.agents.read_text())
    del rows[0]["pid"]
    w.agents.write_text(json.dumps(rows))
    with w.fx.sleeper() as (proc,):
        T.doubted_holder(w.fx, proc.pid, SEAT, SID)
        r = w.run("refresh", SEAT)
    assert r.rc != 0 and "may still be running" in r.out and w.lines() == [], "%s\n%s" % (r.out, w.lines())


# ---- what the update changes is checked before a start of `up` and `init --up` ----

def during_update(w, code):
    """The `fleet-repo` stand-in also runs CODE, as though the update had brought its effect in."""
    w.update.write_text(w.update.read_text() + code + "\n")


def writes(w, path, text):
    during_update(w, "open(%r, 'w').write(%r)" % (str(path), text))


def block(seat):
    return T.seat_yaml(*[s for s in T.RECORD_SEATS if s[2] == seat][0])


def redeclare(w, seat, old, new):
    """The update changes SEAT's declaration in the fleet record: OLD becomes NEW in its block."""
    record = w.fx.T / "rec.yaml"
    was = block(seat)
    assert old in was and was in record.read_text(), was
    writes(w, record, record.read_text().replace(was, was.replace(old, new)))


def gone(w, seat, key):
    line = [l for l in block(seat).split("\n") if l.startswith("    %s:" % key)][0] + "\n"
    redeclare(w, seat, line, "")


def elsewhere(w, seat):
    redeclare(w, seat, "canonicalMachines: [%s]" % T.HOST, "canonicalMachines: [some-other-host]")


CHANGES = {
    "machines": (lambda w: elsewhere(w, SEAT), "not a canonical declared for this machine"),
    "identity": (lambda w: gone(w, SEAT, "canonicalIdentity"), "canonicalIdentity"),
    "folder": (lambda w: redeclare(w, SEAT, "canonicalLaunchDir: proj", "canonicalLaunchDir: nowhere"),
               "launch folder"),
}


@pytest.mark.parametrize("change,said", list(CHANGES.values()), ids=list(CHANGES))
def test_up_refuses_and_says_what_the_update_made_unlaunchable(w, change, said):
    w.history()
    change(w)
    r = w.run("up", SEAT)
    assert r.rc != 0 and said in r.out and "REFUSED %s" % SEAT in r.out, "rc %s\n%s" % (r.rc, r.out)
    assert w.kinds() == ["update"], "%s\n%s" % (w.lines(), r.out)


@pytest.mark.parametrize("change,said", [
    (lambda w: elsewhere(w, "theta-canonical"), "not a canonical declared for this machine"),
    (lambda w: gone(w, "theta-canonical", "canonicalIdentity"), "canonicalIdentity"),
    (lambda w: redeclare(w, "theta-canonical", "canonicalLaunchDir: theta", "canonicalLaunchDir: nowhere"),
     "launch folder")], ids=["machines", "identity", "folder"])
def test_init_up_refuses_what_the_update_made_unlaunchable_and_writes_no_pointer(w, change, said):
    unpoint(w, "theta-canonical")
    change(w)
    r = w.run("init", "--up", "theta-canonical")
    assert r.rc != 0 and said in r.out, "rc %s\n%s" % (r.rc, r.out)
    assert w.kinds() == ["update"] and not (w.fx.state / "theta-canonical.handoff").exists(), r.out


def test_init_up_of_a_listed_seat_refuses_and_writes_no_pointer(w):
    unpoint(w, "theta-canonical")
    w.agents.write_text(json.dumps([{"pid": T.P2, "id": "eee5", "name": "theta-canonical", "sessionId": "other",
                                     "startedAt": w.fx.now - 60, "cwd": "/x", "status": "idle", "state": "done"}]))
    r = w.run("init", "--up", "theta-canonical")
    assert r.rc != 0 and "listed" in r.out, "rc %s\n%s" % (r.rc, r.out)
    assert w.lines() == [] and not (w.fx.state / "theta-canonical.handoff").exists(), "%s\n%s" % (w.lines(), r.out)


# ---- no update of a seat already seen to be refused or held ----

def pointer_to_nothing(w):
    w.fx.pointer(w.fx.state, SEAT, w.handoffs / "no-such.md", w.fx.now)


@pytest.mark.parametrize("setup,said", [(lambda w: unpoint(w, SEAT), "no handoff recorded"),
                                        (pointer_to_nothing, "missing file")], ids=["no-pointer", "missing-file"])
def test_up_of_a_seat_with_no_handoff_file_updates_nothing(w, setup, said):
    w.history()
    setup(w)
    r = w.run("up", SEAT)
    assert r.rc != 0 and said in r.out, r.out
    assert w.lines() == [], "%s\n%s" % (w.lines(), r.out)


def test_resume_at_updates_no_seat_once_a_stop_holds(w):
    (w.fx.T / "rec.yaml").write_text(T.record_text([s for s in T.RECORD_SEATS if s[0] in ("theta", "zeta")],
                                                  elsewhere=False))
    stops = w.fx.T / "requests" / "jeremy"
    stops.mkdir(parents=True)
    writes(w, stops / "stops.jsonl",
           json.dumps({"kind": "stop", "id": "mid", "by": "jeremy", "covers": "all", "why": "x"}) + "\n")
    past = time.strftime("%Y-%m-%d %H:%M:%S", time.localtime(time.time() - 3600))
    r = w.run("resume-at", "--at", past)
    assert r.rc != 0 and "mid" in r.out, r.out
    assert w.lines() == ["update theta"], "the seat after the stop is not updated: %s\n%s" % (w.lines(), r.out)


# ---- `refresh` does what it did before this change ----

# EXPECTED is what the tool of commit 2d86920 did in these same cases: its events, its exit status and
# the lines that give the result. `refresh` checks, stops, then updates and launches, so what the update
# changes in the declaration reaches the launch unchecked.

def results(r):
    return [" ".join(l.split()) for l in r.out.splitlines()
            if l.startswith(("REFUSED", "FAILED", "started ", "fleet-canonicals:", "starting "))]


def folder_arrives(w):
    """The seat is declared to start in a folder that only the update makes."""
    record = w.fx.T / "rec.yaml"
    was = block(SEAT)
    record.write_text(record.read_text().replace(was, was.replace("canonicalLaunchDir: proj",
                                                                  "canonicalLaunchDir: proj/sub")))
    during_update(w, "os.makedirs(%r, exist_ok=True)" % str(w.proj / "sub"))
    # Its earlier session is filed under that folder.
    filed = [d for d in w.fx.ftd.iterdir() if (d / (SID + ".jsonl")).exists()][0]
    filed.rename(filed.with_name(filed.name + "-sub"))


SAME_AS_BEFORE = dict((k, v[0]) for k, v in CHANGES.items())
SAME_AS_BEFORE["folder-arrives"] = folder_arrives

RUNNING, OFF = (["rm", "update", "launch"], 0), (["update", "launch"], 0)


def started(folder):
    return ["starting delta-canonical %s (fable)" % folder, "started 1"]


EXPECTED = {}
for _case in SAME_AS_BEFORE:
    _folder = "proj/sub" if _case == "folder-arrives" else "proj"
    EXPECTED[_case, True] = (*RUNNING, started(_folder))
    EXPECTED[_case, False] = (*OFF, started(_folder))
# The one difference since: a launch folder that is missing gets its update before the stop.
EXPECTED["folder-arrives", True] = (["update", "rm", "launch"], 0, started("proj/sub"))


@pytest.mark.parametrize("seat_runs", [True, False], ids=["running", "not-running"])
@pytest.mark.parametrize("case", list(SAME_AS_BEFORE))
def test_refresh_does_what_it_did_before(w, case, seat_runs):
    w.history()
    if seat_runs:
        w.running()
    SAME_AS_BEFORE[case](w)
    r = w.run("refresh", SEAT)
    got = (w.kinds(), r.rc, results(r))
    assert got == EXPECTED[case, seat_runs], "%r\n%s\n%s" % (got, r.out, w.lines())


@pytest.mark.parametrize("seat_runs", [True, False], ids=["running", "not-running"])
def test_no_git_runs_in_the_folder_the_suite_starts_in(w, seat_runs, tmp_path_factory, monkeypatch):
    """The suite starts in a checkout whose `.git` is a folder and whose origin is one commit ahead. A linked
    worktree has a `.git` file, which the stand-in passes over, so a run in one cannot show this."""
    outside = tmp_path_factory.mktemp("outside")
    origin, checkout = outside / "origin", outside / "checkout"
    w.git(outside, "init", "-q", "-b", "main", str(origin))
    w.git(origin, "commit", "-q", "--allow-empty", "-m", "one")
    w.git(outside, "clone", "-q", str(origin), str(checkout))
    w.git(origin, "commit", "-q", "--allow-empty", "-m", "two")
    before = w.git(checkout, "rev-parse", "HEAD").stdout
    w.history()
    if seat_runs:
        w.running()
    folder_arrives(w)
    trace = outside / "trace"
    trace.mkdir()
    monkeypatch.chdir(checkout)
    r = w.run("refresh", SEAT, env={"GIT_TRACE2_EVENT": trace})
    got = (w.kinds(), r.rc, results(r))
    assert got == EXPECTED["folder-arrives", seat_runs], "%r\n%s\n%s" % (got, r.out, w.lines())
    assert "update proj" in w.lines() and "update checkout" not in w.lines(), w.lines()
    events = [json.loads(line) for f in trace.iterdir() for line in f.read_text().splitlines()]
    ran_in = {os.path.realpath(e["worktree"]) for e in events if e["event"] == "def_repo"}
    assert os.path.realpath(w.proj) in ran_in, "the trace saw no Git at all: %s" % ran_in
    assert os.path.realpath(checkout) not in ran_in, "Git ran outside the fixture"
    assert w.git(checkout, "rev-parse", "HEAD").stdout == before and not (checkout / ".git" / "FETCH_HEAD").exists()


# ---- a missing launch folder never sends the update to the folder the caller stands in ----

@pytest.fixture
def caller(w, monkeypatch):
    """The tool is started from a folder of its own, `caller`, which no seat declares."""
    d = w.fx.T / "caller"
    d.mkdir()
    monkeypatch.chdir(d)
    return d


def never_made(w):
    """The seat is declared to start below `proj`, in a folder that nothing makes."""
    record = w.fx.T / "rec.yaml"
    record.write_text(record.read_text().replace(block(SEAT), block(SEAT).replace("canonicalLaunchDir: proj",
                                                                                  "canonicalLaunchDir: proj/no/sub")))
    # Its earlier session is filed under that folder.
    filed = [d for d in w.fx.ftd.iterdir() if (d / (SID + ".jsonl")).exists()][0]
    filed.rename(filed.with_name(filed.name + "-no-sub"))


def updates(w):
    return [line for line in w.lines() if line.startswith("update ")]


@pytest.mark.parametrize("verb", ["up", "refresh"])
def test_a_missing_launch_folder_is_updated_from_its_nearest_folder_not_the_callers(w, caller, verb):
    w.history()
    never_made(w)
    r = w.run(verb, SEAT)
    assert updates(w) == ["update proj"], "%s\n%s" % (w.lines(), r.out)
    said = "checkout %-24s the launch folder %s/proj/no/sub does not exist; updating from %s/proj\n" % (
        SEAT, w.fx.T, w.fx.T)
    assert said in r.out, r.out


def test_a_folder_that_the_update_brings_in_is_not_updated_from_the_callers(w, caller):
    w.history()
    folder_arrives(w)
    r = w.run("refresh", SEAT)
    assert r.rc == 0 and updates(w) == ["update proj"], "%s\n%s" % (w.lines(), r.out)


# ---- `refresh` of a seat whose launch folder is missing updates before it stops or checks anything ----

STUB = {"plain": (), "stub": ("--stub", "nothing to inherit")}


def pointed(w):
    """The seat's pointer and the generated handoffs, as they are now."""
    return (w.fx.state / (SEAT + ".handoff")).read_bytes(), sorted(w.fx.state.glob("stub-handoffs/*"))


@pytest.mark.parametrize("flags", list(STUB.values()), ids=list(STUB))
@pytest.mark.parametrize("seat_runs", [True, False], ids=["running", "not-running"])
def test_refresh_refuses_a_launch_folder_that_stays_missing_and_stops_nothing(w, seat_runs, flags):
    w.history()
    never_made(w)
    if seat_runs:
        w.running()
    before = pointed(w)
    r = w.run("refresh", SEAT, *flags)
    assert r.rc != 0 and w.kinds() == ["update"], "a session was stopped or started: %s\n%s" % (w.lines(), r.out)
    assert "the launch folder %s/proj/no/sub of %s does not exist" % (w.fx.T, SEAT) in r.out, r.out
    assert pointed(w) == before, r.out


@pytest.mark.parametrize("seat_runs", [True, False], ids=["running", "not-running"])
def test_refresh_updates_once_and_first_for_a_folder_that_the_update_brings_in(w, seat_runs):
    w.history()
    if seat_runs:
        w.running()
    folder_arrives(w)
    r = w.run("refresh", SEAT)
    assert r.rc == 0, r.out
    assert w.kinds() == (["update", "rm", "launch"] if seat_runs else ["update", "launch"]), w.lines()
    assert r.out.index("updating from") < r.out.index("handoff  "), r.out


def test_refresh_checks_the_handoff_that_the_update_for_a_missing_folder_brings_in(w):
    w.history()
    w.upstream("HEAD")
    w.running()
    folder_arrives(w)
    r = w.run("refresh", SEAT)
    assert r.rc != 0 and "written BEFORE the session started" in r.out, "%s\n%s" % (r.out, w.lines())
    assert w.kinds() == ["update"], w.lines()


def test_the_update_for_a_missing_folder_comes_before_the_sessions_are_read(w):
    """An update can take minutes, so no row read before it may steer the stop."""
    w.history()
    w.running()
    folder_arrives(w)
    listing = w.script("list-stub", "#!%s\nwith open(%r, 'a') as fh:\n    fh.write('list\\n')\nprint(open(%r).read())\n"
                       % (sys.executable, str(w.events), str(w.agents)))
    r = w.run("refresh", SEAT, env={"FLEET_AGENTS_JSON_CMD": listing})
    assert r.rc == 0, r.out
    order = [line.split()[0] if line != "claude rm ddd1" else "stop" for line in w.lines()]
    assert order[0] == "update" and order.index("list") < order.index("stop"), w.lines()
    assert order.count("update") == 1, w.lines()


@pytest.mark.parametrize("seat_runs", [True, False], ids=["running", "not-running"])
def test_a_dry_run_of_refresh_with_a_missing_folder_updates_nothing_and_says_so(w, seat_runs):
    w.history()
    never_made(w)
    if seat_runs:
        w.running()
    r = w.run("refresh", SEAT, "--dry-run")
    assert w.lines() == [], w.lines()
    said = ("the launch folder %s/proj/no/sub does not exist: a real run would update the checkout first, and "
            "refuse if the folder stays missing" % w.fx.T)
    assert r.rc == 0 and said in r.out, r.out


def test_with_no_root_for_the_launch_folder_nothing_is_updated(w, caller):
    w.history()
    root = w.fx.T / "no-root"
    r = w.run("up", SEAT, env={"FLEET_ROOT": root})
    assert updates(w) == [], "%s\n%s" % (w.lines(), r.out)
    said = "checkout %-24s the fleet root %s is not a folder; not updated, the start goes on\n" % (SEAT, root)
    assert said in r.out, r.out


# ---- the update is told which record was read ----

@pytest.mark.parametrize("record", ["", "rec.yaml"], ids=["the-default", "a-relative-path"])
def test_the_update_gets_the_record_that_was_read_as_an_absolute_path(w, monkeypatch, record):
    """Unnamed, `fleet-repo` takes the nearest record above the launch folder, which may be another one."""
    home = w.fx.T / "record-home"       # the fixture's own HOME must stay unwritten
    default = home / "Devel" / "mani.yaml"
    default.parent.mkdir(parents=True, exist_ok=True)
    default.write_text((w.fx.T / "rec.yaml").read_text())
    (w.proj / "mani.yaml").write_text("projects: {}\n")
    told = w.fx.T / "told"
    writes_env = "open(%r, 'w').write(os.environ.get('FLEET_RECORD') or '')" % str(told)
    during_update(w, writes_env)
    monkeypatch.chdir(w.fx.T)
    w.history()
    r = w.run("up", SEAT, env={"FLEET_RECORD": record, "HOME": home})
    assert updates(w) == ["update proj"], "%s\n%s" % (w.lines(), r.out)
    assert told.read_text() == str(w.fx.T / record if record else default), r.out


# ---- a record that cannot be read is not called a missing declaration ----

def load_tool():
    path = HERE.parent / source_path("private_dot_local") / "bin" / "executable_fleet-canonicals"
    loader = importlib.machinery.SourceFileLoader("fleet_canonicals_under_test", str(path))
    mod = importlib.util.module_from_spec(importlib.util.spec_from_loader(loader.name, loader))
    loader.exec_module(mod)
    return mod


@pytest.mark.parametrize("read", ["--values", "--canonical"])
@pytest.mark.parametrize("rc,said", [(124, "fleet-decl failed (exit 124) reading "), (2, "the fleet record cannot be read")])
def test_a_failed_read_of_the_record_is_named(monkeypatch, capsys, read, rc, said):
    tool = load_tool()
    monkeypatch.setattr(tool, "DECL", lambda *args, **kw: (rc, "") if args[0] == read else (0, "p\t%s\n" % SEAT))
    monkeypatch.setattr(tool, "run_bounded", lambda *args, **kw: pytest.fail("nothing is updated"))
    tool.update_checkout(SEAT)
    line = capsys.readouterr().out
    assert said in line and "not updated" in line, line
    assert "no launch folder is declared" not in line and "no project declares it" not in line, line


# ---- a launch folder that holds `..` and lies outside FLEET_ROOT ----

def outside_the_root(w):
    """The seat is declared to start below a folder beside FLEET_ROOT, in a folder that nothing makes."""
    beyond = w.fx.T.parent / (w.fx.T.name + "-beyond")
    beyond.mkdir()
    declared = "../%s/no/sub" % beyond.name
    record = w.fx.T / "rec.yaml"
    record.write_text(record.read_text().replace(block(SEAT), block(SEAT).replace("canonicalLaunchDir: proj",
                                                                                  "canonicalLaunchDir: " + declared)))
    return beyond, "%s/%s" % (w.fx.T, declared)


@pytest.mark.parametrize("verb", ["up", "refresh"])
def test_a_launch_folder_outside_the_root_is_updated_from_on_the_way_to_it(w, verb):
    w.history()
    beyond, folder = outside_the_root(w)
    if verb == "refresh":
        w.running()
    r = w.run(verb, SEAT)
    assert w.kinds() == ["update"] and updates(w) == ["update %s" % beyond.name], "%s\n%s" % (w.lines(), r.out)
    assert "the launch folder %s does not exist; updating from %s/../%s\n" % (folder, w.fx.T, beyond.name) in r.out, r.out
    assert r.rc != 0 and "the launch folder %s of %s does not exist" % (folder, SEAT) in r.out, r.out


@pytest.mark.parametrize("mode", [[], ["--fork"]], ids=["wake", "fork"])
def test_resume_with_no_declared_launch_folder_updates_nothing(w, caller, mode):
    w.history()
    record = w.fx.T / "rec.yaml"
    record.write_text(record.read_text().replace(block(SEAT),
                                                 block(SEAT).replace("    canonicalLaunchDir: proj\n", "")))
    w.agents.write_text(json.dumps([{"id": SID[:8], "name": SEAT, "sessionId": SID, "startedAt": w.fx.now - 3600,
                                     "kind": "background", "cwd": str(w.proj), "state": "stopped"}]))
    r = w.run("resume", SEAT, *mode, env={"FLEET_RESUME_WAIT": "0"})
    assert updates(w) == [], "%s\n%s" % (w.lines(), r.out)
    assert "checkout %-24s no launch folder is declared; not updated, " % SEAT in r.out, r.out


if __name__ == "__main__":
    sys.exit(pytest.main([__file__, "-q", "-p", "no:cacheprovider", *sys.argv[1:]]))
