#!/usr/bin/env -S uv run --script
# /// script
# requires-python = ">=3.15"
# dependencies = ["pytest==8.4.2", "pytest-xdist==3.8.0"]
# ///
"""Tests for a seat's activity (working, tasks, blocked, idle, unknown): what the session snapshot
records of it, what `status` shows, and what `down` and `refresh` do about a seat whose own subagent or
background command still runs (private_dot_local/bin/executable_fleet-canonicals-queue and
executable_fleet-canonicals).

Run: python3 tests/apply-suites.py run test-fleet-canonicals-activity.py
 or: uv run --script tests/test-fleet-canonicals-activity.py [-k <pattern>]

It reuses the fixtures of test-fleet-canonicals-requests.py, loaded as a module. The seats are made up,
the pid records, /proc and transcripts are fixture files (so it needs no /proc of the machine's), and
the snapshot's clock is the case's own.
"""
import importlib.util
import json
import os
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
T0 = 1_800_000_000          # the case's clock, in seconds


def record(fleet, status, session="s-a", pid=PID, at=T0 - 100, name=SEAT, **extra):
    """A live process's pid record. AT is its statusUpdatedAt in seconds; None leaves the field out."""
    if at is not None:
        extra["statusUpdatedAt"] = at * 1000
    fleet.pid_record(pid, name, "555", sessionId=session, status=status, **extra)
    fleet.proc_alive(pid, 555)


def snap(fleet, at=T0, name=SEAT):
    """Take a snapshot at AT on the case's clock and return the seat's entry."""
    fleet.q.now = lambda: at
    r = fleet.snapshot()
    assert r.status == 0, r
    return json.loads(fleet.snap.read_text())["seats"][name]


def got(entry):
    return entry.get("activity"), entry.get("activitySince")


# ================================================================= the rules, first match wins

def test_no_live_record_is_unknown(fleet):
    fleet.live_row("11111111", SEAT, "idle", "s-a"); fleet.roster_worker("s-a")
    seat = snap(fleet)
    assert seat["state"] == "live" and got(seat) == ("unknown", T0), seat


def test_a_record_that_cannot_be_read_never_leaves_a_seat_idle(fleet):
    record(fleet, "idle"); fleet.transcript("s-a", "ended")
    assert snap(fleet)["activity"] == "idle"
    (fleet.pids / "7.json").write_text("{not json")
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


@pytest.mark.parametrize("turn, want", [("ended", "tasks"), ("working", "working"), (None, "working")])
def test_busy_is_tasks_only_once_the_turn_has_ended(fleet, turn, want):
    record(fleet, "busy")
    if turn:
        fleet.transcript("s-a", turn)
    assert snap(fleet)["activity"] == want


def test_shell_is_tasks(fleet):
    record(fleet, "shell")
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
    record(fleet, "shell", at=T0 - 300)
    assert got(snap(fleet)) == ("tasks", T0 - 300)


def test_since_is_carried_across_two_snapshots(fleet):
    record(fleet, "shell", at=T0 - 300)
    snap(fleet)
    record(fleet, "shell", at=T0 + 10)      # the record's own time moves; the spell is the same one
    assert got(snap(fleet, T0 + 15)) == ("tasks", T0 - 300)


def test_a_new_session_id_starts_a_new_spell(fleet):
    record(fleet, "shell", "s-a", at=T0 - 300)
    snap(fleet)
    record(fleet, "shell", "s-b", at=T0 + 5)
    seat = snap(fleet, T0 + 15)
    assert got(seat) == ("tasks", T0 + 5) and seat["activitySessionId"] == "s-b", seat


def test_a_status_time_in_the_future_is_cut_to_now(fleet):
    record(fleet, "shell", at=T0 + 5000)
    assert got(snap(fleet)) == ("tasks", T0)


@pytest.mark.parametrize("value", [None, "yesterday", True, -5, float("inf"), 10 ** 400])
def test_a_status_time_that_is_no_time_counts_from_now(fleet, value):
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
    (fleet.pids / "7.json").write_text("{not json")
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
    (900, "assistant", None, False, "working"), # a tool call still out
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
    ("blocked", 12, {}, "  blocked 12m"),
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


# ================================================================= the runner's down and refresh

SUBAGENT = "the seat's own subagent still runs"
BACKGROUND = "the seat's own background command still runs"
ENDED = "a background command of '%s' ended with it" % SEAT
ENDS = "running tasks end with it"
JOB_SESSION = "aaaa1111-sess"


def seat_with_tasks(fleet, how, listed="done", parked=True, **row):
    """A seat whose turn has ended while its own work runs: a `shell` record, or a `busy` one. Its
    session id begins with its job id, as a real one does. PARKED keeps the world's handoff, recorded
    after the session began; else the pointer is one recorded as the session started."""
    if listed:
        fleet.live_row("aaaa1111", SEAT, listed, JOB_SESSION, **row)
    else:
        fleet.done_row("aaaa1111", SEAT, JOB_SESSION)        # left out of the live listing
    record(fleet, how, JOB_SESSION)
    fleet.transcript(JOB_SESSION, "ended")
    fleet.set_config("allow-self-refresh = true")
    if not parked:
        fcq._park_pointer_at(fleet, fcq.TRANSCRIPT_START)


def stranger(fleet, rid, verb="down"):
    """Another seat's request for SEAT, served once."""
    fleet.plant(rid, verb, SEAT, HUB)
    fleet.serve()


def waits(fleet, rid, listed, says):
    fleet.expect(rid, "waiting", "working" if listed else "live-process", "it waits")
    assert says in fleet.result(rid, "detail") and fleet.claude_calls() == "", fleet.result_doc(rid)


@pytest.mark.parametrize("verb", ["down", "refresh"])
@pytest.mark.parametrize("listed", ["done", "working", None])
def test_the_runner_waits_for_a_parked_seats_subagent(fleet, verb, listed):
    seat_with_tasks(fleet, "busy", listed)
    stranger(fleet, "r-t1", verb)
    waits(fleet, "r-t1", listed, SUBAGENT)
    record(fleet, "idle", JOB_SESSION)
    fleet.serve()
    fleet.expect("r-t1", "done", "", "and is served once it is over")
    assert ENDED not in fleet.result("r-t1", "output"), fleet.result("r-t1", "output")


@pytest.mark.parametrize("verb", ["down", "refresh"])
@pytest.mark.parametrize("listed", ["done", "working", "blocked", None])
def test_a_parked_seats_background_command_does_not_hold_another_seats_request(fleet, verb, listed):
    seat_with_tasks(fleet, "shell", listed)
    stranger(fleet, "r-b1", verb)
    fleet.expect("r-b1", "done", "", "the seat has parked")
    assert ENDED in fleet.result("r-b1", "output"), fleet.result("r-b1", "output")
    assert "background command" in fleet.result("r-b1", "admitted"), fleet.result_doc("r-b1")
    assert "rm aaaa1111" in fleet.claude_calls()


@pytest.mark.parametrize("verb", ["down", "refresh"])
@pytest.mark.parametrize("listed", ["done", "working", None])
def test_the_runner_waits_for_the_background_command_of_a_seat_that_has_not_parked(fleet, verb, listed):
    seat_with_tasks(fleet, "shell", listed, parked=False)
    stranger(fleet, "r-b2", verb)
    waits(fleet, "r-b2", listed, BACKGROUND)
    assert "has not parked: its handoff was recorded before" in fleet.result("r-b2", "detail")


@pytest.mark.parametrize("how, says", [("busy", SUBAGENT), ("shell", BACKGROUND)])
def test_a_request_that_goes_stale_names_what_it_waited_for(fleet, how, says):
    seat_with_tasks(fleet, how, "working", parked=False)
    stranger(fleet, "r-s1")
    path = fleet.qp("r-s1", "request")
    path.write_text(json.dumps(dict(json.loads(path.read_text()), time=int(time.time()) - 700)))
    fleet.serve()
    fleet.expect("r-s1", "refused", "age", "it went stale")
    assert says in fleet.result("r-s1", "detail"), fleet.result("r-s1", "detail")


def test_a_seat_that_worked_on_past_its_park_has_not_parked(fleet):
    fleet.live_row("pk100001", SEAT, "working", "s-pk")
    record(fleet, "shell", "s-pk")
    fcq._work_after_park(fleet, fleet.q.WORK_SINCE_PARK_MAX + 1)
    stranger(fleet, "r-b3")
    waits(fleet, "r-b3", "working", "kept working after")


@pytest.mark.parametrize("turn, check", [("working", "working"), (None, "working")])
def test_a_turn_not_seen_to_end_is_not_passed_over(fleet, turn, check):
    seat_with_tasks(fleet, "shell", "working")
    path = fleet.transcripts / (JOB_SESSION + ".jsonl")
    path.unlink()
    if turn:
        fleet.transcript(JOB_SESSION, turn)
    stranger(fleet, "r-b4")
    assert fleet.result("r-b4", "outcome") != "done" and fleet.claude_calls() == "", fleet.result_doc("r-b4")


def test_a_parked_seat_that_waits_on_a_prompt_is_not_passed_over(fleet):
    seat_with_tasks(fleet, "shell", "working", waitingFor="permission prompt")
    stranger(fleet, "r-b5")
    waits(fleet, "r-b5", "working", "waiting for permission prompt")


def test_a_second_process_running_a_subagent_holds_the_request(fleet):
    seat_with_tasks(fleet, "shell", "working")
    record(fleet, "busy", JOB_SESSION, PID + 1)
    stranger(fleet, "r-b6")
    waits(fleet, "r-b6", "working", SUBAGENT)


@pytest.mark.parametrize("listed", ["working", None])
def test_two_sessions_with_a_background_command_are_not_passed_over(fleet, listed):
    seat_with_tasks(fleet, "shell", listed)
    record(fleet, "shell", "s-other", PID + 1)
    fleet.transcript("s-other", "ended")
    stranger(fleet, "r-b7")
    waits(fleet, "r-b7", listed, "more than one session")


def test_a_record_of_another_session_than_the_listed_one_is_not_passed_over(fleet):
    seat_with_tasks(fleet, "shell", "working")
    record(fleet, "shell", "s-other")
    fleet.transcript("s-other", "ended")
    stranger(fleet, "r-b9")
    waits(fleet, "r-b9", "working", "more than one session")


def test_an_unread_pid_record_keeps_the_request_waiting(fleet):
    seat_with_tasks(fleet, "shell", "working")
    (fleet.pids / "7.json").write_text("{not json")
    stranger(fleet, "r-b8")
    waits(fleet, "r-b8", "working", "a pid record cannot be read")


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
def test_an_unfinished_subagent_transcript_keeps_the_request_waiting(fleet, entries):
    seat_with_tasks(fleet, "shell", "working")
    subagent(fleet, entries)
    stranger(fleet, "r-a1")
    waits(fleet, "r-a1", "working", "a subagent's transcript")


@pytest.mark.parametrize("entries, age", [
    ([_agent(stop="end_turn")], 0),
    ([_agent(stop="stop_sequence")], 0),
    ([_agent(HANDBACK)], 0),
    ([_agent(HANDBACK), _result("h1")], 0),
    ([_agent(BASH)], 3600),
], ids=["ended", "stop-sequence", "handing-back", "handed-back", "long-quiet"])
def test_a_finished_or_long_quiet_subagent_holds_nothing(fleet, entries, age):
    seat_with_tasks(fleet, "shell", "working")
    subagent(fleet, entries, age)
    stranger(fleet, "r-a2")
    fleet.expect("r-a2", "done", "", "no subagent runs")


def test_a_subagent_transcript_that_cannot_be_read_keeps_the_request_waiting(fleet):
    seat_with_tasks(fleet, "shell", "working")
    os.mkfifo(subagent(fleet, [_agent(stop="end_turn")]).parent / "agent-a2.jsonl")
    stranger(fleet, "r-a3")
    waits(fleet, "r-a3", "working", "a subagent's transcript")


@pytest.mark.parametrize("verb", ["down", "refresh"])
@pytest.mark.parametrize("how, listed", [("shell", "done"), ("busy", "done"), ("shell", "working"),
                                         ("busy", "working"), ("shell", None), ("busy", None)])
def test_a_seats_own_stop_or_refresh_goes_ahead_and_says_its_tasks_end(fleet, verb, how, listed):
    seat_with_tasks(fleet, how, listed)
    fleet.plant("r-t2", verb, SEAT, SEAT)
    fleet.serve()
    fleet.expect("r-t2", "done", "", "the seat decided for itself")
    assert ENDS in fleet.result("r-t2", "output"), fleet.result("r-t2", "output")
    assert "rm aaaa1111" in fleet.claude_calls()


@pytest.mark.parametrize("turn, listed, extra, outcome", [
    ("working", "done", {}, "waiting"),
    (None, "done", {}, "refused"),
    ("ended", "working", {"waitingFor": "permission prompt"}, "waiting"),
    ("ended", "blocked", {}, "waiting"),
])
def test_a_seats_own_request_still_waits_on_what_is_not_its_tasks(fleet, turn, listed, extra, outcome):
    fleet.live_row("aaaa1111", SEAT, listed, "s-a", **extra)
    record(fleet, "shell")
    if turn:
        fleet.transcript("s-a", turn)
    fleet.plant("r-t3", "down", SEAT, SEAT)
    fleet.serve()
    fleet.expect("r-t3", outcome, "working", "nothing but its own tasks is passed over")
    assert fleet.claude_calls() == ""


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
