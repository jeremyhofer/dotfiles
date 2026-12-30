#!/usr/bin/env -S uv run --script
# /// script
# requires-python = ">=3.15"
# dependencies = ["pytest==8.4.2", "pytest-xdist==3.8.0"]
# ///
"""Tests for an error in the check or the serving of one lifecycle request: it ends that request, and the
runner's pass serves the ones behind it (home/private_dot_local/bin/executable_fleet-canonicals-queue). An error
in what every request shares still ends the pass, with the queue left as it was.

Run: python3 tests/apply-suites.py run test-fleet-canonicals-one-bad-request.py
 or: uv run --script tests/test-fleet-canonicals-one-bad-request.py [-k <pattern>]

It reuses the fixtures of test-fleet-canonicals-requests.py, loaded as a module. Requests are served in the
order of their ids, so `r-1` is the odd one and `r-2` the good one behind it.
"""
import importlib.util
import json
import os
import sys
import tempfile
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
GOOD = "gamma-canonical"
HUB = "director-canonical"


def listed(fleet, *lines):
    """SEAT listed idle, its turn ended, with LINES at the end of its transcript."""
    fleet.live_row("alph1111", SEAT, "idle", "s-a")
    fleet.transcript("s-a", "ended")
    with open(fleet.transcripts / "s-a.jsonl", "a") as fh:
        fh.write("".join(json.dumps(x) + "\n" for x in lines))


def good_behind(fleet):
    fleet.plant("r-2", "up", GOOD, GOOD)


def raising(real, when, error):
    """REAL, but it raises ERROR for the arguments that WHEN picks."""
    def call(*a, **k):
        if when(*a, **k):
            raise error
        return real(*a, **k)
    return call


def outcomes(fleet, rid):
    return [a["outcome"] for a in fleet.audit_lines() if a.get("id") == rid]


@pytest.mark.parametrize("verb", ["down", "refresh"])
def test_a_line_that_may_be_a_prompt_holds_only_its_request(fleet, verb):
    listed(fleet, {"type": "user", "message": "user text"})
    fleet.plant("r-1", verb, SEAT, HUB)
    good_behind(fleet)
    fleet.serve()
    fleet.expect("r-1", "refused", "presence", "the stop is refused")
    fleet.expect("r-2", "done", "", "the request behind it is served in the same pass")
    detail = fleet.result("r-1", "detail")
    assert "s-a.jsonl" in detail and "AttributeError" in detail and "terminal" in detail, detail
    assert "rm alph1111" not in fleet.claude_calls(), fleet.claude_calls()
    fleet.plant("r-3", verb, SEAT, HUB)
    fleet.serve()
    fleet.expect("r-3", "refused", "presence", "and it is refused each time")


def test_an_odd_request_first_and_a_good_one_behind_it(fleet):
    """The same with an error that no transcript causes: any check may raise."""
    def odd(name, fn):
        return raising(fn, lambda req, *_a: name == "working" and req["name"] == SEAT, KeyError("odd"))
    checks = [(n, odd(n, f)) for n, f in fleet.q.CHECKS]
    fleet.mp.setattr(fleet.q, "CHECKS", checks)
    listed(fleet)
    fleet.plant("r-1", "down", SEAT, HUB)
    good_behind(fleet)
    fleet.serve()
    fleet.expect("r-1", "refused", "working", "the check that raised is named")
    fleet.expect("r-2", "done", "", "the request behind it is served in the same pass")
    detail = fleet.result("r-1", "detail")
    assert "KeyError: 'odd'" in detail and "r-1.request.json" in detail and "Nothing was run" in detail, detail
    assert outcomes(fleet, "r-1") == ["refused"]


@pytest.mark.parametrize("verb", ["down", "refresh", "up"])
def test_a_check_that_raises_refuses_its_request(fleet, verb):
    listed(fleet)
    fleet.mp.setattr(fleet.q, "CHECKS", fleet.q.CHECKS + [
        ("last", raising(lambda *_a: None, lambda *_a: True, RuntimeError("odd")))])
    fleet.plant("r-1", verb, SEAT if verb != "up" else GOOD, HUB)
    before = fleet.claude_calls()
    fleet.serve()
    fleet.expect("r-1", "refused", "last", "a request that no check could judge does not run")
    assert fleet.claude_calls() == before, fleet.claude_calls()


def executing(fleet, error, seat=SEAT):
    """The verbs are run by a stand-in, which raises ERROR for SEAT. Returns the names it ran."""
    runs = []

    def execute(req, ctx):
        runs.append(req["name"])
        if req["name"] == seat:
            raise error
        return "done", "ok"
    fleet.mp.setattr(fleet.q, "execute", execute)
    return runs


def test_a_verb_that_raises_is_failed_and_never_run_again(fleet):
    runs = executing(fleet, UnicodeDecodeError("utf-8", b"\xff", 0, 1, "odd output"))
    listed(fleet)
    fleet.plant("r-1", "refresh", SEAT, HUB)
    good_behind(fleet)
    fleet.serve()
    fleet.expect("r-1", "failed", "", "an error after the claim is a failure")
    fleet.expect("r-2", "done", "", "the request behind it is served in the same pass")
    out = fleet.result("r-1", "output")
    assert "UnicodeDecodeError" in out and "may have begun" in out and "r-1.running.json" in out, out
    assert outcomes(fleet, "r-1") == ["failed"], "it counts against the rate limits, once"
    fleet.plant("r-3", "down", SEAT, HUB)
    fleet.serve()
    fleet.expect("r-3", "refused", "one-per-canonical", "no stop goes past the marker of a verb that may have begun")
    assert runs == [SEAT, GOOD], "nothing runs a second time: %s" % runs


def test_a_verb_that_cannot_be_started_stays_queued_and_ends_the_pass(fleet):
    """Nothing has begun, so no seat is held by a marker, and the next pass tries again."""
    runs = executing(fleet, fleet.q.CannotStart("odd"))
    fleet.plant("r-1", "up", SEAT, HUB)
    good_behind(fleet)
    for _pass in (1, 2):
        with pytest.raises(fleet.q.PassFailed):
            fleet.serve()
        assert fleet.qp("r-1", "request").is_file() and not fleet.qp("r-1", "running").exists()
        assert fleet.audit_lines() == [] and fleet.qp("r-2", "request").is_file()
    assert runs == [SEAT, SEAT], "it is tried once in each pass: %s" % runs


def test_a_verb_that_ran_out_of_room_ends_the_pass(fleet):
    runs = executing(fleet, OSError(28, "No space"))
    fleet.plant("r-1", "up", SEAT, HUB)
    good_behind(fleet)
    with pytest.raises(fleet.q.PassFailed):
        fleet.serve()
    fleet.expect("r-1", "failed", "", "it may have begun, so it keeps its marker")
    assert runs == [SEAT] and fleet.qp("r-1", "running").is_file() and fleet.qp("r-2", "request").is_file()


def test_a_program_that_cannot_be_started_says_so(fleet):
    odd = fleet.T / "odd-program"
    odd.write_text("x")
    with pytest.raises(fleet.q.CannotStart, match="odd-program"):
        fleet.q.run([str(odd)])


def test_an_error_that_may_follow_the_start_is_not_called_one(fleet):
    fleet.mp.setattr(fleet.q.subprocess, "run", raising(None, lambda *_a, **_k: True, OSError(5, "Input/output error")))
    with pytest.raises(OSError) as got:
        fleet.q.run(["odd"])
    assert not isinstance(got.value, fleet.q.CannotStart)


@pytest.mark.parametrize("kind", ["done", "refused"])
def test_a_result_that_cannot_be_written_keeps_the_true_outcome(fleet, kind):
    """A folder stands at the result's name. The audit has the outcome, and the pass says what is missing."""
    requester = HUB if kind == "done" else GOOD
    fleet.plant("r-1", "up" if kind == "done" else "down", SEAT, requester)
    fleet.qp("r-1", "result").mkdir()
    good_behind(fleet)
    with pytest.raises(fleet.q.PassFailed, match="the result of r-1 .%s. cannot be written" % kind):
        fleet.serve()
    fleet.expect("r-2", "done", "", "the request behind it is served in the same pass")
    assert outcomes(fleet, "r-1") == [kind], "nothing is called failed that was not: %s" % fleet.audit_lines()


@pytest.mark.parametrize("fault", ["marker-gone", "folder-at-served"])
def test_a_verb_that_ran_is_always_in_the_audit(fleet, fault):
    def execute(req, ctx):
        if req["name"] == SEAT and fault == "marker-gone":
            fleet.qp("r-1", "running").unlink()
        elif req["name"] == SEAT:
            fleet.qp("r-1", "served").mkdir()
        return "done", "ok"
    fleet.mp.setattr(fleet.q, "execute", execute)
    fleet.plant("r-1", "up", SEAT, HUB)
    good_behind(fleet)
    with pytest.raises(fleet.q.PassFailed, match="cannot be marked served"):
        fleet.serve()
    fleet.expect("r-1", "done", "", "its result stands")
    fleet.expect("r-2", "done", "", "the request behind it is served in the same pass")
    assert outcomes(fleet, "r-1") == ["done"]


def test_a_request_that_cannot_be_claimed_is_refused(fleet):
    fleet.qp("r-1", "running", HUB).mkdir()
    fleet.plant("r-1", "up", SEAT, HUB)
    good_behind(fleet)
    fleet.serve()
    fleet.expect("r-1", "refused", "claim", "it cannot be marked, so it does not run")
    fleet.expect("r-2", "done", "", "the request behind it is served in the same pass")
    assert "-n " + SEAT not in fleet.claude_calls(), fleet.claude_calls()


def test_a_forged_request_that_cannot_be_moved_aside_blocks_no_other_seat(fleet):
    """A folder at the served name kept the refused request queued, and `up` of its target was refused for it."""
    fleet.plant("r-1", "down", GOOD, SEAT)
    fleet.qp("r-1", "served").mkdir()
    fleet.serve()
    assert fleet.result("r-1", "outcome") == "refused" and not fleet.qp("r-1", "request").exists()
    good_behind(fleet)
    fleet.serve()
    fleet.expect("r-2", "done", "", "the seat it named can be started")


def test_a_request_that_cannot_be_moved_at_all_holds_no_other(fleet):
    """Its folder takes no rename. Its verb never runs, it stays queued, and the pass says so."""
    fleet.mp.setattr(fleet.q.os, "replace", raising(os.replace, lambda src, _dst: "r-1." in str(src),
                                                    PermissionError(13, "Permission denied")))
    fleet.plant("r-1", "up", SEAT, HUB)
    good_behind(fleet)
    with pytest.raises(fleet.q.PassFailed, match="r-1.request.json was left as it is"):
        fleet.serve()
    fleet.expect("r-2", "done", "", "the request behind it is served in the same pass")
    assert "-n " + SEAT not in fleet.claude_calls(), fleet.claude_calls()


def test_a_pass_that_ends_early_still_names_what_it_could_not_record(fleet):
    executing(fleet, fleet.q.CannotStart("odd"), seat=GOOD)
    fleet.plant("r-1", "up", SEAT, HUB)
    fleet.qp("r-1", "result").mkdir()
    good_behind(fleet)
    with pytest.raises(fleet.q.PassFailed, match="odd.*the result of r-1 .done. cannot be written"):
        fleet.serve()


def test_a_usage_file_nested_too_deep_refuses_no_start(fleet):
    """It is passed over, as one that is no JSON is."""
    fleet.q.USAGE_DIR.mkdir(parents=True, exist_ok=True)
    (fleet.q.USAGE_DIR / "odd.json").write_text("[" * 200000)
    good_behind(fleet)
    fleet.serve()
    fleet.expect("r-2", "done", "", "the start goes ahead")


@pytest.mark.skipif(not os.path.exists("/dev/full"), reason="no /dev/full here")
def test_a_disk_with_no_room_for_the_audit_is_seen(fleet):
    with open("/dev/full", "w") as fh, pytest.raises(fleet.q.PassFailed, match="no room"):
        fleet.q.room_for_a_line(fh.fileno())


def test_no_verb_runs_where_the_audit_has_no_room(fleet):
    fleet.mp.setattr(fleet.q, "room_for_a_line", raising(None, lambda *_a: True, fleet.q.PassFailed("no room")))
    good_behind(fleet)
    with pytest.raises(fleet.q.PassFailed, match="no room"):
        fleet.serve()
    assert fleet.claude_calls() == "" and fleet.qp("r-2", "request").is_file()


def test_a_withdrawal_that_cannot_be_recorded_holds_no_request(fleet):
    fleet.plant("r-1", "down", SEAT, HUB)
    os.replace(fleet.qp("r-1", "request"), fleet.qp("r-1", "cancelled"))
    fleet.qp("r-1", "result").mkdir()
    good_behind(fleet)
    with pytest.raises(fleet.q.PassFailed, match="r-1.cancelled.json cannot be recorded"):
        fleet.serve()
    fleet.expect("r-2", "done", "", "a withdrawal holds no request")


@pytest.mark.parametrize("fault", ["process-record", "snapshot"])
def test_a_shared_file_of_an_odd_shape_is_named(fleet, fault):
    if fault == "process-record":
        (fleet.pids / "7.json").write_text("[" * 200000)
        path = fleet.pids / "7.json"
    else:
        path = fleet.snap
        real = fleet.q.read_snapshot
        fleet.mp.setattr(fleet.q, "read_snapshot", lambda: dict(real() or {}, seats=["odd"]))
    fleet.plant("r-1", "up", SEAT, HUB)
    fleet.serve()
    assert fleet.result("r-1", "outcome") == "refused" and str(path) in fleet.result("r-1", "detail"), fleet.result_doc("r-1")


def shared_fault(fleet, fault):
    def refuse(name):
        real = fleet.q.run
        fleet.mp.setattr(fleet.q, "run", raising(real, lambda cmd, *_a, **_k: any(name in str(c) for c in cmd),
                                                 fleet.q.CannotStart(name + " cannot be started")))
    if fault == "a-list-entry":
        rows = json.loads(fleet.agents.read_text())
        fleet.mp.setattr(fleet.q, "agents", lambda all_rows=False: rows + ["odd"])
    elif fault == "no-files-left":
        fleet.mp.setattr(fleet.q, "CHECKS", [("shape", raising(None, lambda *_a: True, OSError(24, "Too many open files")))])
    else:
        refuse({"the-trust-check": "--names-only", "fleet-decl": "fleet-decl"}[fault])


@pytest.mark.parametrize("fault", ["a-list-entry", "the-trust-check", "fleet-decl", "no-files-left"])
def test_a_shared_error_ends_the_pass_and_leaves_the_queue(fleet, fault):
    listed(fleet)
    shared_fault(fleet, fault)
    fleet.plant("r-1", "down" if fault == "a-list-entry" else "up", SEAT, HUB)
    good_behind(fleet)
    with pytest.raises(fleet.q.PassFailed):
        fleet.serve()
    for rid in ("r-1", "r-2"):
        assert fleet.result_doc(rid) == {} and fleet.qp(rid, "request").is_file(), rid


def test_an_unreadable_queue_folder_still_ends_the_pass(fleet):
    good_behind(fleet)
    fleet.mp.setattr(fleet.q, "queued", raising(None, lambda: True, PermissionError(13, "Permission denied")))
    with pytest.raises(PermissionError):
        fleet.serve()
    assert fleet.result_doc("r-2") == {} and fleet.qp("r-2", "request").is_file()


def test_an_audit_that_cannot_be_written_runs_nothing(fleet):
    """The rate limits count from the audit, so no verb runs without it."""
    fleet.plant("r-1", "up", SEAT, HUB)
    fleet.audit.mkdir()
    with pytest.raises(fleet.q.PassFailed, match="audit"):
        fleet.serve()
    assert fleet.claude_calls() == "" and fleet.qp("r-1", "request").is_file(), fleet.claude_calls()


if __name__ == "__main__":
    workers = os.environ.get("DOTFILES_SUITE_WORKERS") or str(min(8, os.cpu_count() or 2))
    base = tempfile.mkdtemp(prefix="fcob-basetemp-", dir=fcq.ORIGINAL_TMP)
    try:
        status = pytest.main([__file__, "-q", "-p", "no:cacheprovider", "--basetemp", base,
                              "-n", workers, *sys.argv[1:]])
    finally:
        import shutil
        shutil.rmtree(base, ignore_errors=True)
    sys.exit(status)
