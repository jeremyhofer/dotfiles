#!/usr/bin/env -S uv run --script
# /// script
# requires-python = ">=3.15"
# dependencies = ["pytest==8.4.2"]
# ///
"""Tests for fleet-slot. The state directory, the config file and the session-name sources are all
under a temp dir, so nothing reads or writes the machine's real slot. fleet-slot runs as a
subprocess, the way a session meets it."""
import json
import re
import signal
import socket
import os
import subprocess
import sys
import time
from contextlib import contextmanager
from pathlib import Path

import pytest

from own_process import bystander, command_of, survives

HERE = Path(__file__).resolve().parent
TOOL = HERE.parent / "private_dot_local" / "bin" / "executable_fleet-slot"
# How long a case waits for something it expects to HAPPEN (a process exiting, a line arriving, a
# file or ledger entry appearing): a bound on a hang, never a timing claim. Generous because a loaded
# machine runs these suites beside others (10 s bounds expired under load on the work machine's
# post-apply runs and passed on a re-run); an expected event returns at once, so the size costs
# nothing on a pass. A wait expected to come back EMPTY passes its own short timeout instead.
WAIT_BOUND = 60


# A stand-in for fleet-decl: what the fleet record says about the director seat, by STUB_DECL.
#   here       the record declares director-canonical for this machine (every test's default)
#   elsewhere  it declares it for another machine only
#   none       it declares no director
#   unreadable fleet-decl exits 2: no record, or one it cannot read
DECL_STUB = """#!/bin/sh
mode=${STUB_DECL:-here}
[ "$mode" = unreadable ] && { echo 'fleet-decl: no record' >&2; exit 2; }
[ "$2" = director-canonical ] || exit 1
[ "$mode" = none ] && exit 1
case "$1" in
  --canonical) echo director ;;
  --canonical-list) if [ "$mode" = here ]; then hostname; else echo another-host; fi ;;
  *) exit 1 ;;
esac
"""


@pytest.fixture(autouse=True)
def isolated(monkeypatch, tmp_path):
    stub = tmp_path / "fleet-decl"
    stub.write_text(DECL_STUB)
    stub.chmod(0o755)
    monkeypatch.setenv("FLEET_DECL_CMD", str(stub))
    monkeypatch.setenv("STUB_DECL", "here")
    monkeypatch.setenv("FLEET_SLOT_STATE", str(tmp_path / "slot"))
    monkeypatch.setenv("FLEET_SLOT_SNAPSHOT_CMD", str(tmp_path / "no-machine-snapshot"))   # never the real one
    monkeypatch.setenv("FLEET_CANONICALS_CONFIG", str(tmp_path / "config"))
    monkeypatch.setenv("XDG_RUNTIME_DIR", str(tmp_path / "run"))
    monkeypatch.setenv("FLEET_AGENTS_JSON_CMD", "echo []")
    monkeypatch.delenv("FLEET_AGENTS_JSON_ALL_CMD", raising=False)
    monkeypatch.delenv("CLAUDE_CODE_SESSION_ID", raising=False)
    for name in ("PROJECT", "TARGET", "CONFIGURATION"):   # the suite's own, when Nx runs it
        monkeypatch.delenv(f"NX_TASK_TARGET_{name}", raising=False)
    monkeypatch.setenv("FLEET_SLOT_PRESSURE_DIR", str(tmp_path / "pressure"))
    pressure(tmp_path)
    return tmp_path


def pressure(tmp_path, cpu=0.0, mem=0.0):
    """Fake /proc/pressure: the real files' line shapes."""
    d = tmp_path / "pressure"
    d.mkdir(exist_ok=True)
    (d / "cpu").write_text(f"some avg10={cpu:.2f} avg60=1.00 avg300=1.00 total=123\n")
    (d / "memory").write_text(f"some avg10=9.00 avg60=1.00 avg300=1.00 total=1\n"
                              f"full avg10={mem:.2f} avg60=1.00 avg300=1.00 total=1\n")


def slot(*args, env=None, cwd=None):
    e = dict(os.environ, **(env or {}))
    return subprocess.run([sys.executable, str(TOOL), *args], capture_output=True, text=True, env=e, cwd=cwd)


def inside(tmp_path, name, sid="sid-1"):
    """The environment of a session named `name`: the usage file the status line writes."""
    d = tmp_path / "run" / "claude-usage"
    d.mkdir(parents=True, exist_ok=True)
    (d / f"{sid}.json").write_text(json.dumps({"session_name": name}))
    return {"CLAUDE_CODE_SESSION_ID": sid}


def state(tmp_path):
    return json.loads((tmp_path / "slot" / "slot.json").read_text())


def history(tmp_path):
    return [json.loads(l) for l in (tmp_path / "slot" / "history.jsonl").read_text().splitlines()]


def granted(holder="alpha", minutes="20"):
    assert slot("request", holder, "--minutes", minutes, "--what", "timed run", "--as", holder).returncode == 0
    r = slot("grant", holder, "--as", "director-canonical")
    assert r.returncode == 0, r.stderr


# ---- check -----------------------------------------------------------------------------------

def test_check_is_free_with_no_state_and_writes_nothing(isolated):
    r = slot("check", "alpha")
    assert r.returncode == 0 and r.stdout.strip() == "free"
    assert not (isolated / "slot").exists()


def test_check_exits_1_for_a_non_holder_and_0_for_the_holder(isolated):
    granted("alpha")
    other = slot("check", "beta")
    assert other.returncode == 1
    assert "held by alpha" in other.stdout and "timed run" in other.stdout
    assert slot("check", "alpha").returncode == 0


def test_check_reads_the_calling_session_and_treats_an_unnamed_caller_as_another(isolated):
    granted("alpha")
    assert slot("check", env=inside(isolated, "alpha")).returncode == 0
    assert slot("check", env=inside(isolated, "beta", sid="sid-2")).returncode == 1
    anon = slot("check")
    assert anon.returncode == 1 and "could not be read" in anon.stdout


def test_check_names_the_caller_from_the_agents_listing_when_there_is_no_usage_file(isolated):
    granted("alpha")
    listing = json.dumps([{"sessionId": "sid-9", "name": "alpha"}])
    env = {"CLAUDE_CODE_SESSION_ID": "sid-9", "FLEET_AGENTS_JSON_CMD": f"echo {listing}"}
    r = slot("check", env=env)
    assert r.returncode == 0 and "(you)" in r.stdout, r.stdout
    other = json.dumps([{"sessionId": "sid-9", "name": "beta"}])
    r = slot("check", env={**env, "FLEET_AGENTS_JSON_CMD": f"echo {other}"})
    assert r.returncode == 1 and "could not be read" not in r.stdout


def test_check_does_not_run_the_listing_when_the_slot_is_free(isolated):
    marker = isolated / "listing-ran"
    env = {"CLAUDE_CODE_SESSION_ID": "sid-9", "FLEET_AGENTS_JSON_CMD": f"touch {marker}"}
    assert slot("check", env=env).returncode == 0
    assert not marker.exists()


def test_fleet_slot_as_names_the_caller_where_nothing_else_can(isolated):
    granted("alpha")
    r = slot("check", env={"FLEET_SLOT_AS": "alpha"})
    assert r.returncode == 0 and "(you)" in r.stdout, r.stdout
    assert slot("check", env={"FLEET_SLOT_AS": "beta"}).returncode == 1
    # a change made as that name records it, and --as may not contradict it
    r = slot("release", "alpha", env={"FLEET_SLOT_AS": "alpha"})
    assert r.returncode == 0, r.stderr
    assert slot("request", "beta", "--minutes", "5", "--what", "x", "--as", "gamma",
                env={"FLEET_SLOT_AS": "beta"}).returncode == 1


def test_the_usage_file_wins_over_fleet_slot_as(isolated):
    granted("alpha")
    env = {**inside(isolated, "alpha"), "FLEET_SLOT_AS": "beta"}
    assert slot("check", env=env).returncode == 0


# ---- grant -----------------------------------------------------------------------------------

def test_a_non_arbiter_grant_is_refused_and_changes_nothing(isolated):
    assert slot("request", "alpha", "--minutes", "5", "--what", "x", "--as", "alpha").returncode == 0
    r = slot("grant", "alpha", "--as", "alpha")
    assert r.returncode == 1 and "not an arbiter" in r.stderr
    assert state(isolated)["holder"] is None


def test_the_arbiter_list_comes_from_the_config(isolated):
    (isolated / "config").write_text("# comment\nslot-arbiter = director-canonical operator\n")
    assert slot("grant", "alpha", "--minutes", "5", "--what", "x", "--as", "operator").returncode == 0
    assert state(isolated)["holder"]["granted_by"] == "operator"


def test_grant_takes_minutes_and_what_from_the_queue_and_removes_the_entry(isolated):
    granted("alpha", minutes="17")
    st = state(isolated)
    assert st["holder"]["name"] == "alpha" and st["holder"]["minutes"] == 17
    assert st["holder"]["what"] == "timed run" and st["queue"] == []


def test_grant_to_an_unqueued_holder_needs_minutes_and_what(isolated):
    r = slot("grant", "alpha", "--as", "director-canonical")
    assert r.returncode == 2 and "--minutes and --what" in r.stderr


def test_grant_while_held_is_refused(isolated):
    granted("alpha")
    r = slot("grant", "beta", "--minutes", "5", "--what", "x", "--as", "director-canonical")
    assert r.returncode == 1 and "released first" in r.stderr
    assert state(isolated)["holder"]["name"] == "alpha"


# ---- who is asking ---------------------------------------------------------------------------

def test_as_may_not_contradict_the_session_it_runs_in(isolated):
    r = slot("grant", "alpha", "--minutes", "5", "--what", "x", "--as", "director-canonical",
             env=inside(isolated, "alpha"))
    assert r.returncode == 1 and "running inside 'alpha'" in r.stderr
    assert not (isolated / "slot" / "slot.json").exists()


def test_a_session_name_read_from_the_session_needs_no_as(isolated):
    env = inside(isolated, "director-canonical")
    assert slot("grant", "alpha", "--minutes", "5", "--what", "x", env=env).returncode == 0


def test_the_agents_listing_names_the_session_when_the_usage_file_is_missing(isolated):
    listing = json.dumps([{"sessionId": "sid-9", "name": "director-canonical"}])
    env = {"CLAUDE_CODE_SESSION_ID": "sid-9", "FLEET_AGENTS_JSON_CMD": f"echo {listing}"}
    r = slot("grant", "alpha", "--minutes", "5", "--what", "x", env=env)
    assert r.returncode == 0, r.stderr


def test_outside_a_session_as_is_required(isolated):
    r = slot("request", "alpha", "--minutes", "5", "--what", "x")
    assert r.returncode == 1 and "--as" in r.stderr


def test_a_session_requests_only_for_itself(isolated):
    r = slot("request", "beta", "--minutes", "5", "--what", "x", "--as", "alpha")
    assert r.returncode == 1 and "only for itself" in r.stderr
    assert slot("request", "beta", "--minutes", "5", "--what", "x", "--as", "director-canonical").returncode == 0


def test_two_builders_naming_session_suffixes_are_both_queued(isolated):
    env = inside(isolated, "alpha")
    for suffix in ("b1", "b2"):
        r = slot("request", f"alpha.{suffix}", "--minutes", "5", "--what", suffix, env=env)
        assert r.returncode == 0, r.stderr
    q = state(isolated)["queue"]
    assert [e["name"] for e in q] == ["alpha.b1", "alpha.b2"] and all(e["by"] == "alpha" for e in q), q
    assert "alpha.b1" in slot("status").stdout and "alpha.b2" in slot("status").stdout


def test_request_with_no_holder_is_a_usage_error_naming_the_form(isolated):
    r = slot("request", "--minutes", "5", "--what", "x", env=inside(isolated, "alpha"))
    assert r.returncode == 2 and "<session>.<builder>" in r.stderr and "alpha.typo-lint" in r.stderr, r.stderr
    assert not (isolated / "slot" / "slot.json").exists()


def test_a_session_suffix_holder_can_be_released_by_its_session(isolated):
    env = inside(isolated, "alpha")
    assert slot("request", "alpha.b1", "--minutes", "5", "--what", "x", env=env).returncode == 0
    assert slot("release", "alpha.b1", env=inside(isolated, "beta", "sid-2")).returncode == 1
    assert slot("release", "alpha.b1", env=env).returncode == 0
    assert state(isolated)["queue"] == []


def test_an_explicit_holder_still_wins(isolated):
    env = inside(isolated, "alpha")
    assert slot("request", "alpha", "--minutes", "5", "--what", "x", env=env).returncode == 0
    assert slot("request", "alpha", "--minutes", "9", "--what", "y", env=env).stdout.startswith("updated")
    assert [e["name"] for e in state(isolated)["queue"]] == ["alpha"]


# ---- the queue -------------------------------------------------------------------------------

def test_one_queue_entry_per_holder_a_second_request_updates_it_in_place(isolated):
    for who in ("alpha", "beta"):
        assert slot("request", who, "--minutes", "5", "--what", "first", "--as", who).returncode == 0
    r = slot("request", "alpha", "--minutes", "9", "--what", "second", "--as", "alpha")
    assert r.returncode == 0 and r.stdout.startswith("updated")
    q = state(isolated)["queue"]
    assert [e["name"] for e in q] == ["alpha", "beta"]
    assert q[0]["minutes"] == 9 and q[0]["what"] == "second"


def test_the_holder_cannot_queue_again_while_holding(isolated):
    granted("alpha")
    r = slot("request", "alpha", "--minutes", "5", "--what", "x", "--as", "alpha")
    assert r.returncode == 1 and "already holds" in r.stderr


def test_request_needs_minutes_and_what(isolated):
    assert slot("request", "alpha", "--what", "x", "--as", "alpha").returncode == 2
    assert slot("request", "alpha", "--minutes", "0", "--what", "x", "--as", "alpha").returncode == 2
    assert slot("request", "alpha", "--minutes", "five", "--what", "x", "--as", "alpha").returncode == 2


# ---- release ---------------------------------------------------------------------------------

def test_release_by_the_holder_records_how_long_it_ran(isolated):
    granted("alpha")
    r = slot("release", "alpha", "--as", "alpha")
    assert r.returncode == 0, r.stderr
    assert state(isolated)["holder"] is None
    last = history(isolated)[-1]
    assert last["event"] == "release" and last["holder"] == "alpha"
    assert isinstance(last["held_seconds"], int) and last["minutes"] == 20
    assert slot("check", "beta").returncode == 0


def test_release_by_another_session_is_refused_but_an_arbiter_may(isolated):
    granted("alpha")
    r = slot("release", "alpha", "--as", "beta")
    assert r.returncode == 1 and state(isolated)["holder"]["name"] == "alpha"
    assert slot("release", "alpha", "--as", "director-canonical").returncode == 0


def test_release_withdraws_a_queued_request(isolated):
    assert slot("request", "alpha", "--minutes", "5", "--what", "x", "--as", "alpha").returncode == 0
    r = slot("release", "alpha", "--as", "alpha")
    assert r.returncode == 0 and "withdrew" in r.stdout
    assert state(isolated)["queue"] == []


def test_release_of_a_name_neither_holding_nor_queued_is_refused(isolated):
    assert slot("release", "alpha", "--as", "alpha").returncode == 1


# ---- no arbiter: first come, first served ----------------------------------------------------
#
# The default arbiter is the director seat, and a machine has none until its fleet record declares
# one for it. With no arbiter nobody could ever grant, so the slot goes to whoever asks first.

def test_with_no_director_declared_a_request_on_a_free_slot_takes_it(isolated, monkeypatch):
    monkeypatch.setenv("STUB_DECL", "none")
    r = slot("request", "alpha", "--minutes", "5", "--what", "x", "--as", "alpha")
    assert r.returncode == 0, r.stderr
    h = state(isolated)["holder"]
    assert h["name"] == "alpha" and h["granted_by"] == "first-come"
    assert state(isolated)["queue"] == []
    assert "no arbiter" in r.stdout and "holds the slot" in r.stdout
    assert slot("check", "alpha").returncode == 0


def test_with_no_arbiter_a_release_passes_the_slot_to_the_next_in_line(isolated, monkeypatch):
    monkeypatch.setenv("STUB_DECL", "none")
    for who in ("alpha", "beta", "gamma"):
        assert slot("request", who, "--minutes", "5", "--what", who, "--as", who).returncode == 0
    assert state(isolated)["holder"]["name"] == "alpha"
    assert [e["name"] for e in state(isolated)["queue"]] == ["beta", "gamma"]
    r = slot("release", "alpha", "--as", "alpha")
    assert r.returncode == 0, r.stderr
    assert "beta now holds the slot" in r.stdout
    st = state(isolated)
    assert st["holder"]["name"] == "beta" and st["holder"]["what"] == "beta"
    assert [e["name"] for e in st["queue"]] == ["gamma"]
    last = history(isolated)[-1]
    assert (last["event"], last["holder"], last["rule"]) == ("grant", "beta", "first-come")


def test_an_unreadable_fleet_record_means_no_director_and_says_so(isolated, monkeypatch):
    monkeypatch.setenv("STUB_DECL", "unreadable")
    r = slot("request", "alpha", "--minutes", "5", "--what", "x", "--as", "alpha")
    assert r.returncode == 0 and state(isolated)["holder"]["name"] == "alpha"
    assert "unreadable" in slot("status").stdout


def test_a_director_declared_only_for_another_machine_is_no_arbiter_here(isolated, monkeypatch):
    monkeypatch.setenv("STUB_DECL", "elsewhere")
    assert slot("request", "alpha", "--minutes", "5", "--what", "x", "--as", "alpha").returncode == 0
    assert state(isolated)["holder"]["name"] == "alpha"


@pytest.mark.parametrize("machine, queued", [("here", True), ("another-host", False)])
def test_the_real_fleet_decl_run_in_process_decides_the_arbiter(isolated, monkeypatch, machine, queued):
    # No FLEET_DECL_CMD: the tool finds the Python fleet-decl beside it in this source tree and runs
    # it in its own process. A record declaring the director for this machine makes it the arbiter,
    # so a request on a free slot queues; one declaring it for another machine leaves first come.
    monkeypatch.delenv("FLEET_DECL_CMD")
    host = socket.gethostname() if machine == "here" else machine
    rec = isolated / "mani.yaml"
    rec.write_text("projects:\n  sys:\n    path: sys\n    canonical: director-canonical\n"
                   f"    canonicalLaunchDir: sys\n    canonicalMachines:\n      - {host}\n")
    monkeypatch.setenv("FLEET_RECORD", str(rec))
    r = slot("request", "alpha", "--minutes", "5", "--what", "x", "--as", "alpha")
    assert r.returncode == 0, r.stderr
    st = state(isolated)
    if queued:
        assert st["holder"] is None and [e["name"] for e in st["queue"]] == ["alpha"]
    else:
        assert st["holder"]["name"] == "alpha"


def test_the_real_fleet_decl_in_process_keeps_an_unreadable_record_unreadable(isolated, monkeypatch):
    # Its exit 2 must survive the in-process run: read as 1, the status would say no director is
    # declared rather than that the record cannot be read.
    monkeypatch.delenv("FLEET_DECL_CMD")
    monkeypatch.setenv("FLEET_RECORD", str(isolated / "no-such-record.yaml"))
    assert "unreadable" in slot("status").stdout


def test_an_empty_slot_arbiter_key_means_first_come(isolated):
    (isolated / "config").write_text("slot-arbiter =\n")
    assert slot("request", "alpha", "--minutes", "5", "--what", "x", "--as", "alpha").returncode == 0
    assert state(isolated)["holder"]["name"] == "alpha"


def test_with_no_arbiter_grant_is_refused_and_names_the_rule(isolated, monkeypatch):
    monkeypatch.setenv("STUB_DECL", "none")
    r = slot("grant", "alpha", "--minutes", "5", "--what", "x", "--as", "director-canonical")
    assert r.returncode == 1 and "first come" in r.stderr
    assert not (isolated / "slot" / "slot.json").exists()


def test_a_declared_director_is_the_default_arbiter_and_a_request_waits_for_it(isolated):
    r = slot("request", "alpha", "--minutes", "5", "--what", "x", "--as", "alpha")
    assert r.returncode == 0 and state(isolated)["holder"] is None
    assert "director-canonical" in r.stdout
    assert slot("grant", "alpha", "--as", "director-canonical").returncode == 0


def test_an_explicit_arbiter_list_is_used_as_written_whatever_the_record_says(isolated, monkeypatch):
    monkeypatch.setenv("STUB_DECL", "none")
    (isolated / "config").write_text("slot-arbiter = operator\n")
    assert slot("request", "alpha", "--minutes", "5", "--what", "x", "--as", "alpha").returncode == 0
    assert state(isolated)["holder"] is None
    assert slot("release", "alpha", "--as", "alpha").returncode == 0   # withdraws; nothing passes on
    assert state(isolated)["holder"] is None


def test_status_names_who_arbitrates(isolated, monkeypatch):
    assert "arbiter  director-canonical" in slot("status").stdout
    assert json.loads(slot("status", "--json").stdout)["arbiters"] == ["director-canonical"]
    monkeypatch.setenv("STUB_DECL", "none")
    out = slot("status").stdout
    assert "arbiter  none" in out and "first come" in out
    assert json.loads(slot("status", "--json").stdout)["arbiters"] == []


# ---- status ----------------------------------------------------------------------------------

def test_status_shows_holder_queue_recent_and_load(isolated):
    granted("alpha")
    assert slot("release", "alpha", "--as", "alpha").returncode == 0
    granted("beta")
    assert slot("request", "gamma", "--minutes", "7", "--what", "gate", "--as", "gamma").returncode == 0
    out = slot("status").stdout
    assert "held by beta" in out and "1. gamma, 7 min: gate" in out
    assert "recent   alpha" in out and "load" in out
    js = json.loads(slot("status", "--json").stdout)
    assert js["holder"]["name"] == "beta" and js["queue"][0]["name"] == "gamma"
    assert js["recent"][0]["holder"] == "alpha"


def test_an_overdue_slot_is_shown_overdue_and_never_released(isolated):
    granted("alpha", minutes="1")
    st = state(isolated)
    st["holder"]["since"] = int(time.time()) - 600   # ten minutes into a one-minute slot
    (isolated / "slot" / "slot.json").write_text(json.dumps(st))
    out = slot("status").stdout
    assert "OVERDUE by 9 min" in out
    assert slot("check", "beta").returncode == 1
    assert "overdue" in slot("check", "beta").stdout


def test_an_unreadable_state_file_is_exit_2_not_free(isolated):
    (isolated / "slot").mkdir()
    (isolated / "slot" / "slot.json").write_text("{not json")
    r = slot("check", "alpha")
    assert r.returncode == 2 and "not a readable slot state" in r.stderr


# ---- wait ------------------------------------------------------------------------------------
# The waits must be SEEN to hold a run back: a command started under `wait` has not run while the
# slot is held or the load is high, and runs once that changes. A wait that returned at once would
# pass every case that only checks the end state.

def wait_bg(*args, env=None):
    e = dict(os.environ, **(env or {}))
    return subprocess.Popen([sys.executable, str(TOOL), "wait", *args], stdout=subprocess.PIPE,
                            stderr=subprocess.PIPE, text=True, env=e)


def write_whole(path, text):
    """Rewrite a file a running tool re-reads. write_text empties it first, and a poll that lands there
    reads nothing: the load file's reader then ends with exit 1."""
    new = path.with_name(path.name + ".new")
    new.write_text(text)
    os.replace(new, path)


def test_wait_on_a_free_slot_runs_the_command_at_once(isolated):
    r = slot("wait", "--free", "--interval", "0.1", "--", "sh", "-c", "echo ran")
    assert r.returncode == 0 and r.stdout.strip() == "ran", r.stderr


def test_wait_runs_the_command_without_its_own_interpreter_first_on_path(isolated):
    """`uv run --script` puts the tool's own environment's bin first on PATH; the command must not
    inherit it. Measured 2026-11-10: a publish run under `fleet-slot wait` resolved python3 to
    fleet-slot's uv environment, and overlay-doctor's report then named a path in the home
    directory, failing publish-check."""
    own = os.path.dirname(sys.executable)
    env = {"PATH": own + os.pathsep + os.environ["PATH"], "VIRTUAL_ENV": sys.prefix}
    r = slot("wait", "--free", "--interval", "0.1", "--", "sh", "-c", 'echo "$PATH"; echo "venv=${VIRTUAL_ENV:-}"',
             env=env)
    assert r.returncode == 0, r.stderr
    path_line, venv_line = r.stdout.strip().splitlines()
    dirs = [os.path.realpath(d) for d in path_line.split(os.pathsep) if d]
    assert os.path.realpath(own) not in dirs
    assert venv_line == "venv="
    assert "/usr/bin" in dirs or "/bin" in dirs  # the rest of PATH survives


def test_wait_returns_the_commands_status(isolated):
    r = slot("wait", "--free", "--interval", "0.1", "--", "sh", "-c", "exit 7")
    assert r.returncode == 7


def test_wait_holds_while_another_session_has_the_slot_then_runs_when_released(isolated):
    granted("alpha")
    mark = isolated / "ran"
    p = wait_bg("--free", "--interval", "0.1", "--", "sh", "-c", f"touch {mark}")
    time.sleep(1.5)
    assert p.poll() is None and not mark.exists(), "the command ran while another session held the slot"
    assert slot("release", "alpha", "--as", "alpha").returncode == 0
    assert p.wait(timeout=WAIT_BOUND) == 0 and mark.exists()


def test_wait_holds_while_the_load_is_high_then_runs_when_it_falls(isolated):
    lf = isolated / "load"
    lf.write_text("9.5 9 9\n")
    mark = isolated / "ran"
    p = wait_bg("--free", "--load", "8", "--interval", "0.1", "--", "sh", "-c", f"touch {mark}",
                env={"FLEET_SLOT_LOAD": str(lf)})
    time.sleep(1.5)
    assert p.poll() is None and not mark.exists(), "the command ran at a load above the limit"
    write_whole(lf, "3.0 5 6\n")
    assert p.wait(timeout=WAIT_BOUND) == 0 and mark.exists()


def test_wait_steady_needs_the_conditions_to_hold_for_that_long(isolated):
    lf = isolated / "load"
    lf.write_text("1.0\n")
    t0 = time.monotonic()
    r = slot("wait", "--free", "--load", "8", "--steady", "1.5", "--interval", "0.1",
             env={"FLEET_SLOT_LOAD": str(lf)})
    assert r.returncode == 0 and time.monotonic() - t0 >= 1.5


def test_wait_times_out_with_exit_3_naming_the_holder(isolated):
    granted("alpha")
    r = slot("wait", "--free", "--timeout", "0.5", "--interval", "0.1", "--", "sh", "-c", "echo ran")
    assert r.returncode == 3 and "held by alpha" in r.stderr and "ran" not in r.stdout


def test_wait_without_free_accepts_the_callers_own_slot(isolated):
    granted("alpha")
    r = slot("wait", "--as", "alpha", "--timeout", "2", "--interval", "0.1", "--", "sh", "-c", "echo ran")
    assert r.returncode == 0 and r.stdout.strip() == "ran", r.stderr
    r = slot("wait", "--free", "--as", "alpha", "--timeout", "0.5", "--interval", "0.1")
    assert r.returncode == 3


def test_wait_usage_errors(isolated):
    assert slot("wait", "--load", "x").returncode == 2
    assert slot("wait", "--timeout", "-1").returncode == 2
    assert slot("wait", "--").returncode == 2
    assert slot("wait", "extra").returncode == 2


def test_the_help_of_request_says_it_is_for_timing_alone(isolated):
    r = slot("--help")
    flat = " ".join(r.stdout.split())
    assert r.returncode == 0, r.stderr
    assert ("Only for a timing measurement. Checks, tests, builds and browser runs take no slot."
            in flat), flat[:400]


def test_unknown_command_and_option_are_usage_errors(isolated):
    assert slot("frob").returncode == 2
    assert slot("status", "--frob").returncode == 2
    assert slot().returncode == 2


# ---- the load at grant time ------------------------------------------------------------------
# A grant onto a loaded machine is reported, never refused: the record is what makes it visible.

def holder_load(tmp_path):
    return state(tmp_path)["holder"]["grant_load"]


def test_a_grant_on_a_quiet_machine_records_pressure_and_is_not_under_load(isolated):
    pressure(isolated, cpu=12.3, mem=0.4)
    r = slot("request", "alpha", "--minutes", "5", "--what", "x", "--as", "alpha")
    g = slot("grant", "alpha", "--as", "director-canonical")
    assert g.returncode == 0 and g.stderr == ""
    gl = holder_load(isolated)
    assert gl["measure"] == "pressure" and gl["under_load"] is False
    assert gl["cpu_some_avg10"] == 12.3 and gl["mem_full_avg10"] == 0.4
    assert "load1" in gl and "cpus" in gl
    assert history(isolated)[-1]["grant_load"] == gl
    out = slot("status").stdout
    assert "UNDER-LOAD" not in out


def test_a_grant_under_cpu_pressure_warns_and_still_grants(isolated):
    pressure(isolated, cpu=63.0, mem=2.0)
    slot("request", "alpha", "--minutes", "5", "--what", "x", "--as", "alpha")
    g = slot("grant", "alpha", "--as", "director-canonical")
    assert g.returncode == 0
    assert "under load" in g.stderr and "63" in g.stderr
    assert holder_load(isolated)["under_load"] is True
    out = slot("status").stdout
    assert "GRANTED-UNDER-LOAD (cpu some 63%, mem full 2% at grant)" in out


def test_a_grant_under_memory_pressure_is_under_load(isolated):
    pressure(isolated, cpu=1.0, mem=11.0)
    slot("request", "alpha", "--minutes", "5", "--what", "x", "--as", "alpha")
    g = slot("grant", "alpha", "--as", "director-canonical")
    assert g.returncode == 0 and "under load" in g.stderr
    assert holder_load(isolated)["under_load"] is True


def test_the_thresholds_come_from_the_config(isolated):
    (isolated / "config").write_text("slot-grant-cpu-some-pct = 5\nslot-grant-mem-full-pct = 90\n")
    pressure(isolated, cpu=6.0, mem=11.0)
    slot("request", "alpha", "--minutes", "5", "--what", "x", "--as", "alpha")
    assert slot("grant", "alpha", "--as", "director-canonical").returncode == 0
    assert holder_load(isolated)["under_load"] is True
    assert slot("release", "alpha", "--as", "alpha").returncode == 0
    pressure(isolated, cpu=4.0, mem=11.0)
    slot("request", "alpha", "--minutes", "5", "--what", "x", "--as", "alpha")
    slot("grant", "alpha", "--as", "director-canonical")
    assert holder_load(isolated)["under_load"] is False


def test_a_grant_exactly_at_a_threshold_is_not_under_load(isolated):
    pressure(isolated, cpu=50.0, mem=10.0)
    slot("request", "alpha", "--minutes", "5", "--what", "x", "--as", "alpha")
    slot("grant", "alpha", "--as", "director-canonical")
    assert holder_load(isolated)["under_load"] is False


def test_without_pressure_files_the_load_average_stands_in(isolated):
    lf = isolated / "load"
    env = {"FLEET_SLOT_PRESSURE_DIR": str(isolated / "nowhere"), "FLEET_SLOT_LOAD": str(lf),
           "FLEET_SLOT_CPUS": "8"}
    lf.write_text("9.50 1 1\n")
    slot("request", "alpha", "--minutes", "5", "--what", "x", "--as", "alpha")
    g = slot("grant", "alpha", "--as", "director-canonical", env=env)
    assert g.returncode == 0 and "under load" in g.stderr
    gl = holder_load(isolated)
    assert gl["measure"] == "load" and gl["under_load"] is True
    assert gl["load1"] == 9.5 and gl["cpus"] == 8 and "cpu_some_avg10" not in gl
    assert "GRANTED-UNDER-LOAD (load 9.50 on 8 CPUs at grant)" in slot("status").stdout
    slot("release", "alpha", "--as", "alpha")
    lf.write_text("7.99 1 1\n")
    slot("request", "alpha", "--minutes", "5", "--what", "x", "--as", "alpha")
    slot("grant", "alpha", "--as", "director-canonical", env=env)
    assert holder_load(isolated)["under_load"] is False


def test_unreadable_pressure_and_load_record_none_and_never_break_the_grant(isolated):
    lf = isolated / "load"
    lf.write_text("garbage")
    env = {"FLEET_SLOT_PRESSURE_DIR": str(isolated / "nowhere"), "FLEET_SLOT_LOAD": str(lf)}
    slot("request", "alpha", "--minutes", "5", "--what", "x", "--as", "alpha")
    g = slot("grant", "alpha", "--as", "director-canonical", env=env)
    assert g.returncode == 0 and g.stderr == ""
    gl = holder_load(isolated)
    assert gl["measure"] == "none" and gl["under_load"] is None
    assert "UNDER-LOAD" not in slot("status").stdout


def test_a_garbled_pressure_file_falls_back_rather_than_crashing(isolated):
    (isolated / "pressure" / "cpu").write_text("nonsense\n")
    slot("request", "alpha", "--minutes", "5", "--what", "x", "--as", "alpha")
    assert slot("grant", "alpha", "--as", "director-canonical").returncode == 0
    assert holder_load(isolated)["measure"] in ("load", "none")


def test_the_first_come_path_records_the_load_too(isolated, monkeypatch):
    monkeypatch.setenv("STUB_DECL", "none")
    pressure(isolated, cpu=80.0, mem=0.0)
    r = slot("request", "alpha", "--minutes", "5", "--what", "x", "--as", "alpha")
    assert r.returncode == 0 and "under load" in r.stderr
    assert holder_load(isolated)["under_load"] is True
    assert history(isolated)[-1]["rule"] == "first-come"
    assert history(isolated)[-1]["grant_load"]["under_load"] is True
    # and the slot passed on by a release
    slot("request", "beta", "--minutes", "5", "--what", "y", "--as", "beta")
    pressure(isolated, cpu=0.0, mem=0.0)
    slot("release", "alpha", "--as", "alpha")
    assert holder_load(isolated)["under_load"] is False


def test_recent_lines_and_json_carry_the_grant_load(isolated):
    pressure(isolated, cpu=70.0, mem=3.0)
    granted("alpha")
    slot("release", "alpha", "--as", "alpha")
    pressure(isolated, cpu=1.0, mem=0.0)
    granted("beta")
    slot("release", "beta", "--as", "beta")
    out = slot("status").stdout
    recent = [l for l in out.splitlines() if "alpha" in l and "-" in l]
    assert any("GRANTED-UNDER-LOAD (cpu some 70%, mem full 3% at grant)" in l for l in recent), out
    assert not any("UNDER-LOAD" in l for l in out.splitlines() if "beta" in l)
    js = json.loads(slot("status", "--json").stdout)
    by = {e["holder"]: e for e in js["recent"]}
    assert by["alpha"]["grant_load"]["under_load"] is True
    assert by["beta"]["grant_load"]["under_load"] is False
    granted("gamma")
    assert json.loads(slot("status", "--json").stdout)["holder"]["grant_load"]["under_load"] is False


def test_records_from_before_grant_load_existed_still_render(isolated):
    d = isolated / "slot"
    d.mkdir()
    now = int(time.time())
    (d / "slot.json").write_text(json.dumps({"holder": {"name": "old", "since": now, "minutes": 5,
                                                         "what": "w", "granted_by": "x"}, "queue": []}))
    (d / "history.jsonl").write_text(json.dumps({"event": "release", "holder": "older", "since": now - 60,
                                                 "minutes": 5, "what": "w", "held_seconds": 30}) + "\n")
    r = slot("status")
    assert r.returncode == 0 and "held by old" in r.stdout and "older" in r.stdout
    assert "UNDER-LOAD" not in r.stdout
    js = json.loads(slot("status", "--json").stdout)
    assert "grant_load" not in js["holder"]


# ---- share: the shared side, heavy work claiming cores from a machine budget ------------------

def share_bg(*args, env=None):
    e = dict(os.environ, **(env or {}))
    return subprocess.Popen([sys.executable, str(TOOL), "share", *args], stdout=subprocess.PIPE,
                            stderr=subprocess.PIPE, text=True, env=e)


def budget(tmp_path, total=4, quiet=2, mode="enforce", quiet_limit=None, extra="", cpus=4):
    """A 4-CPU machine with a budget of 4 cores and a quiet budget of 2, from the config file.
    Enforcing unless `mode` says otherwise (None leaves the key out, so the default applies); the
    quiet limit is off unless `quiet_limit` says so."""
    lines = [f"share-budget = {total}", f"share-quiet-budget = {quiet}"]
    if mode:
        lines.append(f"share-mode = {mode}")
    if quiet_limit:
        lines.append(f"share-quiet-limit = {quiet_limit}")
    (tmp_path / "config").write_text("\n".join(lines) + "\n" + extra)
    return {"FLEET_SLOT_CPUS": str(cpus)}


def hold_until(flag):
    """A command that runs until `flag` exists (30 s at most), and marks that it started."""
    return ["sh", "-c", f'touch "{flag}.started"; i=0; '
                        f'while [ ! -e "{flag}" ] && [ $i -lt 600 ]; do sleep 0.05; i=$((i+1)); done']


def started(flag, timeout=WAIT_BOUND):
    end = time.monotonic() + timeout
    while time.monotonic() < end:
        if Path(f"{flag}.started").exists():
            return True
        time.sleep(0.05)
    return False


def shares(tmp_path):
    return [e for e in history(tmp_path) if e.get("event", "").startswith("share-")]


def test_share_on_an_idle_machine_runs_at_once_and_returns_the_status(isolated):
    env = budget(isolated)
    r = slot("share", "--cores", "1", "--as", "alpha", "--", "sh", "-c", "echo ran; exit 5", env=env)
    assert r.returncode == 5 and r.stdout.strip() == "ran", r.stderr
    ends = [e for e in shares(isolated) if e["event"] == "share-end"]
    assert len(ends) == 1 and ends[0]["cores"] == 1 and ends[0]["rc"] == 5
    assert isinstance(ends[0]["mean_cores"], float) and "measured_cores" not in ends[0]
    assert list((isolated / "slot" / "shares").iterdir()) == [], "the claim outlived its run"


def test_share_waits_while_the_claims_would_pass_the_budget_then_runs(isolated):
    env = budget(isolated)
    flag = isolated / "a-done"
    a = share_bg("--cores", "3", "--as", "alpha", "--interval", "0.1", "--", *hold_until(flag), env=env)
    assert started(flag)
    mark = isolated / "b-ran"
    b = share_bg("--cores", "2", "--as", "beta", "--interval", "0.1", "--", "touch", str(mark), env=env)
    time.sleep(1.0)
    assert b.poll() is None and not mark.exists(), "3 + 2 cores ran on a budget of 4"
    flag.touch()
    assert a.wait(timeout=WAIT_BOUND) == 0
    assert b.wait(timeout=WAIT_BOUND) == 0 and mark.exists()


def test_share_admits_side_by_side_what_fits(isolated):
    env = budget(isolated)
    flag = isolated / "a-done"
    a = share_bg("--cores", "2", "--as", "alpha", "--interval", "0.1", "--", *hold_until(flag), env=env)
    assert started(flag)
    r = slot("share", "--cores", "2", "--as", "beta", "--timeout", "5", "--interval", "0.1", "--",
             "echo", "beside", env=env)
    assert r.returncode == 0 and r.stdout.strip() == "beside", r.stderr
    flag.touch()
    assert a.wait(timeout=WAIT_BOUND) == 0


def test_share_is_first_come_a_later_small_claim_does_not_pass_a_waiting_one(isolated):
    env = budget(isolated)
    flag = isolated / "a-done"
    a = share_bg("--cores", "3", "--as", "alpha", "--interval", "0.1", "--", *hold_until(flag), env=env)
    assert started(flag)
    b = share_bg("--cores", "2", "--as", "beta", "--interval", "0.1", "--", "true", env=env)
    time.sleep(0.5)
    mark = isolated / "c-ran"
    c = share_bg("--cores", "1", "--as", "gamma", "--interval", "0.1", "--", "touch", str(mark), env=env)
    time.sleep(1.0)
    assert c.poll() is None and not mark.exists(), "a later claim passed one waiting ahead of it"
    flag.touch()
    for p in (a, b, c):
        assert p.wait(timeout=WAIT_BOUND) == 0
    assert mark.exists()


def test_a_quiet_share_waits_for_the_quiet_budget_and_holds_others_to_it(isolated):
    env = budget(isolated, quiet_limit="on")  # total 4, quiet 2
    flag = isolated / "a-done"
    a = share_bg("--cores", "2", "--as", "alpha", "--interval", "0.1", "--", *hold_until(flag), env=env)
    assert started(flag)
    qflag = isolated / "q-done"
    q = share_bg("--cores", "1", "--quiet", "--as", "quiet", "--interval", "0.1", "--", *hold_until(qflag), env=env)
    time.sleep(1.0)
    assert q.poll() is None and not Path(f"{qflag}.started").exists(), \
        "a quiet run started at 3 of a quiet budget of 2"
    flag.touch()
    assert a.wait(timeout=WAIT_BOUND) == 0
    assert started(qflag)
    mark = isolated / "d-ran"
    d = share_bg("--cores", "2", "--as", "delta", "--interval", "0.1", "--", "touch", str(mark), env=env)
    time.sleep(1.0)
    assert d.poll() is None and not mark.exists(), "a run pushed a quiet run's machine past the quiet budget"
    qflag.touch()
    assert q.wait(timeout=WAIT_BOUND) == 0
    assert d.wait(timeout=WAIT_BOUND) == 0 and mark.exists()


def test_a_killed_claimant_frees_its_cores(isolated):
    env = budget(isolated)
    flag = isolated / "never"
    a = share_bg("--cores", "4", "--as", "alpha", "--interval", "0.1", "--", *hold_until(flag), env=env)
    assert started(flag)
    a.kill()
    a.wait(timeout=WAIT_BOUND)
    r = slot("share", "--cores", "4", "--as", "beta", "--timeout", "5", "--interval", "0.1", "--",
             "echo", "after", env=env)
    assert r.returncode == 0 and r.stdout.strip() == "after", r.stderr
    flag.touch()


def test_a_nested_share_runs_inside_its_parents_claim(isolated):
    env = budget(isolated)
    inner = f'"{sys.executable}" "{TOOL}" share --cores 4 --as alpha --timeout 3 -- echo inner'
    r = slot("share", "--cores", "4", "--as", "alpha", "--timeout", "5", "--", "sh", "-c", inner, env=env)
    assert r.returncode == 0 and r.stdout.strip() == "inner", r.stderr


def test_share_waits_while_another_session_holds_the_timing_slot(isolated):
    env = budget(isolated)
    granted("alpha")
    r = slot("share", "--cores", "1", "--as", "beta", "--timeout", "0.5", "--interval", "0.1", "--",
             "echo", "ran", env=env)
    assert r.returncode == 3 and "held by alpha" in r.stderr and "ran" not in r.stdout


def test_share_times_out_with_exit_3_naming_the_claims(isolated):
    env = budget(isolated)
    flag = isolated / "a-done"
    a = share_bg("--cores", "4", "--as", "alpha", "--job", "big-gate", "--interval", "0.1", "--",
                 *hold_until(flag), env=env)
    assert started(flag)
    r = slot("share", "--cores", "1", "--as", "beta", "--timeout", "0.5", "--interval", "0.1", "--",
             "echo", "ran", env=env)
    assert r.returncode == 3 and "alpha" in r.stderr and "big-gate" in r.stderr
    flag.touch()
    assert a.wait(timeout=WAIT_BOUND) == 0


def test_a_claim_larger_than_the_budget_is_clamped_and_says_so(isolated):
    env = budget(isolated)
    r = slot("share", "--cores", "40", "--as", "alpha", "--timeout", "5", "--", "true", env=env)
    assert r.returncode == 0 and "40" in r.stderr and "4" in r.stderr
    assert [e for e in shares(isolated) if e["event"] == "share-end"][0]["cores"] == 4


def test_status_lists_the_running_and_waiting_shares(isolated):
    env = budget(isolated)
    flag = isolated / "a-done"
    a = share_bg("--cores", "3", "--as", "alpha", "--job", "gate-a", "--interval", "0.1", "--",
                 *hold_until(flag), env=env)
    assert started(flag)
    b = share_bg("--cores", "2", "--as", "beta", "--job", "gate-b", "--interval", "0.1", "--", "true", env=env)
    time.sleep(0.5)
    r = slot("status", env=env)
    assert r.returncode == 0
    assert "3 of 4 cores" in r.stdout and "gate-a" in r.stdout and "waiting" in r.stdout and "gate-b" in r.stdout
    flag.touch()
    assert a.wait(timeout=WAIT_BOUND) == 0 and b.wait(timeout=WAIT_BOUND) == 0


# ---- share, the admission record's gaps the prototype left (mode, peaks, job key, quiet, tasks) -----

def wait_for(pred, timeout=WAIT_BOUND):
    end = time.monotonic() + timeout
    while time.monotonic() < end:
        if pred():
            return True
        time.sleep(0.05)
    return False


def claim_files(tmp_path):
    return sorted((tmp_path / "slot" / "shares").glob("*.json"))


def starts(tmp_path):
    return [e for e in shares(tmp_path) if e["event"] == "share-start"]


def ends(tmp_path):
    return [e for e in shares(tmp_path) if e["event"] == "share-end"]


def seed(tmp_path, *events):
    d = tmp_path / "slot"
    d.mkdir(exist_ok=True)
    with open(d / "history.jsonl", "a") as fh:
        for e in events:
            fh.write(json.dumps(e) + "\n")


def ended(job, ticket, pid=77, ago=300):
    t = int(time.time())
    return {"event": "share-end", "job": job, "ticket": ticket, "session_pid": pid, "since": t - ago - 100,
            "end": t - ago, "t": t - ago, "cores": 2, "rc": 0}


def peak_event(job, ticket, peak):
    return {"event": "share-peak", "job": job, "ticket": ticket, "peak_cores": peak, "samples": 9}


SNAPSHOT_STUB = """#!/bin/sh
echo "$@" >> "$STUB_LOG"
[ -n "$STUB_SLEEP" ] && sleep "$STUB_SLEEP"
[ -n "$STUB_FAIL" ] && { echo 'boom' >&2; exit 1; }
if [ -n "$STUB_PEAK" ]; then echo "$STUB_PEAK"; else echo '{"peak_cores": 5.2, "samples": 9}'; fi
"""


def snapshot_stub(tmp_path, peak=None, fail=False):
    stub = tmp_path / "machine-snapshot-stub"
    stub.write_text(SNAPSHOT_STUB)
    stub.chmod(0o755)
    env = {"FLEET_SLOT_SNAPSHOT_CMD": str(stub), "STUB_LOG": str(tmp_path / "snapshot.log")}
    if peak is not None:
        env["STUB_PEAK"] = json.dumps(peak)
    if fail:
        env["STUB_FAIL"] = "1"
    return env


def snapshot_calls(tmp_path):
    p = tmp_path / "snapshot.log"
    return p.read_text().splitlines() if p.exists() else []


def sessions(tmp_path, sid="sid-pp", pid=4242):
    """~/.claude/sessions as Claude Code writes it: one file per live session, by host pid."""
    d = tmp_path / "claude-sessions"
    d.mkdir(exist_ok=True)
    (d / f"{pid}.json").write_text(json.dumps({"pid": pid, "sessionId": sid, "cwd": "/x"}))
    (d / "999.json").write_text(json.dumps({"pid": 999, "sessionId": "another-session"}))
    return {"FLEET_SLOT_CLAUDE_SESSIONS": str(d), "CLAUDE_CODE_SESSION_ID": sid}


GIT = ["git", "-c", "user.email=t@example.org", "-c", "user.name=t", "-c", "commit.gpgsign=false",
       "-c", "core.hooksPath=/dev/null"]


def make_repo(tmp_path, name="proj"):
    r = tmp_path / name
    r.mkdir()
    r = r.resolve()
    subprocess.run([*GIT, "init", "-q"], cwd=r, check=True, capture_output=True)
    subprocess.run([*GIT, "commit", "-q", "--allow-empty", "-m", "x"], cwd=r, check=True, capture_output=True)
    return r


# -- gap 1: share-mode -------------------------------------------------------------------------

def test_an_unknown_share_mode_is_a_usage_error(isolated):
    env = budget(isolated, mode="sometimes")
    r = slot("share", "--as", "alpha", "--", "echo", "ran", env=env)
    assert r.returncode == 2 and "share-mode" in r.stderr and "ran" not in r.stdout
    for ok_mode in ("record", "enforce"):
        env = budget(isolated, mode=ok_mode)
        assert slot("share", "--cores", "1", "--as", "alpha", "--", "true", env=env).returncode == 0


# -- gap 2: record-only mode -------------------------------------------------------------------

def test_record_mode_admits_at_once_through_the_timing_slot_and_records_the_wait_it_would_impose(isolated):
    env = budget(isolated, mode="record")
    granted("alpha")
    r = slot("share", "--cores", "1", "--as", "beta", "--timeout", "5", "--interval", "0.1", "--",
             "echo", "ran", env=env)
    assert r.returncode == 0 and r.stdout.strip() == "ran", r.stderr
    (e,) = starts(isolated)
    assert e["mode"] == "record" and e["would_wait"] is True and "held by alpha" in e["would_wait_why"]


def test_record_mode_records_the_wait_the_claims_would_impose_and_none_on_an_idle_machine(isolated):
    env = budget(isolated, mode=None)   # no share-mode key: record is the default
    idle = slot("share", "--cores", "1", "--as", "alpha", "--job", "idle", "--", "true", env=env)
    assert idle.returncode == 0
    flag = isolated / "a-done"
    a = share_bg("--cores", "3", "--as", "alpha", "--job", "big", "--interval", "0.1", "--",
                 *hold_until(flag), env=env)
    assert started(flag)
    r = slot("share", "--cores", "2", "--as", "beta", "--job", "over", "--timeout", "5", "--", "true", env=env)
    assert r.returncode == 0, r.stderr
    flag.touch()
    assert a.wait(timeout=WAIT_BOUND) == 0
    by_job = {e["job"]: e for e in starts(isolated)}
    assert by_job["idle"]["would_wait"] is False and by_job["idle"]["would_wait_why"] == ""
    assert by_job["over"]["mode"] == "record" and by_job["over"]["would_wait"] is True
    assert "3 of 4" in by_job["over"]["would_wait_why"]


def test_enforce_mode_records_its_mode_on_share_start(isolated):
    env = budget(isolated, mode="enforce")
    assert slot("share", "--cores", "1", "--as", "alpha", "--", "true", env=env).returncode == 0
    (e,) = starts(isolated)
    assert e["mode"] == "enforce"


# -- gap 3: peak sizing ------------------------------------------------------------------------

def test_a_job_never_measured_claims_a_quarter_of_the_cpus_rounded_up(isolated):
    env = budget(isolated, total=40, quiet=20, cpus=10)
    assert slot("share", "--as", "alpha", "--job", "fresh", "--", "true", env=env).returncode == 0
    assert ends(isolated)[0]["cores"] == 3   # ceil(10 / 4)


def test_share_records_the_sessions_pid_the_admission_epoch_and_the_ticket(isolated):
    env = {**budget(isolated), **sessions(isolated)}
    flag = isolated / "a-done"
    a = share_bg("--cores", "1", "--as", "alpha", "--interval", "0.1", "--", *hold_until(flag), env=env)
    assert started(flag)
    (claim,) = claim_files(isolated)
    assert json.loads(claim.read_text())["session_pid"] == 4242
    flag.touch()
    assert a.wait(timeout=WAIT_BOUND) == 0
    (s,), (e,) = starts(isolated), ends(isolated)
    assert s["session_pid"] == 4242 and e["session_pid"] == 4242
    assert e["ticket"] == s["ticket"] == claim.stem
    assert e["since"] == s["t"] and e["end"] >= e["since"]
    assert isinstance(e["mean_cores"], float) and "measured_cores" not in e


def test_a_session_with_no_match_or_no_session_id_has_a_null_pid(isolated):
    env = {**budget(isolated), **sessions(isolated)}
    env["CLAUDE_CODE_SESSION_ID"] = "not-in-the-directory"
    assert slot("share", "--cores", "1", "--as", "alpha", "--", "true", env=env).returncode == 0
    assert ends(isolated)[0]["session_pid"] is None
    # no session id at all: the variable is removed from the child's environment
    e = {k: v for k, v in dict(os.environ, **env).items() if k != "CLAUDE_CODE_SESSION_ID"}
    r = subprocess.run([sys.executable, str(TOOL), "share", "--cores", "1", "--as", "beta", "--", "true"],
                       capture_output=True, text=True, env=e)
    assert r.returncode == 0 and ends(isolated)[-1]["session_pid"] is None


def test_a_claim_is_the_largest_of_the_last_five_peaks_rounded_up(isolated):
    env = {**budget(isolated, total=40, quiet=20), **snapshot_stub(isolated)}
    seed(isolated, *[peak_event("j", f"t{i}", p) for i, p in enumerate([20.0, 1.0, 7.3, 2.1, 3.0, 1.5])])
    assert slot("share", "--as", "alpha", "--job", "j", "--", "true", env=env).returncode == 0
    assert ends(isolated)[-1]["cores"] == 8   # the oldest peak (20) is out; ceil(7.3)
    assert slot("share", "--as", "alpha", "--job", "other", "--", "true", env=env).returncode == 0
    assert ends(isolated)[-1]["cores"] == 1   # a job's peaks are its own: ceil(4/4)


def peak_events(tmp_path):
    return [e for e in history(tmp_path) if e.get("event") == "share-peak"]


def test_a_finished_run_gets_its_peak_from_machine_snapshot_once_30_seconds_have_passed(isolated):
    env = {**budget(isolated, total=40, quiet=20), **snapshot_stub(isolated)}
    old, fresh = ended("j", "t-old", pid=77, ago=300), ended("j", "t-fresh", pid=78, ago=5)
    nopid = ended("j", "t-nopid", pid=None, ago=300)
    seed(isolated, old, fresh, nopid)
    assert slot("share", "--as", "alpha", "--job", "j", "--", "true", env=env).returncode == 0
    assert wait_for(lambda: peak_events(isolated))
    (call,) = snapshot_calls(isolated)
    assert call.startswith("peak ") and "--session-pid 77" in call
    assert f"--from {old['since']}" in call and f"--to {old['end']}" in call
    assert [(e["ticket"], e["job"], e["peak_cores"], e["samples"]) for e in peak_events(isolated)] \
        == [("t-old", "j", 5.2, 9)]
    assert ends(isolated)[-1]["cores"] == 1   # the peak arrives after the admission: one run later
    assert slot("share", "--as", "alpha", "--job", "j", "--", "true", env=env).returncode == 0
    assert ends(isolated)[-1]["cores"] == 6
    time.sleep(1.0)
    assert len(snapshot_calls(isolated)) == 1, "a ticket that has a peak was measured again"


def test_a_run_whose_peak_cannot_be_read_records_why_and_does_not_count(isolated):
    cpus4 = budget(isolated, total=40, quiet=20)
    cases = [("missing", {"FLEET_SLOT_SNAPSHOT_CMD": str(isolated / "no-such-tool")}),
             ("failing", snapshot_stub(isolated, fail=True)),
             ("empty", snapshot_stub(isolated, peak={"peak_cores": None, "samples": 0}))]
    for n, (job, env) in enumerate(cases, 1):
        seed(isolated, ended(job, f"t{n}"))
        assert slot("share", "--as", "alpha", "--job", job, "--", "true", env={**cpus4, **env}).returncode == 0
        assert wait_for(lambda: len(peak_events(isolated)) == n)
    peaks = {e["job"]: e for e in peak_events(isolated)}
    assert set(peaks) == {"missing", "failing", "empty"}
    for e in peaks.values():
        assert e["peak_cores"] is None and e["reason"]
    calls = len(snapshot_calls(isolated))
    env = {**cpus4, **snapshot_stub(isolated)}
    assert slot("share", "--as", "alpha", "--job", "missing", "--", "true", env=env).returncode == 0
    time.sleep(1.0)
    assert len(snapshot_calls(isolated)) == calls, "a peak that was tried was tried again"
    assert [e["cores"] for e in ends(isolated) if e.get("who") == "alpha"] == [1, 1, 1, 1]   # none measured: ceil(4/4)


def test_each_claim_reads_at_most_ten_missing_peaks_of_every_job_newest_first(isolated):
    env = {**budget(isolated, total=40, quiet=20), **snapshot_stub(isolated)}
    seed(isolated, *[ended(f"job{n % 3}", f"t{n:02d}", ago=1000 - n) for n in range(12)])
    assert slot("share", "--as", "alpha", "--job", "other", "--", "true", env=env).returncode == 0
    assert wait_for(lambda: len(peak_events(isolated)) == 10)
    time.sleep(1.0)
    assert [e["ticket"] for e in peak_events(isolated)] == [f"t{n:02d}" for n in range(11, 1, -1)]
    assert slot("share", "--as", "alpha", "--job", "other", "--", "true", env=env).returncode == 0
    # the two left, and the first claim's own run is not 30 seconds old
    assert wait_for(lambda: len(peak_events(isolated)) == 12)
    assert [e["ticket"] for e in peak_events(isolated)][10:] == ["t01", "t00"]


def test_two_claims_at_once_measure_each_run_once(isolated):
    env = {**budget(isolated, total=40, quiet=20), **snapshot_stub(isolated), "STUB_SLEEP": "0.5"}
    seed(isolated, *[ended("j", f"t{n}") for n in range(4)])
    a = share_bg("--as", "alpha", "--job", "x", "--", "true", env=env)
    b = share_bg("--as", "beta", "--job", "y", "--", "true", env=env)
    assert a.wait(timeout=WAIT_BOUND) == 0 and b.wait(timeout=WAIT_BOUND) == 0
    assert wait_for(lambda: len(peak_events(isolated)) == 4)
    time.sleep(1.5)
    assert sorted(e["ticket"] for e in peak_events(isolated)) == ["t0", "t1", "t2", "t3"]
    assert len(snapshot_calls(isolated)) == 4, "a run was measured twice"


def test_a_run_may_declare_more_than_its_peak_never_less(isolated):
    env = {**budget(isolated, total=40, quiet=20), **snapshot_stub(isolated)}
    seed(isolated, peak_event("j", "t1", 5.5))
    r = slot("share", "--cores", "2", "--as", "alpha", "--job", "j", "--", "true", env=env)
    assert r.returncode == 0 and ends(isolated)[-1]["cores"] == 6
    assert "2" in r.stderr and "6" in r.stderr
    r = slot("share", "--cores", "9", "--as", "alpha", "--job", "j", "--", "true", env=env)
    assert r.returncode == 0 and ends(isolated)[-1]["cores"] == 9 and r.stderr == ""
    r = slot("share", "--cores", "99", "--as", "alpha", "--job", "j", "--", "true", env=env)
    assert ends(isolated)[-1]["cores"] == 40   # above the budget: cut to it, as before


# -- gap 4: the job key ------------------------------------------------------------------------

PRINT_JOB_CASES = [
    (["nx", "run-many", "-t", "test", "build", "--parallel=3", "--verbose", "-p", "b", "a"],
     "nx run-many -t build,test -p a,b"),
    (["npx", "nx", "affected", "--targets=test,lint", "--exclude", "z,y", "--base=main"],
     "nx affected -t lint,test --exclude y,z"),
    (["pnpm", "exec", "nx", "build", "myapp", "--configuration", "ci"], "nx run -t build -p myapp"),
    (["yarn", "nx", "run", "myapp:build:ci"], "nx run -t build -p myapp"),
    (["/usr/local/bin/nx", "run-many", "--target", "b", "--projects", "x"], "nx run-many -t b -p x"),
    (["npm", "exec", "nx", "--", "run-many", "-t", "a"], "nx run-many -t a"),
    (["pnpm", "nx", "run-many", "-t", "a", "b", "--exclude=q", "--skip-nx-cache"], "nx run-many -t a,b --exclude q"),
    (["pytest", "-q", "tests/x"], "pytest -q tests/x"),
    (["pnpm", "test"], "pnpm test"),
]


@pytest.mark.parametrize("argv,command", PRINT_JOB_CASES)
def test_the_default_job_is_the_repository_and_the_normalized_command(isolated, argv, command):
    repo = make_repo(isolated)
    r = slot("share", "--print-job", "--", *argv, env={"HOME": str(isolated)}, cwd=repo)
    assert r.returncode == 0 and r.stdout.strip() == f"~/proj: {command}", r.stderr


def test_every_worktree_and_subdirectory_of_a_repository_shares_a_job_key(isolated):
    repo = make_repo(isolated)
    wt = isolated / "proj-wt"
    subprocess.run([*GIT, "worktree", "add", "-q", str(wt), "-b", "side"], cwd=repo, check=True,
                   capture_output=True)
    (repo / "sub").mkdir()
    keys = {slot("share", "--print-job", "--", "make", "all", env={"HOME": str(isolated)}, cwd=c).stdout.strip()
            for c in (repo, wt, repo / "sub")}
    assert keys == {"~/proj: make all"}


def test_outside_a_repository_the_job_is_the_working_directory(isolated):
    d = isolated / "plain"
    d.mkdir()
    r = slot("share", "--print-job", "--", "make", env={"HOME": str(isolated)}, cwd=d)
    assert r.returncode == 0 and r.stdout.strip() == "~/plain: make"


def test_a_share_without_job_files_its_runs_under_that_key(isolated):
    repo = make_repo(isolated)
    env = {**budget(isolated), "HOME": str(isolated)}
    assert slot("share", "--cores", "1", "--as", "alpha", "--", "true", env=env, cwd=repo).returncode == 0
    assert ends(isolated)[0]["job"] == "~/proj: true"


# -- gap 5: the slot holder passes the queue ---------------------------------------------------

def test_the_slot_holders_claim_is_not_held_behind_a_claim_waiting_on_its_slot(isolated):
    env = budget(isolated)
    granted("alpha")
    b = share_bg("--cores", "1", "--as", "beta", "--interval", "0.1", "--timeout", "30", "--", "echo", "b", env=env)
    try:
        assert wait_for(lambda: len(claim_files(isolated)) == 1), "beta's claim never queued"
        r = slot("share", "--cores", "1", "--as", "alpha", "--timeout", "5", "--interval", "0.1", "--",
                 "echo", "mine", env=env)
        assert r.returncode == 0 and r.stdout.strip() == "mine", r.stderr
        assert b.poll() is None, "beta ran while alpha held the slot"
    finally:
        b.kill()
        b.wait(timeout=WAIT_BOUND)


# -- gap 6: the default wait --------------------------------------------------------------------

def test_the_default_wait_is_60_minutes_when_enforcing(isolated):
    env = budget(isolated, mode="enforce")
    r = slot("share", "--print-timeout", "--", "true", env=env)
    assert r.returncode == 0 and float(r.stdout.strip()) == 3600
    r = slot("share", "--print-timeout", "--timeout", "90", "--", "true", env=env)
    assert r.returncode == 0 and float(r.stdout.strip()) == 90


# -- gap 7: the nested-mark rule, built and disabled --------------------------------------------

def test_with_the_quiet_limit_off_quiet_is_recorded_and_ignored(isolated):
    env = budget(isolated)   # share-quiet-limit unset: off
    flag = isolated / "a-done"
    a = share_bg("--cores", "3", "--as", "alpha", "--interval", "0.1", "--", *hold_until(flag), env=env)
    assert started(flag)
    r = slot("share", "--cores", "1", "--quiet", "--as", "quiet", "--timeout", "5", "--interval", "0.1", "--",
             "echo", "ran", env=env)   # 3 + 1 > the quiet budget of 2, and it starts at once
    assert r.returncode == 0 and r.stdout.strip() == "ran", r.stderr
    assert [e["quiet"] for e in starts(isolated) if e["who"] == "quiet"] == [True]
    flag.touch()
    assert a.wait(timeout=WAIT_BOUND) == 0
    assert list((isolated / "slot" / "shares").iterdir()) == []


def test_a_nested_quiet_share_waits_then_marks_its_parent_quiet(isolated):
    env = budget(isolated, quiet_limit="on")   # total 4, quiet 2
    other = isolated / "x-done"
    x = share_bg("--cores", "1", "--as", "xray", "--interval", "0.1", "--", *hold_until(other), env=env)
    assert started(other)
    ran = isolated / "child-ran"
    copied = isolated / "marker-copy"
    shares_dir = isolated / "slot" / "shares"
    child = f'cp "{shares_dir}/$FLEET_SLOT_SHARE.quiet" "{copied}"; touch "{ran}"'
    inner = (f'"{sys.executable}" "{TOOL}" share --quiet --as parent --interval 0.1 --timeout 20 '
             f"-- sh -c '{child}'")
    p = share_bg("--cores", "2", "--as", "parent", "--interval", "0.1", "--", "sh", "-c", inner, env=env)
    try:
        time.sleep(1.0)
        assert p.poll() is None and not ran.exists(), "a quiet child ran with 3 cores claimed on a quiet budget of 2"
        assert list(shares_dir.glob("*.quiet")) == [], "the parent was marked before the child could run"
        other.touch()
        assert x.wait(timeout=WAIT_BOUND) == 0
        assert p.wait(timeout=WAIT_BOUND) == 0, p.stderr.read()
        assert ran.exists() and copied.exists(), "the child did not run in a claim marked quiet"
    finally:
        other.touch()
    assert list(shares_dir.iterdir()) == [], "a marker or claim outlived the parent"


def test_a_marked_claim_holds_new_claims_to_the_quiet_budget(isolated):
    env = budget(isolated, quiet_limit="on")
    held = isolated / "p-done"
    inner = (f'"{sys.executable}" "{TOOL}" share --quiet --as parent --timeout 20 '
             f"-- sh -c 'touch \"{held}.started\"; while [ ! -e \"{held}\" ]; do sleep 0.05; done'")
    p = share_bg("--cores", "2", "--as", "parent", "--interval", "0.1", "--", "sh", "-c", inner, env=env)
    try:
        assert started(held)
        assert wait_for(lambda: list((isolated / "slot" / "shares").glob("*.quiet")))
        r = slot("share", "--cores", "1", "--as", "late", "--timeout", "0.5", "--interval", "0.1", "--",
                 "echo", "ran", env=env)   # 2 + 1 > the quiet budget of 2, while the parent is marked
        assert r.returncode == 3 and "ran" not in r.stdout
        assert slot("status", env=env).returncode == 0   # a marker is not a claim
    finally:
        held.touch()
    assert p.wait(timeout=WAIT_BOUND) == 0


def test_timing_sensitive_targets_declared_in_the_fleet_layer_count_as_quiet(isolated, monkeypatch):
    bindir = isolated / "bin"
    bindir.mkdir()
    (bindir / "nx").write_text("#!/bin/sh\nexit 0\n")
    (bindir / "nx").chmod(0o755)
    monkeypatch.setenv("PATH", f"{bindir}{os.pathsep}{os.environ['PATH']}")
    repo = make_repo(isolated, "myrepo")
    env = budget(isolated, quiet_limit="on", extra="share-timing-sensitive = myrepo:e2e, other:test\n")
    flag = isolated / "a-done"
    a = share_bg("--cores", "2", "--as", "alpha", "--interval", "0.1", "--", *hold_until(flag), env=env)
    assert started(flag)
    # listed (myrepo:e2e among several targets): quiet, so 2 + 1 > 2 waits
    r = slot("share", "--cores", "1", "--as", "beta", "--timeout", "0.5", "--interval", "0.1", "--",
             "nx", "run-many", "-t", "lint", "e2e", env=env, cwd=repo)
    assert r.returncode == 3
    # a target listed only for another repo, and one not listed at all, are not quiet: 2 + 1 <= 4
    for target in ("test", "lint"):
        r = slot("share", "--cores", "1", "--as", "beta", "--timeout", "5", "--interval", "0.1", "--",
                 "nx", "run-many", "-t", target, env=env, cwd=repo)
        assert r.returncode == 0, r.stderr
    flag.touch()
    assert a.wait(timeout=WAIT_BOUND) == 0
    r = slot("share", "--cores", "1", "--as", "beta", "--timeout", "5", "--", "nx", "run-many", "-t", "e2e",
             env=env, cwd=repo)
    assert r.returncode == 0 and starts(isolated)[-1]["quiet"] is True


# -- gap 8: task results ------------------------------------------------------------------------

def test_a_claims_task_lines_reach_the_ledger_with_its_ticket_and_job(isolated):
    env = budget(isolated)
    script = (
        'echo "$FLEET_SLOT_SHARE_TASKS" > "$OUT"; '
        'echo \'{"id":"a:build","status":"success","cache":true,"start":1,"end":2,"extra":"dropped"}\' '
        '>> "$FLEET_SLOT_SHARE_TASKS"; '
        'echo "this is not json" >> "$FLEET_SLOT_SHARE_TASKS"; '
        'echo \'[1,2]\' >> "$FLEET_SLOT_SHARE_TASKS"; '
        'echo \'{"status":"success"}\' >> "$FLEET_SLOT_SHARE_TASKS"; '
        'echo \'{"id":"b:test","status":"failure","cache":false,"start":3,"end":5}\' >> "$FLEET_SLOT_SHARE_TASKS"')
    out = isolated / "tasks-path"
    r = slot("share", "--cores", "1", "--as", "alpha", "--job", "jobx", "--", "sh", "-c", script,
             env={**env, "OUT": str(out)})
    assert r.returncode == 0, r.stderr
    (e,) = ends(isolated)
    assert out.read_text().strip().endswith(f"{e['ticket']}.tasks")
    ledger = [json.loads(l) for l in (isolated / "slot" / "tasks.jsonl").read_text().splitlines()]
    assert ledger == [
        {"ticket": e["ticket"], "job": "jobx", "id": "a:build", "status": "success", "cache": True,
         "start": 1, "end": 2, "cpu_seconds": None, "cpu_seconds_reason": CACHED},
        {"ticket": e["ticket"], "job": "jobx", "id": "b:test", "status": "failure", "cache": False,
         "start": 3, "end": 5, "cpu_seconds": None, "cpu_seconds_reason": UNSEEN}]
    assert list((isolated / "slot" / "shares").iterdir()) == [], "the tasks file outlived the claim"


# ---- share --hold: the claim an Nx run's plugin holds through a pipe ---------------------------

def hold_bg(*args, env=None, cwd=None, stdin=subprocess.PIPE):
    """A holder, the way the Nx plugin spawns it: stdin and stdout are pipes."""
    e = dict(os.environ, **(env or {}))
    return subprocess.Popen([sys.executable, str(TOOL), "share", "--hold", *args], stdin=stdin,
                            stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True, env=e, cwd=cwd)


def first_line(p, timeout=WAIT_BOUND):
    """The holder's next stdout line, or None when none comes in time."""
    import select
    if not select.select([p.stdout], [], [], timeout)[0]:
        return None
    return p.stdout.readline().strip()


HOLD_ARGV = ["--", "nx", "run-many", "-t", "test"]


def test_a_hold_is_released_when_the_writer_closes_the_pipe(isolated):
    env = budget(isolated)
    a = hold_bg("--cores", "4", "--as", "alpha", "--interval", "0.1", *HOLD_ARGV, env=env)
    line = first_line(a)
    assert line and line.startswith("admitted "), line
    blocked = slot("share", "--cores", "1", "--as", "beta", "--timeout", "0.5", "--interval", "0.1", "--",
                   "echo", "ran", env=env)
    assert blocked.returncode == 3, "the control: the hold must fill the budget while the pipe is open"
    a.stdin.close()
    assert a.wait(timeout=WAIT_BOUND) == 0
    assert claim_files(isolated) == []
    r = slot("share", "--cores", "4", "--as", "beta", "--timeout", "5", "--interval", "0.1", "--",
             "echo", "after", env=env)
    assert r.returncode == 0 and r.stdout.strip() == "after", r.stderr


def test_a_hold_is_released_when_the_writer_is_killed_with_kill_9(isolated):
    env = budget(isolated)
    r_fd, w_fd = os.pipe()
    writer = subprocess.Popen(["sleep", "60"], stdout=w_fd)   # the only process holding the write end
    os.close(w_fd)
    a = hold_bg("--cores", "4", "--as", "alpha", "--interval", "0.1", *HOLD_ARGV, env=env, stdin=r_fd)
    os.close(r_fd)
    assert (first_line(a) or "").startswith("admitted ")
    assert a.poll() is None, "the holder ended with its writer still alive"
    writer.kill()
    writer.wait()
    assert a.wait(timeout=WAIT_BOUND) == 0
    assert claim_files(isolated) == []
    r = slot("share", "--cores", "4", "--as", "beta", "--timeout", "5", "--interval", "0.1", "--",
             "echo", "after", env=env)
    assert r.returncode == 0 and r.stdout.strip() == "after", r.stderr


def test_a_hold_is_released_when_the_holder_itself_is_killed(isolated):
    env = budget(isolated)
    a = hold_bg("--cores", "4", "--as", "alpha", "--interval", "0.1", *HOLD_ARGV, env=env)
    assert (first_line(a) or "").startswith("admitted ")
    a.kill()
    a.wait(timeout=WAIT_BOUND)
    r = slot("share", "--cores", "4", "--as", "beta", "--timeout", "5", "--interval", "0.1", "--",
             "echo", "after", env=env)
    assert r.returncode == 0 and r.stdout.strip() == "after", r.stderr
    a.stdin.close()


def test_a_second_hold_waits_while_the_first_fills_the_budget_and_is_admitted_when_it_closes(isolated):
    env = budget(isolated)
    a = hold_bg("--cores", "4", "--as", "alpha", "--interval", "0.1", *HOLD_ARGV, env=env)
    assert (first_line(a) or "").startswith("admitted ")
    b = hold_bg("--cores", "2", "--as", "beta", "--interval", "0.1", *HOLD_ARGV, env=env)
    assert first_line(b, timeout=1.0) is None, "4 + 2 cores were admitted on a budget of 4"
    a.stdin.close()
    assert a.wait(timeout=WAIT_BOUND) == 0
    assert (first_line(b) or "").startswith("admitted ")
    b.stdin.close()
    assert b.wait(timeout=WAIT_BOUND) == 0


def test_an_enforcing_hold_says_on_stderr_what_it_waits_for(isolated):
    env = budget(isolated)
    a = hold_bg("--cores", "4", "--as", "alpha", "--job", "big-gate", "--interval", "0.1", *HOLD_ARGV, env=env)
    assert (first_line(a) or "").startswith("admitted ")
    b = hold_bg("--cores", "2", "--as", "beta", "--interval", "0.1", *HOLD_ARGV, env=env)
    assert wait_for(lambda: "claimed" in (_peek_stderr(b) or ""))
    a.stdin.close()
    assert (first_line(b) or "").startswith("admitted ")
    b.stdin.close()
    b.wait(timeout=WAIT_BOUND)
    a.wait(timeout=WAIT_BOUND)


def _peek_stderr(p):
    """What a holder has written to stderr so far, without blocking."""
    import select
    if select.select([p.stderr], [], [], 0)[0]:
        return os.read(p.stderr.fileno(), 65536).decode()
    return ""


def test_a_waiting_hold_gives_up_quietly_when_its_pipe_closes_before_admission(isolated):
    env = budget(isolated)
    a = hold_bg("--cores", "4", "--as", "alpha", "--interval", "0.1", *HOLD_ARGV, env=env)
    assert (first_line(a) or "").startswith("admitted ")
    b = hold_bg("--cores", "2", "--as", "beta", "--interval", "0.1", *HOLD_ARGV, env=env)
    time.sleep(0.5)
    b.stdin.close()
    assert b.wait(timeout=WAIT_BOUND) == 0 and b.stdout.read() == ""
    assert len(claim_files(isolated)) == 1, "only alpha's claim should be left"
    a.stdin.close()
    a.wait(timeout=WAIT_BOUND)


def test_the_admitting_line_is_the_protocols_v1_line(isolated):
    # THE CONTRACT with the Nx plugin (keystone's @jmh/nx-fleet-slot), which reads this line: changing
    # it is a protocol change. Bump the version, and tell keystone, whose plugin records any other
    # line as an unclaimed run (reason `protocol`) rather than claiming.
    a = hold_bg("--cores", "1", "--as", "alpha", "--interval", "0.1", *HOLD_ARGV, env=budget(isolated))
    line = first_line(a) or ""
    m = re.fullmatch(r"admitted v1 (\S+)", line)
    assert m, line
    [c] = [json.loads(f.read_text()) for f in claim_files(isolated)]
    assert m.group(1) == str(c["ticket"]), (line, c)
    a.stdin.close()
    assert a.wait(timeout=WAIT_BOUND) == 0


def test_task_results_written_to_a_holds_stdin_reach_the_ledger_with_its_ticket(isolated):
    env = budget(isolated)
    a = hold_bg("--cores", "1", "--as", "alpha", "--job", "jobx", "--interval", "0.1", env=env)
    ticket = (first_line(a) or "").split()[-1]
    assert ticket
    a.stdin.write('{"id":"a:build","status":"success","cache":true,"start":1,"end":2,"extra":"dropped"}\n'
                  'this is not json\n[1,2]\n{"status":"success"}\n'
                  '{"id":"b:test","status":"failure","cache":false,"start":3,"end":5}\n')
    a.stdin.close()
    assert a.wait(timeout=WAIT_BOUND) == 0
    ledger = [json.loads(l) for l in (isolated / "slot" / "tasks.jsonl").read_text().splitlines()]
    assert ledger == [
        {"ticket": ticket, "job": "jobx", "id": "a:build", "status": "success", "cache": True,
         "start": 1, "end": 2, "cpu_seconds": None, "cpu_seconds_reason": CACHED},
        {"ticket": ticket, "job": "jobx", "id": "b:test", "status": "failure", "cache": False,
         "start": 3, "end": 5, "cpu_seconds": None, "cpu_seconds_reason": UNSEEN}]
    (e,) = ends(isolated)
    assert e["ticket"] == ticket and e["hold"] is True and e["rc"] is None
    if MEASURED:
        assert isinstance(e["mean_cores"], float)   # measured from the writer, here this process
    else:
        assert (e["mean_cores"], e["mean_cores_reason"]) == (None, "not measured")
    assert list((isolated / "slot" / "shares").iterdir()) == []


def test_a_hold_that_gives_up_prints_refused_naming_the_claims_and_exits_3(isolated):
    env = budget(isolated)
    a = hold_bg("--cores", "4", "--as", "alpha", "--job", "big-gate", "--interval", "0.1", *HOLD_ARGV, env=env)
    assert (first_line(a) or "").startswith("admitted ")
    b = hold_bg("--cores", "1", "--as", "beta", "--timeout", "0.5", "--interval", "0.1", *HOLD_ARGV, env=env)
    out = first_line(b)
    assert b.wait(timeout=WAIT_BOUND) == 3
    assert out.startswith("refused ") and "alpha" in out and "big-gate" in out and "\n" not in out
    a.stdin.close()
    a.wait(timeout=WAIT_BOUND)


def test_record_mode_hold_admits_at_once_over_budget_and_records_would_wait(isolated):
    env = budget(isolated, mode="record")
    a = hold_bg("--cores", "4", "--as", "alpha", "--interval", "0.1", *HOLD_ARGV, env=env)
    assert (first_line(a) or "").startswith("admitted ")
    b = hold_bg("--cores", "4", "--as", "beta", "--interval", "0.1", *HOLD_ARGV, env=env)
    assert (first_line(b) or "").startswith("admitted ")
    for p in (a, b):
        p.stdin.close()
        assert p.wait(timeout=WAIT_BOUND) == 0
    beta = [e for e in starts(isolated) if e["who"] == "beta"][0]
    assert beta["mode"] == "record" and beta["would_wait"] is True


def test_a_hold_inside_a_claim_refuses_with_exit_2(isolated):
    env = {**budget(isolated), "FLEET_SLOT_SHARE": "some-ticket"}
    a = hold_bg("--as", "alpha", *HOLD_ARGV, env=env)
    out, err = a.communicate(timeout=WAIT_BOUND)
    assert a.returncode == 2 and out == "" and "claim" in err and len(err.strip().splitlines()) == 1
    assert claim_files(isolated) == []


def test_sigint_does_not_release_a_hold(isolated):
    import signal
    env = budget(isolated)
    a = hold_bg("--cores", "4", "--as", "alpha", "--interval", "0.1", *HOLD_ARGV, env=env)
    assert (first_line(a) or "").startswith("admitted ")
    a.send_signal(signal.SIGINT)
    time.sleep(0.5)
    assert a.poll() is None and len(claim_files(isolated)) == 1
    assert "alpha" in slot("status", env=env).stdout
    a.stdin.close()
    assert a.wait(timeout=WAIT_BOUND) == 0


def test_sigterm_releases_a_hold_and_records_its_end(isolated):
    import signal
    env = budget(isolated)
    a = hold_bg("--cores", "4", "--as", "alpha", "--interval", "0.1", *HOLD_ARGV, env=env)
    assert (first_line(a) or "").startswith("admitted ")
    a.send_signal(signal.SIGTERM)
    a.wait(timeout=WAIT_BOUND)
    assert claim_files(isolated) == [] and len(ends(isolated)) == 1
    a.stdin.close()


# A signal that lands after the interpreter's last signal check and before a blocking call starts is
# only flagged: nothing runs its Python handler until that call returns, and a call that waits on a
# pipe or a child may not return for hours. This runner puts a signal exactly there. It sends the
# signal and enters the tool's first blocking call (a read or select of stdin, or a wait for the
# command) inside one C-level `map`, where no handler can run between the two. The signal goes through
# libc, since `os.kill` runs the handler itself before it returns.
IN_THE_WINDOW = """
import ctypes, functools, importlib.machinery, importlib.util, operator, os, select, signal, sys
tool, number, argv = sys.argv[1], int(sys.argv[2]), sys.argv[3:]
placed = []

def place(real, blocks):
    def call(*args):
        if placed or not blocks(*args) or signal.getsignal(number) == signal.SIG_DFL:
            return real(*args)
        placed.append(True)
        os.write(2, b"placed\\n")
        send = functools.partial(ctypes.CDLL(None).kill, os.getpid(), number)   # os.kill runs the handler
        return list(map(operator.call, [send, functools.partial(real, *args)]))[1]
    return call

os.read = place(os.read, lambda fd, n: fd == 0)
os.waitpid = place(os.waitpid, lambda pid, flags: flags == 0)
select.select = place(select.select, lambda r, *rest: True)
loader = importlib.machinery.SourceFileLoader("fleet_slot", tool)
mod = importlib.util.module_from_spec(importlib.util.spec_from_loader("fleet_slot", loader))
loader.exec_module(mod)
sys.exit(mod.main(argv))
"""


@contextmanager
def signalled_in_the_window(number, *args, env):
    """`share` with `args`, sent signal `number` in the window. Its stdin stays open throughout. A caller
    waits for it with `exit_unreaped`, which leaves it unreaped, so its group can still be signaled after."""
    p = subprocess.Popen([sys.executable, "-c", IN_THE_WINDOW, str(TOOL), str(int(number)), "share", *args],
                         stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True,
                         env=dict(os.environ, **env), start_new_session=True)
    try:
        yield p
    finally:
        if p.returncode is None:   # once it is reaped, its pid and group may be another process's
            try:
                os.killpg(p.pid, signal.SIGKILL)   # a command `share` started and never signaled
            except (ProcessLookupError, PermissionError):   # macOS: PermissionError, when only P is left
                pass
        p.communicate()


def exit_unreaped(p):
    """P's exit status as `Popen.wait` gives it, P left unreaped: until it is reaped, its pid and its
    group are its own."""
    seen = []
    def look():
        seen.append(os.waitid(os.P_PID, p.pid, os.WEXITED | os.WNOHANG | os.WNOWAIT))
        return seen[-1]
    assert wait_for(look), "it did not end"
    return seen[-1].si_status if seen[-1].si_code == os.CLD_EXITED else -seen[-1].si_status


def test_the_window_runner_signals_no_group_once_its_leader_is_reaped(isolated, monkeypatch):
    sent = []
    monkeypatch.setattr(os, "killpg", lambda group, sig: sent.append(group))
    with signalled_in_the_window(signal.SIGTERM, "--hold", "--cores", "1", "--as", "alpha", *HOLD_ARGV,
                                 env=budget(isolated)) as p:
        assert p.wait(timeout=WAIT_BOUND) == 0
    assert sent == [], "its pid is free for another process by now"


def test_the_window_runner_signals_the_group_of_a_leader_that_has_ended_but_is_unreaped(isolated, monkeypatch):
    sent = []
    monkeypatch.setattr(os, "killpg", lambda group, sig: sent.append(group))
    with signalled_in_the_window(signal.SIGTERM, "--hold", "--cores", "1", "--as", "alpha", *HOLD_ARGV,
                                 env=budget(isolated)) as p:
        assert exit_unreaped(p) == 0 and p.returncode is None
    assert sent == [p.pid] and p.returncode == 0


@pytest.mark.parametrize("number", [signal.SIGTERM, signal.SIGHUP], ids=["sigterm", "sighup"])
def test_a_signal_just_before_an_admitted_hold_blocks_still_releases_it(isolated, number):
    env = budget(isolated)
    with signalled_in_the_window(number, "--hold", "--cores", "4", "--as", "alpha", *HOLD_ARGV, env=env) as p:
        assert (first_line(p) or "").startswith("admitted ")
        assert exit_unreaped(p) == 0
        assert "placed" in p.stderr.read()
    assert claim_files(isolated) == [] and len(ends(isolated)) == 1


def test_a_signal_just_before_a_waiting_hold_blocks_still_ends_it(isolated):
    env = budget(isolated)
    a = hold_bg("--cores", "4", "--as", "alpha", "--interval", "0.1", *HOLD_ARGV, env=env)
    assert (first_line(a) or "").startswith("admitted ")
    # An interval longer than the bound: the wake-up has to come from the signal.
    with signalled_in_the_window(signal.SIGTERM, "--hold", "--cores", "2", "--as", "beta",
                                 "--interval", "600", "--timeout", "900", *HOLD_ARGV, env=env) as b:
        assert exit_unreaped(b) == 0
        assert "placed" in b.stderr.read() and b.stdout.read() == ""
        assert len(claim_files(isolated)) == 1, "only alpha's claim should be left"
    a.stdin.close()
    assert a.wait(timeout=WAIT_BOUND) == 0


@pytest.mark.parametrize("number", [signal.SIGTERM, signal.SIGHUP], ids=["sigterm", "sighup"])
def test_a_signal_just_before_share_waits_for_its_command_is_still_passed_on(isolated, number):
    env = budget(isolated)
    command = [sys.executable, "-c", "import time; time.sleep(600)"]
    with signalled_in_the_window(number, "--cores", "1", "--as", "alpha", "--", *command, env=env) as p:
        assert exit_unreaped(p) == 128 + number
        assert "placed" in p.stderr.read()
    assert claim_files(isolated) == [] and len(ends(isolated)) == 1


def test_a_hold_started_with_no_standard_input_ends_at_once(isolated):
    env = dict(os.environ, **budget(isolated))
    r = subprocess.run([sys.executable, str(TOOL), "share", "--hold", "--as", "alpha", *HOLD_ARGV], env=env,
                       capture_output=True, text=True, timeout=WAIT_BOUND, preexec_fn=lambda: os.close(0))
    assert r.returncode == 0 and r.stdout.startswith("admitted "), r.stderr
    assert claim_files(isolated) == [] and len(ends(isolated)) == 1


def test_share_sees_its_command_end_when_its_caller_blocked_sigchld(isolated):
    env = dict(os.environ, **budget(isolated))
    r = subprocess.run([sys.executable, str(TOOL), "share", "--as", "alpha", "--", "sleep", "0.5"], env=env,
                       capture_output=True, text=True, timeout=WAIT_BOUND,
                       preexec_fn=lambda: signal.pthread_sigmask(signal.SIG_BLOCK, {signal.SIGCHLD}))
    assert r.returncode == 0, r.stderr


def test_a_hold_whose_reader_is_gone_releases_quietly(isolated):
    env = budget(isolated)
    a = hold_bg("--cores", "1", "--as", "alpha", "--interval", "0.1", *HOLD_ARGV, env=env)
    a.stdout.close()   # the plugin died before reading `admitted`
    a.stdin.close()
    assert a.wait(timeout=WAIT_BOUND) in (0, -13) and claim_files(isolated) == []
    assert "Traceback" not in a.stderr.read()


def test_a_hold_needs_an_nx_argv_or_a_job(isolated):
    r = slot("share", "--hold", "--as", "alpha", env=budget(isolated))
    assert r.returncode == 2 and r.stdout == ""
    a = hold_bg("--as", "alpha", "--cores", "1", "--job", "k", env=budget(isolated))
    assert (first_line(a) or "").startswith("admitted ")
    a.stdin.close()
    assert a.wait(timeout=WAIT_BOUND) == 0 and starts(isolated)[0]["job"] == "k"


def test_record_unclaimed_writes_one_event_and_a_bad_reason_is_a_usage_error(isolated):
    env = budget(isolated)
    for reason in ("daemon", "isolated", "protocol"):
        r = slot("share", "--record-unclaimed", "--reason", reason, "--as", "alpha", "--job", "jobx", "--",
                 "nx", "run-many", "-t", "test", env=env)
        assert r.returncode == 0 and r.stdout == "", r.stderr
    evs = [e for e in history(isolated) if e.get("event") == "share-unclaimed"]
    assert [e["reason"] for e in evs] == ["daemon", "isolated", "protocol"]
    assert evs[0]["job"] == "jobx" and evs[0]["who"] == "alpha" and {"at", "t", "session_pid"} <= set(evs[0])
    assert claim_files(isolated) == []
    for bad in (["--reason", "whim"], []):
        r = slot("share", "--record-unclaimed", *bad, "--as", "alpha", "--", "nx", "run", "x:y", env=env)
        assert r.returncode == 2
    assert len([e for e in history(isolated) if e.get("event") == "share-unclaimed"]) == 3


def test_a_holds_job_key_is_the_one_share_print_job_gives(isolated):
    repo = make_repo(isolated)
    env = {**budget(isolated), "HOME": str(isolated)}
    argv = ["nx", "run-many", "-t", "test,lint", "-p", "a"]
    want = slot("share", "--print-job", "--", *argv, env=env, cwd=repo).stdout.strip()
    assert want == "~/proj: nx run-many -t lint,test -p a"
    a = hold_bg("--as", "alpha", "--", *argv, env=env, cwd=repo)
    assert (first_line(a) or "").startswith("admitted ")
    a.stdin.close()
    assert a.wait(timeout=WAIT_BOUND) == 0
    assert starts(isolated)[0]["job"] == want


# ---- measuring never delays a run -------------------------------------------------------------

SLOW = 20   # seconds the slow machine-snapshot sleeps
AT_ONCE = 10   # a bound well under SLOW and well over a loaded machine's start of the tool


@contextmanager
def slow_snapshot(tmp_path):
    """A machine-snapshot that takes SLOW seconds to answer. Whoever called it is stopped afterwards."""
    stub = tmp_path / "machine-snapshot-slow"
    # Its own pid and its caller's; it sleeps under a name that holds the test's directory.
    stub.write_text(f'#!/usr/bin/env bash\necho "$$ $PPID" >> "{tmp_path}/slow.pids"\n'
                    f'exec -a "{tmp_path}/slow-snapshot" sleep {SLOW}\n')
    stub.chmod(0o755)
    try:
        yield {"FLEET_SLOT_SNAPSHOT_CMD": str(stub)}
    finally:
        pids = tmp_path / "slow.pids"
        for line in pids.read_text().splitlines() if pids.exists() else []:
            stub_pid, group = map(int, line.split())
            # The measurer leads its own process group, and nobody here holds its pid. A stub still
            # running in that group keeps the group's number from reuse; a stub that has ended leaves
            # a measurer that ends by itself.
            if str(tmp_path) + os.sep in command_of(stub_pid):
                try:
                    if os.getpgid(stub_pid) == group:
                        os.killpg(group, signal.SIGKILL)
                except ProcessLookupError:
                    pass


def test_the_slow_snapshot_leaves_a_recorded_pid_that_is_another_process_now(tmp_path):
    with bystander() as other:
        with slow_snapshot(tmp_path):
            (tmp_path / "slow.pids").write_text(f"{other.pid} {other.pid}\n")
        assert survives(other)


def test_the_slow_snapshot_stops_the_group_of_a_stub_that_is_still_running(tmp_path):
    with slow_snapshot(tmp_path) as slow:
        # The shell stands in for the measurer: it leads a group of its own and runs the stub.
        p = subprocess.Popen(["sh", "-c", '"$0"; true', slow["FLEET_SLOT_SNAPSHOT_CMD"]], start_new_session=True)
        assert wait_for(lambda: (tmp_path / "slow.pids").exists())
    assert p.wait(timeout=WAIT_BOUND) == -signal.SIGKILL


def test_share_is_admitted_and_ends_at_once_while_earlier_peaks_are_slow_to_read(isolated):
    seed(isolated, ended("j", "t-old"))
    with slow_snapshot(isolated) as slow:
        t0 = time.monotonic()
        r = slot("share", "--as", "alpha", "--job", "j", "--", "echo", "ran", env={**budget(isolated), **slow})
        took = time.monotonic() - t0
        assert r.returncode == 0 and r.stdout.strip() == "ran", r.stderr
        assert took < AT_ONCE, f"share took {took:.1f}s: it waited for the earlier peak"
        assert starts(isolated)[0]["waited_seconds"] < AT_ONCE
        assert wait_for(lambda: (isolated / "slow.pids").exists()), "the earlier peak was never asked for"


def test_a_hold_is_admitted_and_ends_at_once_while_earlier_peaks_are_slow_to_read(isolated):
    seed(isolated, ended("j", "t-old"))
    with slow_snapshot(isolated) as slow:
        t0 = time.monotonic()
        a = hold_bg("--as", "alpha", "--job", "j", env={**budget(isolated), **slow})
        line = first_line(a) or ""
        took = time.monotonic() - t0
        assert line.startswith("admitted "), line
        assert took < AT_ONCE, f"the hold took {took:.1f}s to be admitted: it waited for the earlier peak"
        t0 = time.monotonic()
        out, err = a.communicate(timeout=WAIT_BOUND)   # closes its input; its pipes must close with it
        assert a.returncode == 0, err
        assert time.monotonic() - t0 < AT_ONCE
        assert wait_for(lambda: (isolated / "slow.pids").exists()), "the earlier peak was never asked for"


# ---- a held run's processor time --------------------------------------------------------------
# A fake Nx: the writer of a hold, which burns processor time itself and in task processes that carry
# the variables Nx gives a task. Each process reports what it used, from its own os.times().

MEASURED = sys.platform == "linux"
CACHED = "cached: no process ran" if MEASURED else "not measured"   # elsewhere the tool gives one reason
UNSEEN = "no process seen" if MEASURED else "not measured"
linux_only = pytest.mark.skipif(not MEASURED, reason="the figures are read from /proc")

BURN = """
import json, os, subprocess, sys, time

def used():
    t = os.times()
    return t.user + t.system

def burn(seconds):
    while used() < seconds:
        pass
"""

# One task process: burns argv[1] seconds, has a child burn argv[2] and reaps it, then stays alive long
# enough for a sample to see the reaped time. Prints what it and its child used.
TASK = BURN + """
own, child = float(sys.argv[1]), float(sys.argv[2])
if child:
    subprocess.run([sys.executable, sys.argv[0], str(child), "0"], check=True, stdout=subprocess.DEVNULL)
burn(own)
time.sleep(1.5)
t = os.times()
print(t.user + t.system + t.children_user + t.children_system)
"""

# argv: the tool, the task script, where to write what was used, "direct" or "isolated", and how the
# tool is started: "python" or "first-line", its own, as every real caller starts it
NX = BURN + """
tool, task, out, mode, start = sys.argv[1:6]
command = [tool] if start == "first-line" else [sys.executable, tool]
hold = [*command, "share", "--hold", "--as", "alpha", "--job", "nx"]
if mode == "direct":
    holder = subprocess.Popen(hold, stdin=subprocess.PIPE, stdout=subprocess.PIPE, text=True)
else:
    holder = subprocess.Popen([sys.executable, os.path.join(os.path.dirname(task), "plugin-worker.js")],
                              stdin=subprocess.PIPE, stdout=subprocess.PIPE, text=True,
                              env=dict(os.environ, HOLD_COMMAND=json.dumps(hold)))
ticket = holder.stdout.readline().split()[-1]

def total():
    t = os.times()
    return t.user + t.system + t.children_user + t.children_system

before = total()
os.environ["FLEET_SLOT_SHARE"] = ticket
running = {}
for name, own, child, config in (("burn", 1.0, 0.0, None), ("kids", 0.0, 1.0, None), ("conf", 0.5, 0.0, "prod")):
    env = dict(os.environ, NX_TASK_TARGET_PROJECT="app", NX_TASK_TARGET_TARGET=name, UNRELATED_SECRET="sekrit-7")
    if config:
        env["NX_TASK_TARGET_CONFIGURATION"] = config
    running["app:" + name + (":" + config if config else "")] = subprocess.Popen(
        [sys.executable, task, str(own), str(child)], env=env, stdout=subprocess.PIPE, text=True)
used_by = {k: float(p.communicate()[0]) for k, p in running.items()}
burn(used() + 1.0)
used_by["nx"] = total() - before
for task_id, cached in [*((k, False) for k in used_by if k != "nx"), ("app:cached", True), ("app:gone", False)]:
    holder.stdin.write(json.dumps({"id": task_id, "status": "local-cache" if cached else "success",
                                   "cache": cached, "start": 1, "end": 2}) + "\\n")
holder.stdin.close()
holder.wait()
open(out, "w").write(json.dumps(used_by))
"""

# Nx's isolated plugin worker: the holder's parent, which only relays the pipe and uses nothing. Like
# the real one, its command line does not hold the holder's.
WORKER = """
import json, os, subprocess, sys
p = subprocess.Popen(json.loads(os.environ["HOLD_COMMAND"]), stdin=subprocess.PIPE)
for line in sys.stdin:
    p.stdin.write(line.encode())
    p.stdin.flush()
p.stdin.close()
p.wait()
"""


def run_nx(tmp_path, mode="direct", start="python"):
    d = tmp_path / "nx"
    d.mkdir()
    for name, text in (("task.py", TASK), ("nx.py", NX), ("plugin-worker.js", WORKER)):
        (d / name).write_text(text)
    r = subprocess.run([sys.executable, str(d / "nx.py"), str(TOOL), str(d / "task.py"), str(d / "used"), mode,
                        start], capture_output=True, text=True, timeout=WAIT_BOUND * 2,
                       # uv starts the tool on the interpreter running this suite, wherever it looks.
                       env=dict(os.environ, **budget(tmp_path), UV_PYTHON=sys.executable))
    assert r.returncode == 0, r.stderr
    return json.loads((d / "used").read_text()), r


def ledger(tmp_path):
    return {t["id"]: t for t in map(json.loads, (tmp_path / "slot" / "tasks.jsonl").read_text().splitlines())}


@linux_only
@pytest.mark.parametrize("start", ["python", "first-line"])
@pytest.mark.parametrize("mode", ["direct", "isolated"])
def test_a_held_runs_mean_cores_is_the_nx_processs_own_and_reaped_time(isolated, mode, start):
    used, _ = run_nx(isolated, mode, start)
    (e,) = ends(isolated)
    assert abs(e["mean_cores"] * e["wall_seconds"] - used["nx"]) < 0.5, (e, used)
    assert "mean_cores_reason" not in e


@linux_only
def test_each_task_line_holds_its_processor_time_counted_once(isolated):
    used, r = run_nx(isolated)
    tasks = ledger(isolated)
    for name in ("app:burn", "app:kids", "app:conf:prod"):
        t = tasks[name]
        assert abs(t["cpu_seconds"] - used[name]) < 0.3, (name, t, used)
        assert "cpu_seconds_reason" not in t
    assert tasks["app:kids"]["cpu_seconds"] < 1.6, "the reaped child was counted twice"
    assert (tasks["app:cached"]["cpu_seconds"], tasks["app:cached"]["cpu_seconds_reason"]) == (None, CACHED)
    assert (tasks["app:gone"]["cpu_seconds"], tasks["app:gone"]["cpu_seconds_reason"]) == (None, UNSEEN)
    kept = "".join(p.read_text() for p in (isolated / "slot").glob("*.json*"))
    assert "sekrit" not in kept + r.stdout + r.stderr


@linux_only
def test_a_shares_task_lines_hold_their_processor_time_too(isolated):
    d = isolated / "nx"
    d.mkdir()
    (d / "task.py").write_text(TASK)
    script = (f'NX_TASK_TARGET_PROJECT=app NX_TASK_TARGET_TARGET=burn "{sys.executable}" "{d}/task.py" 0.7 0; '
              'echo \'{"id":"app:burn","cache":false}\' >> "$FLEET_SLOT_SHARE_TASKS"')
    r = slot("share", "--as", "alpha", "--", "sh", "-c", script, env=budget(isolated))
    assert r.returncode == 0, r.stderr
    assert abs(ledger(isolated)["app:burn"]["cpu_seconds"] - float(r.stdout)) < 0.3


# argv[1] processes, each the child of the one before, the last of which burns 1.5 s. Every parent ends
# as soon as its child has, so they all end within one sampling interval. The first prints what the
# whole chain used.
CHAIN = BURN + """
levels, top = int(sys.argv[1]), len(sys.argv) > 2
if levels:
    subprocess.run([sys.executable, sys.argv[0], str(levels - 1)], check=True)
else:
    burn(1.5)
if top:
    t = os.times()
    print(t.user + t.system + t.children_user + t.children_system)
"""


def run_chain(tmp_path, script):
    """(the chain's task figure, what it used) after `share` ran `script`, a shell line that starts
    the chain: `$TASK` marks a command as the task's, `$CHAIN` runs the chain."""
    (tmp_path / "chain.py").write_text(CHAIN)
    task = "env NX_TASK_TARGET_PROJECT=app NX_TASK_TARGET_TARGET=chain"
    line = 'echo \'{"id":"app:chain"}\' >> "$FLEET_SLOT_SHARE_TASKS"'
    r = slot("share", "--as", "alpha", "--", "sh", "-c", f"{script}; {line}",
             env={**budget(tmp_path), "TASK": task, "CHAIN": f"{sys.executable} {tmp_path}/chain.py"})
    assert r.returncode == 0, r.stderr
    return ledger(tmp_path)["app:chain"]["cpu_seconds"], float(r.stdout)


@linux_only
@pytest.mark.parametrize("levels", [2, 3])
def test_processes_that_end_together_below_a_living_one_are_counted_once(isolated, levels):
    # The task's shell outlives the chain, so its reaped time holds every process of it.
    figure, used = run_chain(isolated, f"$TASK sh -c '$CHAIN {levels} top; sleep 1.5; :'")
    assert abs(figure - used) < 0.3, (figure, used)


@linux_only
def test_a_chain_that_ends_within_one_interval_top_included_counts_each_second_once(isolated):
    # Nothing of the task outlives it: each process counts with its last sample, up to half a second old.
    figure, used = run_chain(isolated, "$TASK $CHAIN 2 top; sleep 1.5")
    assert used - 0.8 < figure < used + 0.3, (figure, used)


# A caller that keeps a program of another file, under the tool's name, between itself and the holder.
# That program hands on the holder's arguments as the tool's own launcher does.
WRAPPER = """
import subprocess, sys
sys.exit(subprocess.run([{tool!r}, *sys.argv[1:]]).returncode)
"""


@linux_only
def test_a_launcher_that_does_not_run_this_script_leaves_mean_cores_empty_with_a_reason(isolated):
    wrapper = isolated / "fleet-slot"
    wrapper.write_text(WRAPPER.format(tool=str(TOOL)))
    r = subprocess.run([sys.executable, str(wrapper), "share", "--hold", "--as", "alpha", "--job", "k"], input="",
                       capture_output=True, text=True, timeout=WAIT_BOUND,
                       env=dict(os.environ, **budget(isolated), UV_PYTHON=sys.executable))
    assert r.returncode == 0 and r.stdout.startswith("admitted v1 "), r.stderr
    (e,) = ends(isolated)
    assert e["mean_cores"] is None, e
    assert e["mean_cores_reason"] == "not measured: the program that holds the claim could not be shown", e


# The tool with one thing changed before it runs: argv is the change, the tool, then the tool's own.
PATCHED = """
import importlib.machinery, importlib.util, sys, time
change, tool, argv = sys.argv[1], sys.argv[2], sys.argv[3:]
loader = importlib.machinery.SourceFileLoader("fleet_slot", tool)
mod = importlib.util.module_from_spec(importlib.util.spec_from_loader("fleet_slot", loader))
loader.exec_module(mod)

def broken(*_args):
    raise RuntimeError("the reader is broken")

if change == "darwin":
    sys.platform = "darwin"
elif change == "orphan":
    mod.os.getppid = lambda: 1   # what a holder reads once its caller has ended
elif change == "broken":
    mod.proc_stat = mod.task_env = broken
elif change == "stuck":
    mod.proc_stat = mod.task_env = lambda *_args: time.sleep(600)
sys.exit(mod.main(argv))
"""


@linux_only
def test_a_hold_whose_caller_has_ended_leaves_mean_cores_empty_with_a_reason(isolated):
    tool = [sys.executable, "-c", PATCHED, "orphan", str(TOOL), "share", "--hold", "--as", "alpha", "--job", "k"]
    r = subprocess.run(tool, input="", capture_output=True, text=True, timeout=WAIT_BOUND,
                       env=dict(os.environ, **budget(isolated)))
    assert r.returncode == 0, r.stderr
    (e,) = ends(isolated)
    assert (e["mean_cores"], e["mean_cores_reason"]) == (
        None, "not measured: the program that held the claim had ended"), e


@pytest.mark.parametrize("change,reason", [("darwin", "not measured"),
                                           pytest.param("broken", "not measured: the reader failed (RuntimeError)",
                                                        marks=linux_only),
                                           pytest.param("stuck", "not measured: ", marks=linux_only)])
def test_a_figure_that_cannot_be_measured_is_empty_and_the_run_ends_as_before(isolated, change, reason):
    tool = [sys.executable, "-c", PATCHED, change, str(TOOL), "share"]
    env = dict(os.environ, **budget(isolated))
    line = 'echo \'{"id":"a:b"}\' >> "$FLEET_SLOT_SHARE_TASKS"; echo ran; exit 5'
    r = subprocess.run([*tool, "--as", "alpha", "--", "sh", "-c", line], capture_output=True, text=True,
                       env=env, timeout=AT_ONCE)
    assert (r.returncode, r.stdout, r.stderr) == (5, "ran\n", "")
    task = ledger(isolated)["a:b"]
    assert task["cpu_seconds"] is None and task["cpu_seconds_reason"].startswith(reason), task
    r = subprocess.run([*tool, "--hold", "--as", "alpha", "--job", "k"], input='{"id":"c:d"}\n',
                       capture_output=True, text=True, env=env, timeout=AT_ONCE)
    assert r.returncode == 0 and r.stdout.startswith("admitted v1 ") and r.stderr == "", r.stderr
    held = ends(isolated)[-1]
    assert held["mean_cores"] is None and held["mean_cores_reason"].startswith(reason), held
    task = ledger(isolated)["c:d"]
    assert task["cpu_seconds"] is None and task["cpu_seconds_reason"].startswith(reason), task


def test_the_help_says_what_each_figure_is_and_what_it_misses():
    flat = " ".join(slot("--help").stdout.split())
    for said in ("mean_cores", "cpu_seconds", "half a second", "in whole seconds", "not measured", "one run later",
                 "the whole session's", "waited_seconds", "`rc` cannot be known"):
        assert said in flat, said


# ---- a free slot with a grant pending is not a go --------------------------------------------

def queue_up(who):
    r = slot("request", who, "--minutes", "5", "--what", who, "--as", who)
    assert r.returncode == 0, r.stderr


def test_with_an_arbiter_a_free_slot_and_a_queue_is_a_go_for_nobody_but_the_requester(isolated):
    queue_up("bravo")
    assert state(isolated)["holder"] is None
    r = slot("check", "alpha")
    assert r.returncode == 1 and "grant is pending" in r.stdout
    assert slot("check", "bravo").returncode == 0   # its own request is the whole queue
    r = slot("wait", "--as", "alpha", "--timeout", "1", "--interval", "0.1", "--", "sh", "-c", "echo ran")
    assert r.returncode == 3 and "ran" not in r.stdout and "grant is pending" in r.stderr
    assert slot("wait", "--free", "--timeout", "1", "--interval", "0.1").returncode == 3


def test_with_an_arbiter_the_grantee_goes_and_others_wait_until_the_queue_empties(isolated):
    queue_up("bravo")
    assert slot("grant", "bravo", "--as", "director-canonical").returncode == 0
    assert slot("check", "bravo").returncode == 0
    assert slot("check", "alpha").returncode == 1
    assert slot("release", "bravo", "--as", "bravo").returncode == 0
    assert state(isolated)["queue"] == []
    assert slot("check", "alpha").returncode == 0
    r = slot("wait", "--as", "alpha", "--timeout", "1", "--interval", "0.1", "--", "sh", "-c", "echo ran")
    assert r.returncode == 0 and r.stdout.strip() == "ran", r.stderr


def test_with_an_arbiter_a_wait_started_in_the_gap_holds_until_the_grant_then_the_release(isolated):
    queue_up("bravo")
    w = wait_bg("--as", "alpha", "--timeout", "20", "--interval", "0.1", "--", "sh", "-c", "echo ran")
    time.sleep(0.6)
    assert w.poll() is None
    assert slot("grant", "bravo", "--as", "director-canonical").returncode == 0
    time.sleep(0.6)
    assert w.poll() is None
    assert slot("release", "bravo", "--as", "bravo").returncode == 0
    out, err = w.communicate(timeout=WAIT_BOUND)
    assert w.returncode == 0 and out.strip() == "ran", err


def test_with_no_arbiter_only_the_head_of_a_free_slots_queue_may_go(isolated, monkeypatch):
    monkeypatch.setenv("STUB_DECL", "none")
    # a free slot with a queue is a transient state here (a release grants the head at once), so
    # plant it in the state file
    (isolated / "slot").mkdir()
    (isolated / "slot" / "slot.json").write_text(json.dumps({
        "holder": None,
        "queue": [{"name": n, "minutes": 5, "what": n, "since": 1} for n in ("bravo", "charlie")]}))
    assert slot("check", "bravo").returncode == 0
    assert slot("check", "charlie").returncode == 1
    assert slot("check", "alpha").returncode == 1
    r = slot("wait", "--as", "charlie", "--timeout", "1", "--interval", "0.1")
    assert r.returncode == 3
    r = slot("wait", "--as", "bravo", "--timeout", "1", "--interval", "0.1")
    assert r.returncode == 0, r.stderr
    assert slot("wait", "--free", "--timeout", "1", "--interval", "0.1").returncode == 3


# The caller's own queued request is not a grant pending FOR the caller: the arbiter would grant it
# to the caller, so nobody else's measurement can start under the caller's work. Before this, a seat
# that queued for the slot and then committed or ran `land check` waited on its own request (both
# gates run `wait`), up to the 45-minute cap or until its own grant. With anyone else in the queue,
# ahead or behind, the caller still waits: the order is the arbiter's, so another grant may come first.

def test_with_an_arbiter_the_callers_own_request_alone_is_a_go_for_the_caller(isolated):
    queue_up("alpha")
    r = slot("check", "alpha")
    assert r.returncode == 0 and "your own" in r.stdout, r.stdout
    assert slot("check", "bravo").returncode == 1
    r = slot("wait", "--as", "alpha", "--timeout", "2", "--interval", "0.1", "--", "sh", "-c", "echo ran")
    assert r.returncode == 0 and r.stdout.strip() == "ran", r.stderr
    assert slot("wait", "--as", "bravo", "--timeout", "1", "--interval", "0.1").returncode == 3
    assert slot("wait", "--free", "--timeout", "1", "--interval", "0.1").returncode == 3
    assert state(isolated)["queue"][0]["name"] == "alpha"   # going does not consume the request


def test_with_an_arbiter_the_callers_request_is_no_go_when_anyone_else_is_queued(isolated):
    queue_up("alpha")
    queue_up("bravo")
    assert slot("check", "alpha").returncode == 1
    assert slot("check", "bravo").returncode == 1
    assert slot("wait", "--as", "alpha", "--timeout", "1", "--interval", "0.1").returncode == 3


def test_check_names_a_queued_caller_from_the_agents_listing(isolated):
    queue_up("alpha")
    listing = json.dumps([{"sessionId": "sid-9", "name": "alpha"}])
    env = {"CLAUDE_CODE_SESSION_ID": "sid-9", "FLEET_AGENTS_JSON_CMD": f"echo {listing}"}
    r = slot("check", env=env)
    assert r.returncode == 0 and "your own" in r.stdout, r.stdout
    assert slot("check", env=inside(isolated, "alpha")).returncode == 0
    assert slot("check").returncode == 1


# ---- wait --held: a timed run goes only on a grant ---------------------------------------------
# `wait` without --held lets a caller whose request is the whole queue go on a free slot, so a
# commit gate does not wait on its own request. A TIMED run must not: the arbiter may be holding the
# grant back on purpose (a loaded machine), and a run started then measures that load.

def test_wait_held_holds_a_sole_request_until_the_grant(isolated):
    queue_up("bravo")
    assert slot("wait", "--as", "bravo", "--timeout", "1", "--interval", "0.1").returncode == 0  # the control
    w = wait_bg("--held", "--as", "bravo", "--timeout", "20", "--interval", "0.1", "--", "sh", "-c", "echo ran")
    time.sleep(0.8)
    assert w.poll() is None, "wait --held went on a request the arbiter had not granted"
    assert slot("grant", "bravo", "--as", "director-canonical").returncode == 0
    out, err = w.communicate(timeout=WAIT_BOUND)
    assert w.returncode == 0 and out.strip() == "ran", err


def test_wait_held_times_out_while_another_holds_the_slot(isolated):
    granted("alpha")
    queue_up("bravo")
    r = slot("wait", "--held", "--as", "bravo", "--timeout", "0.5", "--interval", "0.1", "--", "sh", "-c", "echo ran")
    assert r.returncode == 3 and "ran" not in r.stdout and "held by alpha" in r.stderr, r.stderr


def test_wait_held_refuses_a_caller_neither_holding_nor_queued(isolated):
    r = slot("wait", "--held", "--as", "alpha", "--timeout", "5", "--interval", "0.1", "--", "sh", "-c", "echo ran")
    assert r.returncode == 1 and "ran" not in r.stdout and "request the slot first" in r.stderr, r.stderr


def test_wait_held_ends_when_the_request_is_withdrawn(isolated):
    queue_up("bravo")
    w = wait_bg("--held", "--as", "bravo", "--timeout", "20", "--interval", "0.1", "--", "sh", "-c", "echo ran")
    time.sleep(0.6)
    assert slot("release", "bravo", "--as", "bravo").returncode == 0
    out, err = w.communicate(timeout=WAIT_BOUND)
    assert w.returncode == 1 and "ran" not in out and "request the slot first" in err, err


def test_wait_held_with_no_arbiter_goes_once_the_request_takes_the_free_slot(isolated, monkeypatch):
    monkeypatch.setenv("STUB_DECL", "none")
    queue_up("bravo")
    r = slot("wait", "--held", "--as", "bravo", "--timeout", "2", "--interval", "0.1", "--", "sh", "-c", "echo ran")
    assert r.returncode == 0 and r.stdout.strip() == "ran", r.stderr


def test_wait_held_usage_errors(isolated):
    assert slot("wait", "--held", "--free", "--as", "alpha").returncode == 2
    r = slot("wait", "--held", "--timeout", "1")   # no name: no --as, no session
    assert r.returncode == 2 and "--held" in r.stderr, r.stderr


if __name__ == "__main__":
    sys.exit(pytest.main([__file__, "-q", "-p", "no:cacheprovider"]))
