#!/usr/bin/env -S uv run --script
# /// script
# requires-python = ">=3.15"
# dependencies = ["pytest==8.4.2", "pytest-xdist==3.8.0"]
# ///
"""Tests for the one rule a queued `down` or `refresh` rests on: each process that may be the seat's is
proven gone, or proven to be between turns with no unfinished subagent (the evidence table in
docs/reference/fleet-sessions.md). Each case goes through the real runner, snapshot or wait.

Run: python3 tests/apply-suites.py run test-fleet-canonicals-stop.py
 or: uv run --script tests/test-fleet-canonicals-stop.py [-k <pattern>]

It reuses the fixtures of test-fleet-canonicals-activity.py, loaded as a module: made-up seats, fixture pid
records, /proc, transcripts, roster and sessions list.
"""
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
_spec = importlib.util.spec_from_file_location("fcq_activity", HERE / "test-fleet-canonicals-activity.py")
act = importlib.util.module_from_spec(_spec)
sys.modules["fcq_activity"] = act
_spec.loader.exec_module(act)
fcq = act.fcq

world = fcq.world
fleet = fcq.fleet

SEAT, HUB, PID, SESSION = act.SEAT, act.HUB, act.PID, act.JOB_SESSION
record, subagent = act.record, act.subagent
UNFINISHED = [act._agent(act.BASH)]
# Read at import: the fixture clears every FLEET_* variable before a case runs.
FLEET_WAIT = os.environ.get("FLEET_WAIT_BIN") or str(fcq.BIN / "executable_fleet-wait")


def seat(fleet, status="idle", listed="done", turn="ended", **row):
    """A parked seat: a listed row unless LISTED is None, a live process with a STATUS record unless
    STATUS is None, and a transcript whose last turn is TURN."""
    if listed:
        fleet.live_row("aaaa1111", SEAT, listed, SESSION, **row)
    else:
        fleet.done_row("aaaa1111", SEAT, SESSION)
    if status:
        record(fleet, status, SESSION)
    if turn:
        fleet.transcript(SESSION, turn)
    fleet.set_config("allow-self-refresh = true")


def ask(fleet, rid="r-1", verb="down", by=HUB):
    fleet.plant(rid, verb, SEAT, by)
    fleet.serve()


def waits(fleet, says, rid="r-1"):
    doc = fleet.result_doc(rid)
    assert doc.get("outcome") == "waiting" and says in doc.get("detail", "") and fleet.claude_calls() == "", doc


def held(fleet, rid="r-1"):
    doc = fleet.result_doc(rid)
    assert doc.get("outcome") == "waiting" and fleet.claude_calls() == "", doc


def goes(fleet, rid="r-1"):
    doc = fleet.result_doc(rid)
    assert doc.get("outcome") == "done", doc.get("output")


def admitted(fleet, rid="r-1"):
    """The queue let the request through to the verb, whose own handoff gate is not this suite's subject."""
    doc = fleet.result_doc(rid)
    assert doc.get("outcome") != "waiting" and doc.get("admitted"), doc


def names_session(fleet, session=SESSION, key="sessionIds"):
    """A fresh snapshot of the case's own that names SESSION as the last the seat had."""
    fleet.write_snapshot(1, SEAT, "dead", **{key: [session]})


def lines(fleet, *entries, session=SESSION):
    with open(fleet.transcripts / (session + ".jsonl"), "a") as fh:
        fh.write("".join(json.dumps(e) + "\n" for e in entries))


LOCAL = {"type": "user", "rowSource": "local", "message": {"content": "x"}, "timestamp": "2026-11-08T01:01:00Z"}


# ---- the listed row is a hint

@pytest.mark.parametrize("state", ["done", "idle", "working"])
def test_a_waiting_record_holds_whatever_the_row_says(fleet, state):
    seat(fleet, "waiting", state)
    ask(fleet)
    waits(fleet, "waiting")


@pytest.mark.parametrize("state", ["done", "idle"])
@pytest.mark.parametrize("status", ["idle", "shell"])
def test_an_unfinished_subagent_holds_whatever_the_row_and_record_say(fleet, state, status):
    seat(fleet, status, state)
    subagent(fleet, UNFINISHED)
    ask(fleet)
    waits(fleet, act.SUBAGENT)
    assert "end it or let it finish, then send the request again" in fleet.result("r-1", "detail")


def test_a_row_stuck_on_working_does_not_hold_a_seat_between_turns(fleet):
    seat(fleet, "idle", "working")
    ask(fleet)
    goes(fleet)


def test_a_row_stuck_on_working_with_no_record_and_no_worker_does_not_hold(fleet):
    seat(fleet, None, "working")
    ask(fleet)
    goes(fleet)


def test_a_row_with_an_open_question_waits(fleet):
    seat(fleet, "idle", "idle", waitingFor="permission prompt")
    ask(fleet)
    waits(fleet, "permission prompt")


# ---- records of dead processes, and records that cannot be read

def bad_record(fleet, pid, how="truncated", alive=False):
    f = fleet.pids / ("%d.json" % pid)
    if how == "fifo":
        os.mkfifo(f)
    elif how == "folder":
        f.mkdir()
    else:
        f.write_text('{"pid": ')
    if alive:
        fleet.proc_alive(pid, 555)
    return f


@pytest.mark.parametrize("how", ["truncated", "fifo", "folder"])
@pytest.mark.parametrize("by", [HUB, SEAT])
def test_a_bad_record_of_a_dead_process_is_passed_over(fleet, how, by):
    seat(fleet)
    bad_record(fleet, 4999000, how)
    ask(fleet, by=by)
    goes(fleet)


@pytest.mark.parametrize("how", ["truncated", "fifo"])
def test_a_bad_record_of_a_live_process_holds_and_is_named(fleet, how):
    seat(fleet)
    bad_record(fleet, 4999000, how, alive=True)
    ask(fleet)
    waits(fleet, "4999000.json")


@pytest.mark.parametrize("born, outcome", [(100, "done"), (-100, "waiting")])
def test_a_bad_record_whose_number_was_reused_is_passed_over(fleet, born, outcome):
    seat(fleet)
    f = bad_record(fleet, 4999000, alive=True)
    fleet.q.started_epoch = lambda pid: int(f.stat().st_mtime) + born
    ask(fleet)
    assert fleet.result("r-1", "outcome") == outcome, fleet.result_doc("r-1")


# ---- no record of the seat

@pytest.mark.parametrize("state", ["done", "idle"])
@pytest.mark.parametrize("how", ["missing", "empty-object", "no-name"])
def test_with_no_record_a_roster_worker_holds(fleet, state, how):
    seat(fleet, None, state)
    subagent(fleet, UNFINISHED)
    fleet.roster_worker(SESSION)
    if how == "empty-object":
        (fleet.pids / "4999001.json").write_text("{}")
    elif how == "no-name":
        (fleet.pids / "4999001.json").write_text(json.dumps({"pid": 4999001, "sessionId": SESSION}))
        fleet.proc_alive(4999001, 555)
    ask(fleet)
    waits(fleet, "roster lists")


@pytest.mark.parametrize("roster", ["absent", "not-json", "fifo"])
def test_with_no_record_a_roster_that_cannot_be_read_holds(fleet, roster):
    seat(fleet, None, "done")
    fleet.roster.unlink()
    if roster == "fifo":
        os.mkfifo(fleet.roster)
    elif roster == "not-json":
        fleet.roster.write_text("{")
    ask(fleet)
    waits(fleet, "roster")


def test_a_second_session_the_roster_lists_with_no_record_holds(fleet):
    seat(fleet, "idle")
    fleet.live_row("bbbb2222", SEAT, "idle", "s-two")
    fleet.roster_worker("s-two")
    ask(fleet)
    waits(fleet, "roster lists")


def test_with_no_row_the_snapshots_last_session_is_asked_of_the_roster(fleet):
    seat(fleet, None, None)
    names_session(fleet, "s-last")
    fleet.roster_worker("s-last")
    ask(fleet)
    waits(fleet, "roster lists")


def test_with_no_row_and_no_record_a_session_the_roster_does_not_list_is_gone(fleet):
    seat(fleet, None, None)
    names_session(fleet, "s-last", "lastSessionIds")
    ask(fleet)
    goes(fleet)


def test_with_no_row_record_or_snapshot_session_the_request_waits(fleet):
    seat(fleet, None, None)
    ask(fleet)
    waits(fleet, "cannot be shown gone")


def test_the_snapshot_keeps_the_last_session_of_a_seat_that_is_gone(fleet):
    seat(fleet, "idle", None)
    assert act.snap(fleet)["sessionIds"] == [SESSION]
    (fleet.pids / ("%s.json" % PID)).unlink()
    fleet.agents.write_text("[]")
    for at in (act.T0 + 15, act.T0 + 30):
        entry = act.snap(fleet, at)
        assert entry["sessionIds"] == [] and entry["lastSessionIds"] == [SESSION], entry


# ---- the last line, and the transcript

def test_a_typed_local_command_is_passed_over_for_an_idle_process(fleet):
    seat(fleet, "idle")
    lines(fleet, LOCAL)
    ask(fleet)
    goes(fleet)


def test_status_passes_over_a_typed_local_command(fleet):
    record(fleet, "idle", SESSION)
    fleet.transcript(SESSION, "ended")
    lines(fleet, dict(LOCAL, timestamp=act.stamp(act.T0 - 5)))
    assert act.snap(fleet)["activity"] == "idle"


@pytest.mark.parametrize("status, turn", [("busy", "ended"), ("shell", "ended"), ("idle", "working")])
def test_a_passed_over_line_is_never_enough_by_itself(fleet, status, turn):
    seat(fleet, status, turn=turn)
    lines(fleet, LOCAL)
    ask(fleet)
    held(fleet)


@pytest.mark.parametrize("extra", [{"turnOrigin": "human"}, {"isMeta": True}, {"rowSource": "recorded"},
                                   {"isMeta": True, "rowSource": None}, {"queueTranscriptOnly": True, "rowSource": None}],
                         ids=["an-origin", "meta", "recorded", "a-meta-note", "a-queue-note"])
def test_a_line_without_the_narrow_mark_holds_a_stop(fleet, extra):
    seat(fleet, "idle")
    lines(fleet, dict(LOCAL, **extra))
    ask(fleet)
    waits(fleet, "last turn has not ended")


@pytest.mark.parametrize("how", ["missing", "fifo", "folder", "unreadable"])
@pytest.mark.parametrize("status", ["shell", "busy"])
def test_a_transcript_that_cannot_be_read_waits_and_hangs_nothing(fleet, how, status):
    seat(fleet, status, turn=None)
    f = fleet.transcripts / (SESSION + ".jsonl")
    if how == "fifo":
        os.mkfifo(f)
    elif how == "folder":
        f.mkdir()
    elif how == "unreadable":
        f.write_text("{}\n")
        f.chmod(0)
    ask(fleet)
    waits(fleet, "transcript")


@pytest.mark.parametrize("fn", ["last_typed_prompt_at", "tool_calls_after", "transcript_start", "user_active"])
def test_a_fifo_transcript_never_hangs_a_reader(fleet, fn):
    os.mkfifo(fleet.transcripts / (SESSION + ".jsonl"))
    args = {"tool_calls_after": (SESSION, 0), "user_active": (SESSION, 0.0)}.get(fn, (SESSION,))
    code = ("import importlib.machinery as m, importlib.util as u, sys; l = m.SourceFileLoader('q', sys.argv[1]); "
            "q = u.module_from_spec(u.spec_from_loader('q', l)); l.exec_module(q); "
            "r = getattr(q, sys.argv[2])(*eval(sys.argv[3])); sys.exit(0 if r in (None, 'user-active ?') else 1)")
    p = subprocess.run([sys.executable, "-c", code, str(fcq.QUEUE_SRC), fn, repr(args)], timeout=20,
                       capture_output=True, text=True)
    assert p.returncode == 0, p.stderr


def test_an_idle_process_that_has_run_no_turn_goes_ahead(fleet):
    seat(fleet, "idle", turn=None)
    ask(fleet)
    admitted(fleet)


@pytest.mark.parametrize("status", ["idle", "shell"])
def test_a_subagent_that_has_been_silent_for_long_holds_nothing(fleet, status):
    seat(fleet, status)
    subagent(fleet, UNFINISHED, 16 * 60)
    ask(fleet)
    goes(fleet)


# ---- two processes, the seat's own request, and the second read

@pytest.mark.parametrize("status", ["waiting", "busy", "compacting"])
def test_each_of_two_processes_must_pass(fleet, status):
    seat(fleet, "idle")
    record(fleet, status, "s-two", PID + 1)
    fleet.transcript("s-two", "ended")
    ask(fleet)
    waits(fleet, str(PID + 1))


@pytest.mark.parametrize("verb", ["down", "refresh"])
@pytest.mark.parametrize("status", ["busy", "idle", "shell"])
def test_a_seats_own_request_waits_for_its_unfinished_subagent(fleet, verb, status):
    seat(fleet, status)
    subagent(fleet, UNFINISHED)
    ask(fleet, verb=verb, by=SEAT)
    waits(fleet, act.SUBAGENT)


def test_a_seats_own_background_command_does_not_hold_it(fleet):
    seat(fleet, "shell")
    fcq._park_pointer_at(fleet, fcq.TRANSCRIPT_START)
    ask(fleet, by=SEAT)
    admitted(fleet)
    assert "background command still ran" in fleet.result("r-1", "output")


@pytest.mark.parametrize("change", ["a-new-subagent", "a-busy-record", "a-new-turn"])
def test_evidence_that_changes_before_the_stop_makes_it_wait(fleet, change):
    seat(fleet, "idle")

    def meanwhile(req, ctx, path):
        if change == "a-new-subagent":
            subagent(fleet, UNFINISHED)
        elif change == "a-busy-record":
            record(fleet, "busy", SESSION)
        else:       # a whole turn ran in between: every rule passes, on other evidence
            lines(fleet, {"type": "user", "message": {"content": "x"}, "timestamp": "2026-11-08T02:00:00Z"},
                  {"type": "system", "subtype": "turn_duration", "timestamp": "2026-11-08T02:00:09Z"})
        return None

    fleet.q.CHECKS.append(("meanwhile", meanwhile))
    ask(fleet)
    held(fleet)


# ---- what status and fleet-wait say

@pytest.mark.parametrize("status, note, want", [
    ("idle", {"turnCompanion": True}, "working"), ("busy", {"turnCompanion": True}, "working"),
    ("idle", {}, "idle"), ("busy", {}, "tasks"),
])
def test_status_does_not_pass_over_a_note_that_starts_a_turn(fleet, status, note, want):
    record(fleet, status, SESSION)
    fleet.transcript(SESSION, "ended")
    lines(fleet, dict({"type": "user", "isMeta": True, "message": {"content": "x"}, "timestamp": act.stamp(act.T0 - 5)},
                      **note))
    assert act.snap(fleet)["activity"] == want


def test_an_unfinished_subagent_beside_an_idle_record_is_tasks(fleet):
    record(fleet, "idle", SESSION)
    fleet.transcript(SESSION, "ended")
    subagent(fleet, UNFINISHED, int(time.time()) - act.T0)
    assert act.snap(fleet)["activity"] == "tasks"


def test_status_names_why_an_activity_cannot_be_read(fleet):
    record(fleet, "compacting", SESSION)
    fleet.q.now = lambda: int(time.time())
    fleet.snapshot()
    _r, line = act.status_line(fleet)
    assert "activity ? (" in line and "compacting" in line, line


@pytest.mark.parametrize("how, watched", [("a-bad-record", False), ("a-status-word", False), ("nothing", True)])
def test_fleet_wait_claims_no_idle_watch_while_a_source_cannot_be_read(fleet, how, watched):
    (fleet.Q / HUB).mkdir(parents=True, exist_ok=True)
    record(fleet, "compacting" if how == "a-status-word" else "idle", SESSION)
    fleet.transcript(SESSION, "ended")
    if how == "a-bad-record":
        bad_record(fleet, 4999000, alive=True)
    fleet.q.now = lambda: int(time.time())
    fleet.snapshot()
    env = {k: os.environ[k] for k in ("PATH", "HOME", "FLEET_CANONICALS_CONFIG", "FLEET_PID_RECORD_DIR",
                                      "FLEET_PROC_ROOT", "FLEET_TRANSCRIPT_DIR", "FLEET_RECORD",
                                      "FLEET_DAEMON_ROSTER", "FLEET_DEVEL_ROOT", "FLEET_ROOT") if k in os.environ}
    env.update(MISE_NO_ENV="1", FLEET_STATE=str(fleet.snap.parent), FLEET_REQUESTS=str(fleet.Q), FLEET_SLOT_AS=HUB,
               FLEET_SLOT_STATE=str(fleet.T / "slot"), XDG_RUNTIME_DIR=str(fleet.T / "run"),
               XDG_STATE_HOME=str(fleet.T / "xdg"), FLEET_WAIT_NTFY_CMD=str(fcq.BIN / "executable_ntfy-inbox"))
    p = subprocess.run([FLEET_WAIT, "--heartbeat", "30m", "--interval", "0.05s", "--once"],
                       capture_output=True, text=True, timeout=60, env=env)
    first = next((x for x in p.stdout.splitlines() if x.startswith("fleet-wait: watching")), "")
    assert ("idle seats watched" in first) is watched and "idle seats" in first, p.stdout + p.stderr


if __name__ == "__main__":
    workers = os.environ.get("DOTFILES_SUITE_WORKERS") or str(min(8, os.cpu_count() or 2))
    base = tempfile.mkdtemp(prefix="fcst-basetemp-", dir=fcq.ORIGINAL_TMP)
    try:
        status = pytest.main([__file__, "-q", "-p", "no:cacheprovider", "--basetemp", base,
                              "-n", workers, *sys.argv[1:]])
    finally:
        import shutil
        shutil.rmtree(base, ignore_errors=True)
    sys.exit(status)
