#!/usr/bin/env -S uv run --script
# /// script
# requires-python = ">=3.15"
# dependencies = ["pytest==8.4.2", "pytest-xdist==3.8.0"]
# ///
"""Tests for what keeps the session snapshot honest: the limit a snapshot run puts on itself, and the
request runner's report of a snapshot that has stopped (home/private_dot_local/bin/executable_fleet-canonicals-queue).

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
from source_dir import source_path  # noqa: E402

HERE = Path(__file__).resolve().parent
_spec = importlib.util.spec_from_file_location("fcq_requests", HERE / "test-fleet-canonicals-requests.py")
fcq = importlib.util.module_from_spec(_spec)
sys.modules["fcq_requests"] = fcq
_spec.loader.exec_module(fcq)

# Fixtures of that suite, by name so pytest finds them here.
world = fcq.world
fleet = fcq.fleet

UNIT = HERE.parent / source_path("dot_config") / "systemd" / "user" / "fleet-canonicals-snapshot.service.tmpl"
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


def started_snapshot(fleet, env):
    """A `snapshot` as a process of this case's own, once the hanging list and its child run."""
    env_, pids = env
    proc = subprocess.Popen([str(fcq.TOOL), "snapshot"], stdin=subprocess.DEVNULL, stdout=subprocess.PIPE,
                            stderr=subprocess.STDOUT, text=True, env=dict(os.environ, **env_))
    end = time.monotonic() + 60
    while len(planted(pids)) < 2 and time.monotonic() < end:
        time.sleep(0.1)
    return proc


def parent_of(pid):
    p = subprocess.run(["ps", "-o", "ppid=", "-p", str(pid)], capture_output=True, text=True)
    return int(p.stdout.strip() or 0)


def forked_run(proc, pids):
    """The forked run of PROC: the parent of the first hanging program."""
    found = [f for f in (parent_of(p) for p in planted(pids)) if parent_of(f) == proc.pid]
    assert found, "no forked run under %d" % proc.pid
    return found[0]


def test_a_run_whose_parent_is_killed_still_ends_at_its_limit(fleet):
    env, pids = hanging_list(fleet)
    env["FLEET_SNAPSHOT_RUN_LIMIT"] = "4"
    proc = started_snapshot(fleet, (env, pids))
    run = 0
    try:
        assert len(planted(pids)) == 2
        run = forked_run(proc, pids)
        proc.kill()
        proc.wait(timeout=20)
        end = time.monotonic() + 30
        while time.monotonic() < end and (running(run) or any(running(p) for p in planted(pids))):
            time.sleep(0.2)
        left = [p for p in [run, *planted(pids)] if running(p)]
        assert not left, "still running after the limit: %s" % left
    finally:
        proc.kill()
        if run and running(run):
            os.kill(run, signal.SIGKILL)
        reap(pids)
        proc.communicate()


def test_a_run_that_a_signal_ends_says_so(fleet):
    env, pids = hanging_list(fleet)
    proc = started_snapshot(fleet, (env, pids))
    try:
        assert len(planted(pids)) == 2
        os.kill(forked_run(proc, pids), signal.SIGKILL)
        # The hanging programs hold the output pipe, so they are ended before it is read.
        proc.wait(timeout=20)
        reap(pids)
        out = proc.communicate(timeout=30)[0]
        assert proc.returncode == 1 and len(out.splitlines()) == 1 and "SIGKILL" in out, (proc.returncode, out)
    finally:
        proc.kill()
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
        out = proc.communicate(timeout=30)[0].decode()
        assert len(out.splitlines()) == 1 and "SIGTERM" in out, out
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


def passes(fleet, first, last, step=60, age=None):
    """The runner's passes from FIRST to LAST, STEP seconds apart, and what each printed. AGE: each finds a
    snapshot that old."""
    outs = []
    for t in range(first, last + 1, step):
        if age is not None:
            taken(fleet, t - age)
        outs.append(serve_at(fleet, t))
    return outs


def test_a_stopped_snapshot_is_reported_once_after_ten_minutes(fleet):
    sent = hook(fleet)
    taken(fleet, T0 - 700)
    passes(fleet, T0, T0 + 540)
    serve_at(fleet, T0 + 599)
    assert messages(sent) == [], "a usable one was seen less than 10 minutes ago, or may have been"
    out = serve_at(fleet, T0 + 600)
    assert len(messages(sent)) == 1 and "session snapshot" in messages(sent)[0] and "snapshot" in out, out
    passes(fleet, T0 + 660, T0 + 4200)
    assert len(messages(sent)) == 1, "one alert for one outage"


@pytest.mark.parametrize("age, limit, reported", [(45, None, False), (46, None, True), (590, None, True),
                                                  (90, 100, False), (101, 100, True)])
def test_an_hour_of_snapshots_too_old_to_use_is_one_report(fleet, age, limit, reported):
    """Each pass finds a snapshot `status` and `up` refuse, however new it is."""
    sent = hook(fleet)
    if limit:
        fleet.config.write_text("snapshot-max-age = %d\n" % limit)
    passes(fleet, T0, T0 + 3600, age=age)
    assert len(messages(sent)) == (1 if reported else 0), messages(sent)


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
    passes(fleet, T0, T0 + 600)
    assert len(messages(sent)) == 1


def test_a_usable_snapshot_ends_the_mark(fleet):
    sent = hook(fleet)
    taken(fleet, T0 - 700)
    passes(fleet, T0, T0 + 600)
    taken(fleet, T0 + 650)
    serve_at(fleet, T0 + 660)
    passes(fleet, T0 + 720, T0 + 1260)
    assert len(messages(sent)) == 1, "a new outage needs its own 10 minutes"
    serve_at(fleet, T0 + 1320)
    assert len(messages(sent)) == 2


def test_two_sights_far_apart_are_not_one_outage(fleet):
    """A pass that ran just before the machine slept, or in a brief wake, and the first pass after it."""
    sent = hook(fleet)
    taken(fleet, T0 - 700)
    serve_at(fleet, T0)
    woke = T0 + 8 * 3600
    passes(fleet, woke, woke + 540)
    assert messages(sent) == []
    serve_at(fleet, woke + 600)
    assert len(messages(sent)) == 1


class Stop(BaseException):
    """Ends `serve-requests --loop` from inside a pass."""


@pytest.mark.parametrize("interval, pass_takes", [(400, 1), (400, 200), (60, 0)])
def test_a_loop_reports_at_its_own_interval(fleet, monkeypatch, interval, pass_takes):
    """The loop on a clock that only its sleeps and its passes move."""
    sent = hook(fleet)
    fleet.no_snapshot()
    fleet.q.ALERT_SECONDS = 10_000      # the hook takes real time, which the case's clock does not show
    clock = [0.0]

    class Clock:
        monotonic = staticmethod(lambda: clock[0])
        sleep = staticmethod(lambda s: clock.__setitem__(0, clock[0] + max(s, 0.05)))

        def __getattr__(self, name):
            return getattr(time, name)

    def queue():
        clock[0] += pass_takes
        if clock[0] > 1500:
            raise Stop

    monkeypatch.setattr(fleet.q, "time", Clock())
    monkeypatch.setattr(fleet.q, "now", lambda: T0 + int(clock[0]))
    monkeypatch.setattr(fleet.q, "serve_queue", queue)
    monkeypatch.setattr(fleet.q.signal, "signal", lambda *a: None)
    with pytest.raises(Stop):
        fleet.q.cmd_serve(["--loop", "--interval", str(interval)])
    assert len(messages(sent)) == 1


@pytest.mark.parametrize("queue", ["empty", "absent"])
def test_the_report_needs_no_request_and_no_queue_folder(fleet, queue):
    sent = hook(fleet)
    if queue == "absent":
        fleet.Q.rmdir()
    fleet.no_snapshot()
    passes(fleet, T0, T0 + 600)
    assert len(messages(sent)) == 1


def test_without_a_hook_the_log_has_the_line_once(fleet):
    fleet.no_snapshot()
    outs = passes(fleet, T0, T0 + 4800)
    assert [n for n, o in enumerate(outs) if "session snapshot" in o] == [10], outs


def test_a_hook_that_fails_is_tried_three_times_then_hourly_until_it_works(fleet):
    sent = hook(fleet, 'echo try >> "$SENT"\nexit 1\n')
    fleet.no_snapshot()
    outs = passes(fleet, T0, T0 + 720)
    assert len(messages(sent)) == 3 and "alert hook failed" in outs[10], outs
    passes(fleet, T0 + 780, T0 + 4260)
    assert len(messages(sent)) == 3, "no fourth try within the hour"
    serve_at(fleet, T0 + 4320)
    assert len(messages(sent)) == 4
    hook(fleet)
    passes(fleet, T0 + 4380, T0 + 7860)
    assert len(messages(sent)) == 4
    serve_at(fleet, T0 + 7920)
    assert len(messages(sent)) == 5 and "session snapshot" in messages(sent)[-1]
    passes(fleet, T0 + 7980, T0 + 16000)
    assert len(messages(sent)) == 5, "sent: no more for this outage"


def test_an_alert_that_reached_no_phone_is_said_once_and_not_sent_again(fleet):
    sent = hook(fleet, 'echo try >> "$SENT"\nexit 3\n')
    fleet.no_snapshot()
    outs = passes(fleet, T0, T0 + 8000)
    assert [n for n, o in enumerate(outs) if "no phone alert went out" in o] == [10], outs
    assert "this machine's screen" in outs[10] and "alert hook failed" not in "".join(outs), outs
    assert len(messages(sent)) == 1


def test_a_hook_that_hangs_is_ended_and_counts_as_a_failed_try(fleet):
    sent = hook(fleet, 'trap "" TERM\necho "$$" >> "$SENT"\nsleep 60 &\necho "$!" >> "$SENT"\nwait\n')
    fleet.q.ALERT_SECONDS = 1
    fleet.no_snapshot()
    try:
        passes(fleet, T0, T0 + 540)
        start = time.monotonic()
        out = serve_at(fleet, T0 + 600)
        assert time.monotonic() - start < 30 and "did not finish" in out, out
        assert len(planted(sent)) == 2 and gone(sent), "the hook and its child are ended"
        passes(fleet, T0 + 660, T0 + 1200)
        assert len(planted(sent)) == 6 and gone(sent), "three tries, two processes each"
    finally:
        reap(sent)


def test_a_last_try_ahead_of_the_clock_does_not_put_the_retry_off(fleet):
    """A clock set back, or a planted mark: the wait between tries is never more than an hour."""
    sent = hook(fleet)
    fleet.no_snapshot()
    (fleet.state / "snapshot-watch.json").write_text(json.dumps({"tries": 3, "sent": False, "lastTry": T0 + 86400}))
    passes(fleet, T0, T0 + 600)
    assert len(messages(sent)) == 1


def test_a_damaged_mark_never_stops_a_pass(fleet):
    sent = hook(fleet)
    fleet.no_snapshot()
    mark = fleet.state / "snapshot-watch.json"
    mark.write_text('{"since": "x", "seen": null, "tries": [], "lastTry": "y"}')
    passes(fleet, T0, T0 + 600)
    assert len(messages(sent)) == 1
    mark.unlink()
    mark.mkdir()
    out = serve_at(fleet, T0 + 660)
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
