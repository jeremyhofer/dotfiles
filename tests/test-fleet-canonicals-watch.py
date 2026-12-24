#!/usr/bin/env -S uv run --script
# /// script
# requires-python = ">=3.15"
# dependencies = ["pytest==8.4.2", "pytest-xdist==3.8.0"]
# ///
"""Tests for what keeps the session snapshot honest: the limit a snapshot run puts on itself, and the
request runner's report of a snapshot that has stopped (private_dot_local/bin/executable_fleet-canonicals-queue).

Run: python3 tests/apply-suites.py run test-fleet-canonicals-watch.py
 or: uv run --script tests/test-fleet-canonicals-watch.py [-k <pattern>]

It reuses the fixtures of test-fleet-canonicals-requests.py, loaded as a module. The sessions list, the
alert hook and the hanging programs are fixture files; a test signals only processes it started.
"""
import importlib.util
import json
import os
import re
import signal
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

UNIT = HERE.parent / "dot_config" / "systemd" / "user" / "fleet-canonicals-snapshot.service.tmpl"
T0 = 1_800_000_000          # the case's clock, in seconds


# ================================================================= the run's own limit

# A stand-in for `claude agents --json` that hangs, ignores TERM, and starts a child that does the same.
# Each writes its pid, and ends by itself after 90 seconds, so a failed case leaves nothing for long.
HANG = """import os, signal, sys, time
signal.signal(signal.SIGTERM, signal.SIG_IGN)
child = os.fork()
with open(sys.argv[1], "a") as fh:
    fh.write("%d\\n" % os.getpid())
time.sleep(90)
"""


def hanging_list(fleet):
    """FLEET_AGENTS_JSON_CMD for the hanging stand-in, and the file its processes name themselves in."""
    script, pids = fleet.T / "hang.py", fleet.T / "hang.pids"
    script.write_text(HANG)
    return {"FLEET_AGENTS_JSON_CMD": "%s %s %s" % (sys.executable, script, pids)}, pids


def planted(pids):
    return [int(n) for n in pids.read_text().split()] if pids.exists() else []


def running(pid):
    p = subprocess.run(["ps", "-o", "stat=", "-p", str(pid)], capture_output=True, text=True)
    return p.returncode == 0 and not p.stdout.strip().startswith("Z")


def gone(pids, within=10):
    end = time.monotonic() + within
    while time.monotonic() < end:
        if not any(running(p) for p in planted(pids)):
            return True
        time.sleep(0.1)
    return False


def reap(pids):
    for p in planted(pids):
        if running(p):
            os.kill(p, signal.SIGKILL)


def old_snapshot(fleet):
    fleet.write_snapshot(30, "alpha-canonical", "live")
    return fleet.snap.read_bytes()


@pytest.mark.parametrize("by", ["environment", "config"])
def test_a_snapshot_past_its_limit_ends_what_it_started_and_keeps_the_old_one(fleet, by):
    env, pids = hanging_list(fleet)
    if by == "config":
        fleet.config.write_text("snapshot-run-limit = 8\n")
    else:
        env["FLEET_SNAPSHOT_RUN_LIMIT"] = "8"
    before = old_snapshot(fleet)
    try:
        r = fleet.fc("snapshot", env=env, timeout=45)
        assert r.status != 0 and len(r.out.splitlines()) == 1 and "limit of 8s" in r.out, r.out
        assert len(planted(pids)) == 2, "both the program and its child ran: %s" % planted(pids)
        assert gone(pids), "still running: %s" % [p for p in planted(pids) if running(p)]
        assert fleet.snap.read_bytes() == before
        assert not list(fleet.state.glob(".tmp-*"))
        r = fleet.fc("snapshot", timeout=300)
        assert r.status == 0 and json.loads(fleet.snap.read_text())["seats"], r.out
    finally:
        reap(pids)


def test_a_snapshot_that_is_told_to_end_takes_what_it_started_with_it(fleet):
    env, pids = hanging_list(fleet)
    proc = subprocess.Popen([str(fcq.TOOL), "snapshot"], stdin=subprocess.DEVNULL, stdout=subprocess.PIPE,
                            stderr=subprocess.STDOUT, env=dict(os.environ, **env))
    try:
        end = time.monotonic() + 60
        while len(planted(pids)) < 2 and time.monotonic() < end:
            time.sleep(0.1)
        assert len(planted(pids)) == 2
        proc.terminate()
        proc.wait(timeout=20)
        assert proc.returncode != 0 and gone(pids), "still running: %s" % [p for p in planted(pids) if running(p)]
    finally:
        proc.kill()
        proc.communicate()
        reap(pids)


def test_the_limit_is_240_seconds_and_the_unit_waits_longer(fleet):
    assert fleet.q.config()["snapshot-run-limit"] == "240"
    stop = re.search(r"^TimeoutStartSec=(\d+)s$", UNIT.read_text(), re.M)
    assert stop and int(stop.group(1)) > 240, "systemd must not end a run before its own limit does"


@pytest.mark.parametrize("value", ["0", "-5", "soon"])
def test_a_limit_that_is_no_positive_number_is_refused(fleet, value):
    r = fleet.fc("snapshot", env={"FLEET_SNAPSHOT_RUN_LIMIT": value})
    assert r.status != 0 and "snapshot-run-limit" in r.out, r.out


# ================================================================= the runner's report

def hook(fleet, body='printf "%s\\n" "$1" >> "$SENT"\n'):
    """A fake alert hook where the base looks for one; returns the file it writes each message to."""
    path = fleet.T / "xdg-config" / "dotfiles" / "alert"
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text('#!/bin/sh\nSENT="%s"\n%s' % (fleet.T / "sent", body))
    path.chmod(0o755)
    return fleet.T / "sent"


def messages(sent):
    return sent.read_text().splitlines() if sent.exists() else []


def taken(fleet, at):
    fleet.snap.write_text(json.dumps({"version": 1, "takenAt": at, "seats": {}}))


def serve_at(fleet, t):
    fleet.q.now = lambda: t
    return fleet.serve()


def test_a_stopped_snapshot_is_reported_once_after_two_passes(fleet):
    sent = hook(fleet)
    taken(fleet, T0 - 700)
    serve_at(fleet, T0)
    assert messages(sent) == [], "one pass alone reports nothing"
    serve_at(fleet, T0 + 59)
    assert messages(sent) == [], "two passes less than 60 s apart report nothing"
    out = serve_at(fleet, T0 + 61)
    assert len(messages(sent)) == 1 and "session snapshot" in messages(sent)[0] and "snapshot" in out, out
    serve_at(fleet, T0 + 121)
    serve_at(fleet, T0 + 3600)
    serve_at(fleet, T0 + 3660)
    assert len(messages(sent)) == 1, "one alert for one outage, a sleep in it included"


@pytest.mark.parametrize("age, reported", [(600, False), (601, True)])
def test_a_snapshot_is_stopped_past_ten_minutes(fleet, age, reported):
    sent = hook(fleet)
    for t in (T0, T0 + 61):
        taken(fleet, t - age)
        serve_at(fleet, t)
    assert bool(messages(sent)) is reported


@pytest.mark.parametrize("how", ["missing", "unreadable", "no-takenAt", "dated-ahead"])
def test_a_snapshot_that_cannot_be_used_is_reported(fleet, how):
    sent = hook(fleet)
    if how == "missing":
        fleet.no_snapshot()
    elif how == "unreadable":
        fleet.snap.write_text("{half")
    elif how == "no-takenAt":
        fleet.snap.write_text('{"seats": {}}')
    else:
        taken(fleet, T0 + 86400)
    serve_at(fleet, T0)
    serve_at(fleet, T0 + 61)
    assert len(messages(sent)) == 1


def test_a_fresh_snapshot_ends_the_mark(fleet):
    sent = hook(fleet)
    taken(fleet, T0 - 700)
    serve_at(fleet, T0)
    serve_at(fleet, T0 + 61)
    taken(fleet, T0 + 100)
    serve_at(fleet, T0 + 121)
    serve_at(fleet, T0 + 800)
    assert len(messages(sent)) == 1, "a new outage needs its own two passes"
    serve_at(fleet, T0 + 861)
    assert len(messages(sent)) == 2


def test_two_sights_far_apart_are_not_two_passes_of_one_outage(fleet):
    """A pass that ran just before the machine slept, or in a brief wake, and the first pass after it."""
    sent = hook(fleet)
    taken(fleet, T0 - 700)
    serve_at(fleet, T0)
    serve_at(fleet, T0 + 8 * 3600)
    assert messages(sent) == []
    serve_at(fleet, T0 + 8 * 3600 + 61)
    assert len(messages(sent)) == 1


@pytest.mark.parametrize("queue", ["empty", "absent"])
def test_the_report_needs_no_request_and_no_queue_folder(fleet, queue):
    sent = hook(fleet)
    if queue == "absent":
        fleet.Q.rmdir()
    fleet.no_snapshot()
    serve_at(fleet, T0)
    serve_at(fleet, T0 + 61)
    assert len(messages(sent)) == 1


def test_without_a_hook_the_log_has_the_line_once(fleet):
    fleet.no_snapshot()
    outs = [serve_at(fleet, T0 + n * 61) for n in range(4)]
    assert ["session snapshot" in o for o in outs] == [False, True, False, False], outs


def test_a_hook_that_fails_is_tried_three_times_and_holds_nothing_up(fleet):
    sent = hook(fleet, 'echo try >> "$SENT"\nexit 3\n')
    fleet.no_snapshot()
    outs = [serve_at(fleet, T0 + n * 61) for n in range(6)]
    assert len(messages(sent)) == 3 and "alert hook failed" in outs[1], outs


def test_a_hook_that_hangs_is_ended_and_not_run_again(fleet):
    sent = hook(fleet, 'trap "" TERM\necho "$$" >> "$SENT"\nsleep 60 &\necho "$!" >> "$SENT"\nwait\n')
    fleet.q.ALERT_SECONDS = 2
    fleet.no_snapshot()
    try:
        serve_at(fleet, T0)
        start = time.monotonic()
        out = serve_at(fleet, T0 + 61)
        assert time.monotonic() - start < 30 and "did not finish" in out, out
        assert len(planted(sent)) == 2 and gone(sent), "the hook and its child are ended"
        serve_at(fleet, T0 + 122)
        assert len(planted(sent)) == 2
    finally:
        reap(sent)


def test_a_damaged_mark_never_stops_a_pass(fleet):
    sent = hook(fleet)
    fleet.no_snapshot()
    mark = fleet.state / "snapshot-watch.json"
    mark.write_text('{"since": "x", "seen": null, "tries": []}')
    serve_at(fleet, T0)
    serve_at(fleet, T0 + 61)
    assert len(messages(sent)) == 1
    mark.unlink()
    mark.mkdir()
    out = serve_at(fleet, T0 + 122)
    assert "snapshot-watch" in out and len(messages(sent)) == 1, out


if __name__ == "__main__":
    workers = os.environ.get("DOTFILES_SUITE_WORKERS") or str(min(8, os.cpu_count() or 2))
    base = tempfile.mkdtemp(prefix="fcw-basetemp-", dir=fcq.ORIGINAL_TMP)
    try:
        status = pytest.main([__file__, "-q", "-p", "no:cacheprovider", "--basetemp", base,
                              "-n", workers, *sys.argv[1:]])
    finally:
        import shutil
        shutil.rmtree(base, ignore_errors=True)
    sys.exit(status)
