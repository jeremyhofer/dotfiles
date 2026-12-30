#!/usr/bin/env -S uv run --script
# /// script
# requires-python = ">=3.15"
# dependencies = ["pytest==8.4.2", "pytest-xdist==3.8.0"]
# ///
"""Tests for a seat's activity (working, tasks, blocked, idle, unknown): what the session snapshot
records of it, what `status` shows, what `fleet-wait` says of it, and what a `down` or `refresh` run from
a terminal says of a seat whose own subagent or background command still runs (home/private_dot_local/bin/executable_fleet-canonicals-queue and
executable_fleet-canonicals).

Run: python3 tests/apply-suites.py run test-fleet-canonicals-activity.py
 or: uv run --script tests/test-fleet-canonicals-activity.py [-k <pattern>]

It reuses the fixtures of test-fleet-canonicals-requests.py, loaded as a module. The seats are made up,
the pid records, /proc and transcripts are fixture files (so it needs no /proc of the machine's), and
the snapshot's clock is the case's own.
"""
import importlib.machinery
import importlib.util
import json
import os
import subprocess
import sys
import tempfile
import time
from pathlib import Path

import pytest

HERE = Path(__file__).resolve().parent
_spec = importlib.util.spec_from_file_location("fcq_requests", HERE / "test-fleet-canonicals-requests.py")
fcq = importlib.util.module_from_spec(_spec)
sys.modules["fcq_requests"] = fcq
_spec.loader.exec_module(fcq)

# Fixtures of that suite, by name so pytest finds them here.
world = fcq.world
fleet = fcq.fleet

SEAT = "alpha-canonical"
HUB = "director-canonical"
PID = fcq.FAKE_PID
# Read at import: the fixture clears every FLEET_* variable before a case runs.
FLEET_WAIT = os.environ.get("FLEET_WAIT_BIN") or str(fcq.BIN / "executable_fleet-wait")
FLEET_CANONICALS = os.environ.get("FLEET_CANONICALS_UNDER_TEST") or str(fcq.TOOL)
T0 = 1_800_000_000          # the case's clock, in seconds


def record(fleet, status, session="s-a", pid=PID, at=T0 - 100, name=SEAT, **extra):
    """A live process's pid record. AT is its statusUpdatedAt in seconds; None leaves the field out."""
    if at is not None:
        extra["statusUpdatedAt"] = at * 1000
    fleet.pid_record(pid, name, "555", sessionId=session, status=status, **extra)
    fleet.proc_alive(pid, 555)


def bad_record(fleet):
    """A record that cannot be read, of a process that runs."""
    (fleet.pids / "7.json").write_text("{not json")
    fleet.proc_alive(7, 555)


def snap(fleet, at=T0, name=SEAT):
    """Take a snapshot at AT on the case's clock and return the seat's entry."""
    fleet.q.now = lambda: at
    r = fleet.snapshot()
    assert r.status == 0, r
    return json.loads(fleet.snap.read_text())["seats"][name]


def got(entry):
    return entry.get("activity"), entry.get("activitySince")


# ================================================================= a seat that the sandbox's list omits

SANDBOX = {"SANDBOX_RUNTIME": "1"}
OTHERS = ("beta-canonical", "gamma-canonical", "director-canonical")


def omitted(fleet, state="live", age=5, **seat):
    """A fresh snapshot of SEAT as a live, listed seat (SEAT's keys replace these), with SEAT left out of
    the sessions list and every other seat in it."""
    for name in OTHERS:
        fleet.live_row(name[:4] + "0000", name, "idle", "s-" + name)
    entry = {"listed": True, "rows": 1, "rowProcess": True, "pids": [PID], "sessionIds": ["s-a"], "claudeVersions": ["1.2.3"],
             "context": {"tokens": 50000, "window": 200000, "percent": 25.0}, "activity": "working",
             "activitySince": int(time.time()) - 125}
    entry.update(seat)
    fleet.write_snapshot(age, SEAT, state, "pid 9 (fixture)", **entry)


def sandboxed_status(fleet, env=SANDBOX):
    r = fleet.fc("status", env=env)
    return r, next((line for line in r.out.splitlines() if line.startswith(SEAT)), "")


def test_status_in_a_sandbox_reads_ok_from_the_snapshot_for_an_omitted_seat(fleet):
    omitted(fleet)
    r, line = sandboxed_status(fleet)
    assert line.split()[1] == "OK" and "session snapshot" in line and "LIVE-UNLISTED" not in r.out, r.out
    for part in ("context 25.0% (50k of 200k)", "claude 1.2.3", "user-active ?"):
        assert part in line, r.out
    assert line.endswith("  working 2m") and r.status == 0, r.out


@pytest.mark.parametrize("seat", [
    {"listed": False}, {"listed": None}, {"listed": "true"}, {"listed": 1},
    {"pids": []}, {"pids": None}, {"pids": [PID, PID + 1]}, {"age": -600},
    {"rows": 2}, {"rows": None}, {"rows": True}, {"rowProcess": False}, {"rowProcess": None},
    {"rowProcess": 1},
], ids=["unlisted", "no-listed", "listed-a-string", "listed-a-number", "no-pid", "no-pids", "two-pids",
        "taken-in-the-future", "two-rows", "rows-unread", "rows-a-bool", "not-the-rows-process",
        "no-row-process", "row-process-a-number"])
def test_status_in_a_sandbox_keeps_live_unlisted_in_any_doubt(fleet, seat):
    omitted(fleet, **seat)
    r, line = sandboxed_status(fleet)
    assert line.split()[1] == "LIVE-UNLISTED" and r.status == 1, r.out


@pytest.mark.parametrize("state, word", [("unknown", "UNKNOWN"), ("dead", "MISSING")])
def test_status_in_a_sandbox_never_reads_ok_for_a_seat_not_read_live(fleet, state, word):
    omitted(fleet, state=state)
    r, line = sandboxed_status(fleet)
    assert line.split()[1] == word and r.status == 1, r.out


def test_status_outside_a_sandbox_keeps_live_unlisted(fleet):
    omitted(fleet)
    r, line = sandboxed_status(fleet, env={})
    assert line.split()[1] == "LIVE-UNLISTED" and r.status == 1, r.out


def test_status_refuses_a_stale_snapshot_in_a_sandbox(fleet):
    omitted(fleet, age=100)
    r, line = sandboxed_status(fleet)
    assert r.status != 0 and line == "" and "old" in r.out, r.out


def test_the_other_verbs_still_treat_an_omitted_seat_as_running(fleet):
    omitted(fleet)
    r = fleet.fc("up", "--dry-run", SEAT, env=SANDBOX)
    assert "REFUSED %-24s the session snapshot shows it running" % SEAT in r.out, r.out
    assert "would start" not in r.out, r.out
    for verb in ("down", "refresh"):
        r = fleet.fc(verb, "--dry-run", SEAT, env=SANDBOX)
        assert r.status != 0 and "request %s %s" % (verb, SEAT) in r.out, r.out


@pytest.mark.parametrize("extra, want", [
    ({"waitingFor": "permission prompt"}, "  blocked 0m: permission prompt"),
    ({}, "  blocked 0m, no reason recorded"),
], ids=["with-a-reason", "without"])
def test_a_waiting_record_reaches_a_sandboxed_status(fleet, extra, want):
    """The whole way: the pid record, the snapshot taken outside every sandbox, then `status` inside one,
    whose list omits the seat."""
    at = int(time.time())
    fleet.live_row("11111111", SEAT, "blocked", "s-a")
    record(fleet, "waiting", at=at, **extra)
    assert snap(fleet, at=at)["activity"] == "blocked"
    fleet.agents.write_text("[]")
    r, line = sandboxed_status(fleet)
    assert line.split()[1] == "OK" and line.endswith(want), r.out


@pytest.mark.parametrize("rows, process, want", [
    ([("11111111", "idle", "s-a")], "s-a", "OK"),
    ([("11111111", "idle", "s-a"), ("22222222", "idle", "s-b")], "s-a", "LIVE-UNLISTED"),
    ([("11111111", "done", "s-old")], "s-new", "LIVE-UNLISTED"),
    ([("11111111", "idle", "s-a")], "", "LIVE-UNLISTED"),
], ids=["its-own-process", "two-rows", "an-old-row-and-another-process", "a-process-with-no-session"])
def test_an_omitted_seat_reads_ok_only_for_one_row_run_by_its_own_process(fleet, rows, process, want):
    """The whole way: rows and a pid record, the snapshot taken outside every sandbox, `status` inside one."""
    at = int(time.time())
    for rid, state, session in rows:
        fleet.live_row(rid, SEAT, state, session)
    record(fleet, "busy", session=process, at=at)
    snap(fleet, at=at)
    fleet.agents.write_text("[]")
    r, line = sandboxed_status(fleet)
    assert line.split()[1] == want, r.out


@pytest.mark.parametrize("field", ["version", "installed", "percent"])
def test_status_prints_no_control_character_or_line_from_a_snapshot_field(fleet, field):
    planted = "9\x1b[2J\u2028\r\nbeta-canonical  OK  FORGED\x07"
    context = {"tokens": 50000, "window": 200000, "percent": planted if field == "percent" else 25.0}
    omitted(fleet, context=context, claudeVersions=[planted if field == "version" else "1.2.3"])
    if field == "installed":
        doc = json.loads(fleet.snap.read_text())
        doc["claudeInstalled"] = planted
        fleet.snap.write_text(json.dumps(doc))
    r, line = sandboxed_status(fleet)
    assert "FORGED" in line and line.split()[1] == "OK", "the text stays on the seat's own line: %r" % r.out
    assert not [c for c in r.out if c != "\n" and not c.isprintable()], repr(r.out)


# ================================================================= the rules, first match wins

def test_no_live_record_is_unknown(fleet):
    fleet.live_row("11111111", SEAT, "idle", "s-a"); fleet.roster_worker("s-a")
    seat = snap(fleet)
    assert seat["state"] == "live" and got(seat) == ("unknown", T0), seat
    assert "no process record" in seat["activityWhy"], seat


def test_a_record_that_cannot_be_read_never_leaves_a_seat_idle(fleet):
    record(fleet, "idle"); fleet.transcript("s-a", "ended")
    assert snap(fleet)["activity"] == "idle"
    bad_record(fleet)
    assert snap(fleet)["activity"] == "unknown", "the unread record could be a second process at work"


@pytest.mark.parametrize("status", ["compacting", None, 7, ["idle"]])
def test_a_status_not_listed_is_unknown(fleet, status):
    record(fleet, status); fleet.transcript("s-a", "ended")
    assert snap(fleet)["activity"] == "unknown"


@pytest.mark.parametrize("first, second, want", [
    ("idle", "busy-running", "working"),
    ("waiting", "shell", "blocked"),
    ("waiting", "busy-running", "working"),
    ("shell", "idle", "tasks"),
    ("compacting", "idle", "unknown"),
    ("compacting", "busy-running", "working"),
    ("compacting", "waiting", "unknown"),
])
def test_two_processes_of_a_seat_read_as_the_busiest(fleet, first, second, want):
    for i, (status, session) in enumerate(((first, "s-a"), (second, "s-b"))):
        record(fleet, status.split("-")[0], session, PID + i)
        fleet.transcript(session, "working" if status == "busy-running" else "ended")
    assert snap(fleet)["activity"] == want


def test_waiting_is_blocked_and_keeps_what_it_waits_for_as_one_clean_line(fleet):
    record(fleet, "waiting", waitingFor="permission\n\x1b[31mprompt\u2028\t\u202e  now" + "x" * 200)
    seat = snap(fleet)
    assert seat["activity"] == "blocked", seat
    assert seat["waitingFor"].startswith("permission [31mprompt now"), seat
    assert seat["waitingFor"].isprintable() and len(seat["waitingFor"]) <= 80, seat


def test_only_a_blocked_seat_keeps_waiting_for(fleet):
    record(fleet, "shell", waitingFor="permission prompt")
    assert "waitingFor" not in snap(fleet)


@pytest.mark.parametrize("turn, want", [("ended", "tasks"), ("working", "working"), (None, "unknown")])
def test_busy_is_tasks_only_once_the_turn_has_ended(fleet, turn, want):
    record(fleet, "busy")
    if turn:
        fleet.transcript("s-a", turn)
    assert snap(fleet)["activity"] == want


def test_shell_is_tasks(fleet):
    record(fleet, "shell"); fleet.transcript("s-a", "ended")
    assert snap(fleet)["activity"] == "tasks"


@pytest.mark.parametrize("turn, want", [("ended", "idle"), ("working", "working"), (None, "unknown")])
def test_idle_needs_a_turn_that_has_ended(fleet, turn, want):
    record(fleet, "idle")
    if turn == "working":
        interrupted(fleet, 5)       # a turn that has just begun
    elif turn:
        fleet.transcript("s-a", turn)
    assert snap(fleet)["activity"] == want


@pytest.mark.parametrize("line", ['{"type": "assistant", "message": "text"}', "[" * 100000])
def test_a_transcript_that_breaks_the_reader_is_unknown_and_the_snapshot_is_written(fleet, line):
    record(fleet, "idle")
    (fleet.transcripts / "s-a.jsonl").write_text(line + "\n")
    assert snap(fleet)["activity"] == "unknown"


def test_a_seat_that_is_not_live_has_no_activity(fleet):
    fleet.live_row("11111111", SEAT, "idle", "s-a")        # listed, no process: stopped
    seat = snap(fleet)
    assert seat["state"] == "stopped" and "activity" not in seat, seat


# ================================================================= since when

def test_since_is_the_records_status_time(fleet):
    fleet.transcript("s-a", "ended")
    record(fleet, "shell", at=T0 - 300)
    assert got(snap(fleet)) == ("tasks", T0 - 300)


def test_since_is_carried_across_two_snapshots(fleet):
    fleet.transcript("s-a", "ended")
    record(fleet, "shell", at=T0 - 300)
    snap(fleet)
    assert got(snap(fleet, T0 + 15)) == ("tasks", T0 - 300)


def test_a_new_session_id_starts_a_new_spell(fleet):
    fleet.transcript("s-a", "ended"); fleet.transcript("s-b", "ended")
    record(fleet, "shell", "s-a", at=T0 - 300)
    snap(fleet)
    record(fleet, "shell", "s-b", at=T0 + 5)
    seat = snap(fleet, T0 + 15)
    assert got(seat) == ("tasks", T0 + 5) and seat["activitySessionId"] == "s-b", seat


def test_a_status_time_in_the_future_is_cut_to_now(fleet):
    fleet.transcript("s-a", "ended")
    record(fleet, "shell", at=T0 + 5000)
    assert got(snap(fleet)) == ("tasks", T0)


@pytest.mark.parametrize("value", [None, "yesterday", True, -5, float("inf"), 10 ** 400])
def test_a_status_time_that_is_no_time_counts_from_now(fleet, value):
    fleet.transcript("s-a", "ended")
    record(fleet, "shell", at=None, statusUpdatedAt=value)
    assert got(snap(fleet)) == ("tasks", T0)


@pytest.mark.parametrize("before, after", [("working", "ended"), ("ended", "working")])
def test_an_activity_that_changes_under_an_unchanged_status_starts_then(fleet, before, after):
    """`busy` covers a turn and the tasks after it, and `idle` lags behind a new turn: the record's
    status time is then older than the change."""
    status = "busy" if before == "working" else "idle"
    record(fleet, status, at=T0 - 900)
    fleet.transcript("s-a", before)
    first = snap(fleet)["activity"]
    if after == "working":
        interrupted(fleet, -10)     # the new turn's prompt, after the first snapshot
    else:
        fleet.transcript("s-a", after)
    seat = snap(fleet, T0 + 15)
    assert seat["activity"] != first and seat["activitySince"] == T0 + 15, seat
    assert snap(fleet, T0 + 30)["activitySince"] == T0 + 15, "and it stays there"


def test_one_unreadable_pass_does_not_reset_an_idle_spell(fleet):
    record(fleet, "idle", at=T0 - 900); fleet.transcript("s-a", "ended")
    snap(fleet)
    bad_record(fleet)
    assert snap(fleet, T0 + 15)["activity"] == "unknown"
    (fleet.pids / "7.json").unlink()
    assert got(snap(fleet, T0 + 30)) == ("idle", T0 - 900)


def _entry(**seat):
    return {"version": 1, "takenAt": T0 - 15, "seats": {SEAT: dict(
        {"activity": "tasks", "activitySessionId": "s-a"}, **seat)}}


@pytest.mark.parametrize("previous", [
    None, "not json", "[1, 2]", "{}", '{"seats": []}', '{"seats": {"alpha-canonical": "x"}}', "[" * 100000,
    json.dumps(_entry(activitySince="0", workingSince="0")),
    json.dumps(_entry(activitySince=True, workingSince=[1])),
    json.dumps(_entry(activitySince=-1, workingSince=10 ** 400)),
    json.dumps(dict(_entry(), takenAt="soon")),
    "fifo",
], ids=["missing", "not-json", "a-list", "empty", "seats-a-list", "seat-a-string", "nested",
        "strings", "wrong-types", "out-of-range", "takenAt-a-string", "fifo"])
def test_a_bad_previous_snapshot_never_stops_the_snapshot(fleet, previous):
    fleet.transcript("s-a", "ended")
    record(fleet, "shell", at=T0 - 300)
    fleet.no_snapshot()
    if previous == "fifo":
        os.mkfifo(fleet.snap)
    elif previous is not None:
        fleet.snap.write_text(previous)
    seat = snap(fleet)
    assert seat["activity"] == "tasks" and T0 - 300 <= seat["activitySince"] <= T0, seat
    assert seat.get("workingSince") in (None, T0), seat


def test_a_planted_since_in_the_future_is_cut_to_now(fleet):
    record(fleet, "shell", at=T0 - 300)
    fleet.snap.write_text(json.dumps(_entry(activitySince=T0 + 9999, workingSince=T0 + 9999)))
    seat = snap(fleet)
    assert seat["activitySince"] == T0 and seat["workingSince"] == T0, seat


def test_the_last_working_spell_is_kept_for_the_same_session(fleet):
    record(fleet, "busy", at=T0 - 60); fleet.transcript("s-a", "working")
    assert snap(fleet)["workingSince"] == T0 - 60
    record(fleet, "idle", at=T0 + 10); fleet.transcript("s-a", "ended")
    seat = snap(fleet, T0 + 15)
    assert (seat["activity"], seat["workingSince"]) == ("idle", T0 - 60), seat
    (fleet.pids / ("%s.json" % PID)).write_text("{not json")          # no source says anything
    fleet.mp.setenv("FLEET_AGENTS_JSON_CMD", "false")
    seat = snap(fleet, T0 + 30)
    assert seat["state"] == "unknown" and seat["workingSince"] == T0 - 60, seat
    record(fleet, "idle", at=T0 + 10)
    assert snap(fleet, T0 + 45)["workingSince"] == T0 - 60
    record(fleet, "idle", "s-b", at=T0 + 50); fleet.transcript("s-b", "ended")
    assert snap(fleet, T0 + 60).get("workingSince") is None, "a new session has had no working spell seen"


# ================================================================= an interrupted turn

def stamp(at):
    return time.strftime("%Y-%m-%dT%H:%M:%S.000Z", time.gmtime(at))


def interrupted(fleet, age, kind="user", when=None, side=False):
    """A transcript whose last main-thread entry is a KIND line AGE seconds before T0."""
    entry = {"type": kind, "timestamp": stamp(T0 - age) if when is None else when,
             "message": {"stop_reason": "tool_use"}}
    after = {"type": "user", "isSidechain": True, "timestamp": stamp(T0)}
    lines = [entry] + ([after] if side else [])
    (fleet.transcripts / "s-a.jsonl").write_text("".join(json.dumps(x) + "\n" for x in lines))


@pytest.mark.parametrize("age, kind, when, side, want", [
    (121, "user", None, False, "idle"),
    (121, "user", None, True, "idle"),          # a subagent's later line is not the main thread
    (120, "user", None, False, "working"),      # the record may only lag behind a new turn
    (5, "user", None, False, "working"),
    (5, "assistant", None, False, "working"),   # a tool call out, and the record lags
    (121, "assistant", None, False, "idle"),    # no turn lags that long
    (900, "assistant", "", False, "unknown"),
    (900, "user", "", False, "unknown"),
    (900, "user", "soon", False, "unknown"),
])
def test_an_interrupted_turn_does_not_read_working_for_ever(fleet, age, kind, when, side, want):
    record(fleet, "idle"); interrupted(fleet, age, kind, when, side)
    assert snap(fleet)["activity"] == want


def test_the_runner_reads_an_interrupted_turn_as_before(fleet):
    record(fleet, "idle"); interrupted(fleet, 900)
    assert fleet.q.transcript_turn_ended("s-a") is False


# ================================================================= when a working spell began

@pytest.mark.parametrize("status, at, want", [
    ("busy", T0 - 900, T0),           # a turn after the seat's own tasks: the record's time is older
    ("busy", None, T0),               # no time in the record
    ("busy", T0 + 7, T0 + 7),         # a record that dates the start
])
def test_working_since_is_never_later_than_the_spells_start(fleet, status, at, want):
    record(fleet, "busy", at=T0 - 900); fleet.transcript("s-a", "ended")
    assert snap(fleet)["activity"] == "tasks"
    record(fleet, status, at=at); fleet.transcript("s-a", "working")
    seat = snap(fleet, T0 + 15)
    assert (seat["activity"], seat["workingSince"]) == ("working", want), seat
    assert snap(fleet, T0 + 30)["workingSince"] == want, "and it stays there"


def shell_turn(fleet):
    """A turn that began at T0-100, seen working, whose record then says `shell`."""
    record(fleet, "busy", at=T0 - 100); interrupted(fleet, 100)
    assert snap(fleet, T0 - 99)["workingSince"] == T0 - 100
    record(fleet, "shell", at=T0 - 60)
    assert snap(fleet, T0 - 45)["activity"] == "working"


@pytest.mark.parametrize("unread", [False, True], ids=["read-throughout", "an-unread-pass-between"])
def test_quiet_time_inside_an_open_turn_does_not_move_working_since(fleet, unread):
    shell_turn(fleet)
    assert snap(fleet, T0 + 75)["activity"] == "tasks"
    assert snap(fleet, T0 + 80)["activity"] == "tasks"
    if unread:
        bad_record(fleet)
        record(fleet, "compacting", at=T0 - 60)
        assert snap(fleet, T0 + 90)["activity"] == "unknown"
        (fleet.pids / "7.json").unlink()
        record(fleet, "shell", at=T0 - 60)
    interrupted(fleet, -95)
    seat = snap(fleet, T0 + 100)
    assert (seat["activity"], seat["workingSince"]) == ("working", T0 - 100), seat


def test_a_turn_after_an_ended_one_moves_working_since_under_a_shell_record(fleet):
    shell_turn(fleet)
    fleet.transcript("s-a", "ended")
    assert snap(fleet, T0 + 75)["activity"] == "tasks"
    interrupted(fleet, -95)
    seat = snap(fleet, T0 + 100)
    assert (seat["activity"], seat["workingSince"]) == ("working", T0 + 75), seat


# ================================================================= one spell, one rule

READ, UNREAD, UNREAD_SEAT = "read", "unread-pass", "seat-unknown-pass"


def pass_between(fleet, how, at):
    """A snapshot pass that cannot read the seat: its activity, or (UNREAD_SEAT) the seat at all."""
    if how == UNREAD:
        record(fleet, "compacting", at=at)
        assert snap(fleet, at)["activity"] == "unknown"
    elif how == UNREAD_SEAT:
        (fleet.pids / ("%s.json" % PID)).write_text("{not json")
        fleet.mp.setenv("FLEET_AGENTS_JSON_CMD", "false")
        assert snap(fleet, at)["state"] == "unknown"
        fleet.mp.undo_agents()


@pytest.mark.parametrize("between", [READ, UNREAD, UNREAD_SEAT])
@pytest.mark.parametrize("activity", ["idle", "blocked", "tasks"])
@pytest.mark.parametrize("session, moved", [("s-a", False), ("s-a", True), ("s-b", False)])
def test_the_spell_table(fleet, between, activity, session, moved):
    """(activity, session, the record's status time the same or moved, the last pass read or not)."""
    status = {"idle": "idle", "blocked": "waiting", "tasks": "shell"}[activity]
    record(fleet, status, at=T0 - 900)
    fleet.transcript("s-a", "ended"); fleet.transcript("s-b", "ended")
    first = snap(fleet)
    assert got(first) == (activity, T0 - 900), first
    agents = os.environ["FLEET_AGENTS_JSON_CMD"]
    fleet.mp.undo_agents = lambda: fleet.mp.setenv("FLEET_AGENTS_JSON_CMD", agents)
    pass_between(fleet, between, T0 + 15)
    at = T0 + 20 if moved else T0 - 900
    record(fleet, status, session, at=at)
    seat = snap(fleet, T0 + 30)
    same = session == "s-a" and not moved
    assert got(seat) == (activity, T0 - 900 if same else at), seat
    assert got(snap(fleet, T0 + 45)) == got(seat), "and it stays there"


@pytest.mark.parametrize("off", [15, 3600], ids=["between-two-snapshots", "while-the-timer-was-off"])
def test_a_short_turn_that_no_snapshot_saw_starts_a_new_spell(fleet, off):
    record(fleet, "idle", at=T0 - 900); fleet.transcript("s-a", "ended")
    snap(fleet)
    record(fleet, "idle", at=T0 + off - 5)
    seat = snap(fleet, T0 + off)
    assert got(seat) == ("idle", T0 + off - 5), seat
    assert seat["workingSince"] == T0 - 900, "it worked after that time, so never later than it"


def test_a_reason_written_in_a_turn_that_no_snapshot_saw_still_counts(fleet):
    record(fleet, "idle", at=T0 - 900); fleet.transcript("s-a", "ended")
    snap(fleet)
    record(fleet, "idle", at=T0 + 10)
    seat = snap(fleet, T0 + 15)
    assert seat["workingSince"] <= T0 - 900, seat


@pytest.mark.parametrize("between", [UNREAD, UNREAD_SEAT])
def test_an_interrupted_spell_is_one_spell_across_an_unread_pass(fleet, between):
    record(fleet, "busy", at=T0 - 1000); fleet.transcript("s-a", "working")
    snap(fleet)
    record(fleet, "idle", at=T0 - 900); interrupted(fleet, 900)
    assert got(snap(fleet, T0 + 15)) == ("idle", T0 + 15), "the record's time is older than the change"
    agents = os.environ["FLEET_AGENTS_JSON_CMD"]
    fleet.mp.undo_agents = lambda: fleet.mp.setenv("FLEET_AGENTS_JSON_CMD", agents)
    pass_between(fleet, between, T0 + 30)
    record(fleet, "idle", at=T0 - 900)
    assert got(snap(fleet, T0 + 45)) == ("idle", T0 + 15)


def test_a_change_across_an_unread_pass_is_dated_by_the_last_pass_that_read(fleet):
    record(fleet, "busy", at=T0 - 60); fleet.transcript("s-a", "working")
    snap(fleet)
    record(fleet, "compacting", at=T0 + 5)
    snap(fleet, T0 + 15)
    record(fleet, "idle", at=T0 + 10); fleet.transcript("s-a", "ended")
    assert got(snap(fleet, T0 + 30)) == ("idle", T0 + 10)


# ================================================================= a line that starts no turn

def after_the_turn(fleet, **entry):
    """An ended turn, then a user line 5 seconds old."""
    fleet.transcript("s-a", "ended")
    with open(fleet.transcripts / "s-a.jsonl", "a") as fh:
        fh.write(json.dumps(dict({"type": "user", "timestamp": stamp(T0 + 10)}, **entry)) + "\n")


@pytest.mark.parametrize("entry", [{"isMeta": True}, {"rowSource": "local"},
                                   {"queueTranscriptOnly": True, "promptSource": "system"}],
                         ids=["meta", "local-command", "transcript-only"])
def test_a_line_that_starts_no_turn_leaves_an_idle_seat_idle(fleet, entry):
    record(fleet, "idle", at=T0 - 900); fleet.transcript("s-a", "ended")
    first = snap(fleet)
    after_the_turn(fleet, **entry)
    seat = snap(fleet, T0 + 15)
    assert (got(seat), seat.get("workingSince")) == (got(first), first.get("workingSince")), seat


@pytest.mark.parametrize("entry", [{}, {"isMeta": True, "turnOrigin": "system", "promptSource": "system"},
                                   {"isMeta": True, "turnCompanion": True}, {"rowSource": "local", "turnOrigin": "human"},
                                   {"rowSource": "local", "isMeta": True, "turnCompanion": True}],
                         ids=["prompt", "meta-that-starts-a-turn", "companion", "local-with-an-origin",
                              "local-meta-companion"])
def test_a_line_that_starts_a_turn_reads_working_while_the_record_lags(fleet, entry):
    record(fleet, "idle", at=T0 - 900); fleet.transcript("s-a", "ended")
    snap(fleet)
    after_the_turn(fleet, **entry)
    assert snap(fleet, T0 + 15)["activity"] == "working"


@pytest.mark.parametrize("stop", ["tool_use", "max_tokens", "refusal", None])
def test_a_last_reply_that_ends_no_turn_does_not_read_working_for_ever(fleet, stop):
    record(fleet, "idle", at=T0 - 100)
    (fleet.transcripts / "s-a.jsonl").write_text(json.dumps(
        {"type": "assistant", "timestamp": stamp(T0 - 10), "message": {"stop_reason": stop}}) + "\n")
    assert snap(fleet)["activity"] == "working"
    assert snap(fleet, T0 + 200)["activity"] == "idle"


def test_an_idle_records_time_never_dates_the_start_of_work(fleet):
    """A turn that no snapshot saw ends in a refusal: the record's time is its end, not its start."""
    record(fleet, "idle", at=T0 - 900); fleet.transcript("s-a", "ended")
    snap(fleet)
    record(fleet, "idle", at=T0 + 10)
    (fleet.transcripts / "s-a.jsonl").write_text(json.dumps(
        {"type": "assistant", "timestamp": stamp(T0 + 9), "message": {"stop_reason": "refusal"}}) + "\n")
    seat = snap(fleet, T0 + 15)
    assert seat["activity"] == "working" and seat["workingSince"] <= T0, seat


# ---- busy with a transcript that cannot be read

@pytest.mark.parametrize("how", ["missing", "a-fifo", "no-turn-in-it"])
def test_busy_with_no_readable_transcript_is_unknown(fleet, how):
    record(fleet, "busy")
    f = fleet.transcripts / "s-a.jsonl"
    if how == "a-fifo":
        os.mkfifo(f)
    elif how == "no-turn-in-it":
        f.write_text('{"type": "summary"}\n')
    assert snap(fleet)["activity"] == "unknown"


# ================================================================= status

def status_line(fleet, name=SEAT):
    r = fleet.fc("status")
    return r, next((line for line in r.out.splitlines() if line.startswith(name)), "")


def shown(fleet, age=5, state="live", **seat):
    fleet.write_snapshot(age, SEAT, state, "pid 9 (fixture)", **seat)
    return status_line(fleet)


@pytest.mark.parametrize("activity, minutes, extra, want", [
    ("idle", 34, {}, "  idle 34m, NO REASON"),
    ("tasks", 5, {}, "  tasks 5m"),
    ("working", 0, {}, "  working 0m"),
    ("blocked", 12, {"waitingFor": "permission prompt"}, "  blocked 12m: permission prompt"),
    ("blocked", 12, {}, "  blocked 12m, no reason recorded"),
    ("blocked", 12, {"waitingFor": " \n"}, "  blocked 12m, no reason recorded"),
    ("blocked", 12, {"waitingFor": 7}, "  blocked 12m, no reason recorded"),
    ("unknown", 3, {}, "  activity ?"),
])
def test_status_shows_a_live_seats_activity(fleet, activity, minutes, extra, want):
    r, line = shown(fleet, activity=activity, activitySince=int(time.time()) - minutes * 60 - 5, **extra)
    assert line.endswith(want), r.out


def test_status_cleans_a_planted_snapshot_and_keeps_its_exit_status(fleet):
    plain = shown(fleet)[0].status
    r, line = shown(fleet, activity="blocked", activitySince=int(time.time()),
                    waitingFor="MISSING\n\x1b[2J UNKNOWN")
    assert line.endswith("  blocked 0m: MISSING [2J UNKNOWN"), r.out
    assert r.status == plain and "\x1b" not in r.out, r.out
    r, line = shown(fleet, activity="idle", activitySince="soon")
    assert line.endswith("  idle, NO REASON"), r.out
    r, line = shown(fleet, activity="asleep", activitySince=0)
    assert "asleep" not in r.out, r.out


def test_status_exit_status_is_not_changed_by_what_a_seat_waits_for(fleet):
    fleet.live_row("11111111", SEAT, "idle", "s-a")
    for name in ("beta-canonical", "gamma-canonical", "director-canonical"):
        fleet.live_row(name[:4] + "0000", name, "idle", "s-" + name)
    fleet.write_snapshot(5, SEAT, "live")
    plain = fleet.fc("status")
    r, line = shown(fleet, activity="blocked", activitySince=int(time.time()), waitingFor="MISSING")
    assert line.endswith("blocked 0m: MISSING") and r.status == plain.status == 0, (plain.out, r.out)


def test_status_says_nothing_of_activity_for_a_stale_snapshot(fleet):
    r, _line = shown(fleet, age=100, activity="idle", activitySince=int(time.time()) - 600)
    assert "idle 10m" not in r.out, r.out


def test_status_says_nothing_of_activity_for_a_seat_that_is_not_live(fleet):
    r, _line = shown(fleet, state="dead", activity="idle", activitySince=int(time.time()) - 600)
    assert "idle 10m" not in r.out, r.out


def test_status_shows_activity_on_a_listed_seats_line(fleet):
    fleet.live_row("11111111", SEAT, "idle", "s-a")
    r, line = shown(fleet, activity="tasks", activitySince=int(time.time()) - 300)
    assert " OK " in line and line.endswith("  tasks 5m"), r.out


JOB_SESSION = "aaaa1111-sess"


def seat_with_tasks(fleet, how, listed="done"):
    """A seat whose turn has ended while its own work runs: a `shell` record, or a `busy` one. Its
    session id begins with its job id, as a real one does."""
    fleet.live_row("aaaa1111", SEAT, listed, JOB_SESSION)
    record(fleet, how, JOB_SESSION)
    fleet.transcript(JOB_SESSION, "ended")


# ---- a subagent the record does not show: the subagent transcripts, by entry types and times

def _agent(*blocks, stop="tool_use"):
    return {"type": "assistant", "isSidechain": True, "message": {"stop_reason": stop, "content": list(blocks)}}


def _result(tool_id, **extra):
    return {"type": "user", "isSidechain": True,
            "message": {"content": [dict({"type": "tool_result", "tool_use_id": tool_id}, **extra)]}}


HANDBACK = {"type": "tool_use", "id": "h1", "name": "SubagentHandback"}
BASH = {"type": "tool_use", "id": "b1", "name": "Bash"}


def subagent(fleet, entries, age=0):
    d = fleet.transcripts / JOB_SESSION / "subagents"
    d.mkdir(parents=True, exist_ok=True)
    f = d / "agent-a1.jsonl"
    f.write_text("".join(json.dumps(e) + "\n" for e in entries))
    os.utime(f, (time.time() - age, time.time() - age))
    return f


@pytest.mark.parametrize("entries", [
    [_agent(BASH)],
    [_agent(BASH), _result("b1")],
    [_agent(stop="end_turn"), {"type": "user", "message": {"content": "go on"}}],
    [_agent(HANDBACK), _result("h1", is_error=True)],
    [],
], ids=["a-tool-running", "after-a-tool", "asked-again", "handback-refused", "nothing"])
def test_an_unfinished_subagent_transcript_reads_tasks(fleet, entries):
    assert with_subagent(fleet, entries) == "tasks"


def with_subagent(fleet, entries, age=0):
    """The activity of a seat with an idle record, an ended turn and one subagent transcript."""
    record(fleet, "idle", JOB_SESSION)
    fleet.transcript(JOB_SESSION, "ended")
    subagent(fleet, entries, age + int(time.time()) - T0)
    return snap(fleet)["activity"]


@pytest.mark.parametrize("entries, age", [
    ([_agent(stop="end_turn")], 0),
    ([_agent(stop="stop_sequence")], 0),
    ([_agent(HANDBACK)], 0),
    ([_agent(HANDBACK), _result("h1")], 0),
    ([_agent(BASH)], 3600),
], ids=["ended", "stop-sequence", "handing-back", "handed-back", "long-quiet"])
def test_a_finished_or_long_quiet_subagent_reads_idle(fleet, entries, age):
    assert with_subagent(fleet, entries, age) == "idle"


@pytest.mark.parametrize("age, want", [(14 * 60, "tasks"), (16 * 60, "idle")])
def test_a_subagent_counts_as_running_for_15_minutes_after_its_last_write(fleet, age, want):
    assert with_subagent(fleet, [_agent(BASH)], age) == want


def test_a_subagent_transcript_that_cannot_be_read_counts_as_running(fleet):
    record(fleet, "idle", JOB_SESSION)
    fleet.transcript(JOB_SESSION, "ended")
    path = subagent(fleet, [_agent(stop="end_turn")]).parent / "agent-a2.jsonl"
    os.mkfifo(path)
    os.utime(path, (T0, T0))
    assert snap(fleet)["activity"] == "tasks"


# ---- pid records that cannot be read, for the display

def unreadable_record(fleet, how="truncated", alive=False):
    f = fleet.pids / "4999000.json"
    if how == "fifo":
        os.mkfifo(f)
    elif how == "folder":
        f.mkdir()
    else:
        f.write_text('{"pid": ')
    if alive:
        fleet.proc_alive(4999000, 555)
    return f


@pytest.mark.parametrize("how", ["truncated", "folder"])
def test_a_bad_record_of_a_dead_process_leaves_an_idle_seat_idle(fleet, how):
    record(fleet, "idle"); fleet.transcript("s-a", "ended")
    unreadable_record(fleet, how)
    assert snap(fleet)["activity"] == "idle"


@pytest.mark.parametrize("born, want", [(100, "idle"), (-100, "unknown")])
def test_a_bad_record_whose_number_was_reused_is_passed_over(fleet, born, want):
    record(fleet, "idle"); fleet.transcript("s-a", "ended")
    f = unreadable_record(fleet, alive=True)
    started = fleet.q.started_epoch
    fleet.q.started_epoch = lambda pid: int(f.stat().st_mtime) + born if pid == 4999000 else started(pid)
    assert snap(fleet)["activity"] == want


# ---- the readers hang on nothing

def read_in_a_child(fn, *args):
    """Call the queue's FN in a child process, which a FIFO would hang; its result, printed."""
    code = ("import importlib.machinery as m, importlib.util as u, sys; l = m.SourceFileLoader('q', sys.argv[1]); "
            "q = u.module_from_spec(u.spec_from_loader('q', l)); l.exec_module(q); "
            "print(getattr(q, sys.argv[2])(*eval(sys.argv[3])))")
    p = subprocess.run([sys.executable, "-c", code, str(fcq.QUEUE_SRC), fn, repr(args)], timeout=20,
                       capture_output=True, text=True)
    assert p.returncode == 0, p.stderr
    return p.stdout.strip()


@pytest.mark.parametrize("fn, args, want", [
    ("last_typed_prompt_at", (), "None"), ("tool_calls_after", (0,), "None"), ("transcript_start", (), "None"),
    ("transcript_turn_ended", (), "None"), ("user_active", (0.0,), "user-active ?"),
], ids=["last_typed_prompt_at", "tool_calls_after", "transcript_start", "transcript_turn_ended", "user_active"])
def test_a_fifo_transcript_never_hangs_a_reader(fleet, fn, args, want):
    os.mkfifo(fleet.transcripts / "s-a.jsonl")
    assert read_in_a_child(fn, "s-a", *args) == want


def test_a_fifo_pid_record_is_unread_and_hangs_nothing(fleet):
    unreadable_record(fleet, "fifo")
    assert read_in_a_child("read_pid_records_checked", True) == "([], False)"


@pytest.mark.parametrize("how", ["a-fifo", "a-folder"])
def test_a_stop_refuses_a_transcript_that_is_no_file(fleet, how):
    fleet.live_row("aaaa1111", SEAT, "idle", JOB_SESSION)
    path = fleet.transcripts / (JOB_SESSION + ".jsonl")
    os.mkfifo(path) if how == "a-fifo" else path.mkdir()
    fleet.plant("r-f1", "down", SEAT, HUB)
    fleet.serve()
    fleet.expect("r-f1", "refused", "working", "a transcript that cannot be read lets no stop through")
    assert "transcript cannot be read" in fleet.result("r-f1", "detail") and fleet.claude_calls() == ""


# ================================================================= the snapshot's writer, and the wait

def woken(fleet, at):
    """The seat lines of one real `fleet-wait --once` over the snapshot the fixture wrote."""
    env = dict(os.environ, FLEET_STATE=str(fleet.snap.parent), FLEET_REQUESTS=str(fleet.Q), FLEET_SLOT_AS=HUB,
               FLEET_SLOT_STATE=str(fleet.T / "slot"), FLEET_IDLE_NOW=str(at), XDG_RUNTIME_DIR=str(fleet.T / "run"),
               XDG_STATE_HOME=str(fleet.T / "xdg"), FLEET_WAIT_NTFY_CMD=str(fcq.BIN / "executable_ntfy-inbox"))
    env.pop("CLAUDE_CODE_SESSION_ID", None)
    p = subprocess.run([str(fcq.BIN / "executable_fleet-wait"), "--heartbeat", "30m", "--interval", "0.05s", "--once"],
                       capture_output=True, text=True, timeout=60, env=env)
    assert p.returncode in (0, 1), p.stdout + p.stderr
    return [x for x in p.stdout.splitlines() if x.startswith("event seat-idle ")]


def test_each_spell_the_writer_records_wakes_the_wait_once(fleet):
    (fleet.Q / HUB).mkdir(parents=True, exist_ok=True)
    line = "event seat-idle %s idle 20m, NO REASON" % SEAT
    # An interrupted turn: the record says idle from a time before the snapshot saw the change.
    record(fleet, "busy", at=T0 - 1000); fleet.transcript("s-a", "working")
    snap(fleet)
    record(fleet, "idle", at=T0 - 900); interrupted(fleet, 900)
    snap(fleet, T0 + 15)
    snap(fleet, T0 + 1215)
    assert woken(fleet, T0 + 1215) == [line]
    # One pass that cannot read it, and the same spell again: no second wake.
    bad_record(fleet)
    snap(fleet, T0 + 1230)
    assert woken(fleet, T0 + 1230) == []
    (fleet.pids / "7.json").unlink()
    snap(fleet, T0 + 1245)
    assert woken(fleet, T0 + 1245) == []
    # A turn of 10 s that no snapshot saw: a new spell, which wakes it once more.
    fleet.transcript("s-a", "ended")
    record(fleet, "idle", at=T0 + 1255)
    snap(fleet, T0 + 1260)
    assert woken(fleet, T0 + 1260) == []
    snap(fleet, T0 + 2455)
    assert woken(fleet, T0 + 2455) == [line]


def test_status_passes_over_a_typed_local_command(fleet):
    record(fleet, "idle"); fleet.transcript("s-a", "ended")
    after_the_turn(fleet, rowSource="local", timestamp=stamp(T0 - 5))
    assert snap(fleet)["activity"] == "idle"


@pytest.mark.parametrize("status, note, want", [
    ("idle", {"turnCompanion": True}, "working"), ("busy", {"turnCompanion": True}, "working"),
    ("idle", {}, "idle"), ("busy", {}, "tasks"),
])
def test_status_does_not_pass_over_a_note_that_starts_a_turn(fleet, status, note, want):
    record(fleet, status); fleet.transcript("s-a", "ended")
    after_the_turn(fleet, isMeta=True, message={"content": "x"}, timestamp=stamp(T0 - 5), **note)
    assert snap(fleet)["activity"] == want


def test_status_names_why_an_activity_cannot_be_read(fleet):
    record(fleet, "compacting")
    fleet.q.now = lambda: int(time.time())
    fleet.snapshot()
    _r, line = status_line(fleet)
    assert "activity ? (" in line and "compacting" in line, line


@pytest.mark.parametrize("how, watched", [("a-bad-record", False), ("a-status-word", False), ("nothing", True)])
def test_fleet_wait_claims_no_idle_watch_while_a_source_cannot_be_read(fleet, how, watched):
    (fleet.Q / HUB).mkdir(parents=True, exist_ok=True)
    record(fleet, "compacting" if how == "a-status-word" else "idle")
    fleet.transcript("s-a", "ended")
    if how == "a-bad-record":
        unreadable_record(fleet, alive=True)
    fleet.q.now = lambda: int(time.time())
    fleet.snapshot()
    first = wait_header(fleet)
    assert ("idle seats watched" in first) is watched and "idle seats" in first, first


def wait_header(fleet):
    """The first line of one real `fleet-wait --once` over the snapshot the fixture wrote."""
    (fleet.Q / HUB).mkdir(parents=True, exist_ok=True)
    env = {k: os.environ[k] for k in ("PATH", "HOME", "FLEET_CANONICALS_CONFIG", "FLEET_PID_RECORD_DIR",
                                      "FLEET_PROC_ROOT", "FLEET_TRANSCRIPT_DIR", "FLEET_RECORD",
                                      "FLEET_DAEMON_ROSTER", "FLEET_DEVEL_ROOT", "FLEET_ROOT") if k in os.environ}
    env.update(MISE_NO_ENV="1", FLEET_STATE=str(fleet.snap.parent), FLEET_REQUESTS=str(fleet.Q), FLEET_SLOT_AS=HUB,
               FLEET_SLOT_STATE=str(fleet.T / "slot"), XDG_RUNTIME_DIR=str(fleet.T / "run"),
               XDG_STATE_HOME=str(fleet.T / "xdg"), FLEET_WAIT_NTFY_CMD=str(fcq.BIN / "executable_ntfy-inbox"))
    p = subprocess.run([FLEET_WAIT, "--heartbeat", "30m", "--interval", "0.05s", "--once"],
                       capture_output=True, text=True, timeout=60, env=env)
    first = next((x for x in p.stdout.splitlines() if x.startswith("fleet-wait: watching")), "")
    assert first, p.stdout + p.stderr
    return first


# ================================================================= odd files: what the display says of them

def now_snap(fleet):
    """A snapshot on the real clock, so that `status` and `fleet-wait` take it as current."""
    fleet.q.now = lambda: int(time.time())
    fleet.snapshot()
    return json.loads(fleet.snap.read_text())["seats"][SEAT]


def unknown_everywhere(fleet, *words):
    """The snapshot reads the seat `unknown` and names each of WORDS in its cause, `status` shows that
    cause, and `fleet-wait` does not claim to watch the seat."""
    seat = now_snap(fleet)
    why = seat.get("activityWhy", "")
    assert seat["activity"] == "unknown" and all(w in why for w in words), seat
    _r, line = status_line(fleet)
    assert "activity ? (" in line and words[0] in line, line
    first = wait_header(fleet)
    assert "idle seats NOT all watched" in first and SEAT in first, first


def add_line(fleet, text, session="s-a"):
    with open(fleet.transcripts / (session + ".jsonl"), "a", encoding="utf-8") as fh:
        fh.write(text)


@pytest.mark.parametrize("char", ["\u2028", "\u2029", "\u0085"], ids=["u2028", "u2029", "u0085"])
def test_a_separator_inside_a_string_cuts_no_transcript_line(fleet, char):
    record(fleet, "idle"); fleet.transcript("s-a", "ended")
    add_line(fleet, json.dumps({"type": "user", "timestamp": stamp(T0 - 5), "message": {"content": "a" + char + "b"}},
                               ensure_ascii=False) + "\n")
    assert snap(fleet)["activity"] == "working"


def test_a_separator_inside_a_reply_does_not_hide_its_context_figure(fleet):
    record(fleet, "idle")
    (fleet.transcripts / "s-a.jsonl").write_text(json.dumps(
        {"type": "assistant", "timestamp": stamp(T0), "message": {
            "stop_reason": "end_turn", "content": [{"type": "text", "text": "a\u2028b"}],
            "usage": {"input_tokens": 1234}}}, ensure_ascii=False) + "\n", encoding="utf-8")
    assert snap(fleet)["context"]["tokens"] == 1234


@pytest.mark.parametrize("torn", ['{"type": "user", "mess', "[" * 100000], ids=["half-written", "unclosed"])
def test_a_newest_line_that_cannot_be_parsed_reads_unknown(fleet, torn):
    record(fleet, "idle"); fleet.transcript("s-a", "ended")
    add_line(fleet, torn)
    unknown_everywhere(fleet, "newest line", "cannot be parsed")


def test_a_bad_line_that_is_not_the_newest_is_passed_over(fleet):
    record(fleet, "idle")
    fleet.transcript("s-a", "ended")
    path = fleet.transcripts / "s-a.jsonl"
    path.write_text("{torn\n" + path.read_text() + "\n\n")
    assert snap(fleet)["activity"] == "idle"


def test_a_subagent_whose_newest_line_is_half_written_is_not_finished(fleet):
    record(fleet, "idle", JOB_SESSION); fleet.transcript(JOB_SESSION, "ended")
    path = subagent(fleet, [_agent(stop="end_turn")], int(time.time()) - T0)
    add_line_to = open(path, "a")
    add_line_to.write('{"type": "user", "mess'); add_line_to.close()
    os.utime(path, (T0, T0))
    assert snap(fleet)["activity"] == "tasks"


@pytest.fixture
def locked():
    """Take every permission from a folder of the fixture, and give it back afterwards."""
    done = []

    def lock(folder):
        folder.mkdir(parents=True, exist_ok=True)
        folder.chmod(0)
        done.append(folder)
        if os.access(folder, os.R_OK):
            pytest.skip("this user reads a folder of mode 0")
    yield lock
    for folder in done:
        folder.chmod(0o700)


def test_a_folder_that_cannot_be_read_changes_nothing_for_a_transcript_that_was_found(fleet, locked):
    record(fleet, "idle"); fleet.transcript("s-a", "ended")
    locked(fleet.transcripts.parent / "elsewhere")
    seat = now_snap(fleet)
    assert seat["activity"] == "idle", seat
    assert "idle seats watched" in wait_header(fleet)


@pytest.mark.parametrize("status", ["idle", "busy", "shell", "waiting"])
def test_a_folder_that_could_hold_the_transcript_is_named(fleet, locked, status):
    record(fleet, status)
    locked(fleet.transcripts.parent / "elsewhere")
    unknown_everywhere(fleet, "'elsewhere'", "cannot be read")


def test_a_session_folder_that_cannot_be_read_never_reads_idle(fleet, locked):
    record(fleet, "idle"); fleet.transcript("s-a", "ended")
    locked(fleet.transcripts / "s-a")
    unknown_everywhere(fleet, "s-a/subagents'", "cannot be read")


def test_a_live_seat_with_no_process_record_names_the_cause(fleet):
    fleet.live_row("11111111", SEAT, "idle", "s-a"); fleet.roster_worker("s-a")
    unknown_everywhere(fleet, "no process record")


@pytest.mark.parametrize("age, want", [(5, "working"), (900, "tasks")])
def test_a_shell_record_beside_a_turn_with_no_end_reads_as_the_turn_does(fleet, age, want):
    record(fleet, "shell"); interrupted(fleet, age)
    assert snap(fleet)["activity"] == want


def test_status_calls_a_running_turn_working_and_the_notice_still_names_its_shell(fleet):
    seat_with_tasks(fleet, "shell", "idle")
    (fleet.transcripts / (JOB_SESSION + ".jsonl")).write_text(json.dumps(
        {"type": "user", "timestamp": stamp(int(time.time())), "message": {"content": "go"}}) + "\n")
    assert now_snap(fleet)["activity"] == "working"
    _r, line = status_line(fleet)
    assert "  working " in line, line
    assert SAYS in fleet.fc("down", "--dry-run", SEAT).out


def test_a_shell_record_with_no_transcript_is_unknown(fleet):
    record(fleet, "shell")
    unknown_everywhere(fleet, "cannot be read")


def test_a_shell_records_time_never_dates_the_start_of_work(fleet):
    record(fleet, "idle", at=T0 - 900); fleet.transcript("s-a", "ended")
    snap(fleet)
    record(fleet, "shell", at=T0 + 10)
    interrupted(fleet, -9)
    seat = snap(fleet, T0 + 15)
    assert seat["activity"] == "working" and seat["workingSince"] <= T0, seat


@pytest.mark.parametrize("name", ["\u00b2", "1\u00b2"], ids=["superscript", "digit-and-superscript"])
def test_an_odd_record_name_ends_no_pass(fleet, name):
    record(fleet, "idle"); fleet.transcript("s-a", "ended")
    (fleet.pids / (name + ".json")).write_text("{not json")
    seat = snap(fleet)
    assert seat["activity"] == "unknown" and "cannot be read" in seat["activityWhy"], seat


@pytest.mark.parametrize("name", ["4999999999", "9" * 30], ids=["ten-digits", "huge"])
def test_a_bad_record_whose_number_no_process_can_have_is_passed_over(fleet, name):
    record(fleet, "idle"); fleet.transcript("s-a", "ended")
    (fleet.pids / (name + ".json")).write_text("{not json")
    assert snap(fleet)["activity"] == "idle"


@pytest.mark.parametrize("name", ["4999999999", "9" * 30], ids=["ten-digits", "huge"])
def test_a_number_no_process_can_have_is_never_asked_of_the_system(fleet, name):
    """With no /proc, as on macOS, asking whether such a process runs raises OverflowError."""
    fleet.mp.setattr(fleet.q, "PROC", fleet.pids / "no-proc")
    assert fleet.q.may_hold(fleet.pids / (name + ".json")) is False


def test_a_record_nested_too_deep_to_parse_is_unreadable_and_ends_no_snapshot(fleet):
    record(fleet, "idle"); fleet.transcript("s-a", "ended")
    (fleet.pids / "7.json").write_text("[" * 200000)
    fleet.proc_alive(7, 555)
    seat = snap(fleet)
    assert seat["activity"] == "unknown" and "cannot be read" in seat["activityWhy"], seat
    assert json.loads(fleet.snap.read_text())["sources"]["pidRecords"] == "error"


def test_the_runner_reads_a_record_nested_too_deep_as_before(fleet):
    """A stop's own reading is not changed: it raises, which refuses the request, so nothing is stopped on it."""
    (fleet.pids / "7.json").write_text("[" * 200000)
    with pytest.raises(RecursionError):
        fleet.q.read_pid_records_checked()


def second_record(fleet, status, session):
    """A second record file for the same process, read after the first."""
    (fleet.pids / "zz.json").write_text(json.dumps(
        {"pid": PID, "sessionId": session, "name": SEAT, "procStart": "555", "status": status}))


def test_two_record_files_with_one_pid_read_as_the_busier(fleet):
    record(fleet, "busy"); fleet.transcript("s-a", "working")
    second_record(fleet, "idle", "s-b"); fleet.transcript("s-b", "ended")
    assert snap(fleet)["activity"] == "working"


def test_the_notice_takes_the_busier_of_two_record_files(fleet):
    seat_with_tasks(fleet, "shell", "idle")
    second_record(fleet, "idle", "s-b"); fleet.transcript("s-b", "ended")
    assert SAYS in fleet.fc("down", "--dry-run", SEAT).out


@pytest.mark.parametrize("entries", [[_agent(BASH)], [_agent(stop="end_turn")]], ids=["unfinished", "finished"])
def test_subagent_transcripts_with_no_main_transcript_are_not_idle(fleet, entries):
    record(fleet, "idle", JOB_SESSION)
    subagent(fleet, entries)
    unknown_everywhere(fleet, "no transcript", "subagent")


def test_an_empty_subagents_folder_is_not_called_subagent_transcripts(fleet):
    record(fleet, "idle")
    (fleet.transcripts / "s-a" / "subagents").mkdir(parents=True)
    seat = snap(fleet)
    assert seat["activity"] == "unknown" and "has a subagents folder" in seat["activityWhy"], seat


def test_a_newest_line_longer_than_the_reader_reads_is_named_so(fleet):
    record(fleet, "idle")
    (fleet.transcripts / "s-a.jsonl").write_text(json.dumps({"type": "user", "x": "y" * 600_000}) + "\n")
    seat = snap(fleet)
    assert seat["activity"] == "unknown" and "longer than 512 KB" in seat["activityWhy"], seat


def test_a_token_count_that_is_no_number_ends_no_snapshot(fleet):
    record(fleet, "idle")
    (fleet.transcripts / "s-a.jsonl").write_text(
        '{"type": "assistant", "message": {"stop_reason": "end_turn", "usage": {"input_tokens": Infinity}}}\n')
    assert snap(fleet)["activity"] == "idle"


def test_a_line_too_deep_to_parse_ends_no_reading_of_the_handoff_check(fleet, too_deep):
    fleet.transcript("s-a", "ended")
    path = fleet.transcripts / "s-a.jsonl"
    path.write_text('{"x": "DEEP-MARK"}\n' + path.read_text())
    assert fleet.q.transcript_start("s-a") == fleet.q.iso_epoch("2026-11-08T01:00:00Z")
    assert fleet.q.tool_calls_after("s-a", 0) == 0


def test_a_session_folder_that_cannot_be_read_is_named_without_a_transcript(fleet, locked):
    record(fleet, "idle")
    locked(fleet.transcripts / "s-a")
    unknown_everywhere(fleet, "s-a/subagents'", "cannot be read")


def test_a_transcripts_root_that_cannot_be_read_is_named(fleet, locked):
    record(fleet, "idle")
    locked(fleet.transcripts.parent)
    unknown_everywhere(fleet, "transcripts root cannot be read")


# ================================================================= an unreadable transcript, and an odd line

OTHER = "beta-canonical"
ODD_LINES = {
    "message-a-string": {"type": "user", "message": "user text"},
    "message-a-list": {"type": "user", "message": ["user"]},
    "message-a-number": {"type": "user", "message": 7},
    "message-true": {"type": "user", "message": True},
    "too-deep": '{"type": "user", "x": "DEEP-MARK"}',
}


@pytest.fixture
def too_deep(fleet):
    """A line marked DEEP-MARK is one that Python cannot parse for its depth. Which depth that is differs
    between versions, so the parser is made to say so."""
    real = fleet.q.json.loads

    def loads(text, *a, **k):
        if isinstance(text, str) and "DEEP-MARK" in text:
            raise RecursionError("too deep")
        return real(text, *a, **k)
    fleet.mp.setattr(fleet.q.json, "loads", loads)


def stoppable(fleet, seat=SEAT, session="s-a"):
    """SEAT listed idle, parked, its turn ended: a `down` of it goes ahead."""
    fleet.live_row(seat[:4] + "1111", seat, "idle", session)
    fleet.transcript(session, "ended")


def other_seat(fleet, line):
    stoppable(fleet, OTHER, "s-b")
    add_line(fleet, (line if isinstance(line, str) else json.dumps(line)) + "\n", "s-b")


def refused_a_stop(fleet, rid, session):
    """A line that may be a prompt refuses the stop, and the result names the transcript it is in."""
    fleet.serve()
    fleet.expect(rid, "refused", "presence", "no stop goes past a line that may be a prompt")
    detail = fleet.result(rid, "detail")
    assert session + ".jsonl" in detail and "terminal" in detail, detail
    assert "rm " not in fleet.claude_calls(), fleet.claude_calls()


@pytest.mark.parametrize("line", ODD_LINES.values(), ids=ODD_LINES)
def test_an_odd_line_in_another_seats_transcript_stops_nothing(fleet, too_deep, line):
    stoppable(fleet)
    other_seat(fleet, line)
    fleet.plant("r-b1", "down", SEAT, HUB)
    refused_a_stop(fleet, "r-b1", "s-b")


@pytest.mark.parametrize("message", ["text", ["x"], 7], ids=["a-string", "a-list", "a-number"])
def test_an_odd_reply_in_the_seats_transcript_refuses_its_stop_and_ends_no_pass(fleet, message):
    stoppable(fleet)
    add_line(fleet, json.dumps({"type": "assistant", "message": message}) + "\n")
    fleet.plant("r-b3", "down", SEAT, HUB)
    fleet.serve()
    fleet.expect("r-b3", "refused", "working", "a reply that cannot be read lets no stop through")
    # Refused as a turn that is not known to have ended, and not because the check itself failed.
    assert "the check failed" not in fleet.result("r-b3", "detail"), fleet.result_doc("r-b3")


def test_a_reply_too_deep_to_parse_refuses_the_stop(fleet, too_deep):
    stoppable(fleet)
    add_line(fleet, '{"type": "assistant", "x": "DEEP-MARK"}\n')
    fleet.plant("r-b6", "down", SEAT, HUB)
    fleet.serve()
    fleet.expect("r-b6", "refused", "working", "a turn that cannot be read lets no stop through")
    # Refused as a turn that is not known to have ended, and not because the check itself failed.
    assert "the check failed" not in fleet.result("r-b6", "detail"), fleet.result_doc("r-b6")


def breaks_on_read(fleet, session):
    """The transcript of SESSION opens and then fails to read."""
    real = fleet.q.open_transcript

    def opened(path):
        fh = real(path)
        if fh is not None and path.stem == session:
            def read(*_a):
                raise OSError(5, "Input/output error")
            fh.read = read
        return fh
    fleet.mp.setattr(fleet.q, "open_transcript", opened)


def test_another_seats_unreadable_transcript_stops_no_request(fleet):
    stoppable(fleet)
    stoppable(fleet, OTHER, "s-b")
    breaks_on_read(fleet, "s-b")
    fleet.plant("r-b4", "down", SEAT, HUB)
    fleet.serve()
    fleet.expect("r-b4", "done", "", "one seat's transcript holds no other seat's request")


@pytest.mark.parametrize("requester, check", [(HUB, "presence"), (SEAT, "presence")], ids=["by-the-hub", "by-itself"])
def test_a_seats_own_unreadable_transcript_refuses_its_stop(fleet, requester, check):
    stoppable(fleet)
    breaks_on_read(fleet, "s-a")
    fleet.plant("r-b5", "down", SEAT, requester)
    fleet.serve()
    fleet.expect("r-b5", "refused", check, "a transcript that cannot be read lets no stop through")


def test_the_human_recent_check_refuses_a_transcript_it_cannot_read(fleet):
    stoppable(fleet)
    breaks_on_read(fleet, "s-a")
    ctx = fleet.q.Pass(fleet.q.config())
    why = fleet.q.check_human_recent({"verb": "down", "name": SEAT, "requester": HUB}, ctx, fleet.T)
    assert why and "cannot be read" in why, why


def test_status_reads_every_seat_beside_an_unreadable_transcript(fleet):
    stoppable(fleet)
    breaks_on_read(fleet, "s-a")
    assert fleet.q.user_active("s-a", time.time()) == "user-active ?"
    loader = importlib.machinery.SourceFileLoader("fc_tool", FLEET_CANONICALS)
    tool = importlib.util.module_from_spec(importlib.util.spec_from_loader("fc_tool", loader))
    loader.exec_module(tool)
    fleet.mp.setattr(tool, "queue_module", lambda: fleet.q)
    assert tool.user_active_of(["s-a", "s-b"]) == "  user-active ?", "a seat with several sessions too"


# ================================================================= by hand, from a terminal

SAYS = "tasks    %s" % SEAT


@pytest.mark.parametrize("verb", ["down", "refresh"])
@pytest.mark.parametrize("how", ["shell", "busy"])
def test_by_hand_the_verb_says_what_it_would_end_and_goes_on(fleet, verb, how):
    seat_with_tasks(fleet, how, "idle")
    r = fleet.fc(verb, "--dry-run", SEAT)
    line = next((x for x in r.out.splitlines() if x.startswith(SAYS)), "")
    assert r.status == 0 and "subagent or background command" in line and "ends it" in line, r
    assert "would %s" % ("stop" if verb == "down" else "refresh") in r.out, r


@pytest.mark.parametrize("verb", ["down", "refresh"])
def test_by_hand_the_verb_says_nothing_of_a_seat_without_tasks_or_for_the_runner(fleet, verb):
    seat_with_tasks(fleet, "idle", "idle")
    assert SAYS not in fleet.fc(verb, "--dry-run", SEAT).out
    record(fleet, "shell", JOB_SESSION)
    assert SAYS not in fleet.fc(verb, "--dry-run", SEAT, env={"FLEET_VERB_FROM_RUNNER": "1"}).out


@pytest.mark.parametrize("turn", ["ended", "open", "half-written", "none"])
@pytest.mark.parametrize("verb", ["down", "refresh"])
def test_by_hand_the_verb_names_a_shell_record_whatever_the_transcript_says(fleet, verb, turn):
    fleet.live_row("aaaa1111", SEAT, "done", JOB_SESSION)
    record(fleet, "shell", JOB_SESSION)
    path = fleet.transcripts / (JOB_SESSION + ".jsonl")
    if turn == "open":
        path.write_text(json.dumps({"type": "user", "timestamp": stamp(int(time.time())),
                                    "message": {"content": "go"}}) + "\n")
    elif turn != "none":
        fleet.transcript(JOB_SESSION, "ended")
    if turn == "half-written":
        add_line(fleet, '{"type": "user", "mess', JOB_SESSION)
    r = fleet.fc(verb, "--dry-run", SEAT)
    assert SAYS in r.out, r


# ================================================================= a line that may be a prompt

def typed_at(age, content="hello"):
    return {"type": "user", "timestamp": stamp(int(time.time()) - age), "message": {"content": content}}


def reply_at(age):
    return {"type": "assistant", "timestamp": stamp(int(time.time()) - age), "message": {"stop_reason": "end_turn"}}


def odd(shape, age=60):
    """The two shapes a runner pass could not read: a `message` that is no object, and a line too deep to
    parse (too_deep). AGE is the string shape's own time; None leaves it out."""
    if shape == "too-deep":
        return ODD_LINES["too-deep"]
    line = {"type": "user", "message": "please wait, I am typing"}
    if age is not None:
        line["timestamp"] = stamp(int(time.time()) - age)
    return line


def held_seat(fleet, *lines, seat=SEAT, session="s-a"):
    """SEAT listed idle with LINES in its transcript, after a first line a day old. That one dates the
    session's start before the suite's handoff pointer, which the handoff gate asks for."""
    lines = (reply_at(86400), *lines)
    fleet.live_row(seat[:4] + "1111", seat, "idle", session)
    (fleet.transcripts / (session + ".jsonl")).write_text(
        "".join((x if isinstance(x, str) else json.dumps(x)) + "\n" for x in lines))


def ask(fleet, rid, requester=HUB, verb="down", **more):
    fleet.plant(rid, verb, SEAT, requester)
    path = fleet.qp(rid, "request", requester)
    path.write_text(json.dumps(dict(json.loads(path.read_text()), **more)))


SHAPES = ["a-string", "too-deep"]


@pytest.mark.parametrize("requester, more", [(HUB, {}), (HUB, {"human_ok": True}), (SEAT, {})],
                         ids=["by-the-hub", "with-human-ok", "by-itself"])
@pytest.mark.parametrize("shape", SHAPES)
def test_a_line_that_may_be_a_prompt_refuses_the_stop(fleet, too_deep, shape, requester, more):
    held_seat(fleet, reply_at(70), odd(shape), reply_at(50))
    ask(fleet, "r-s1", requester, **more)
    refused_a_stop(fleet, "r-s1", "s-a")


@pytest.mark.parametrize("verb", ["down", "refresh"])
@pytest.mark.parametrize("shape", SHAPES)
def test_a_late_line_with_an_old_time_frees_no_stop(fleet, too_deep, shape, verb):
    """Claude Code writes some lines late, with the time at which their event began."""
    late = {"type": "attachment", "timestamp": stamp(int(time.time()) - 4266)}
    held_seat(fleet, odd(shape), late, reply_at(50))
    ask(fleet, "r-s2", verb=verb)
    refused_a_stop(fleet, "r-s2", "s-a")


@pytest.mark.parametrize("line", [
    {"type": "user", "message": ""}, {"type": "user", "message": None},
    {"type": "user", "isMeta": True, "message": "x"}, {"type": "user", "isSidechain": True, "message": "x"},
    {"type": "user", "isCompactSummary": True, "message": "x"}, {"type": "assistant", "message": {"user": 1},
                                                              "stop_reason": "user"},
    '{"x": "DEEP-MARK"}',
], ids=["empty", "null", "meta", "sidechain", "compaction", "a-reply", "too-deep-without-the-word"])
def test_a_line_the_runner_read_before_holds_nothing(fleet, too_deep, line):
    held_seat(fleet, line, reply_at(50))
    ask(fleet, "r-s9")
    fleet.serve()
    fleet.expect("r-s9", "done", "", "no pass failed on such a line")


@pytest.mark.parametrize("shape", SHAPES)
def test_a_terminal_stops_a_seat_past_an_odd_line(fleet, shape):
    """A line this deep for real, so that the terminal verb, a process of its own, meets it too."""
    line = json.dumps(odd("a-string")) if shape == "a-string" else '{"type": "user", "x": ' + "[" * 200000
    held_seat(fleet, typed_at(2000), line, reply_at(50))
    r = fleet.fc("down", "--dry-run", SEAT)
    assert r.status == 0 and "would stop" in r.out, r


def test_presence_show_names_a_seat_whose_transcript_cannot_be_read(fleet):
    held_seat(fleet, typed_at(60), seat=OTHER, session="s-b")
    breaks_on_read(fleet, "s-b")
    problems = fleet.q.presence_here().problems
    assert any(OTHER in x and "cannot be read" in x for x in problems), problems


def test_the_refusal_of_an_unreadable_transcript_says_human_ok_cannot_pass_it(fleet):
    stoppable(fleet)
    breaks_on_read(fleet, "s-a")
    ask(fleet, "r-s10", human_ok=True)
    fleet.serve()
    detail = fleet.result("r-s10", "detail")
    assert "--human-ok does not pass" in detail and "fleet-canonicals down %s" % SEAT in detail, detail


if __name__ == "__main__":
    workers = os.environ.get("DOTFILES_SUITE_WORKERS") or str(min(8, os.cpu_count() or 2))
    base = tempfile.mkdtemp(prefix="fcac-basetemp-", dir=fcq.ORIGINAL_TMP)
    try:
        status = pytest.main([__file__, "-q", "-p", "no:cacheprovider", "--basetemp", base,
                              "-n", workers, *sys.argv[1:]])
    finally:
        import shutil
        shutil.rmtree(base, ignore_errors=True)
    sys.exit(status)
