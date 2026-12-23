#!/usr/bin/env -S uv run --script
# /// script
# requires-python = ">=3.15"
# dependencies = ["pytest==8.4.2"]
# ///
"""Tests for the order of a seat's start in `fleet-canonicals`: the checkout is updated first, the handoff
is checked after it, and nothing updates it a second time. What the start needs, and what the update can
change while it runs, is checked before the old session is stopped. One limit no case here covers: another
seat's update can move the checkout that holds this seat's handoff before its session reads it.

Run: python3 tests/apply-suites.py run test-fleet-canonicals-update-order.py
 or: uv run --script tests/test-fleet-canonicals-update-order.py [-k <pattern>]

Every case drives the real tool as a process, in the fixtures of tests/test-fleet-canonicals.py (its `fx`
fixture is used here as it is). The seat is `delta-canonical`, whose launch directory `proj` is a real
repository that also holds the handoffs. The `fleet-repo` stand-in runs a real `git merge --ff-only`, and
the `claude` stand-in records each call beside the updates, so a case can assert their order.
"""
import importlib.util
import json
import os
import subprocess
import sys
import time
from pathlib import Path

import pytest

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
FORMS = HERE.parent / "dot_config" / "handing-over-work" / "forms.json"
DRAFT = ("## What follows\n\n**What follows this park: (1) refresh now.**\n\n## Read first\n\n%s\n\n"
         "## Next step\n\nGo on.\n\n## Not written elsewhere\n\nNothing.\n")
# Every call of either stand-in adds one line, in order: "update <directory>", "claude <arguments>".
UPDATE = """#!%s
import os, subprocess, sys
with open(%%r, "a") as fh:
    fh.write("update %%%%s\\n" %%%% os.path.basename(os.getcwd()))
if os.path.isdir(".git") and subprocess.run(["git", "remote", "get-url", "origin"], capture_output=True).returncode == 0:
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
        self.update = self.script("update-stub", UPDATE % str(self.events))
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

@pytest.mark.parametrize("verb,seat_runs", [("up", False), ("refresh", True), ("refresh", False)],
                         ids=["up", "refresh-running", "refresh-not-running"])
def test_a_revert_that_the_update_brings_in_is_checked_and_refused(w, verb, seat_runs):
    w.history()
    w.upstream("HEAD")
    if seat_runs:
        w.running()
    assert "NEW ORIENTATION" in w.text()
    r = w.run(verb, SEAT)
    assert "OLD ORIENTATION" in w.text(), "the update did not bring the revert in: %s" % r.out
    assert r.rc != 0 and "written BEFORE the session started" in r.out, "the old text passed: %s\n%s" % (r.out, w.lines())
    assert w.kinds() == ["update"], "a refused start launches nothing and stops nothing: %s\n%s" % (w.lines(), r.out)


def test_refresh_force_updates_before_the_check_and_leaves_the_old_session_up_when_refused(w):
    # The revert of the only park removes the file, which --force does not carry through.
    w.git(w.fx.T, "init", "-q", "-b", "main", str(w.proj))
    (w.proj / "README").write_text("x\n")
    w.git(w.proj, "add", "README")
    w.git(w.proj, "commit", "-q", "-m", "start")
    w.session(w.fx.now - 3600)
    w.park("THE PARK", w.fx.now - 600)
    w.upstream("HEAD")
    w.running()
    r = w.run("refresh", "--force", "why", SEAT)
    assert r.rc != 0 and "missing file" in r.out, r.out
    assert w.kinds() == ["update"], "%s\n%s" % (w.lines(), r.out)


# ---- one update for each start, in one order ----

@pytest.mark.parametrize("flag", [(), ("--force", "why"), ("--stub", "why")], ids=["plain", "force", "stub"])
def test_refresh_updates_checks_stops_and_starts_in_that_order(w, flag):
    w.history()
    w.running()
    r = w.run("refresh", *flag, SEAT)
    assert r.rc == 0, r.out
    assert w.kinds() == ["update", "rm", "launch"], "%s\n%s" % (w.lines(), r.out)
    gate = {"--force": "FORCED", "--stub": "stub written"}.get(flag[0] if flag else "", "handoff  ")
    assert r.out.index("stopping") > r.out.index(gate), "the check comes before the stop: %s" % r.out


@pytest.mark.parametrize("verb", ["up", "refresh"])
def test_a_seat_that_is_not_running_gets_one_update_before_its_check(w, verb):
    w.history()
    r = w.run(verb, SEAT)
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

@pytest.mark.parametrize("args,seat_runs", [(("up", SEAT), False), (("refresh", SEAT), True),
                                            (("refresh", SEAT), False)],
                         ids=["up", "refresh-running", "refresh-not-running"])
def test_a_dry_run_updates_nothing_and_says_what_it_checked(w, args, seat_runs):
    w.history()
    if seat_runs:
        w.running()
    r = w.run(*args, "--dry-run")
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


@pytest.mark.parametrize("seat_runs", [True, False], ids=["running", "not-running"])
def test_a_start_queued_during_the_update_refuses_the_refresh_before_the_stop(w, seat_runs):
    w.history()
    if seat_runs:
        w.running()
    queue_up(w)
    request = w.fx.T / "requests" / "director-canonical" / "q-1.request.json"
    body = request.read_text()
    request.unlink()
    w.update.write_text(w.update.read_text() + "open(%r, 'w').write(%r)\n" % (str(request), body))
    r = w.run("refresh", SEAT)
    assert r.rc != 0 and "the request queue is about to start" in r.out, r.out
    assert w.kinds() == ["update"], "%s\n%s" % (w.lines(), r.out)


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


# ---- what the update changes is checked before the stop ----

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


def added(w, seat, lines):
    redeclare(w, seat, "    canonicalLaunchModel:", lines + "    canonicalLaunchModel:")


def elsewhere(w, seat):
    redeclare(w, seat, "canonicalMachines: [%s]" % T.HOST, "canonicalMachines: [some-other-host]")


CHANGES = {
    "machines": (lambda w: elsewhere(w, SEAT), "not a canonical declared for this machine"),
    "identity": (lambda w: gone(w, SEAT, "canonicalIdentity"), "canonicalIdentity"),
    "folder": (lambda w: redeclare(w, SEAT, "canonicalLaunchDir: proj", "canonicalLaunchDir: nowhere"),
               "launch folder"),
    "model": (lambda w: gone(w, SEAT, "canonicalLaunchModel"), "not a canonical declared"),
    "duties": (lambda w: added(w, SEAT, "    canonicalRole: independent\n    canonicalDuties: nope.md\n"), "nope.md"),
    "settings": (lambda w: added(w, SEAT, "    canonicalLaunchSettings: nope.json\n"), "nope.json"),
    "fragment": (lambda w: writes(w, w.fx.T / "no-launch-env", "not a pair\n"), "is not KEY=VALUE"),
}


@pytest.mark.parametrize("flag", [(), ("--force", "why"), ("--stub", "why")], ids=["plain", "force", "stub"])
@pytest.mark.parametrize("change,said", list(CHANGES.values()), ids=list(CHANGES))
def test_refresh_refuses_before_the_stop_what_the_update_made_unlaunchable(w, change, said, flag):
    w.history()
    w.running()
    pointer = w.fx.state / (SEAT + ".handoff")
    before = pointer.read_text()
    change(w)
    r = w.run("refresh", *flag, SEAT)
    assert r.rc != 0 and said in r.out and "Refusing to stop" in r.out, "rc %s\n%s\n%s" % (r.rc, r.out, w.lines())
    assert w.kinds() == ["update"], "the old session stays up: %s\n%s" % (w.lines(), r.out)
    assert pointer.read_text() == before, "a refused refresh replaces no pointer: %s" % r.out


@pytest.mark.parametrize("change,said", [CHANGES[k] for k in ("machines", "identity", "folder")],
                         ids=["machines", "identity", "folder"])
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


# ---- the snapshot's age ----

@pytest.mark.parametrize("seat_runs", [True, False], ids=["running", "not-running"])
def test_a_snapshot_that_goes_stale_during_the_update_refuses_the_refresh_before_the_stop(w, seat_runs):
    w.history()
    if seat_runs:
        w.running()
    writes(w, w.fx.T / "sessions.json", json.dumps({"version": 1, "takenAt": w.fx.now - 999999, "seats": {}}) + "\n")
    r = w.run("refresh", SEAT)
    assert r.rc != 0 and "fleet-canonicals: refresh: the session snapshot is" in r.out, "rc %s\n%s" % (r.rc, r.out)
    assert w.kinds() == ["update"], "%s\n%s" % (w.lines(), r.out)


# ---- the seat's activity, read again after the update ----

def turn(w, *entries):
    """Append main-thread entries to the running session's transcript."""
    d = w.fx.ftd / "".join(c if c.isascii() and c.isalnum() else "-" for c in os.path.realpath(w.proj))
    return d / (SID + ".jsonl"), "".join(json.dumps(dict(e, isSidechain=False, timestamp=T.iso(w.fx.now - 1800)),
                                                    separators=(",", ":")) + "\n" for e in entries)


def idle_seat(w):
    w.history()
    w.running()
    path, text = turn(w, {"type": "assistant", "message": {"stop_reason": "end_turn", "content": []}})
    path.write_text(path.read_text() + text)


def a_turn_begins(w):
    path, text = turn(w, {"type": "user", "message": {"content": "go"}})
    during_update(w, "open(%r, 'a').write(%r)" % (str(path), text))


def the_row_reads_working(w):
    writes(w, w.agents, w.agents.read_text().replace('"state": "done"', '"state": "working"')
           .replace('"status": "idle"', '"status": "busy"'))


RUNNER = {"FLEET_VERB_FROM_RUNNER": "1"}


@pytest.mark.parametrize("begins", [a_turn_begins, the_row_reads_working], ids=["transcript", "listing"])
def test_the_runners_refresh_refuses_a_seat_that_began_work_during_the_update(w, begins):
    idle_seat(w)
    begins(w)
    r = w.run("refresh", SEAT, env=RUNNER)
    assert r.rc != 0 and "is working" in r.out and "Refusing to stop" in r.out, "rc %s\n%s" % (r.rc, r.out)
    assert w.kinds() == ["update"], "%s\n%s" % (w.lines(), r.out)


def test_the_runners_refresh_of_a_seat_still_idle_goes_on(w):
    idle_seat(w)
    r = w.run("refresh", SEAT, env=RUNNER)
    assert r.rc == 0 and w.kinds() == ["update", "rm", "launch"], "%s\n%s" % (r.out, w.lines())


def test_a_persons_refresh_gives_its_notice_of_work_that_began_during_the_update(w):
    idle_seat(w)
    w.fx.live_holder(T.P1, SEAT, SID)
    record = w.fx.pids / ("%s.json" % T.P1)
    writes(w, record, record.read_text().replace('"status": "idle"', '"status": "shell"'))
    r = w.run("refresh", SEAT)
    assert "tasks    %s" % SEAT in r.out, "rc %s\n%s" % (r.rc, r.out)
    assert r.rc == 0 and w.kinds() == ["update", "rm", "launch"], "a person's run is not refused: %s\n%s" % (r.out, w.lines())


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


# ---- the timing line ----

def test_the_timing_line_of_refresh_counts_its_own_checks(w):
    w.history()
    slow = w.script("slow-all", "#!/bin/sh\nsleep 2\ncat %s\n" % w.agents)
    during_update(w, "import time\ntime.sleep(5)")
    r = w.run("refresh", SEAT, env={"FLEET_AGENTS_JSON_ALL_CMD": slow})
    assert r.rc == 0, r.out
    checks, checkout = r.out.split("launched %-23s checks " % SEAT)[1].split("s, ")[:2]
    assert 2.0 <= float(checks) < 5.0 and float(checkout.split()[-1]) >= 5.0, r.out


if __name__ == "__main__":
    sys.exit(pytest.main([__file__, "-q", "-p", "no:cacheprovider", *sys.argv[1:]]))
