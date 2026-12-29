#!/usr/bin/env -S uv run --script
# /// script
# requires-python = ">=3.15"
# dependencies = ["pytest==8.4.2"]
# ///
"""Tests for fleet-wait. Every file it reads is under a temp dir (FLEET_STATE, FLEET_SLOT_STATE, the
config), and the CI read is a stub (FLEET_WAIT_CI_CMD), so nothing touches the machine's real fleet
state or the CI node. fleet-wait runs as a subprocess, the way a session meets it: each event case
starts a wait, waits for its first line (the baseline is taken by then), plants one change, and
expects the wait to end on it well before its heartbeat."""
import contextlib
import fcntl
import importlib.machinery
import importlib.util
import json
import os
import select
import signal
import subprocess
import sys
import threading
import time
from pathlib import Path

import pytest
from source_dir import source_path  # noqa: E402

HERE = Path(__file__).resolve().parent
TOOL = HERE.parent / source_path("private_dot_local") / "bin" / "executable_fleet-wait"

CI_STUB = """#!/bin/sh
[ -f "$CI_FAIL" ] && { echo 'ci-trigger: ssh never reached the node' >&2; exit 1; }
cat "$CI_OUT"
"""


class Fleet:
    def __init__(self, tmp):
        self.tmp, self.state = tmp, tmp / "state"

    def ci(self, run, status):
        (self.tmp / "ci.out").write_text(f"run:    {run}\nstatus: {status}\n{{}}\n")

    def snapshot(self, seats, age=0, ctx=None):
        """ctx: seat -> context percent, as the snapshot's `context.percent` records it."""
        ctx = ctx or {}
        (self.state / "sessions.json").write_text(json.dumps(
            {"version": 1, "takenAt": int(time.time()) - age,
             "seats": {n: ({"state": s, "context": {"percent": ctx[n], "tokens": 1, "window": 100}} if n in ctx
                           else {"state": s}) for n, s in seats.items()}}))

    def alerts(self, messages, live=True):
        """The local copy of the alerts as ntfy-inbox writes it: messages (id, text) in arrival order,
        and state.json whose last_event says whether it is writing now."""
        d = self.tmp / "xdg" / "ntfy-inbox"
        d.mkdir(parents=True, exist_ok=True)
        now = int(time.time())
        (d / "messages.jsonl").write_text("".join(json.dumps(
            {"id": i, "time": now - 5, "topic": "t", "priority": 3, "title": "x", "message": m}) + "\n" for i, m in messages))
        (d / "state.json").write_text(json.dumps({"last_event": now - (5 if live else 900)}))

    def slot(self, holder, queue):
        (self.state / "slot" / "slot.json").write_text(json.dumps(
            {"holder": holder, "queue": [{"name": n, "at": 0, "minutes": 5, "what": "x", "by": n} for n in queue]}))

    def result(self, rid, outcome):
        (self.tmp / "requests" / "alpha-canonical").mkdir(parents=True, exist_ok=True)
        (self.tmp / "requests" / "alpha-canonical" / f"{rid}.result.json").write_text(json.dumps({"id": rid, "outcome": outcome}))


@pytest.fixture
def fl(tmp_path, monkeypatch):
    f = Fleet(tmp_path)
    for d in ("handoff-staging", "slot"):
        (f.state / d).mkdir(parents=True)
    stub = tmp_path / "ci-stub"
    stub.write_text(CI_STUB)
    stub.chmod(0o755)
    env = {"FLEET_STATE": str(f.state), "FLEET_REQUESTS": str(tmp_path / "requests"), "FLEET_SLOT_STATE": str(f.state / "slot"),
           "FLEET_CANONICALS_CONFIG": str(tmp_path / "config"), "FLEET_WAIT_CI_CMD": str(stub),
           "CI_OUT": str(tmp_path / "ci.out"), "CI_FAIL": str(tmp_path / "ci.fail"),
           # No fleet record is read: the default director, which no case here is, is the only seat told.
           "FLEET_DECL_CMD": "false",
           # The alerts copy and its reader are the test's own: no real ntfy-inbox state is touched.
           "XDG_STATE_HOME": str(tmp_path / "xdg"),
           "FLEET_WAIT_NTFY_CMD": str(HERE.parent / source_path("private_dot_local") / "bin" / "executable_ntfy-inbox")}
    for k, v in env.items():
        monkeypatch.setenv(k, v)
    # Who the heartbeat is for: named by FLEET_SLOT_AS, with no session id so the usage file and the
    # agents listing are never consulted.
    monkeypatch.delenv("CLAUDE_CODE_SESSION_ID", raising=False)
    monkeypatch.setenv("FLEET_SLOT_AS", "alpha-canonical")
    monkeypatch.setenv("XDG_RUNTIME_DIR", str(tmp_path / "run"))
    (tmp_path / "config").write_text("context-high-pct = 25\ncontext-critical-pct = 35\n")
    f.ci("run-1", "running")
    f.snapshot({"alpha-canonical": "live", "beta-canonical": "live", "gamma-canonical": "dead"})
    f.slot(None, [])
    return f


def launch(args, env):
    """Start the tool and read its header line, leaving every later line in the pipe for finish().

    The header is read a byte at a time from the pipe itself. A readline() on Popen's buffered
    stream pulls in any line the tool has already written after the header, and communicate()
    then reads the pipe directly and never sees it: a test process slower than the 0.3 s heartbeat
    got (0, '') where the tool had printed its heartbeat (a Mac's pre-apply run, 2026-12-06)."""
    p = subprocess.Popen([str(TOOL), *args], stdout=subprocess.PIPE, stderr=subprocess.PIPE, env=env)
    raw = b""
    while not raw.endswith(b"\n"):
        byte = os.read(p.stdout.fileno(), 1)
        if not byte:
            break
        raw += byte
    return p, raw.decode()


def start(*args):
    # stdout alone: what the tool prints there is the contract. stderr may carry the runner's own
    # warnings (uv warned of a deprecated variable on a work Mac and failed every comparison).
    p, header = launch(args, dict(os.environ))
    assert header.startswith("fleet-wait: watching"), header
    return p, header


def finish(p, timeout=8):
    out, _err = p.communicate(timeout=timeout)
    return p.returncode, out.decode().strip()


def run(*args, timeout=30):
    p = subprocess.run([str(TOOL), *args], capture_output=True, text=True, timeout=timeout, env=dict(os.environ))
    return p.returncode, p.stdout.strip()


FAST = ("--heartbeat", "20s", "--interval", "0.2s")


# ---- the heartbeat, and no early exit ----------------------------------------------------------

def test_heartbeat_fires_at_the_deadline_and_not_before(fl):
    t = time.monotonic()
    rc, out = run("--heartbeat", "0.6s", "--interval", "0.1s")
    took = time.monotonic() - t
    assert rc == 0 and out.splitlines()[-1] == "heartbeat 0.6s" and took >= 0.6, (rc, out, took)


def test_unrelated_rewrites_are_not_events(fl):
    """A waiting result rewritten with the same outcome, the slot queue while it is held, and a
    seat that was already dead: none ends the wait, which then runs to its heartbeat."""
    fl.result("r1", "waiting")
    # The rewrites land well inside the heartbeat, or the case would pass without seeing them.
    p, _ = start("--heartbeat", "1.2s", "--interval", "0.2s")
    time.sleep(0.3)
    fl.result("r1", "waiting")
    fl.slot("alpha-canonical", ["beta-canonical"])
    fl.snapshot({"alpha-canonical": "live", "beta-canonical": "live"})
    rc, out = finish(p)
    assert rc == 0 and out == "heartbeat 1.2s", (rc, out)


def test_heartbeat_only_ignores_events_and_ends_on_the_heartbeat(fl):
    """Opt-in: every event kind that ends a default wait is planted, one already waiting at the start
    (a queued slot request) and the rest after it, and the wait still runs to its heartbeat. The
    header says events are not watched."""
    fl.slot(None, ["finmodel-canonical"])
    p, header = launch(("--heartbeat", "1.2s", "--interval", "0.2s", "--heartbeat-only"), dict(os.environ))
    assert "NOT watched" in header and "heartbeat-only" in header, header
    time.sleep(0.3)
    fl.result("r-x", "done")
    (fl.state / "handoff-staging" / "new.md").write_text("x")
    fl.snapshot({"alpha-canonical": "dead", "beta-canonical": "dead"})
    rc, out = finish(p)
    assert (rc, out) == (0, "heartbeat 1.2s"), (rc, out)


def test_without_heartbeat_only_the_same_unrelated_event_ends_the_wait(fl):
    """The control for the case above: the same planted result ends a default wait."""
    p, _ = start("--heartbeat", "20s", "--interval", "0.2s")
    fl.result("r-x", "done")
    assert finish(p) == (0, "event request-result r-x done")


# ---- each event, planted -----------------------------------------------------------------------

def test_a_new_request_result_is_an_event(fl):
    p, _ = start(*FAST)
    fl.result("r-new", "done")
    assert finish(p) == (0, "event request-result r-new done")


PARK_LINE = "PARK LOOKS WRONG: alpha-canonical: (a) 84k of 1000k, under 20%; (d) the park text names the context gate"


def park_result(fl, rid, line=PARK_LINE, result=True, folder=True, at=None, verb="refresh", outcome="done"):
    """A served refresh whose park looked wrong, as the runner records it: its audit line, and (with
    RESULT) its result file. FOLDER makes the reader's own requester folder, where its mark lives."""
    req = fl.tmp / "requests"
    (req / "director-canonical").mkdir(parents=True, exist_ok=True)
    if folder:
        (req / "alpha-canonical").mkdir(exist_ok=True)
    doc = {"id": rid, "outcome": outcome, "verb": verb, "name": "alpha-canonical",
           "requester": "director-canonical", "check": None, "park_looks_wrong": line}
    with open(req / "audit.jsonl", "a", encoding="utf-8") as fh:
        fh.write(json.dumps(dict(doc, at=at or int(time.time()))) + "\n")
    if result:
        (req / "director-canonical" / f"{rid}.result.json").write_text(json.dumps(doc))


def park_marks(fl):
    """Every park mark file: in a requester folder, and in the state folder a mark was once kept in."""
    old = fl.state / "park-marks"
    return sorted([str(x.relative_to(fl.tmp)) for x in (fl.tmp / "requests").glob("*/park-marks.json")]
                  + ([x.name for x in old.iterdir()] if old.is_dir() else []))


def reader_folder(fl):
    """The reader's own requester folder, which holds its park mark; the queue makes it on a request."""
    (fl.tmp / "requests" / "alpha-canonical").mkdir(parents=True, exist_ok=True)


def test_a_park_that_looks_wrong_wakes_the_wait_once(fl):
    reader_folder(fl)
    p, _ = start(*FAST)
    park_result(fl, "r-park")
    rc, out = finish(p)
    assert rc == 0 and "event " + PARK_LINE in out.splitlines(), (rc, out)
    # Armed again: the same park does not wake it a second time.
    assert finish(start("--heartbeat", "0.6s", "--interval", "0.2s")[0]) == (0, "heartbeat 0.6s")


def earlier_wait(fl):
    """A wait of this session that ran before, so its mark holds the audit offset it read to."""
    reader_folder(fl)
    assert run("--heartbeat", "30m", "--interval", "0.2s", "--once")[0] == 1
    mark = json.loads((fl.tmp / "requests" / "alpha-canonical" / "park-marks.json").read_text())
    assert isinstance(mark.get("offset"), int), mark


def test_a_park_that_looks_wrong_from_before_the_wait_wakes_it_at_once(fl):
    """A park served while no wait of this session was armed, after one that was, is one it has not
    seen: the mark's offset is read on from."""
    earlier_wait(fl)
    park_result(fl, "r-gap")
    p, _ = start("--heartbeat", "20s", "--interval", "10s")
    assert finish(p) == (0, "event " + PARK_LINE)
    assert finish(start("--heartbeat", "0.6s", "--interval", "0.2s")[0]) == (0, "heartbeat 0.6s")


def test_with_no_mark_a_park_from_before_the_wait_does_not_wake_it(fl):
    """No mark yet, so no offset: only a park that arrives during the wait wakes it (the rule with no
    mark), and the mark the wait writes starts from the audit's end."""
    park_result(fl, "r-before")
    assert run("--heartbeat", "30m", "--interval", "0.2s", "--once") == (1, run_header(fl))
    p, _ = start(*FAST)
    park_result(fl, "r-during")
    rc, out = finish(p)
    assert (rc, out.splitlines().count("event " + PARK_LINE)) == (0, 1), (rc, out)


def junk_lines(fl, total=2 << 20, each=48 * 1024):
    """TOTAL bytes of audit lines a requester's refused requests made before their fields were cut:
    each carries a field of EACH bytes, under the 64 KiB line cap."""
    with open(fl.tmp / "requests" / "audit.jsonl", "a", encoding="utf-8") as fh:
        for i in range(total // each + 1):
            fh.write(json.dumps({"at": int(time.time()), "id": "r-junk-%d" % i, "verb": "x" * each,
                                 "name": "alpha-canonical", "requester": "beta-canonical",
                                 "outcome": "refused", "check": "verb"}) + "\n")


def test_the_2_mib_requesters_fixture_wakes(fl):
    """A park line followed by 2 MiB of other lines, as a requester's long refused requests made them:
    the audit is read forward from where the wait last read, not as a fixed tail, so the park is not
    pushed out. During a wait, and at the start after an earlier wait."""
    reader_folder(fl)
    p, _ = start(*FAST)
    park_result(fl, "r-2mib", result=False)
    junk_lines(fl)
    assert finish(p) == (0, "event " + PARK_LINE)
    park_result(fl, "r-2mib-b", result=False)
    junk_lines(fl)
    rc, out = run("--heartbeat", "30m", "--interval", "0.2s", "--once")
    assert (rc, out.splitlines()[-1:]) == (0, ["event " + PARK_LINE]), (rc, out[-300:])


def test_a_mark_offset_past_the_audits_end_reads_from_its_head(fl):
    """An audit shorter than the mark's offset is a new one: it is read from its head."""
    reader_folder(fl)
    folder = fl.tmp / "requests" / "alpha-canonical"
    (folder / "park-marks.json").write_text(json.dumps({"offset": 10 ** 9, "ids": []}))
    park_result(fl, "r-new-audit")
    rc, out = run("--heartbeat", "30m", "--interval", "0.2s", "--once")
    assert (rc, out.splitlines()[-1:]) == (0, ["event " + PARK_LINE]), (rc, out)
    size = (fl.tmp / "requests" / "audit.jsonl").stat().st_size
    assert json.loads((folder / "park-marks.json").read_text())["offset"] == size


def test_an_audit_line_over_the_cap_is_skipped_and_counted(fl):
    """A line over 64 KiB is never read whole: it is skipped, its count goes to stderr, and the park
    line after it still wakes the wait."""
    reader_folder(fl)
    p, _ = start(*FAST)
    with open(fl.tmp / "requests" / "audit.jsonl", "a", encoding="utf-8") as fh:
        fh.write(json.dumps({"id": "r-huge", "verb": "refresh", "outcome": "done", "x": "y" * (70 * 1024)}) + "\n")
    park_result(fl, "r-after-huge", result=False)
    out, err = p.communicate(timeout=8)
    assert (p.returncode, out.decode().strip()) == (0, "event " + PARK_LINE), (out, err)
    assert err.decode().count("skipped 1 audit line(s) over 64 KiB") == 1, err.decode()


def hold_lock(path):
    """Hold an exclusive flock on PATH through a read-only descriptor, as a seat that can read the
    folder but not write it can; returns the descriptor."""
    path.parent.mkdir(parents=True, exist_ok=True)
    path.touch()
    fd = os.open(path, os.O_RDONLY)
    fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
    return fd


def test_a_held_mark_lock_delays_the_wait_two_seconds_at_most(fl):
    """Another seat that can read the folder can hold the mark's lock. The header prints before any
    lock is taken, the lock is waited for 2 s at most, one stderr line says so, and a 1 s heartbeat
    still ends within 4 s."""
    reader_folder(fl)
    fd = hold_lock(fl.tmp / "requests" / "alpha-canonical" / ".park-marks.lock")
    try:
        t = time.monotonic()
        # Its own process group: the tool runs under uv, whose child holds the pipes, so a hung wait
        # is ended by killing the group, not uv alone.
        p = subprocess.Popen([str(TOOL), "--heartbeat", "1s", "--interval", "0.2s"], stdout=subprocess.PIPE,
                             stderr=subprocess.PIPE, env=dict(os.environ), start_new_session=True)
        try:
            out, err = p.communicate(timeout=4)
        except subprocess.TimeoutExpired:
            os.close(fd)
            fd = None
            os.killpg(p.pid, signal.SIGKILL)
            out, err = p.communicate(timeout=10)
            pytest.fail("the wait did not end within 4 s while another process held the mark's lock: %r" % out)
        took = time.monotonic() - t
    finally:
        if fd is not None:
            os.close(fd)
    lines = out.decode().splitlines()
    assert p.returncode == 0 and lines[0].startswith("fleet-wait: watching") and lines[-1] == "heartbeat 1s", lines
    # The wait went the full 2 s on the held lock before it went on without it: a tool that skipped the
    # lock, or took it blocking, shows in the time or in the line.
    assert err.decode().count("was locked by another process for 2s") == 1 and 2 <= took < 4, (err.decode(), took)


def run_with_deadline(args, deadline):
    """The tool in its own process group, ended at DEADLINE seconds by killing the group (it runs under
    uv, whose child holds the pipes); returns (returncode, stdout, stderr, whether the deadline was hit)."""
    p = subprocess.Popen([str(TOOL), *args], stdout=subprocess.PIPE, stderr=subprocess.PIPE, env=dict(os.environ),
                         start_new_session=True)
    try:
        out, err = p.communicate(timeout=deadline)
        return p.returncode, out.decode(), err.decode(), False
    except subprocess.TimeoutExpired:
        os.killpg(p.pid, signal.SIGKILL)
        out, err = p.communicate(timeout=10)
        return p.returncode, out.decode(), err.decode(), True


LOCKED_LINE = "was locked by another process for 2s"


def test_a_park_is_marked_without_the_lock_after_two_seconds_when_a_seat_holds_it(fl):
    """The commit that marks a printed park takes the mark's lock for 2 s at most (the start's own
    save waits too: two lines), then writes the mark without it. A commit that blocked would hang the
    wait after it printed the event; one that did not wait, or skipped the write, shows in the line
    count or the mark."""
    earlier_wait(fl)
    park_result(fl, "r-held")
    fd = hold_lock(fl.tmp / "requests" / "alpha-canonical" / ".park-marks.lock")
    try:
        rc, out, err, hung = run_with_deadline(["--heartbeat", "20s", "--interval", "0.2s"], 12)
    finally:
        os.close(fd)
    assert not hung, ("the wait hung while a seat held the mark's lock", out, err)
    assert (rc, out.splitlines()[1:]) == (0, ["event " + PARK_LINE]), (rc, out, err)
    assert err.count(LOCKED_LINE) == 2, err
    mark = json.loads((fl.tmp / "requests" / "alpha-canonical" / "park-marks.json").read_text())
    assert "r-held" in mark["ids"], mark


def test_an_offset_only_save_skips_a_held_lock_at_once_and_says_nothing(fl):
    """With no park to mark the offset alone is saved, and only where the lock is free now: a held
    lock costs no wait and no line (the start's own save is the one line)."""
    earlier_wait(fl)
    with open(fl.tmp / "requests" / "audit.jsonl", "a", encoding="utf-8") as fh:
        fh.write(json.dumps({"id": "r-other", "verb": "cancel", "outcome": "done"}) + "\n")
    fd = hold_lock(fl.tmp / "requests" / "alpha-canonical" / ".park-marks.lock")
    try:
        rc, out, err, hung = run_with_deadline(["--heartbeat", "1s", "--interval", "0.2s"], 12)
    finally:
        os.close(fd)
    assert not hung, ("the wait hung while a seat held the mark's lock", out, err)
    assert (rc, out.splitlines()[-1]) == (0, "heartbeat 1s"), (rc, out, err)
    assert err.count(LOCKED_LINE) == 1, err


def test_the_header_prints_before_the_mark_lock_is_waited_for(fl):
    """With the lock held the tool says nothing about it for 2 s. When the header has been read, no
    stderr line has been written yet: a tool that took the lock first would print its line, then
    the header 2 s late."""
    reader_folder(fl)
    fd = hold_lock(fl.tmp / "requests" / "alpha-canonical" / ".park-marks.lock")
    p = None
    try:
        p = subprocess.Popen([str(TOOL), "--heartbeat", "1s", "--interval", "0.2s"], stdout=subprocess.PIPE,
                             stderr=subprocess.PIPE, env=dict(os.environ), start_new_session=True)
        raw = b""
        while not raw.endswith(b"\n"):
            byte = os.read(p.stdout.fileno(), 1)
            if not byte:
                break
            raw += byte
        assert raw.decode().startswith("fleet-wait: watching"), raw
        assert not select.select([p.stderr], [], [], 0)[0], "a stderr line came before the header"
        assert p.poll() is None, "it ended before waiting for the lock"
    finally:
        os.close(fd)
        if p is not None:
            try:
                p.communicate(timeout=10)
            except subprocess.TimeoutExpired:
                os.killpg(p.pid, signal.SIGKILL)
                p.communicate(timeout=10)


def test_a_failed_refresh_wakes_the_wait_and_says_it_failed(fl):
    """A seat that parked and got no successor is what the hub most needs to hear."""
    reader_folder(fl)
    p, _ = start(*FAST)
    park_result(fl, "r-failed", outcome="failed", result=False)
    assert finish(p) == (0, "event " + PARK_LINE + " -- the refresh FAILED, so the seat may have no successor")


PARK_LINE_B = PARK_LINE.replace("(d) the park text names the context gate", "(b) the session lasted 5 min, under 15 min")


@pytest.mark.parametrize("verb,outcome", [("refresh", "refused"), ("down", "done"), ("refresh", "cancelled"),
                                          ("up", "failed")])
def test_only_a_served_or_failed_refresh_wakes_the_wait(fl, verb, outcome):
    """The verb and outcome filter: a park line on any other audit line wakes nothing. The control,
    a served refresh's line after it, wakes the same wait, and is its only line."""
    reader_folder(fl)
    p, _ = start(*FAST)
    park_result(fl, "r-other", verb=verb, outcome=outcome, result=False)
    time.sleep(0.5)
    park_result(fl, "r-control", line=PARK_LINE_B, result=False)
    rc, out = finish(p)
    assert (rc, out.splitlines()) == (0, ["event " + PARK_LINE_B]), (rc, out)


def test_the_mark_is_written_only_after_the_line_is_printed(fl):
    """A wait whose output cannot be written (its reader went away) has shown the park to no one, so
    it marks nothing, and the next wait wakes on it."""
    earlier_wait(fl)
    p, header = launch(FAST, dict(os.environ))
    assert header.startswith("fleet-wait: watching"), header
    p.stdout.close()        # the reader is gone: the event line cannot be written
    park_result(fl, "r-unprinted")
    p.wait(timeout=8)
    mark = json.loads((fl.tmp / "requests" / "alpha-canonical" / "park-marks.json").read_text())
    assert "r-unprinted" not in mark["ids"], mark
    rc, out = run("--heartbeat", "30m", "--interval", "0.2s", "--once")
    assert (rc, out.splitlines()[-1:]) == (0, ["event " + PARK_LINE]), (rc, out)


def load_wait():
    """fleet-wait as a module, reading its paths from this case's environment."""
    loader = importlib.machinery.SourceFileLoader("fleet_wait_case", str(TOOL))
    spec = importlib.util.spec_from_loader("fleet_wait_case", loader)
    mod = importlib.util.module_from_spec(spec)
    loader.exec_module(mod)
    return mod


def test_two_writers_of_one_mark_keep_both_ids(fl, monkeypatch):
    """The mark is rewritten under its flock: each writer here is slowed between reading the mark and
    renaming its new copy over it, so without the lock the second reads the mark before the first
    replaced it, and one id is lost."""
    reader_folder(fl)
    folder = fl.tmp / "requests" / "alpha-canonical"
    mod = load_wait()
    real = os.replace

    def slow(a, b, *k, **kw):
        time.sleep(0.3)
        return real(a, b, *k, **kw)
    watches = []
    for _ in range(2):
        w = mod.Watch.__new__(mod.Watch)
        w.park_folder, w.park_saved = folder, None
        watches.append(w)
    monkeypatch.setattr(mod.os, "replace", slow)
    ts = [threading.Thread(target=w.write_park_mark, args=({"r-%d" % i}, 0)) for i, w in enumerate(watches)]
    for t in ts:
        t.start()
    for t in ts:
        t.join(10)
    monkeypatch.setattr(mod.os, "replace", real)
    mark = json.loads((folder / "park-marks.json").read_text())
    assert mark["ids"] == ["r-0", "r-1"], mark


def test_a_linked_requester_folder_keeps_no_mark(fl):
    """The reader's requester folder is a link to a folder elsewhere: no mark is read or written
    through it, so the wait keeps none, as for a reader with no folder."""
    elsewhere = fl.tmp / "elsewhere"
    elsewhere.mkdir()
    (fl.tmp / "requests").mkdir(parents=True, exist_ok=True)
    (fl.tmp / "requests" / "alpha-canonical").symlink_to(elsewhere, target_is_directory=True)
    (elsewhere / "park-marks.json").write_text(json.dumps({"offset": 0, "ids": []}))
    park_result(fl, "r-link", folder=False)
    assert run("--heartbeat", "30m", "--interval", "0.2s", "--once") == (1, run_header(fl))
    assert sorted(x.name for x in elsewhere.iterdir()) == ["park-marks.json"] \
        and json.loads((elsewhere / "park-marks.json").read_text()) == {"offset": 0, "ids": []}


def test_an_over_cap_mark_is_said_and_rewritten_with_the_audits_end_as_its_offset_and_no_ids(fl):
    reader_folder(fl)
    mark = fl.tmp / "requests" / "alpha-canonical" / "park-marks.json"
    mark.write_text(json.dumps({"offset": 0, "ids": ["r-%07d" % i for i in range(40000)]}))
    p, _ = start(*FAST)
    park_result(fl, "r-cap", result=False)
    out, err = p.communicate(timeout=8)
    assert (p.returncode, out.decode().strip()) == (0, "event " + PARK_LINE), (out, err)
    assert err.decode().count("is over 256 KiB; rewriting it with the audit's end as its offset and no ids") == 1, err.decode()
    doc = json.loads(mark.read_text())
    assert doc["ids"] == ["r-cap"] and mark.stat().st_size < 1024, doc


def _lock_refused(fl, make, tmp_target=None):
    """One wait with the mark's lock name made by MAKE(path): it ends within 8 s, keeps no mark, and
    tmp_target (a link's target) is never made."""
    reader_folder(fl)
    lock = fl.tmp / "requests" / "alpha-canonical" / ".park-marks.lock"
    make(lock)
    p = subprocess.Popen([str(TOOL), "--heartbeat", "1s", "--interval", "0.2s", "--once"],
                         stdout=subprocess.PIPE, stderr=subprocess.PIPE, env=dict(os.environ),
                         start_new_session=True)
    try:
        out, err = p.communicate(timeout=8)
    except subprocess.TimeoutExpired:
        with contextlib.suppress(OSError):
            os.close(os.open(lock, os.O_WRONLY | os.O_NONBLOCK))
        os.killpg(p.pid, signal.SIGKILL)
        p.communicate(timeout=10)
        pytest.fail("the wait did not end within 8 s: it blocked opening the mark's lock")
    assert not (lock.parent / "park-marks.json").exists(), "a mark was written under a refused lock"
    if tmp_target is not None:
        assert not tmp_target.exists(), "the lock's link was followed"
    assert err.decode().count("refusing the park mark lock") == 1, err.decode()
    assert p.returncode == 1, (p.returncode, out, err)
    return out.decode(), err.decode()


def test_a_symlinked_mark_lock_is_refused_by_the_wait(fl):
    target = fl.tmp / "mark-lock-target"
    _lock_refused(fl, lambda lock: lock.symlink_to(target), target)


def test_a_fifo_as_the_mark_lock_does_not_block_the_wait(fl):
    _lock_refused(fl, os.mkfifo)


def test_a_hard_linked_mark_lock_is_refused_by_the_wait(fl):
    other = fl.tmp / "mark-lock-other"
    other.write_text("keep")
    _, err = _lock_refused(fl, lambda lock: os.link(other, lock))
    assert "2 links" in err and other.read_text() == "keep", err


def test_an_unresolved_reader_wakes_once_on_a_park_and_never_at_the_start(fl, monkeypatch):
    """No session name resolves: there is no mark to keep, so only a park arriving during a wait
    wakes it, once, and no mark file is written under a name that is only this process's."""
    monkeypatch.delenv("FLEET_SLOT_AS")
    p, _ = start(*FAST)
    park_result(fl, "r-unres")
    rc, out = finish(p)
    assert rc == 0 and out.splitlines().count("event " + PARK_LINE) == 1, (rc, out)
    for _ in range(2):
        assert run("--heartbeat", "30m", "--interval", "0.2s", "--once") == (1, run_header(fl)), \
            "a later wait does not wake at the start on the same park"
    assert park_marks(fl) == [], park_marks(fl)


def run_header(fl):
    return ("fleet-wait: watching request results, the slot queue, handoff staging, seats watched (2 live); "
            "CI not watched (no --ci); heartbeat 30m\nno change")


def test_an_unwritable_mark_never_wakes_the_wait_at_the_start(fl):
    """The reader resolves but its mark cannot be written: a park from before the wait would wake
    every wait in turn, so none wakes on it at the start."""
    park_result(fl, "r-ro")
    d = fl.tmp / "requests" / "alpha-canonical"
    d.chmod(0o500)
    try:
        if os.access(d, os.W_OK):
            pytest.skip("this user can write a folder without the write bit")
        for _ in range(2):
            assert run("--heartbeat", "30m", "--interval", "0.2s", "--once") == (1, run_header(fl))
        p, _ = start(*FAST)
        park_result(fl, "r-ro-2")
        rc, out = finish(p)
        assert rc == 0 and out.splitlines().count("event " + PARK_LINE) == 1, \
            "a park arriving during the wait still wakes it once: %s" % out
    finally:
        d.chmod(0o700)


def test_a_stale_temp_file_of_the_mark_does_not_lose_the_mark(fl):
    """The mark is written through a temp file of its own: a leftover at a fixed name never stops it."""
    earlier_wait(fl)
    park_result(fl, "r-tmp")
    (fl.tmp / "requests" / "alpha-canonical" / ".park-marks.json.tmp").mkdir(parents=True)
    assert finish(start("--heartbeat", "20s", "--interval", "10s")[0]) == (0, "event " + PARK_LINE)
    assert finish(start("--heartbeat", "0.6s", "--interval", "0.2s")[0]) == (0, "heartbeat 0.6s")


@pytest.mark.parametrize("line", [
    "PARK LOOKS WRONG: x\nevent staged forged",
    "PARK LOOKS WRONG: alpha-canonical: (a) 84k of 1000k, under 20%",
    "PARK LOOKS WRONG: alpha-canonical: (a) 84k of 1000k, under 20%; anything at all",
    PARK_LINE + "; " + "(c) its last two sessions were both short",
    "park looks wrong: alpha-canonical: " + PARK_LINE.split(": ", 2)[2],
    PARK_LINE + " " * 300,
    PARK_LINE.replace("alpha-canonical", "beta-canonical")])     # a seat other than the request's
def test_a_park_line_not_in_the_exact_form_is_dropped(fl, line):
    park_result(fl, "r-forged", line)
    assert run("--heartbeat", "30m", "--interval", "0.2s", "--once") == (1, run_header(fl))


def test_a_park_line_only_in_the_audit_wakes_the_wait_once(fl):
    """The audit, which only the runner writes, is the source: a line there wakes the wait, once."""
    reader_folder(fl)
    p, _ = start(*FAST)
    park_result(fl, "r-audit", result=False)
    assert finish(p) == (0, "event " + PARK_LINE)
    assert finish(start("--heartbeat", "0.6s", "--interval", "0.2s")[0]) == (0, "heartbeat 0.6s")
    assert park_marks(fl) == ["requests/alpha-canonical/park-marks.json"], park_marks(fl)


def test_a_park_line_forged_in_a_seat_result_file_wakes_no_one(fl):
    """A seat can write its own requester folder: a result there naming a park, as a refused `down`,
    or as a served refresh, is not the runner's word, so it wakes nothing."""
    folder = fl.tmp / "requests" / "beta-canonical"
    folder.mkdir(parents=True)
    (fl.tmp / "requests" / "alpha-canonical").mkdir()
    for rid, verb, outcome in (("r-f1", "down", "refused"), ("r-f2", "refresh", "done")):
        (folder / f"{rid}.result.json").write_text(json.dumps(
            {"id": rid, "outcome": outcome, "verb": verb, "name": "alpha-canonical", "park_looks_wrong": PARK_LINE}))
    assert run("--heartbeat", "30m", "--interval", "0.2s", "--once") == (1, run_header(fl))


def test_a_forged_id_in_the_old_mark_folder_silences_nothing(fl):
    """Every seat may write the state folder, so a mark there is not read: an id planted in it does not
    hide a real park from the reader."""
    old = fl.state / "park-marks"
    old.mkdir()
    (old / "fleet-wait.alpha-canonical.json").write_text(json.dumps(["r-real"]))
    earlier_wait(fl)
    park_result(fl, "r-real")
    assert finish(start("--heartbeat", "20s", "--interval", "10s")[0]) == (0, "event " + PARK_LINE)


def test_a_nested_mark_file_never_crashes_the_wait(fl):
    """A mark nested past the parser's depth, under the read cap, reads as no mark: the wait runs and,
    with no offset, does not wake at the start; the mark it writes then holds one, and a park after it
    wakes the next wait."""
    park_result(fl, "r-deep")
    deep = "[" * 100000 + "]" * 100000
    (fl.tmp / "requests" / "alpha-canonical" / "park-marks.json").write_text(deep)
    (fl.state / "park-marks").mkdir()
    (fl.state / "park-marks" / "fleet-wait.alpha-canonical.json").write_text(deep)
    assert run("--heartbeat", "30m", "--interval", "0.2s", "--once") == (1, run_header(fl))
    park_result(fl, "r-deep-2")
    rc, out = run("--heartbeat", "30m", "--interval", "0.2s", "--once")
    assert (rc, out.splitlines()[-1:]) == (0, ["event " + PARK_LINE]), (rc, out[-400:])


def test_a_reader_with_no_requester_folder_never_wakes_at_the_start(fl):
    """The name resolves, but no requester folder holds its mark: as an unresolved reader, it wakes
    once on a park that arrives during a wait, and never at the start."""
    park_result(fl, "r-nf", folder=False)
    assert run("--heartbeat", "30m", "--interval", "0.2s", "--once") == (1, run_header(fl))
    p, _ = start(*FAST)
    park_result(fl, "r-nf-2", folder=False)
    rc, out = finish(p)
    assert rc == 0 and out.splitlines().count("event " + PARK_LINE) == 1, (rc, out)
    assert park_marks(fl) == [], park_marks(fl)


def test_a_park_line_older_than_the_queue_keeps_a_request_is_not_read(fl):
    park_result(fl, "r-old", at=int(time.time()) - 8 * 24 * 3600)
    assert run("--heartbeat", "30m", "--interval", "0.2s", "--once") == (1, run_header(fl))


def test_a_changed_outcome_is_an_event(fl):
    fl.result("r1", "waiting")
    p, _ = start(*FAST)
    fl.result("r1", "done")
    assert finish(p) == (0, "event request-result r1 done")


def test_a_slot_request_queued_while_free_is_an_event(fl):
    p, _ = start(*FAST)
    fl.slot(None, ["keystone-groove-canonical"])
    assert finish(p) == (0, "event slot-queued keystone-groove-canonical")


def test_the_slot_coming_free_with_a_queue_is_an_event(fl):
    fl.slot("alpha-canonical", ["beta-canonical"])
    p, _ = start(*FAST)
    fl.slot(None, ["beta-canonical"])
    assert finish(p) == (0, "event slot-queued beta-canonical")


def test_a_request_already_queued_against_a_free_slot_is_an_event_at_once(fl):
    """A request queued before the wait starts is one nobody has seen. Compared only with the queue
    as found at the start, it raised nothing until the queue changed: finmodel-canonical's request
    of 2026-12-06 05:42 sat through a 15-minute heartbeat armed at 05:46 against a free slot. It is
    reported before the first interval, so a long interval proves the wait did not poll for it."""
    fl.slot(None, ["finmodel-canonical"])
    t = time.monotonic()
    p, _ = start("--heartbeat", "20s", "--interval", "10s")
    assert finish(p) == (0, "event slot-queued finmodel-canonical")
    assert time.monotonic() - t < 5


def test_a_request_already_queued_is_an_event_under_once(fl):
    fl.slot(None, ["finmodel-canonical"])
    t = time.monotonic()
    assert run("--heartbeat", "30m", "--interval", "10s", "--once", timeout=8) == (
        0, "fleet-wait: watching request results, the slot queue, handoff staging, seats watched (2 live); "
        "CI not watched (no --ci); heartbeat 30m\nevent slot-queued finmodel-canonical")
    assert time.monotonic() - t < 5


def test_a_queue_behind_a_holder_at_the_start_is_not_an_event(fl):
    fl.slot("alpha-canonical", ["beta-canonical"])
    rc, out = run("--heartbeat", "0.6s", "--interval", "0.1s")
    assert rc == 0 and out.splitlines()[-1] == "heartbeat 0.6s", (rc, out)


def test_the_same_holder_queuing_again_after_a_release_is_an_event(fl):
    """Armed while beta held the slot: the release, then beta queuing again. The queue it ends with
    is one nobody has seen, whatever the queue was earlier (measured 2026-11-15, 18:42 to 19:12, when
    a comparison with the start alone hid such a request until the heartbeat)."""
    fl.slot("beta-canonical", [])
    p, _ = start(*FAST)
    time.sleep(0.5)
    fl.slot(None, [])
    time.sleep(0.5)
    fl.slot(None, ["beta-canonical"])
    assert finish(p) == (0, "event slot-queued beta-canonical")


def test_a_staged_handoff_is_an_event(fl):
    p, _ = start(*FAST)
    (fl.state / "handoff-staging" / "2026-11-12-1930-x-park.md").write_text("x")
    assert finish(p) == (0, "event staged 2026-11-12-1930-x-park.md")


def test_a_live_seat_going_missing_is_an_event(fl):
    p, header = start(*FAST)
    assert "seats watched (2 live)" in header, header
    fl.snapshot({"alpha-canonical": "live", "beta-canonical": "dead", "gamma-canonical": "dead"})
    assert finish(p) == (0, "event seat-missing beta-canonical dead")


def test_a_live_seat_absent_from_the_snapshot_is_an_event(fl):
    p, _ = start(*FAST)
    fl.snapshot({"alpha-canonical": "live"})
    assert finish(p) == (0, "event seat-missing beta-canonical absent")


def test_a_snapshot_going_stale_is_an_event(fl):
    p, _ = start(*FAST)
    fl.snapshot({"alpha-canonical": "live", "beta-canonical": "live"}, age=100)
    rc, out = finish(p)
    assert rc == 0 and out.startswith("event snapshot-stale 10") and out.endswith("s"), (rc, out)


def test_a_stale_snapshot_at_the_start_is_said_and_not_watched(fl):
    fl.snapshot({"alpha-canonical": "live"}, age=100)
    p, header = start("--heartbeat", "0.3s", "--interval", "0.1s")
    assert "seats NOT watched (the snapshot was already older than 45s)" in header, header
    assert finish(p) == (0, "heartbeat 0.3s")


def test_a_snapshot_with_no_seats_is_watched_and_said(fl):
    """A machine with no seats declared has a readable, empty snapshot: not "no readable snapshot",
    and its going stale still ends the wait."""
    fl.snapshot({})
    p, header = start(*FAST)
    assert "seats watched (0 live; the snapshot names no seat for this machine)" in header, header
    fl.snapshot({}, age=100)
    rc, out = finish(p)
    assert rc == 0 and out.startswith("event snapshot-stale"), (rc, out)


def test_an_unreadable_snapshot_is_said(fl):
    (fl.state / "sessions.json").write_text("{not json")
    p, header = start("--heartbeat", "0.3s", "--interval", "0.1s")
    assert "seats NOT watched (no readable snapshot at" in header, header
    assert finish(p) == (0, "heartbeat 0.3s")


SNAPSHOT_CAP = 16 * 1024 * 1024     # the most the wait reads of the snapshot, as of any JSON file it watches


def pad_snapshot_to(fl, size):
    """The snapshot as `fl.snapshot` writes it, padded to exactly SIZE bytes with one extra field."""
    fl.snapshot({"alpha-canonical": "live"})
    path = fl.state / "sessions.json"
    doc = json.loads(path.read_text())
    doc["pad"] = ""
    doc["pad"] = "x" * (size - len(json.dumps(doc).encode()))
    path.write_text(json.dumps(doc))
    assert path.stat().st_size == size


def test_a_snapshot_of_16_mib_is_read_and_one_byte_more_is_not(fl):
    """The cap on a JSON file the wait reads is 16 MiB: at it the snapshot is watched, one byte over it
    reads as absent and the header says so."""
    pad_snapshot_to(fl, SNAPSHOT_CAP)
    p, header = start("--heartbeat", "0.3s", "--interval", "0.1s")
    assert "seats watched (1 live" in header, header
    finish(p)
    pad_snapshot_to(fl, SNAPSHOT_CAP + 1)
    p, header = start("--heartbeat", "0.3s", "--interval", "0.1s")
    assert "seats NOT watched (no readable snapshot at" in header, header
    assert finish(p) == (0, "heartbeat 0.3s")


def test_the_context_read_refuses_a_snapshot_over_the_cap(fl):
    """snapshot_context reads the snapshot as every other JSON file the wait watches: at 16 MiB a live
    seat's context is read, one byte over it nothing is. The padded file is valid JSON, so only the cap
    refuses it."""
    mod = load_wait()
    fl.snapshot({"alpha-canonical": "live"}, ctx={"alpha-canonical": 30})
    path = fl.state / "sessions.json"
    doc = json.loads(path.read_text())
    for size, want in ((SNAPSHOT_CAP, {"alpha-canonical": 30.0}), (SNAPSHOT_CAP + 1, {})):
        doc["pad"] = ""
        doc["pad"] = "x" * (size - len(json.dumps(doc).encode()))
        path.write_text(json.dumps(doc))
        assert path.stat().st_size == size
        assert mod.snapshot_context() == want, size


def test_snapshot_max_age_comes_from_the_config(fl):
    (fl.tmp / "config").write_text("snapshot-max-age = 200\n")
    fl.snapshot({"alpha-canonical": "live"}, age=100)
    p, header = start("--heartbeat", "0.3s", "--interval", "0.1s")
    assert "seats watched (1 live)" in header, header
    finish(p)


def test_a_ci_change_is_an_event(fl):
    p, header = start("--ci", "--ci-every", "0.2s", *FAST)
    assert "CI watched (run-1 running)" in header, header
    fl.ci("run-1", "passed")
    assert finish(p) == (0, "event ci run-1 passed")


def test_ci_is_polled_only_every_ci_every(fl):
    p, _ = start("--ci", "--ci-every", "10m", "--heartbeat", "0.6s", "--interval", "0.2s")
    fl.ci("run-2", "running")
    assert finish(p) == (0, "heartbeat 0.6s")


def test_an_unreachable_ci_is_said_at_the_start(fl):
    (fl.tmp / "ci.fail").write_text("")
    p, header = start("--ci", "--heartbeat", "0.3s", "--interval", "0.1s")
    assert "CI NOT watched: ci-trigger: ssh never reached the node" in header, header
    # The way a sandboxed seat watches a run instead (the fleet's run-end answer of 2026-11-15): named in
    # the line, so a seat reading it does not have to find that answer elsewhere.
    assert "ci-trigger wait <run-id>" in header and "bare" in header, header
    assert finish(p) == (0, "heartbeat 0.3s")


def test_without_ci_it_is_said_unwatched(fl):
    p, header = start("--heartbeat", "0.3s", "--interval", "0.1s")
    assert "CI not watched (no --ci)" in header, header
    finish(p)


def test_several_changes_print_one_line_each(fl):
    p, _ = start("--heartbeat", "20s", "--interval", "1s")
    fl.result("r-a", "done")
    (fl.state / "handoff-staging" / "h.md").write_text("x")
    rc, out = finish(p)
    assert rc == 0 and out.splitlines() == ["event request-result r-a done", "event staged h.md"], (rc, out)


# ---- --once, signals, usage --------------------------------------------------------------------
def test_a_heartbeat_past_the_cache_lifetime_is_refused(fl):
    # A session woken after Claude Code's 1-hour prompt cache has expired rewrites its whole context
    # at the cache-write price instead of reading it, so the heartbeat stays at 55 minutes or under.
    p = subprocess.run([str(TOOL), "--heartbeat", "56m", "--interval", "0.2s", "--once"],
                       capture_output=True, text=True, timeout=30, env=dict(os.environ))
    assert p.returncode == 2 and "cache" in p.stderr, (p.returncode, p.stderr)
    assert run("--heartbeat", "2h", "--interval", "0.2s", "--once")[0] == 2
    assert run("--heartbeat", "55m", "--interval", "0.2s", "--once")[0] == 1



def test_once_with_no_change_exits_1(fl):
    assert run("--heartbeat", "30m", "--interval", "0.2s", "--once")[0] == 1


def test_once_with_a_change_exits_0(fl):
    p, _ = start("--heartbeat", "30m", "--interval", "0.5s", "--once")
    fl.result("r-once", "failed")
    assert finish(p) == (0, "event request-result r-once failed")


@pytest.mark.parametrize("sig", [signal.SIGTERM, signal.SIGINT])
def test_a_signal_ends_the_wait_cleanly(fl, sig):
    p, _ = start("--heartbeat", "30m", "--interval", "0.2s")
    time.sleep(0.3)
    p.send_signal(sig)
    rc, out = finish(p)
    assert rc == 0 and out == f"stopped ({sig.name})", (rc, out)


# ---- one heartbeat per holder ------------------------------------------------------------------

def rec(fl, holder="alpha-canonical"):
    return fl.state / "heartbeats" / f"{holder}.rec"


def plant_stale(fl, holder, age=3600):
    """A record whose wait died without cleaning up: the file is there and nobody holds its lock."""
    path = rec(fl, holder)
    path.parent.mkdir(exist_ok=True)
    path.write_text(f"holder: {holder}\nstarted: {time.time() - age}\nheartbeat: 1200.0\ninterval: 0.2\n")
    os.utime(path, (time.time() - age,) * 2)
    return path.read_text()


def lock_held(path):
    fd = os.open(path, os.O_RDONLY)
    try:
        fcntl.flock(fd, fcntl.LOCK_SH | fcntl.LOCK_NB)
        return False
    except OSError:
        return True
    finally:
        os.close(fd)


def holder_pid(path):
    """The pid of the process holding the record's lock (the python process, not the uv wrapper).
    Linux: from /proc/locks by inode. macOS has no /proc, so there it is the one process `lsof -t`
    finds with the record open: the holder keeps its fd open for its whole life, and nothing else
    opens the record except for a moment."""
    if Path("/proc/locks").exists():
        ino = os.stat(path).st_ino
        for line in Path("/proc/locks").read_text().splitlines():
            f = line.split()
            if "FLOCK" in f and f[5].endswith(f":{ino}"):
                return int(f[4])
        raise AssertionError(f"no flock on inode {ino}")
    out = subprocess.run(["lsof", "-t", str(path)], stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
                         text=True).stdout.split()
    assert len(out) == 1, f"expected one process with {path} open, lsof found {out}"
    return int(out[0])


def arm_as(holder, *args):
    env = dict(os.environ, FLEET_SLOT_AS=holder)
    p, header = launch(args, env)
    assert header.startswith("fleet-wait: watching"), header
    return p


def test_a_heartbeat_writes_its_record_and_removes_it_on_a_wake(fl):
    p, _ = start(*FAST)
    text = rec(fl).read_text()
    assert text.splitlines()[0] == "holder: alpha-canonical" and "interval: 0.2" in text, text
    fl.result("r-wake", "done")
    assert finish(p)[0] == 0
    assert not rec(fl).exists()


def test_a_heartbeat_removes_its_record_on_sigterm(fl):
    p, _ = start(*FAST)
    assert rec(fl).exists()
    p.send_signal(signal.SIGTERM)
    assert finish(p)[0] == 0
    assert not rec(fl).exists()


def test_a_heartbeat_removes_its_record_on_an_exception(fl):
    """A config that is not valid UTF-8 makes the tool raise after the record is written."""
    (fl.tmp / "config").write_bytes(b"\xff\xfe\x00")
    rc, _out = run(*FAST)
    assert rc not in (0, 2), rc
    assert not rec(fl).exists()


def test_a_second_heartbeat_for_the_same_holder_is_refused(fl):
    p, _ = start(*FAST)
    before = rec(fl).read_text()
    q = subprocess.run([str(TOOL), *FAST], capture_output=True, text=True, timeout=10, env=dict(os.environ))
    assert q.returncode == 2 and q.stdout == "", (q.returncode, q.stdout)
    assert q.stderr.startswith("fleet-wait: REFUSED: a heartbeat for alpha-canonical is already armed"), q.stderr
    assert rec(fl).read_text() == before
    fl.result("r-first", "done")
    assert finish(p) == (0, "event request-result r-first done")
    assert not rec(fl).exists()


def test_a_different_holder_is_not_refused(fl):
    p, _ = start(*FAST)
    q = arm_as("beta-canonical", *FAST)
    assert rec(fl, "beta-canonical").exists() and rec(fl).exists()
    fl.result("r-both", "done")
    assert finish(p)[0] == 0 and finish(q)[0] == 0


def test_a_record_with_no_lock_holder_does_not_refuse_and_is_replaced(fl):
    old = plant_stale(fl, "alpha-canonical")
    p, _ = start(*FAST)
    new = rec(fl).read_text()
    assert new != old and lock_held(rec(fl))
    p.send_signal(signal.SIGTERM)
    finish(p)


def test_a_sigkilled_heartbeat_is_taken_over_at_once(fl):
    """The kernel frees the lock when the holder dies by SIGKILL, with the record file left behind.
    The next wait for the same holder is not refused and takes the record over. The signal goes to
    the python process holding the lock, not the uv wrapper that launched it."""
    p, _ = start(*FAST)
    holder = holder_pid(rec(fl))
    old = rec(fl).read_text()
    os.kill(holder, signal.SIGKILL)
    for _ in range(50):
        if not lock_held(rec(fl)):
            break
        time.sleep(0.1)
    assert rec(fl).exists()  # SIGKILL ran no cleanup
    q, _ = start(*FAST)
    assert rec(fl).read_text() != old
    assert holder_pid(rec(fl)) != holder
    q.send_signal(signal.SIGTERM)
    finish(q)
    p.kill()
    p.communicate()


def test_the_record_is_refreshed_while_waiting(fl):
    p, _ = start(*FAST)
    os.utime(rec(fl), (time.time() - 5,) * 2)
    time.sleep(0.5)
    assert time.time() - os.path.getmtime(rec(fl)) < 2
    p.send_signal(signal.SIGTERM)
    finish(p)


def test_the_record_is_written_in_place_so_the_lock_stays_on_its_inode(fl):
    p, _ = start(*FAST)
    ino = os.stat(rec(fl)).st_ino
    time.sleep(0.8)
    assert os.stat(rec(fl)).st_ino == ino and lock_held(rec(fl))
    p.send_signal(signal.SIGTERM)
    finish(p)


def test_armed_lists_the_live_one_and_the_json_parses(fl):
    p, _ = start(*FAST)
    plant_stale(fl, "beta-canonical")
    rc, out = run("--armed")
    assert rc == 0 and "alpha-canonical" in out.split("stale")[0], out
    assert "stale" in out and "beta-canonical" in out.split("stale")[1], out
    rc, out = run("--armed", "--json")
    d = json.loads(out)
    assert rc == 0 and [r["holder"] for r in d["armed"]] == ["alpha-canonical"], d
    assert [r["holder"] for r in d["stale"]] == ["beta-canonical"], d
    p.send_signal(signal.SIGTERM)
    finish(p)


def test_armed_with_nothing_armed(fl):
    assert run("--armed") == (0, "armed: none")
    assert json.loads(run("--armed", "--json")[1]) == {"armed": [], "stale": []}


def test_once_writes_no_record(fl):
    p, _ = start("--heartbeat", "30m", "--interval", "0.5s", "--once")
    assert not rec(fl).exists() and not (fl.state / "heartbeats").exists()
    fl.result("r-once2", "failed")
    finish(p)


def test_an_unresolved_holder_is_said_in_the_records_first_line(fl, monkeypatch):
    monkeypatch.delenv("FLEET_SLOT_AS")
    p, _ = start(*FAST)
    (path,) = list((fl.state / "heartbeats").glob("unresolved-*.rec"))
    assert "UNRESOLVED" in path.read_text().splitlines()[0]
    p.send_signal(signal.SIGTERM)
    finish(p)


@pytest.mark.parametrize("args", [(), ("--heartbeat",), ("--heartbeat", "1m", "--heartbeat-only", "--ci"), ("--heartbeat", "soon"), ("--heartbeat", "0"),
                                  ("--heartbeat", "1m", "--frob"), ("--heartbeat", "1m", "--interval", "-1")])
def test_usage_errors_exit_2(fl, args):
    assert run(*args)[0] == 2


if __name__ == "__main__":
    sys.exit(pytest.main([__file__, "-q", "-p", "no:cacheprovider"]))


# ---- a seat passing a context level ------------------------------------------------------------

LIVE2 = {"alpha-canonical": "live", "beta-canonical": "live"}


def test_a_seat_passing_the_high_level_wakes_the_wait(fl):
    fl.snapshot(LIVE2, ctx={"alpha-canonical": 12, "beta-canonical": 10})
    p, _ = start(*FAST)
    fl.snapshot(LIVE2, ctx={"alpha-canonical": 12, "beta-canonical": 26})
    assert finish(p) == (0, "event seat-context beta-canonical is at 26%. If it isn't parking, ask it to.")


def test_a_seat_passing_the_critical_level_wakes_it_again(fl):
    """At the start the seat is past the high level, which was reported before this wait: only the
    next level is news."""
    fl.snapshot(LIVE2, ctx={"alpha-canonical": 30, "beta-canonical": 10})
    p, _ = start(*FAST)
    fl.snapshot(LIVE2, ctx={"alpha-canonical": 36, "beta-canonical": 10})
    assert finish(p) == (0, "event seat-context alpha-canonical is at 36%. If it isn't parking, ask it to.")


def test_a_seat_already_past_a_level_at_the_start_does_not_wake_it(fl):
    fl.snapshot(LIVE2, ctx={"alpha-canonical": 30, "beta-canonical": 40})
    p, _ = start("--heartbeat", "0.8s", "--interval", "0.2s")
    fl.snapshot(LIVE2, ctx={"alpha-canonical": 31, "beta-canonical": 41})
    assert finish(p) == (0, "heartbeat 0.8s")


def test_a_seat_that_is_not_live_does_not_wake_it(fl):
    fl.snapshot({"alpha-canonical": "live", "beta-canonical": "dead"}, ctx={"alpha-canonical": 10, "beta-canonical": 10})
    p, _ = start("--heartbeat", "0.8s", "--interval", "0.2s")
    fl.snapshot({"alpha-canonical": "live", "beta-canonical": "dead"}, ctx={"alpha-canonical": 10, "beta-canonical": 90})
    assert finish(p) == (0, "heartbeat 0.8s")


def test_the_context_levels_come_from_the_config_with_the_status_defaults(fl):
    """No config and no variable: 25 and 35, the levels `fleet-canonicals status` flags with, below
    compaction near 36.7% of a 1M window under the base's pinned auto-compact window."""
    (fl.tmp / "config").write_text("")
    fl.snapshot(LIVE2, ctx={"alpha-canonical": 15, "beta-canonical": 10})
    p, _ = start("--heartbeat", "0.8s", "--interval", "0.2s")
    fl.snapshot(LIVE2, ctx={"alpha-canonical": 24, "beta-canonical": 10})
    assert finish(p) == (0, "heartbeat 0.8s"), "24% is under the default high level"
    fl.snapshot(LIVE2, ctx={"alpha-canonical": 26, "beta-canonical": 10})
    p, _ = start(*FAST)
    fl.snapshot(LIVE2, ctx={"alpha-canonical": 36, "beta-canonical": 10})
    assert finish(p)[1].startswith("event seat-context alpha-canonical is at 36%")


# ---- the local copy of the alerts --------------------------------------------------------------

def test_a_machine_with_no_alerts_copy_sees_no_difference(fl):
    p, header = start("--heartbeat", "0.6s", "--interval", "0.2s")
    assert "alerts" not in header, header
    assert finish(p) == (0, "heartbeat 0.6s")


def test_a_message_already_unread_at_the_start_wakes_the_wait_at_once(fl):
    fl.alerts([("m1", "a backup stopped")])
    p, header = start(*FAST)
    assert "alerts watched" in header and "NOT" not in header.split("alerts watched")[1].split(";")[0], header
    assert finish(p) == (0, "event alerts 1 new")


def test_a_new_message_wakes_the_wait_once(fl):
    fl.alerts([("m1", "old")])
    run("--heartbeat", "5s", "--once")  # reads the copy with this seat's mark, so m1 is seen
    p, _ = start(*FAST)
    time.sleep(0.5)  # the first look at the copy comes just after the header; plant after it
    fl.alerts([("m1", "old"), ("m2", "a check went down")])
    assert finish(p) == (0, "event alerts 1 new")
    p, _ = start("--heartbeat", "0.6s", "--interval", "0.2s")
    assert finish(p) == (0, "heartbeat 0.6s"), "the mark moved, so the same message does not wake it again"


def test_reading_here_leaves_the_digests_own_mark_alone(fl):
    fl.alerts([("m1", "a backup stopped")])
    run("--heartbeat", "5s", "--once")
    shown = subprocess.run([os.environ["FLEET_WAIT_NTFY_CMD"], "show", "--new", "digest-reader"],
                           capture_output=True, text=True, env=dict(os.environ)).stdout
    assert "a backup stopped" in shown, "another reader's mark still sees the message"


def closed(path):
    """Close a folder to writing, as a seat's sandbox does; skip where this user can write it anyway."""
    path.mkdir(parents=True, exist_ok=True)
    path.chmod(0o555)
    if os.access(path, os.W_OK):
        pytest.skip("this user writes a read-only folder")


def test_an_alert_wakes_a_session_that_may_not_write_the_alerts_folder(fl):
    fl.alerts([("m1", "a backup stopped")])
    closed(fl.tmp / "xdg" / "ntfy-inbox")
    p, header = start(*FAST)
    assert "alerts watched" in header, header
    assert finish(p) == (0, "event alerts 1 new")
    p, _ = start("--heartbeat", "0.6s", "--interval", "0.2s")
    assert finish(p) == (0, "heartbeat 0.6s"), "the mark was kept, so the same message does not wake it again"


def test_a_read_that_fails_at_the_start_is_said_in_the_first_line_and_wakes_nothing(fl):
    fl.alerts([("m1", "x")])
    closed(fl.state / "alert-marks")
    p, header = start("--heartbeat", "0.6s", "--interval", "0.2s")
    assert "alerts NOT watched (" in header and "ermission denied" in header, header
    assert finish(p) == (0, "heartbeat 0.6s")


def test_a_read_that_starts_to_fail_wakes_the_wait(fl):
    fl.alerts([("m1", "x")])
    run("--heartbeat", "5s", "--once")
    p, header = start(*FAST)
    assert "alerts watched" in header, header
    closed(fl.state / "alert-marks")
    fl.alerts([("m1", "x"), ("m2", "y")])
    rc, out = finish(p)
    assert rc == 0 and out.startswith("event alerts-unread ") and "ermission denied" in out, (rc, out)


def test_ntfy_inbox_stopping_wakes_the_wait(fl):
    fl.alerts([("m1", "x")])
    run("--heartbeat", "5s", "--once")
    p, _ = start(*FAST)
    fl.alerts([("m1", "x")], live=False)
    rc, out = finish(p)
    assert rc == 0 and out.startswith("event alerts-stopped ntfy-inbox has seen no stream event for 5 minutes"), (rc, out)


def test_an_already_stopped_ntfy_inbox_does_not_wake_the_wait(fl):
    fl.alerts([("m1", "x")], live=False)
    run("--heartbeat", "5s", "--once")
    p, header = start("--heartbeat", "0.6s", "--interval", "0.2s")
    assert "ntfy-inbox is not saving them now" in header, header
    assert finish(p) == (0, "heartbeat 0.6s")


def test_heartbeat_only_ignores_the_alerts_too(fl):
    fl.alerts([("m1", "x")])
    p, _ = launch(["--heartbeat", "0.6s", "--interval", "0.2s", "--heartbeat-only"], dict(os.environ))
    assert finish(p) == (0, "heartbeat 0.6s")
