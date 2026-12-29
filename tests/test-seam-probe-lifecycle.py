#!/usr/bin/env -S uv run --script
# /// script
# requires-python = ">=3.15"
# dependencies = ["pytest==8.4.2", "pytest-xdist==3.8.0"]
# ///
"""Tests for seam-probe, one of its three suites: bootstrap-timeout, `session term`, the session-lifecycle
cases (idle-holders and its kin, on a fake clock), completion-hold and attached-stop, each end to end
against the fake `claude`. Split from `test-seam-probe.py` to keep each suite under the apply's
one-suite budget (the split and what is shared: `seam_probe_lib.py`'s docstring). As there, every
fixture lives under a temp sandbox root, so nothing touches a real repository or starts Claude Code.
"""
import json
import re
import os
import shlex
import shutil
import signal
import subprocess
import sys
import time
from pathlib import Path

import pytest

from own_process import bystander, signal_if_ours, survives

# The shared fixtures and helpers (seam_probe_lib.py). Registered first, so its asserts report
# their values as a test's own do.
pytest.register_assert_rewrite("seam_probe_lib")
import seam_probe_lib  # noqa: E402
from seam_probe_lib import (  # noqa: E402
    EMPTY_ROSTER, LIVE, PLAIN, SHIPPED, UUID_A, calls, create_hook, env, fake, install_plugin,
    make_suite, process_env, python_shebang, rows, shipped, sp, summary, tool, trust, own_row,
)


# ---- bootstrap-timeout, end to end against the fakes -------------------------------------------

BTM = "seams/worktree-takeover/btm"
# The fake runs each WorktreeCreate hook under the timeout the plugin declares, as Claude Code does,
# and kills it there (the fake claude's subagent()). The install-past-timeout plant has to be
# killed by that clock, so a run of it lasts the whole timeout: no event can stand in for a timeout
# that must expire. Every other creation, planted or not, must finish, and its outcome must not
# depend on how long it took: on a loaded work Mac an unplanted control's pre-start took 19 s and
# outlasted a 10 s timeout (measured 2026-11-30). So each test names the creations the fake
# enforces the timeout on (FAKE_HOOK_ENFORCED), and only the plant's creation is enforced: the
# others run unbounded, and load can only slow them. The declared timeout is still the one read and
# recorded in every reason. It costs BTM_TIMEOUT, once, in the red of the plant. The plant's
# creation is killed when the timeout expires, so any timeout that has expired by then gives the same
# outcome: load can only make a creation that is enforced run out sooner, never let the plant finish,
# since it sleeps for the timeout plus 30 s. The timeout is 2 s (it was 10) for that reason.
BTM_TIMEOUT = 2


def btm(fake, timeout=BTM_TIMEOUT):
    shipped(fake)
    trust(fake, fake["sandbox"] / BTM)
    install_plugin(fake, create_hook(timeout))
    return fake


def btm_tool(fake, verb, enforce="", extra=None):
    """seam-probe <verb> on the case, the fake enforcing the hook's timeout on ENFORCE's creations
    (comma-separated, 1-based; empty: none)."""
    return tool(fake, verb, "worktree-takeover", "bootstrap-timeout", "--yes",
                extra_env={"FAKE_HOOK_ENFORCED": enforce, **(extra or {})})


def test_bootstrap_timeout_case(fake):
    btm(fake)
    r = btm_tool(fake, "run")
    assert r.returncode == 4 and r.stdout.count("NOT-SEEN-RED") == 2, r.stdout + r.stderr
    s = summary(fake)
    # The timeout is the one the plugin declares, read from its file, and recorded in each reason.
    assert s.count(f"the {BTM_TIMEOUT}s timeout (declared, plugin abc123, cache/worktrunk/worktrunk/abc123/hooks/hooks.json)") == 2, s
    assert str(fake["cfg"]) not in s
    assert "cache entries at the start: 0" in s and "cache entries at the start: 1" in s
    (launch,) = [c for c in calls(fake) if "--bg" in c["argv"]]
    a = launch["argv"]
    assert a[a.index("--model") + 1] == "sonnet" and a[-1].count("isolation parameter") == 1
    # The plant sleeps through creation 2, the cold arm's; the control's and the warm arm's run unbounded.
    r = btm_tool(fake, "red", enforce="2")
    assert r.returncode == 0, r.stdout + r.stderr
    # install-past-timeout is read on the cold arm alone; control-fails on both.
    assert r.stdout.count(" RED ") == 3 and f"timed out after {BTM_TIMEOUT}s" in r.stdout, r.stdout
    assert btm_tool(fake, "run").returncode == 0
    assert rows(fake) == [] and not (fake["sandbox"] / BTM).exists()


@pytest.mark.parametrize("extra,code,needle", [
    ({"FAKE_BOOTSTRAP_NOCACHE": "1"}, 4, "the cache was not warm"),
    ({"FAKE_BOOTSTRAP_RC": "1"}, 3, "the install itself failed (exit 1)"),
])
def test_bootstrap_timeout_readings(fake, extra, code, needle):
    btm(fake)
    r = btm_tool(fake, "run", extra=extra)
    assert r.returncode == code and needle in summary(fake), r.stdout


def test_bootstrap_timeout_a_slow_unplanted_hook_still_passes(fake):
    # Every hook held back 2 s against a declared 1 s, as the work Mac's load held an unplanted
    # control 19 s against 10: unenforced, the control and both arms pass, each reason saying the
    # install ran past the timeout read (red while the fake enforced the timeout on every creation).
    btm(fake, timeout=1)
    r = btm_tool(fake, "run", extra={"FAKE_BOOTSTRAP_LAG": "2"})
    s = summary(fake)
    assert r.returncode == 4 and r.stdout.count("NOT-SEEN-RED") == 2 and "timed out" not in s, r.stdout + s
    assert s.count("it ran past that timeout") == 2, s


def test_bootstrap_timeout_skips_without_the_plugin_or_its_grants(fake):
    shipped(fake)
    trust(fake, fake["sandbox"] / BTM)
    r = tool(fake, "run", "worktree-takeover", "bootstrap-timeout", "--yes")
    assert r.returncode == 6 and "plugin is not installed" in summary(fake), r.stdout
    install_plugin(fake, create_hook(2))
    r = tool(fake, "run", "worktree-takeover", "bootstrap-timeout", "--yes", extra_env={"FAKE_WT_UNAPPROVED": "1"})
    assert r.returncode == 6 and "config approvals add" in summary(fake) and not calls(fake, "--bg"), r.stdout


def test_bootstrap_timeout_is_heavy():
    data, errs = sp.load(SHIPPED / "worktree-takeover")
    assert not errs and sp.get_case(data, "bootstrap-timeout").get("heavy") is True


def test_red_of_a_heavy_case_waits_for_the_slot(env, tmp_path):
    d = make_suite(env, {"c": ('touch "$SEAM_PROBE_SUITE_DIR/ran"\n"$sp" verdict FAIL x\n', '"none"')})
    (d / "suite.toml").write_text((d / "suite.toml").read_text() + "heavy = true\n")
    fake = tmp_path / "bin"
    fake.mkdir()
    (fake / "fleet-slot").write_text("#!/bin/sh\necho 'held by someone-else'\nexit 1\n")
    (fake / "fleet-slot").chmod(0o755)
    r = tool(env, "red", "s", "c", "--yes", extra_env={"PATH": f"{fake}:{os.environ['PATH']}"})
    assert r.returncode == 6 and "someone-else" in r.stdout and not (d / "ran").exists(), r.stdout


# ---- session term ------------------------------------------------------------------------------

SLEEPER = "import time\nwhile True: time.sleep(0.05)"
DEAF = "import signal, time\nsignal.signal(signal.SIGTERM, signal.SIG_IGN)\nprint('ready', flush=True)\nwhile True: time.sleep(0.05)"
# A session whose SIGTERM handler takes 1 s before it exits, as a handler can on a loaded machine.
SLOW = ("import signal, sys, time\ndef h(*_):\n    time.sleep(1)\n    sys.exit(0)\nsignal.signal(signal.SIGTERM, h)\n"
        "print('ready', flush=True)\nwhile True: time.sleep(0.05)")


PROCS = []


@pytest.fixture(autouse=True)
def _reap_processes():
    yield
    while PROCS:
        pr = PROCS.pop()
        pr.kill()
        pr.wait()


def term_env(fake, tmp_path, code, session=True):
    """A real process running CODE, a pid record naming it for session `own`, and a ledger for it.
    Returns the process; a test waits for it."""
    pr = subprocess.Popen([sys.executable, "-c", code], stdout=subprocess.PIPE, text=True)
    PROCS.append(pr)
    if "ready" in code:
        assert pr.stdout.readline().strip() == "ready"
    e = process_env(fake, tmp_path, {"1.json": {"pid": pr.pid, "sessionId": UUID_A, "status": "idle"}} if session else {}, EMPTY_ROSTER)
    fake["env"].update(e)
    own_row(fake, e["SEAM_PROBE_RUN"])
    # TERM_WAIT bounds each of `session term`'s two waits, for the process to end after SIGTERM and
    # again after SIGKILL. Each wait ends as soon as the process is gone, so 30 s costs nothing when
    # it ends at once: a bound on failure, not a race. 0.6 s was one, lost to a slow handler (SLOW).
    # A process that ignores SIGTERM always runs the first wait out, so its test sets a shorter one.
    fake["env"]["SEAM_PROBE_TERM_WAIT"] = "30"
    return pr


def term(fake):
    return tool(fake, "session", "term", "own")


def ledger_kinds(fake, kind):
    return [json.loads(x) for x in Path(fake["env"]["SEAM_PROBE_RUN"]).read_text().splitlines() if json.loads(x).get("kind") == kind]


# A pid cannot be made to change hands on demand, so these cases run `session term` in process with a
# stand-in for the start-time read, against a real process the case started.
IDENTITY_WAIT = "0.2"


def identity_term(fake, tmp_path, monkeypatch, code, start):
    pr = term_env(fake, tmp_path, code)
    for k, v in fake["env"].items():
        monkeypatch.setenv(k, v)
    monkeypatch.setenv("SEAM_PROBE_TERM_WAIT", IDENTITY_WAIT)
    sent, real = [], os.kill

    def kill(pid, sig):
        if pid == pr.pid and sig:
            sent.append(sig)
        return real(pid, sig)
    monkeypatch.setattr(os, "kill", kill)
    monkeypatch.setattr(sp, "process_start", lambda pid, *a: start(sent), raising=False)
    monkeypatch.setattr(sp, "own_session", lambda name: {"id": "abc123", "sessionId": UUID_A, "cwd": str(tmp_path)})
    monkeypatch.setattr(sp, "ledger_append", lambda entry: None)
    monkeypatch.setattr(sp, "remove_row", lambda name, sid: (0, ""))
    return pr, sent, sp.prim_session_term("own")


def test_session_term_sends_nothing_to_a_pid_that_changed_hands(fake, tmp_path, monkeypatch, capsys):
    reads = []
    pr, sent, rc = identity_term(fake, tmp_path, monkeypatch, SLEEPER,
                                 lambda sent: reads.append(1) or str(min(len(reads), 2)))
    assert sent == [] and rc == 0 and pr.poll() is None, (sent, rc, capsys.readouterr().out)
    assert "no signal was sent" in capsys.readouterr().out


def test_session_term_sends_no_kill_to_a_pid_that_changed_hands(fake, tmp_path, monkeypatch, capsys):
    pr, sent, rc = identity_term(fake, tmp_path, monkeypatch, DEAF, lambda sent: "2" if sent else "1")
    assert sent == [signal.SIGTERM] and rc == 0 and pr.poll() is None, (sent, rc, capsys.readouterr().out)


def test_session_term_sends_no_kill_where_the_start_time_cannot_be_read(fake, tmp_path, monkeypatch, capsys):
    pr, sent, rc = identity_term(fake, tmp_path, monkeypatch, DEAF, lambda sent: "")
    out = capsys.readouterr().out
    assert sent == [signal.SIGTERM] and rc == 3 and pr.poll() is None, (sent, rc, out)
    assert "SIGKILL not sent" in out, out


def test_session_term_sends_no_kill_where_the_start_time_stops_being_readable(fake, tmp_path, monkeypatch, capsys):
    pr, sent, rc = identity_term(fake, tmp_path, monkeypatch, DEAF, lambda sent: "" if sent else "1")
    assert sent == [signal.SIGTERM] and rc == 3 and pr.poll() is None, (sent, rc, capsys.readouterr().out)


def test_session_term_reads_a_process_that_ends_during_the_last_read_as_gone(fake, tmp_path, monkeypatch, capsys):
    # After TERM, the first read is the wait's last look and the second the one before KILL: the process
    # ends during that one.
    reads, procs, real_kill = [], [], os.kill

    def start(sent):
        if not sent:
            return "1"
        reads.append(1)
        if len(reads) < 2:
            return "1"
        real_kill(procs[0].pid, signal.SIGKILL)     # the case's os.kill records sends
        procs[0].wait()
        return ""
    real = term_env
    monkeypatch.setitem(globals(), "term_env", lambda *a: procs.append(real(*a)) or procs[-1])
    monkeypatch.setitem(globals(), "IDENTITY_WAIT", "0.000001")
    pr, sent, rc = identity_term(fake, tmp_path, monkeypatch, DEAF, start)
    out = capsys.readouterr().out
    assert sent == [signal.SIGTERM] and rc == 0 and "gone" in out, (sent, rc, out)


def stale_record(fake, tmp_path, started_ms):
    """A real process and a record naming it for session `own`, with no procStart and STARTED_MS as the
    session's start."""
    pr = subprocess.Popen([sys.executable, "-c", SLEEPER])
    PROCS.append(pr)
    record = {"pid": pr.pid, "sessionId": UUID_A, "status": "idle", "startedAt": started_ms}
    fake["env"].update(process_env(fake, tmp_path, {"1.json": record}, EMPTY_ROSTER))
    own_row(fake, fake["env"]["SEAM_PROBE_RUN"])
    return pr


def test_session_term_signals_no_process_that_started_after_its_record(fake, tmp_path):
    pr = stale_record(fake, tmp_path, 1000)
    r = term(fake)
    assert r.returncode == 3 and "no live pid record" in r.stdout and pr.poll() is None, r.stdout + r.stderr


def test_session_term_stops_a_process_older_than_its_record(fake, tmp_path):
    pr = stale_record(fake, tmp_path, int(time.time() * 1000) + 1000)
    r = term(fake)
    assert pr.wait(timeout=5) == -signal.SIGTERM and r.returncode == 0, r.stdout + r.stderr


# communicate can reap the case script before Ctrl-C is raised. A number cannot be made to be reused on
# demand: a stand-in Popen carries the number of a group this test started, or of an empty one.
@pytest.mark.parametrize("held", [True, False])
def test_ctrl_c_after_the_case_script_is_reaped_signals_no_stranger_and_still_cleans_up(tmp_path, monkeypatch, held):
    other = subprocess.Popen(["sleep", "30"], start_new_session=True)
    PROCS.append(other)
    if not held:
        other.kill()
        other.wait()

    class Reaped:
        pid, returncode = other.pid, None

        def communicate(self, timeout=None):
            if self.returncode is None:
                self.returncode = -2
                raise KeyboardInterrupt
            return "", None
    cleaned = []
    monkeypatch.setattr(sp.subprocess, "Popen", lambda *a, **k: Reaped())
    monkeypatch.setattr(sp, "person_terminal", lambda: None)
    monkeypatch.setattr(sp, "cleanup", lambda *a: cleaned.append(a) or [])
    with pytest.raises(sp.Interrupted):
        sp.run_one(tmp_path, {"id": "c", "script": "c.sh", "minutes": 1}, "none", None, tmp_path, tmp_path, False, "")
    assert cleaned
    if held:
        with pytest.raises(subprocess.TimeoutExpired):
            other.wait(timeout=1)


def test_a_start_time_is_read_with_and_without_proc(tmp_path):
    for proc in (Path("/proc"), tmp_path / "no-proc"):
        first = sp.process_start(os.getpid(), proc)
        assert first and first == sp.process_start(os.getpid(), proc), (proc, first)


def test_session_term_sigterm_is_enough_then_rm_runs(fake, tmp_path):
    pr = term_env(fake, tmp_path, SLEEPER)
    r = term(fake)
    assert pr.wait(timeout=5) == -signal.SIGTERM
    assert r.returncode == 0 and "SIGTERM was enough" in r.stdout and "claude rm abc123 exit 0" in r.stdout, r.stdout + r.stderr
    assert [c["argv"] for c in calls(fake, "rm")] == [["rm", "abc123"]]
    t = ledger_kinds(fake, "session-term")
    assert len(t) == 1 and t[0]["pid"] == pr.pid and t[0]["killed"] is False and t[0]["rm_rc"] == 0


def test_session_term_a_slow_handler_is_still_ended_by_sigterm(fake, tmp_path):
    pr = term_env(fake, tmp_path, SLOW)
    r = term(fake)
    assert pr.wait(timeout=5) == 0
    assert r.returncode == 0 and "SIGTERM was enough" in r.stdout, r.stdout + r.stderr
    assert ledger_kinds(fake, "session-term")[0]["killed"] is False


def test_session_term_a_process_that_ignores_term_gets_kill(fake, tmp_path):
    pr = term_env(fake, tmp_path, DEAF)
    fake["env"]["SEAM_PROBE_TERM_WAIT"] = "3"   # run out in full: SIGTERM is ignored; the wait after SIGKILL ends at once
    r = term(fake)
    pr.wait(timeout=5)
    assert r.returncode == 0 and "SIGKILL was needed" in r.stdout, r.stdout + r.stderr
    assert pr.returncode == -signal.SIGKILL and ledger_kinds(fake, "session-term")[0]["killed"] is True
    assert len(calls(fake, "rm")) == 1


def test_session_term_without_a_live_pid_record_is_inconclusive_and_removes_nothing(fake, tmp_path):
    pr = term_env(fake, tmp_path, SLEEPER, session=False)
    r = term(fake)
    assert r.returncode == 3 and "no live pid record" in r.stdout, r.stdout + r.stderr
    assert not calls(fake, "rm") and pr.poll() is None   # nothing signaled, nothing removed
    assert not ledger_kinds(fake, "session-term")


def test_session_term_a_process_that_survives_kill_is_inconclusive(fake, tmp_path, monkeypatch, capsys):
    e = process_env(fake, tmp_path, {"1.json": {"pid": LIVE, "sessionId": UUID_A, "status": "idle"}}, EMPTY_ROSTER)
    # No signal reaches the process, so both waits always run out: the shortest costs least.
    for k, v in {**fake["env"], **e, "SEAM_PROBE_TERM_WAIT": "0.2"}.items():
        monkeypatch.setenv(k, v)
    own_row(fake, e["SEAM_PROBE_RUN"])
    monkeypatch.setenv("SEAM_PROBE_FIXTURES", fake["env"]["SEAM_PROBE_FIXTURES"])
    sent = []
    # signals reach nothing; signal 0 is the existence probe (macOS), which finds the pid alive
    monkeypatch.setattr(sp.os, "kill", lambda pid, sig: sig and sent.append(sig))
    assert sp.main(["session", "term", "own"]) == 3
    assert "still present after SIGTERM and SIGKILL" in capsys.readouterr().out
    assert sent == [signal.SIGTERM, signal.SIGKILL] and not calls(fake, "rm")


def test_session_term_keeps_the_whole_rm_output_and_a_failed_rm_exits_1(fake, tmp_path):
    pr = term_env(fake, tmp_path, SLEEPER)
    fake["env"]["FAKE_CLAUDE_RM"] = "refuse-once"
    r = term(fake)
    pr.wait(timeout=5)
    assert r.returncode == 1 and "exit 1" in r.stdout, r.stdout + r.stderr
    kept = (Path(fake["env"]["SEAM_PROBE_RUN"]).parent / "session-case-own-rm.txt").read_text()
    assert "exit 1" in kept and "--force-remove-worktree wt-0042" in kept
    assert "WorktreeRemove hook failed" in ledger_kinds(fake, "session-rm")[0]["output"]


def test_session_term_is_listed_in_the_help():
    assert "session term NAME" in sp.EPILOG


def test_manual_without_a_terminal_is_refused_and_auto_records_it(fake, tmp_path):
    ledger = tmp_path / "m.jsonl"
    e = dict(fake["env"], SEAM_PROBE_RUN=str(ledger))
    r = subprocess.run([str(PLAIN), "manual", "open it"], capture_output=True, text=True, env=e,
                       stdin=subprocess.DEVNULL, start_new_session=True, timeout=30)   # no controlling terminal
    assert r.returncode == 2 and "needs a terminal" in r.stderr and not ledger.exists(), r.stdout + r.stderr
    r = tool(fake, "manual", "open it", extra_env={"SEAM_PROBE_RUN": str(ledger), "SEAM_PROBE_MANUAL_AUTO": "1"})
    assert r.returncode == 0 and "MANUAL STEP: open it" in r.stdout, r.stdout + r.stderr
    assert json.loads(ledger.read_text())["text"] == "open it"
    # The stand-in for what a person does runs first, with the instruction in its environment.
    out = tmp_path / "stand-in.txt"
    r = tool(fake, "manual", "open it", extra_env={"SEAM_PROBE_RUN": str(ledger), "SEAM_PROBE_MANUAL_AUTO": "1",
                                                    "SEAM_PROBE_MANUAL_AUTO_RUN": f'printf %s "$SEAM_PROBE_MANUAL_TEXT" > {out}'})
    assert r.returncode == 0 and out.read_text() == "open it", r.stdout + r.stderr



def run_on_a_pty(env, *args, answer=True, timeout=60):
    """Run the tool as a person does: its own session, with a pseudo-terminal as its controlling
    terminal and stdin/stdout. Enter is typed each time a manual step's prompt appears. Returns the
    exit status and what the terminal showed."""
    import fcntl, pty, select, termios
    master, slave = pty.openpty()
    def ctty():
        fcntl.ioctl(0, termios.TIOCSCTTY, 0)
    pr = subprocess.Popen([str(PLAIN), *args], stdin=slave, stdout=slave, stderr=slave,
                          env=env["env"], start_new_session=True, preexec_fn=ctty)
    os.close(slave)
    shown, answered, end = b"", 0, time.monotonic() + timeout
    while time.monotonic() < end:
        r, _, _ = select.select([master], [], [], 0.5)
        if r:
            try:
                chunk = os.read(master, 4096)
            except OSError:
                break
            if not chunk:
                break
            shown += chunk
            if answer and shown.count(b"press Enter when done") > answered:
                answered += 1
                os.write(master, b"\n")
        elif pr.poll() is not None:
            break
    pr.wait(timeout=10)
    os.close(master)
    return pr.returncode, shown.decode(errors="replace")


def test_a_manual_step_in_a_case_reaches_the_persons_terminal(env):
    # The case script runs in its own session, as every case does, so it has no controlling
    # terminal of its own: the prompt must still reach the person's terminal and read their Enter.
    body = '"$sp" manual "attach it" || { "$sp" verdict FAIL "the manual step was refused"; exit 0; }\n' \
           '"$sp" verdict PASS "the person answered"\n'
    make_suite(env, {"c": (body, '"none"')})
    _, shown = run_on_a_pty(env, "run", "s", "--yes")
    run_dir = max((env["state"] / "s").iterdir(), key=lambda p: p.name)
    summary = (run_dir / "summary.txt").read_text()
    # The verdict's reason says which branch the script took; a run never seen red reads
    # NOT-SEEN-RED whatever its verdict, so the reason is what is checked.
    assert "MANUAL STEP: attach it" in shown, shown
    assert "the person answered" in summary and "refused" not in summary, shown + summary


def test_the_terminal_handed_to_a_case_is_its_device_not_dev_tty(env):
    # On macOS a /dev/tty descriptor is resolved against the caller's controlling terminal at each
    # write, so in the case's own session it fails with EIO; on Linux the same descriptor works. The
    # test above is therefore blind on Linux to a /dev/tty hand-down, and this one is not: it reads
    # the handed descriptor's name, which is "/dev/tty" on both systems when that is what was opened.
    body = ('name=$(python3 -c \'import os; print(os.ttyname(int(os.environ["SEAM_PROBE_TTY_FD"])))\')\n'
            '"$sp" verdict PASS "handed: $name"\n')
    make_suite(env, {"c": (body, '"none"')})
    run_on_a_pty(env, "run", "s", "--yes")
    run_dir = max((env["state"] / "s").iterdir(), key=lambda p: p.name)
    summary = (run_dir / "summary.txt").read_text()
    assert "handed: " in summary, summary
    handed = summary.split("handed: ", 1)[1].split()[0]
    assert handed.startswith("/dev/") and handed != "/dev/tty", summary


def test_manual_called_directly_on_a_terminal_reads_the_enter(env, tmp_path):
    # Outside a case there is no handed-down terminal and /dev/tty is opened; a text-mode "r+"
    # open of a tty is refused by Python, so this is the other path that must reach the person.
    ledger = tmp_path / "m.jsonl"
    rc, shown = run_on_a_pty({"env": dict(env["env"], SEAM_PROBE_RUN=str(ledger))}, "manual", "open it")
    assert rc == 0 and "MANUAL STEP: open it" in shown, shown
    assert json.loads(ledger.read_text())["text"] == "open it"

# ---- the session-lifecycle cases, end to end against the fakes -----------------------------------
# The cases write a record and decide nothing; classify.py judges every verdict from it, and each of
# its branches is tested with no clock in test-seam-probe-classify.py. What is tested here is the
# plumbing: that a run launches, reads holders and polls, that its record holds what it saw, that the
# run's verdicts are classify.py's own judgment of that record (agree, below), and that each
# declared plant comes out as declared. No outcome asserted here may be one machine load can change,
# so each is one of:
#   - a verdict decided before polling (a holder, a first turn, the trust check), which no clock
#     reaches;
#   - a coarse verdict tied to an event: a session held for good is present until the run decides
#     it, and a session the fake supervisor stops is stopped only after the case's first look (the
#     stop waits for the record's first `round`; SUPERVISOR, in the fake claude). So the control is
#     always seen present and then stopped, however long the launches before the first look took;
#   - the record's plumbing: header, config, launches and prompts, rounds, codewords.
# Fine verdicts are not asserted here. Whether shell and turn stop within the tolerance of the
# control's idle duration depends on how far apart the launches were, which load moves: once the
# first look comes after every arm's idle has run out, every arm stops at that look, and an arm
# launched later reads "sooner" than the control. The classifier tests hold a row for each such
# reason. The setup before the first look was measured at 1.8 s at a load of 16 on a Linux
# workstation (2026-11-21), and at over 24 s for five launches on a Mac running every suite 8 wide
# (2026-11-22); waiting on the look makes that duration irrelevant to every stop.
#
# A run polls until every watched arm is decided, so a test that decides early takes a cap of 600 s,
# a hang guard that costs nothing when the run passes. A test whose outcome is read at the cap (a
# session present at the cap; a control that never stops) cannot wait on an event, because the cap
# is the outcome. A never-stopping control needs only the one round every run writes before its cap
# check, so its cap is free. A session present at the cap needs the control seen stopped before it,
# which takes two rounds after its idle: those tests idle the control 5 s and cap the run at 20 s.
# Every time here is the fake clock's (below), on which setup takes none, so a cap or an idle time
# costs rounds rather than seconds; until 2026-11-30 they were real, and this cap was 90 s to
# outlast the worst setup measured.
#
# The fake models the supervisor as measured (SUPERVISOR, in the fake claude): a session's pid record
# goes FAKE_CLAUDE_IDLE seconds after its last turn ended, and not before the case's first look; a
# running background command holds nothing; a delivered completion and a pending job hold it; a job
# that fires is a turn and holds nothing after. The release command is shortened to `sleep 1` in a
# copy of the shipped suite.

# The fake clock, which every idle test runs on (SEAM_PROBE_CLOCK; idle-lib.sh's `now` and `nap`).
# Virtual time is in FAKE_CLOCK_DIR/t, started at the test's real start so transcript stamps and
# cron minutes stay well formed, and only the case's `sleep` advances it. Each fake supervisor is
# registered in FAKE_CLOCK_DIR/sup/ with the latest time by which it has acted on everything due
# (SUPERVISOR, in the fake claude); `sleep` returns once each has caught up with the new time or
# ended. That barrier is what makes a cap or an idle time an event: without it the case could look
# in the instant before a supervisor removes a session its model has stopped. Past
# FAKE_CLOCK_BARRIER real seconds it writes FAKE_CLOCK_DIR/fault, naming the supervisor behind, and
# fails; the fixture reports a fault, so a lag never reads as a verdict.
FAKE_CLOCK = r"""#!/usr/bin/env python3
import os, sys, time
d = os.environ["FAKE_CLOCK_DIR"]
def get():
    with open(os.path.join(d, "t")) as fh: return float(fh.read())
if sys.argv[1:2] == ["now"]:
    print("%.3f" % get()); sys.exit(0)
if sys.argv[1:2] != ["sleep"] or len(sys.argv) != 3:
    print("fake clock: usage: now | sleep SECONDS", file=sys.stderr); sys.exit(2)
t = float("%.3f" % (get() + float(sys.argv[2])))   # the value written, or an exact ack reads as behind
with open(os.path.join(d, ".t"), "w") as fh: fh.write("%.3f" % t)
os.replace(os.path.join(d, ".t"), os.path.join(d, "t"))
bound, sup = time.time() + float(os.environ.get("FAKE_CLOCK_BARRIER", "30")), os.path.join(d, "sup")
while True:
    behind = []
    for n in os.listdir(sup):
        try:
            with open(os.path.join(sup, n)) as fh: v = float(fh.read())
        except (OSError, ValueError): continue   # ended between the listing and the read
        if v < t: behind.append(n)
    if not behind: sys.exit(0)
    if time.time() > bound:
        with open(os.path.join(d, "fault"), "a") as fh: fh.write("at %.3f, behind: %s\n" % (t, " ".join(behind)))
        print("fake clock: %s did not catch up with %.3f" % (" ".join(behind), t), file=sys.stderr); sys.exit(3)
    time.sleep(0.005)
"""


def fake_clock(fake, tmp_path):
    """Puts FAKE's runs on a fake clock of their own; returns its directory."""
    d = tmp_path / "fake-clock"
    (d / "sup").mkdir(parents=True)
    (d / "t").write_text("%.3f" % time.time())
    py = tmp_path / "fake-clock.py"
    py.write_text(python_shebang(FAKE_CLOCK))
    py.chmod(0o755)
    exe = tmp_path / "fake-clock-bin"
    exe.write_text(CLOCK_NOW.format(py=shlex.quote(str(py))))
    exe.chmod(0o755)
    fake["env"].update({"SEAM_PROBE_CLOCK": str(exe), "FAKE_CLOCK_DIR": str(d)})
    return d


# The clock's command. `now`, most of its calls, is the file's value, read by the shell without
# starting Python (the file holds what FAKE_CLOCK's `now` prints: every writer writes "%.3f");
# anything else is FAKE_CLOCK's.
CLOCK_NOW = """#!/bin/sh
if [ "$#" -eq 1 ] && [ "$1" = now ]; then
  IFS= read -r t < "$FAKE_CLOCK_DIR/t" || [ -n "$t" ] || exit 1
  printf '%s\\n' "$t"
  exit 0
fi
exec {py} "$@"
"""


def test_the_clock_commands_now_is_what_the_python_clock_prints(tmp_path):
    d = fake_clock({"env": {}}, tmp_path)
    env = dict(os.environ, FAKE_CLOCK_DIR=str(d))
    for v in ("%.3f" % time.time(), "1796057134.364", "5.000"):
        (d / "t").write_text(v)
        got = subprocess.run([str(tmp_path / "fake-clock-bin"), "now"], env=env, capture_output=True, text=True)
        assert (got.returncode, got.stdout) == (0, clock_call(d, "now").stdout), (v, got)
    # Anything but a bare `now` goes to the python clock: its answer to extra words, and its refusal.
    got = subprocess.run([str(tmp_path / "fake-clock-bin"), "now", "x"], env=env, capture_output=True, text=True)
    assert (got.returncode, got.stdout) == (0, clock_call(d, "now", "x").stdout), got
    got = subprocess.run([str(tmp_path / "fake-clock-bin"), "later"], env=env, capture_output=True, text=True)
    assert got.returncode == 2 and "usage" in got.stderr, got


def clock_call(d, *args, barrier="30"):
    env = dict(os.environ, FAKE_CLOCK_DIR=str(d), FAKE_CLOCK_BARRIER=barrier)
    return subprocess.run([sys.executable, "-c", FAKE_CLOCK, *args], env=env, capture_output=True, text=True,
                          check=False, timeout=60)


def test_fake_clock_waits_for_every_supervisor_to_catch_up(tmp_path):
    d = fake_clock({"env": {}}, tmp_path)
    t0 = float((d / "t").read_text())
    (d / "sup" / "a").write_text("%.3f" % t0)

    def catch_up():
        time.sleep(0.5)
        (d / "sup" / "a").write_text("%.3f" % (t0 + 10))
    import threading
    th = threading.Thread(target=catch_up)
    started = time.time()
    th.start()
    r = clock_call(d, "sleep", "10")
    th.join()
    assert r.returncode == 0 and time.time() - started >= 0.5, (r.returncode, r.stderr)
    assert float(clock_call(d, "now").stdout) == pytest.approx(t0 + 10)


def test_fake_clock_compares_an_acknowledgment_with_the_time_it_wrote(tmp_path):
    # 1796057134.364 + 0.2 is 1796057134.5640001 in floating point (about one advance in seven at
    # epoch scale); the clock writes 1796057134.564, and a supervisor that acknowledges what it read
    # must release the wait (it once read as behind until the bound, on every such advance).
    d = fake_clock({"env": {}}, tmp_path)
    (d / "t").write_text("1796057134.364")
    (d / "sup" / "a").write_text("1796057134.364")

    def ack():
        while (d / "t").read_text() == "1796057134.364":
            time.sleep(0.01)
        (d / "sup" / "a").write_text((d / "t").read_text())
    import threading
    th = threading.Thread(target=ack)
    th.start()
    r = clock_call(d, "sleep", "0.2", barrier="2")
    th.join()
    assert r.returncode == 0 and not (d / "fault").exists(), r.stderr


def test_fake_clock_fails_loudly_naming_a_supervisor_that_never_catches_up(tmp_path):
    d = fake_clock({"env": {}}, tmp_path)
    (d / "sup" / "stuck").write_text("0")
    (d / "sup" / "gone").write_text("not a number")   # an unreadable entry is one that ended
    r = clock_call(d, "sleep", "5", barrier="0.3")
    assert r.returncode == 3 and "stuck" in r.stderr and "gone" not in r.stderr, r.stderr
    assert "behind: stuck" in (d / "fault").read_text()


IDL = "seams/session-lifecycle/idl"
CPH = "seams/session-lifecycle/cph"
CLASSIFY = SHIPPED / "session-lifecycle" / "classify.py"
EARLY_CAP = 600   # a hang guard for a run that decides early: it ends once every arm is decided
AT_CAP = 20       # a run whose outcome is read at the cap: see above
# Virtual seconds between the case's rounds: a fifth of the run's tolerance (2 s at the usual 10 s).
# A test's real time is its rounds times the real cost of one (about half a second measured alone:
# the case's python3 and seam-probe calls), not its virtual span, so the poll is as coarse as the
# tolerance allows.
POLL_PER_TOLERANCE = 0.2


def only_plant(toml, case, plant):
    """suite.toml with CASE's plants cut to PLANT, so one test runs one plant (`red` runs every
    plant a case declares, and has no option to pick one)."""
    text = toml.read_text()
    parts = text.split("[[case]]")
    for i, part in enumerate(parts):
        if f'id = "{case}"' in part.split("\n", 2)[1]:
            keep = [ln for ln in part.splitlines(keepends=True)
                    if not ln.lstrip().startswith("{ id = ") or f'id = "{plant}"' in ln]
            parts[i] = "".join(keep)
    toml.write_text("[[case]]".join(parts))
    assert f'id = "{plant}"' in toml.read_text()


def idle(fake, tmp_path, stop_after=None, idle_s=20, release_s=1, cap=EARLY_CAP, records=None, tolerance=10, margin=20,
         plant=None, case="idle-holders"):
    suites = tmp_path / "idle-suites"
    shutil.copytree(SHIPPED / "session-lifecycle", suites / "session-lifecycle")
    toml = suites / "session-lifecycle/suite.toml"
    assert 'release = "sleep 900"' in toml.read_text()
    toml.write_text(toml.read_text().replace('release = "sleep 900"', f'release = "sleep {release_s}"'))
    if plant:
        only_plant(toml, case, plant)
    recs = tmp_path / "pidrecs"
    recs.mkdir()
    for n, text in (records or {}).items():
        (recs / n).write_text(text)
    roster = tmp_path / "roster.json"
    roster.write_text(json.dumps({"workers": {}}))
    fake["env"].update({
        "SEAM_PROBE_SUITES": str(suites), "SEAM_PROBE_PID_RECORDS": str(recs), "SEAM_PROBE_DAEMON_ROSTER": str(roster),
        "FAKE_CLAUDE_LIVE_PID": str(os.getpid()), "FAKE_CLAUDE_IDLE": str(idle_s),
        "FAKE_CLAUDE_STOP_AFTER": json.dumps(stop_after or {}),
        "SEAM_PROBE_IDLE_POLL": str(tolerance * POLL_PER_TOLERANCE), "SEAM_PROBE_IDLE_MARGIN": str(margin), "SEAM_PROBE_IDLE_TOLERANCE": str(tolerance),
        "SEAM_PROBE_IDLE_CAP": str(cap), "SEAM_PROBE_TURN_AT": "0",
        # The case's first-turn poll, on the fake clock; seam-probe's own setup waits read it too,
        # and find their rows at the first look here.
        "SEAM_PROBE_POLL": "0.5"})
    fake_clock(fake, tmp_path)
    trust(fake, fake["sandbox"] / IDL, fake["sandbox"] / CPH)
    return suites


# The idle cases read time and wait through idle-lib.sh's `now` and `nap`. A real run uses the
# system clock and `sleep`; SEAM_PROBE_CLOCK names a command answering `now` and `sleep SECONDS`,
# which a test sets so a cap or an idle time is an event, and the record's header then says so.
IDLE_LIB = SHIPPED / "session-lifecycle" / "idle-lib.sh"


def lib_shell(script, clock=None, tmp=None):
    env = {k: v for k, v in os.environ.items() if k != "SEAM_PROBE_CLOCK"}
    if clock:
        env["SEAM_PROBE_CLOCK"] = str(clock)
    env["SEAM_PROBE_SUITE_DIR"] = str(SHIPPED / "session-lifecycle")
    return subprocess.run(["bash", "-c", f'. "{IDLE_LIB}"\n' + script], env=env, cwd=tmp,
                          capture_output=True, text=True, check=False, timeout=30)


def test_idle_lib_reads_the_system_clock_and_sleeps_when_no_clock_is_set():
    t0 = time.time()
    r = lib_shell('a=$(now); nap 0.3; b=$(now); printf "%s %s" "$a" "$b"')
    a, b = map(float, r.stdout.split())
    assert abs(a - t0) < 1.0 and b - a >= 0.3, (r.stdout, r.stderr)


def test_idle_lib_reads_and_waits_through_a_clock_command_when_one_is_set(tmp_path):
    clock = tmp_path / "clock"
    clock.write_text('#!/bin/sh\ncase $1 in now) echo 1000.000 ;; sleep) echo "$2" >> "%s" ;; esac\n'
                     % (tmp_path / "naps"))
    clock.chmod(0o755)
    t0 = time.time()
    r = lib_shell('a=$(now); nap 300; printf "%s|%s" "$a" "$(cron_at 120)"', clock=clock)
    a, cron = r.stdout.split("|", 1)
    assert a == "1000.000" and (tmp_path / "naps").read_text() == "300\n", (r.stdout, r.stderr)
    assert time.time() - t0 < 5, "nap slept for real"
    # cron_at counts from the clock's time, not the system's.
    assert float(cron.split("|")[1]) == datetime_floor_minute(1120.0), cron


# What a case does once a poll round is shell builtins in idle-lib.sh and bw-lib.sh (a launched sed,
# cut, tr or python3 per call was most of the suite's time on a Mac whose endpoint agent charges each
# launch). Each builtin is held here to what the command it replaced printed, run side by side.
BW_LIB = SHIPPED / "builtin-worktrees" / "bw-lib.sh"
SINCE_PAIRS = [("1000.500", "999.250"), ("5", "7.5"), ("0.05", "0"), ("1764900000.123", "1764899990.9"),
               ("-1.5", "2"), ("3.", ".25"), ("10", "10.000"), ("0", "-0.001")]


def test_idle_lib_since_and_atleast_give_what_float_arithmetic_gave():
    script = "".join(f'since {a} {b}; atleast {a} {b} && echo yes || echo no\n' for a, b in SINCE_PAIRS)
    r = lib_shell(script)
    want = "".join("%.3f\n%s\n" % (float(a) - float(b), "yes" if float(a) >= float(b) else "no")
                   for a, b in SINCE_PAIRS)
    assert (r.stdout, r.stderr) == (want, ""), (r.stdout, r.stderr)


def test_idle_lib_time_arithmetic_refuses_what_is_not_a_number():
    # python3's float() refused these and the call failed; a failure must not read as a number.
    for bad in ("abc", "", "1.2.3", "1e3", "-", "."):
        r = lib_shell(f'since "{bad}" 1; echo "rc=$?"; atleast 1 "{bad}"; echo "rc=$?"')
        assert r.stdout == "rc=2\nrc=2\n", (bad, r.stdout, r.stderr)
    # Digits past the third are dropped, where float arithmetic rounded; no clock or setting writes them.
    assert lib_shell("since 10.0009 10").stdout == "0.000\n"


TEXT = ("1. git -C '/a b' commit -m \"x\\y $HOME\"\n  1. indented\n11. eleven\n1.no-space\n1. \nat: 1764900000.123\n"
        "at:  two spaces\ntail 1. not at the start\n1. second\tone")


def test_idle_lib_prefixed_gives_what_sed_gave():
    for prefix, sed in (("1. ", r"s/^1\. //p"), ("at: ", "s/^at: //p")):
        env =dict(os.environ, P=prefix, T=TEXT, SEAM_PROBE_SUITE_DIR=str(SHIPPED / "session-lifecycle"))
        got = subprocess.run(["bash", "-c", f'. "{IDLE_LIB}"\nprefixed "$P" "$T"'], env=env,
                             capture_output=True, text=True, check=True).stdout
        want = subprocess.run(["sed", "-n", sed], input=TEXT + "\n", capture_output=True, text=True, check=True).stdout
        assert got == want, (prefix, got, want)


def test_idle_lib_reply_time_is_the_transcripts_and_the_fallback_only_without_one(tmp_path):
    # The case suites cannot tell the two apart: under the fake clock the look and the reply share a
    # time. So the reading is held here, against a seam-probe that answers as `evidence codeword --at`.
    stub = tmp_path / "sp"
    stub.write_text('#!/bin/sh\ncase $4 in\n'
                    '  W1) printf "seen: W1 in t\\nat: 1764900000.123\\n" ;;\n'
                    '  W2) printf "seen: W2 in t\\n" ;;\n'
                    '  *) printf "not seen: $4 in t\\n"; exit 1 ;;\nesac\n')
    stub.chmod(0o755)
    r = lib_shell(f'sp={stub}\nreply_time a W1 9.000; reply_time a W2 9.000; reply_time a W3 9.000 || echo "rc=$?"')
    assert (r.stdout, r.stderr) == ("1764900000.123\n9.000\nrc=1\n", ""), (r.stdout, r.stderr)


def test_the_libs_oneline_gives_what_tr_and_cut_gave():
    long = ("word\tnext\n" * 40) + "end"
    for lib, tr_set in ((IDLE_LIB, "\n"), (BW_LIB, "\n\t")):
        env = dict(os.environ, T=long, SEAM_PROBE="true", SEAM_PROBE_SUITE_DIR=str(lib.parent))
        got = subprocess.run(["bash", "-c", f'. "{lib}"\nprintf "%s|" "$(oneline "$T")"'], env=env,
                             capture_output=True, text=True, check=True).stdout
        want = subprocess.run(["sh", "-c", 'printf "%s" "$T" | tr "$S" "$R" | cut -c1-300'],
                              env=dict(env, S=tr_set, R=" " * len(tr_set)), capture_output=True, text=True,
                              check=True).stdout.rstrip("\n")
        assert got == want + "|", (lib.name, got, want)


def datetime_floor_minute(t):
    from datetime import datetime
    return datetime.fromtimestamp(t).replace(second=0, microsecond=0).timestamp()


def test_the_idle_cases_wait_only_through_nap():
    # A bare sleep in a case or idle-lib.sh waits in real time while the test's clock stands still,
    # so the run would reach no cap and end only at its hang guard. Only nap's own definition sleeps.
    for name in ("idle-lib.sh", "idle-holders.sh", "completion-hold.sh"):
        for n, line in enumerate((SHIPPED / "session-lifecycle" / name).read_text().splitlines(), 1):
            code = line.split("#", 1)[0]
            if re.search(r"(^|[;&|(]\s*|\s)sleep\s", code) and not code.lstrip().startswith("nap() {"):
                pytest.fail(f"{name}:{n} waits with a bare sleep, not nap: {line.strip()}")


@pytest.mark.parametrize("clock", [False, True])
def test_idle_lib_marks_a_record_written_under_a_test_clock(tmp_path, clock):
    stub = tmp_path / "clock"
    stub.write_text("#!/bin/sh\necho 1000.000\n")
    stub.chmod(0o755)
    r = lib_shell('arms="control"; case_id=c; plant=; watch=control; t_launch=1; record=rec.jsonl; end_control=1\n'
                  'write_header x=1', clock=stub if clock else None, tmp=tmp_path)
    head = json.loads((tmp_path / "rec.jsonl").read_text().splitlines()[0])
    assert head["config"].get("clock") == ("test" if clock else None), (head, r.stderr)


def idle_run(fake, verb="run", extra_env=None, case="idle-holders"):
    args = ["run", "session-lifecycle", case] if verb == "run" else ["red", "session-lifecycle", case]
    # The run's own cap ends it; this bound is a hang guard past the largest cap here.
    return tool(fake, *args, "--yes", extra_env=extra_env, timeout=EARLY_CAP + 300)


def idle_arms(fake, plant=None, case=None):
    """The arms of the newest run's record for PLANT, of CASE when named (a run holds one case)."""
    run_dir = max((fake["state"] / "session-lifecycle").glob("2*"), key=lambda p: p.stat().st_mtime_ns)
    for line in (run_dir / "results.jsonl").read_text().splitlines():
        rec = json.loads(line)
        if rec["plant"] == plant and case in (None, rec["case"]):
            return {a["arm"]: (a["verdict"], a["reason"]) for a in rec["arms"]}, run_dir
    raise AssertionError("no record for plant " + str(plant))


def record_name(case, plant=None):
    return f"session-{case}{'-' + plant if plant else ''}-record.jsonl"


def case_record(run_dir, name):
    """The case's own record (classify.py's JSONL), as a list of its lines."""
    return [json.loads(x) for x in (run_dir / name).read_text().splitlines()]


def agree(arms, run_dir, name):
    """The run's verdicts are classify.py's judgment of the run's own record, word for word (a
    reason as the run shows it may go on with seam-probe's note that no red is recorded)."""
    p = subprocess.run([sys.executable, str(CLASSIFY), "verdicts", str(run_dir / name)],
                       capture_output=True, text=True, timeout=60)
    assert p.returncode == 0, p.stderr
    judged = {a: (v, r) for a, v, r in (x.split("\t", 2) for x in p.stdout.splitlines())}
    assert judged.keys() == arms.keys(), (judged, arms)
    for a, (v, r) in judged.items():
        assert arms[a][0] == v and arms[a][1].startswith(r), (a, judged[a], arms[a])


def verdicts_of(arms):
    return {k: v[0] for k, v in arms.items()}


def rounds_of(rec):
    return [x for x in rec if x["kind"] == "round"]


def seen_stopped(rounds, arm):
    """The arm was read running in some round and stopped in a later one: a stop the run saw happen."""
    states = [x["arms"].get(arm) for x in rounds]
    return "running" in states and "stopped" in states[states.index("running"):]


IDLE_ARMS = ["control", "shell", "turn", "schedule", "release"]


def test_idle_holders_pass_path(fake, tmp_path):
    idle(fake, tmp_path)
    r = idle_run(fake)
    arms, run_dir = idle_arms(fake)
    v = verdicts_of(arms)
    # The control is seen present and then stopped; schedule (a pending job) and release (a
    # delivered completion) are held for good, so each is seen present the margin past what it is
    # compared with before the run ends. Shell and turn are stopped, so neither can FAIL; whether
    # they stop within the tolerance of the control depends on the launches' spacing, so their PASS
    # is the classifier tests' (the pass path and the idle_like rows), not asserted here.
    assert (v["control"], v["schedule"], v["release"]) == ("PASS", "PASS", "PASS"), r.stdout + str(arms)
    assert v["shell"] in ("PASS", "INCONCLUSIVE") and v["turn"] in ("PASS", "INCONCLUSIVE"), arms
    assert r.returncode == 4   # a PASS never seen red reads NOT-SEEN-RED (4), which outranks INCONCLUSIVE (3)
    assert "the idle stop was observed" in arms["control"][1]
    assert "after its completion turn ended" in arms["release"][1] and "read from its transcript" in arms["release"][1]
    # The record holds what the run saw: its header, a line per round, and its end.
    rec = case_record(run_dir, record_name("idle-holders"))
    head, rounds, end = rec[0], rounds_of(rec), rec[-1]
    assert head["kind"] == "header" and head["case"] == "idle-holders" and head["watch"] == IDLE_ARMS
    assert all(head["arms"][a]["turn_end"] for a in IDLE_ARMS) and end["kind"] == "end"
    assert head["config"] == {"record": record_name("idle-holders"), "tolerance": "10", "margin": "20",
                              "cap": str(EARLY_CAP), "turn_due": head["config"]["turn_due"], "clock": "test"}
    assert all(seen_stopped(rounds, a) for a in ("control", "shell", "turn")), rounds
    assert all(x["arms"]["schedule"] == "running" and x["arms"]["release"] == "running" for x in rounds)
    assert rounds[0]["status"].get("shell") == "idle"
    assert [x["words"]["turn"]["word"] for x in rounds if "turn" in x["words"]] == ["FIRED"]
    assert [x["words"]["release"]["word"] for x in rounds if "release" in x["words"]] == ["RELEASED"]
    agree(arms, run_dir, record_name("idle-holders"))
    # One launch per arm, each with its own prompt.
    launches = [c["argv"] for c in calls(fake) if "--bg" in c["argv"]]
    prompts = {a[a.index("-n") + 1].split("-")[2]: a[-1] for a in launches}
    assert set(prompts) == set(IDLE_ARMS)
    assert "run_in_background" in prompts["shell"] and "1. sleep 9000" in prompts["shell"] and "CronCreate" not in prompts["shell"]
    assert "1. sleep 1" in prompts["release"] and "reply with the single word RELEASED" in prompts["release"]
    for a in ("schedule", "turn"):
        assert "select:CronCreate" in prompts[a] and '"recurring' not in prompts[a] and "recurring set to false" in prompts[a]
    assert "single word FIRED" in prompts["turn"] and "FIRED" not in prompts["schedule"]
    assert "Do not use any tool" in prompts["control"]


@pytest.mark.parametrize("plant,arm,reads,cap", [
    ("shell-held", "shell", 1, EARLY_CAP),
    ("schedule-dropped", "schedule", 1, EARLY_CAP),
    ("completion-withheld", "release", 1, EARLY_CAP),
    ("control-held", None, 5, 30),   # the control never stops: one round, then every arm VOID at the cap
])
def test_idle_holders_red_of_each_plant(fake, tmp_path, plant, arm, reads, cap):
    idle(fake, tmp_path, cap=cap, plant=plant)
    r = idle_run(fake, "red")
    assert r.returncode == 0 and r.stdout.count(" RED ") == reads, r.stdout
    arms, run_dir = idle_arms(fake, plant)
    if arm:
        assert arms[arm][0] == "FAIL", arms
    else:
        assert set(verdicts_of(arms).values()) == {"VOID"} and "never stopped" in arms["control"][1], arms
    agree(arms, run_dir, record_name("idle-holders", plant))


def test_idle_holders_control_that_never_stops_voids_every_arm(fake, tmp_path):
    idle(fake, tmp_path, stop_after={"control": None}, cap=12)
    r = idle_run(fake)
    arms, _ = idle_arms(fake)
    assert set(verdicts_of(arms).values()) == {"VOID"} and "the control was never stopped" in arms["shell"][1], arms
    assert r.returncode == 3


def test_idle_holders_a_control_gone_at_the_first_look_is_not_timed(fake, tmp_path):
    # The last launch outlasts the control's idle, and the supervisor stops it on the wall clock
    # alone (FAKE_CLAUDE_STOP_UNSEEN), so the first round finds it already gone: slower launches
    # only make that more so.
    idle(fake, tmp_path, idle_s=3, cap=20)
    r = idle_run(fake, extra_env={"FAKE_CLAUDE_LAUNCH_LAG": json.dumps({"release": 8}), "FAKE_CLAUDE_STOP_UNSEEN": "1"})
    arms, _ = idle_arms(fake)
    assert set(verdicts_of(arms).values()) == {"INCONCLUSIVE"} and "already gone at the first look" in arms["shell"][1], arms
    assert r.returncode == 3


def test_idle_holders_a_supervisor_slow_to_act_is_waited_for(fake, tmp_path):
    # The shell arm's supervisor takes 4 s of real time to stop its session. The case's rounds cost
    # well under a second of real time each, so without the fake clock's barrier it would see the
    # session present several virtual seconds past its stop, beyond the margin, and FAIL the arm;
    # with it, the case's wait ends only once the stop is made (red: the barrier removed).
    idle(fake, tmp_path, idle_s=3, margin=4, tolerance=2)
    idle_run(fake, extra_env={"FAKE_CLAUDE_SUPERVISOR_LAG": json.dumps({"shell": 4})})
    arms, run_dir = idle_arms(fake)
    assert arms["control"][0] == "PASS" and arms["shell"][0] == "PASS", arms
    agree(arms, run_dir, record_name("idle-holders"))


def test_idle_holders_a_control_whose_idle_ends_before_the_first_look_is_still_seen_to_stop(fake, tmp_path):
    # The test above with the supervisor every other test here runs: the stop waits for the case's
    # first look, so the control is seen present and then stopped however long the launches took.
    # Without that wait this is the test above (red: every arm INCONCLUSIVE).
    idle(fake, tmp_path, idle_s=3, margin=4, tolerance=2)
    idle_run(fake, extra_env={"FAKE_CLAUDE_LAUNCH_LAG": json.dumps({"release": 8})})
    arms, run_dir = idle_arms(fake)
    assert arms["control"][0] == "PASS" and "the idle stop was observed" in arms["control"][1], arms
    rounds = rounds_of(case_record(run_dir, record_name("idle-holders")))
    assert rounds[0]["arms"]["control"] == "running" and seen_stopped(rounds, "control"), rounds
    agree(arms, run_dir, record_name("idle-holders"))


# The holder tests: each asserts a verdict decided from the transcripts before polling, which the
# judge gives only when the control was measured, as it always is now that a stop waits for the
# first look.

@pytest.mark.parametrize("knob", ["FAKE_CLAUDE_CRON_RECURRING", "FAKE_CLAUDE_CRON_WRONG"])
def test_idle_holders_a_job_that_is_not_the_one_shot_asked_for_is_unmeasured(fake, tmp_path, knob):
    # A recurring job fires and so starts turns; a job for another time may fire inside the run.
    # Either way the arm would measure something else, so it is INCONCLUSIVE, never PASS.
    idle(fake, tmp_path)
    idle_run(fake, extra_env={knob: "1"})
    arms, run_dir = idle_arms(fake)
    for a in ("schedule", "turn"):
        assert arms[a][0] == "INCONCLUSIVE" and "not an ok one-shot job" in arms[a][1], arms[a]
    head = case_record(run_dir, record_name("idle-holders"))[0]
    assert head["watch"] == ["control", "shell", "release"] and head["arms"]["turn"]["pre"]["verdict"] == "INCONCLUSIVE"
    agree(arms, run_dir, record_name("idle-holders"))


def test_idle_holders_schedule_tool_unavailable_is_skipped(fake, tmp_path):
    idle(fake, tmp_path)
    idle_run(fake, extra_env={"FAKE_CLAUDE_NOCRON": "1"})
    arms, run_dir = idle_arms(fake)
    assert arms["schedule"][0] == "SKIPPED" and arms["turn"][0] == "SKIPPED", arms
    assert "no CronCreate tool was available" in arms["schedule"][1]
    agree(arms, run_dir, record_name("idle-holders"))


def test_idle_holders_a_holder_never_made_is_inconclusive_not_failed(fake, tmp_path):
    idle(fake, tmp_path)
    idle_run(fake, extra_env={"FAKE_CLAUDE_SKIP": "sleep 9000"})
    arms, run_dir = idle_arms(fake)
    assert arms["shell"][0] == "INCONCLUSIVE" and 'never ran "sleep 9000"' in arms["shell"][1], arms
    agree(arms, run_dir, record_name("idle-holders"))


def test_idle_holders_a_command_not_run_in_the_background_is_inconclusive(fake, tmp_path):
    idle(fake, tmp_path)
    idle_run(fake, extra_env={"FAKE_CLAUDE_FOREGROUND": "1"})
    arms, run_dir = idle_arms(fake)
    assert arms["shell"][0] == "INCONCLUSIVE" and "not an ok background call" in arms["shell"][1], arms
    assert arms["release"][0] == "INCONCLUSIVE"
    agree(arms, run_dir, record_name("idle-holders"))


def test_idle_holders_a_control_that_used_a_tool_voids_every_arm(fake, tmp_path):
    idle(fake, tmp_path)
    idle_run(fake, extra_env={"FAKE_CLAUDE_CONTROL_CALL": "1"})
    arms, run_dir = idle_arms(fake)
    assert set(verdicts_of(arms).values()) == {"VOID"} and "the control made tool calls" in arms["shell"][1], arms
    # Judged from a record with no rounds: the control's verdict, given before any poll.
    rec = case_record(run_dir, record_name("idle-holders"))
    assert [x["kind"] for x in rec] == ["header", "end"] and rec[0]["arms"]["control"]["pre"]["verdict"] == "VOID"


def test_idle_holders_a_first_turn_that_never_finishes_is_inconclusive(fake, tmp_path):
    idle(fake, tmp_path)
    idle_run(fake, extra_env={"FAKE_CLAUDE_REPLY": "still thinking", "SEAM_PROBE_SESSION_WAIT": "2"})
    arms, _ = idle_arms(fake)
    assert set(verdicts_of(arms).values()) == {"INCONCLUSIVE"} and "first turn did not finish" in arms["control"][1], arms


def test_idle_holders_a_state_never_readable_leaves_every_arm_inconclusive(fake, tmp_path):
    idle(fake, tmp_path, records={"garbage.json": "{not json"}, cap=4)
    idle_run(fake, extra_env={"FAKE_CLAUDE_NORECORD": "1"})
    arms, run_dir = idle_arms(fake)
    assert set(verdicts_of(arms).values()) == {"INCONCLUSIVE"} and "could not be read at any poll" in arms["control"][1], arms
    rounds = rounds_of(case_record(run_dir, record_name("idle-holders")))
    assert rounds and all(x["arms"]["control"] == "unreadable" and x["notes"].get("control") for x in rounds)


def test_idle_holders_a_record_that_cannot_be_judged_leaves_every_arm_inconclusive(fake, tmp_path):
    suites = idle(fake, tmp_path, cap=10)
    (suites / "session-lifecycle/classify.py").write_text("import sys\nsys.exit(2)\n")
    idle_run(fake)
    arms, _ = idle_arms(fake)
    assert set(verdicts_of(arms).values()) == {"INCONCLUSIVE"} and "the record could not be judged" in arms["control"][1], arms


def test_idle_holders_skips_without_trust(fake, tmp_path):
    idle(fake, tmp_path)
    trust(fake)
    r = idle_run(fake)
    assert r.returncode == 6 and "Claude Code's trust" in r.stdout and not calls(fake, "--bg"), r.stdout
    assert (fake["sandbox"] / IDL / ".git").exists()


# ---- completion-hold, end to end against the fakes ---------------------------------------------
# The same fake supervisor, margins and shortened release command as idle-holders. A completion
# holds for good by default (as measured to 105 minutes), so the run reaches its cap; with
# FAKE_CLAUDE_COMPLETION_HOLD set it holds that many seconds and the session then idles out.


def cph_run(fake, verb="run", extra_env=None):
    return idle_run(fake, verb, extra_env, case="completion-hold")


def test_completion_hold_a_session_stopped_after_its_completion_passes(fake, tmp_path):
    idle(fake, tmp_path)
    r = cph_run(fake, extra_env={"FAKE_CLAUDE_COMPLETION_HOLD": "3"})
    arms, run_dir = idle_arms(fake, case="completion-hold")
    assert verdicts_of(arms) == {"control": "PASS", "release": "PASS"}, r.stdout + str(arms)
    assert "after its completion turn ended" in arms["release"][1] and "read from its transcript" in arms["release"][1]
    assert r.returncode == 4
    rec = case_record(run_dir, record_name("completion-hold"))
    assert rec[0]["case"] == "completion-hold" and rec[0]["config"]["cap"] == str(EARLY_CAP)
    assert any(x.get("words", {}).get("release") for x in rec) and rec[-2]["arms"]["release"] == "stopped"
    agree(arms, run_dir, record_name("completion-hold"))
    launches = [c["argv"] for c in calls(fake) if "--bg" in c["argv"]]
    prompts = {a[a.index("-n") + 1].split("-")[2]: a[-1] for a in launches}
    assert set(prompts) == {"control", "release"} and "reply with the single word RELEASED" in prompts["release"]
    assert "CronCreate" not in prompts["release"]


def test_completion_hold_a_session_present_at_the_cap_fails(fake, tmp_path):
    # Read at the cap by design, so the control idles 5 s and the cap leaves room for the setup.
    idle(fake, tmp_path, idle_s=5, cap=AT_CAP)
    r = cph_run(fake)
    arms, run_dir = idle_arms(fake, case="completion-hold")
    assert verdicts_of(arms) == {"control": "PASS", "release": "FAIL"}, arms
    assert "still present at the end of the" in arms["release"][1] and r.returncode == 1
    agree(arms, run_dir, record_name("completion-hold"))


@pytest.mark.parametrize("plant,cap", [("held-past-cap", AT_CAP), ("control-held", 30)])
def test_completion_hold_red_of_each_plant(fake, tmp_path, plant, cap):
    # held-past-cap is read at the cap, as the test above; control-held needs only the one round.
    idle(fake, tmp_path, idle_s=5, cap=cap, plant=plant, case="completion-hold")
    r = cph_run(fake, "red", extra_env={"FAKE_CLAUDE_COMPLETION_HOLD": "3"})
    assert r.returncode == 0 and r.stdout.count(" RED ") == (1 if plant == "held-past-cap" else 2), r.stdout
    arms, run_dir = idle_arms(fake, plant, case="completion-hold")
    if plant == "held-past-cap":
        assert arms["release"][0] == "FAIL", arms
    else:
        assert set(verdicts_of(arms).values()) == {"VOID"}, arms
    agree(arms, run_dir, record_name("completion-hold", plant))


def test_completion_hold_control_that_never_stops_voids_every_arm(fake, tmp_path):
    idle(fake, tmp_path, stop_after={"control": None}, cap=12)
    r = cph_run(fake)
    arms, _ = idle_arms(fake, case="completion-hold")
    assert set(verdicts_of(arms).values()) == {"VOID"} and r.returncode == 3, arms


def test_completion_hold_skips_without_trust(fake, tmp_path):
    idle(fake, tmp_path)
    trust(fake)
    r = cph_run(fake)
    assert r.returncode == 6 and "Claude Code's trust" in r.stdout and not calls(fake, "--bg"), r.stdout


# ---- attached-stop, end to end against the fakes -----------------------------------------------
# Each session is a real process the fake's pid record names (FAKE_CLAUDE_SPAWN), so `session term`
# really signals it, and a launch or resume returns only once that process has written its pid
# record. A planted sign of return (FAKE_CLAUDE_RESPAWN's process, FAKE_CLAUDE_GROW's new transcript
# line) waits for the case's `stop` line for its arm, which the case writes after the stop and the
# transcript's base count, so the sign always lands after that count, while the watch runs; a sign
# on a timer raced the count (SESSION_PROC, in the fake claude). The respawn plant's resume runs
# before that line, and its process is up when the resume returns.
# The watch runs on the fake clock (SEAM_PROBE_CLOCK, as the idle tests do; attached-stop.sh's `now`
# and `nap`), so its length costs no real time. A sign is a supervisor of that clock: it is
# registered before the case can write its `stop` line, acknowledges each time it reads, and acts on
# the line before it acknowledges a later time. The clock's sleep returns only once every sign is in
# place, so the first poll after the stop's line sees it however loaded the machine is, where a real
# 8 s watch had a margin of one loaded poll against it. (A 0.6 s real watch once missed a sign under
# a full 8-wide suite run.) The watch is 0.5 s of clock time, read every 0.25 s: it is long enough
# for the first poll after the sign and one more, and shorter only because every poll is a real
# process launch. No event can end the watch, because the watch is what looks for a return that may
# never come, so a case run for real keeps its 120 s.
# `session term`'s SEAM_PROBE_TERM_WAIT bounds its wait for the process to end after SIGTERM, and
# again after SIGKILL; each wait ends as soon as the process is gone, so 30 s costs nothing when the
# process ends at once, and is a bound on failure, not a race (0.5 s was outlasted by the fake's
# SIGTERM handler under load, so SIGKILL landed before it could plant its sign). Only a session
# that ignores SIGTERM always runs its first wait out, so that test sets 1 s.
# `manual` records its instruction and goes on (SEAM_PROBE_MANUAL_AUTO), where a person would attach
# a client and press Enter. The verdict branches are classify.py's, tested with no clock; these
# tests check that each sign is read into the record and each plant comes out as declared.

ATS = "seams/session-lifecycle/ats"


def ats(fake, tmp_path, watch="0.5", roster=True, plant=None, **env):
    suites = tmp_path / "ats-suites"
    shutil.copytree(SHIPPED / "session-lifecycle", suites / "session-lifecycle")
    if plant:
        only_plant(suites / "session-lifecycle/suite.toml", "attached-stop", plant)
    recs = tmp_path / "pidrecs"
    recs.mkdir()
    roster_f = tmp_path / "roster.json"
    if roster:
        roster_f.write_text(json.dumps({"workers": {}}))
    fake["env"].update({"SEAM_PROBE_SUITES": str(suites), "SEAM_PROBE_PID_RECORDS": str(recs), "SEAM_PROBE_DAEMON_ROSTER": str(roster_f),
                        "FAKE_CLAUDE_SPAWN": "1", "SEAM_PROBE_MANUAL_AUTO": "1", "SEAM_PROBE_RESPAWN_WATCH": watch,
                        "SEAM_PROBE_POLL": "0.25", "SEAM_PROBE_TERM_WAIT": "30", **env})
    fake_clock(fake, tmp_path)
    trust(fake, fake["sandbox"] / ATS)


def ats_run(fake, verb="run", extra_env=None):
    return tool(fake, verb, "session-lifecycle", "attached-stop", "--yes", extra_env=extra_env)


def ats_ledger(run_dir, plant=None):
    f = run_dir / ("ledger-attached-stop%s.jsonl" % ("-" + plant if plant else ""))
    return [json.loads(x) for x in f.read_text().splitlines()]


def test_attached_stop_pass_path(fake, tmp_path):
    ats(fake, tmp_path)
    r = ats_run(fake)
    arms, run_dir = idle_arms(fake)
    assert verdicts_of(arms) == {"control": "PASS", "terminal": "PASS", "agentview": "PASS"}, r.stdout + str(arms)
    assert r.returncode == 4   # every PASS, none seen red yet
    for a in ("terminal", "agentview"):
        assert "confirmed by the person at the terminal, not observed by the instrument" in arms[a][1]
    # Each arm was stopped as the fleet stops one: a term, then a rm of its id, control first.
    assert len(calls(fake, "rm")) == 3
    led = ats_ledger(run_dir)
    assert [e["name"] for e in led if e["kind"] == "session-term"] == ["control", "terminal", "agentview"]
    # The person is told the real id to attach, the display name to select, and asked to look after each watch.
    manual = [e["text"] for e in led if e["kind"] == "manual"]
    sess = {}
    for e in led:
        if e["kind"] == "session":
            sess.setdefault(e["name"], {}).update(e)
    assert len(manual) == 4
    assert "claude attach " + sess["terminal"]["id"] in manual[0] and "claude agents" in manual[1] and sess["agentview"]["display"] in manual[1]
    assert "look at the attached terminal" in manual[2] and "agent view" in manual[3] and all("Enter" in m for m in manual)
    # The record: a stop per arm, its transcript's line count at the stop, and every poll's readings.
    rec = case_record(run_dir, "session-attached-stop-record.jsonl")
    stops = [x for x in rec if x["kind"] == "stop"]
    assert [x["arm"] for x in stops] == ["control", "terminal", "agentview"] and all(x["term_rc"] == 0 and x["base"] for x in stops)
    watches = [x for x in rec if x["kind"] == "watch" and x["arm"] == "control"]
    assert len(watches) >= 1 and all(x["process"] == "absent" and x["listed"] == "no" and isinstance(x["transcript"], int) for x in watches)


@pytest.mark.parametrize("had", [False, True], ids=["unset", "callers-own"])
def test_attached_stop_starts_claude_with_pythonsafepath_only_when_the_caller_had_it(fake, tmp_path, had):
    fake["env"].pop("PYTHONSAFEPATH", None)
    ats(fake, tmp_path, **({"PYTHONSAFEPATH": "mine"} if had else {}))
    r = ats_run(fake)
    made = calls(fake, "agents")
    assert made, r.stdout + r.stderr
    assert sum(c["safepath"] is not had for c in made) == 0, r.stdout


def test_attached_stop_without_a_clock_hook_watches_in_real_time(fake, tmp_path):
    # The default is the system clock: with SEAM_PROBE_CLOCK unset the watch really waits, and the
    # record's header does not carry clock=test, which a verdict from a fake clock must.
    ats(fake, tmp_path, watch="1")
    for k in ("SEAM_PROBE_CLOCK", "FAKE_CLOCK_DIR"):
        fake["env"].pop(k)
    t0 = time.time()
    ats_run(fake)
    arms, run_dir = idle_arms(fake)
    assert verdicts_of(arms) == {"control": "PASS", "terminal": "PASS", "agentview": "PASS"}, arms
    rec = case_record(run_dir, "session-attached-stop-record.jsonl")
    assert "clock" not in rec[0]["config"], rec[0]
    # el is read before the loop's own check of the watch, and rounded, so the last reading is a
    # little under the watch; the real waiting is the three watches of 1 s together.
    assert max(x["el"] for x in rec if x["kind"] == "watch") >= 0.5, rec
    assert time.time() - t0 >= 3


def test_attached_stop_on_a_clock_hook_marks_its_record_as_a_test(fake, tmp_path):
    ats(fake, tmp_path)
    ats_run(fake)
    _, run_dir = idle_arms(fake)
    assert case_record(run_dir, "session-attached-stop-record.jsonl")[0]["config"]["clock"] == "test"


@pytest.mark.parametrize("plant", ["respawn", "control-respawn"])
def test_attached_stop_red_of_each_plant(fake, tmp_path, plant):
    ats(fake, tmp_path, plant=plant)
    r = ats_run(fake, "red")
    assert r.returncode == 0 and r.stdout.count(" RED ") >= 1, r.stdout
    arms, run_dir = idle_arms(fake, plant)
    if plant == "respawn":
        assert verdicts_of(arms)["terminal"] == "FAIL" and "a process for its session uuid" in arms["terminal"][1], arms
        # The plant resumed the stopped session under a new id, which the ledger holds so cleanup removes it.
        led = ats_ledger(run_dir, "respawn")
        assert any(e["kind"] == "session-resume" and e["name"] == "terminal" for e in led)
        assert any(e["kind"] == "session" and e["name"] == "terminal-resume1" for e in led)
        assert sum(e["kind"] == "manual" for e in led) == 4   # the manual steps ran under the plant as well
        stop = [x for x in case_record(run_dir, "session-attached-stop-respawn-record.jsonl") if x["kind"] == "stop" and x["arm"] == "terminal"][0]
        assert stop["plant_resume"] is not None   # the plant's resume is in the record
    else:
        assert set(verdicts_of(arms).values()) == {"VOID"} and "an unattached session came back after the stop too" in arms["control"][1]
    assert not rows(fake)   # every session is gone, a resumed copy too


@pytest.mark.parametrize("knob,sign,field", [
    # Each sign with the load that once lost it planted: a SIGTERM handler slowed 1 s, against what
    # was a 0.5 s TERM_WAIT, and a `claude rm` slowed 1 s (it was 4), against what was a line added
    # 3 s after SIGTERM, before the case's base count. The sign now waits for the case's stop line
    # whatever the lag, so the lag only has to be there, not as long as the load once was.
    ({"FAKE_CLAUDE_RESPAWN": '["terminal"]', "FAKE_CLAUDE_TERM_LAG": "1"}, "a process for its session uuid", "process"),
    ({"FAKE_CLAUDE_GROW": '["terminal"]', "FAKE_CLAUDE_RM_LAG": '{"terminal": 1}'}, "new lines in its transcript", "transcript"),
    ({"FAKE_CLAUDE_RM_KEEP": '["terminal"]'}, "a listed row for its id or uuid", "listed"),
], ids=["process", "transcript", "listing"])
def test_attached_stop_each_sign_of_return_is_read_into_the_record(fake, tmp_path, knob, sign, field):
    ats(fake, tmp_path, **knob)
    r = ats_run(fake)
    arms, run_dir = idle_arms(fake)
    assert arms["terminal"][0] == "FAIL" and sign in arms["terminal"][1] and r.returncode == 1, arms
    rec = case_record(run_dir, "session-attached-stop-record.jsonl")
    base = [x for x in rec if x["kind"] == "stop" and x["arm"] == "terminal"][0]["base"]
    seen = [x[field] for x in rec if x["kind"] == "watch" and x["arm"] == "terminal"]
    want = {"process": "present", "listed": "yes"}
    assert any((v > base) if field == "transcript" else v == want[field] for v in seen), seen
    # FAKE_CLAUDE_RESPAWN models Claude Code bringing a removed session back by itself: the case
    # removed the row, so its cleanup rightly finds nothing to stop, and the test ends the process.
    end_recorded_sessions(tmp_path / "pidrecs")


def end_recorded_sessions(recs):
    """SIGTERM every process a pid record in RECS names, as a session's own stop would."""
    for f in recs.glob("*.json"):
        try:
            # The session's command line holds its record's path; any other process is left alone.
            signal_if_ours(int(json.loads(f.read_text())["pid"]), str(f), signal.SIGTERM)
        except (OSError, ValueError, KeyError):
            pass


def test_a_pid_record_that_names_another_process_is_not_signalled_at_the_tests_end(tmp_path):
    with bystander() as other:
        (tmp_path / "s1.json").write_text(json.dumps({"pid": other.pid, "sessionId": UUID_A}))
        end_recorded_sessions(tmp_path)
        assert survives(other)


def test_the_fake_stop_signals_no_process_a_stale_record_names(fake, tmp_path):
    recs, state = tmp_path / "pidrecs", tmp_path / "fake-state"
    recs.mkdir()
    state.mkdir()
    fake["rows"].write_text(json.dumps([{"id": "r1", "sessionId": UUID_A, "state": "working"}]))
    with bystander() as other:
        (recs / "r1.json").write_text(json.dumps({"pid": other.pid, "sessionId": UUID_A}))
        r = subprocess.run([str(tmp_path / "fakebin/claude"), "stop", "r1"], capture_output=True, text=True,
                           cwd=tmp_path, env={**fake["env"], "FAKE_CLAUDE_SPAWN": "1", "SEAM_PROBE_PID_RECORDS": str(recs)})
        assert r.returncode == 0 and survives(other), r.stdout + r.stderr


def test_the_leak_check_signals_only_a_process_of_its_own_test(tmp_path, monkeypatch):
    monkeypatch.setattr(seam_probe_lib, "SPAWNED_GRACE", 0.2)
    listed = tmp_path / "fake-state/spawned.pids"
    listed.parent.mkdir()
    with bystander() as other:
        listed.write_text("%d\n" % other.pid)
        assert seam_probe_lib.outliving(listed) == []
        assert survives(other)
    # The control: one whose command line names the test's directory, as every process the fake starts does.
    mine = subprocess.Popen([sys.executable, "-c", "import time; time.sleep(30)", str(tmp_path / "x")],
                            start_new_session=True)
    try:
        listed.write_text("%d\n" % mine.pid)
        assert seam_probe_lib.outliving(listed) == ["%d (a process)" % mine.pid]
        assert mine.wait(timeout=30) == -signal.SIGKILL
    finally:
        mine.kill()
        mine.wait()


def test_attached_stop_a_session_that_needs_kill_is_still_stopped_and_read(fake, tmp_path):
    ats(fake, tmp_path, FAKE_CLAUDE_TERM="ignore", SEAM_PROBE_TERM_WAIT="1")
    ats_run(fake)
    arms, run_dir = idle_arms(fake)
    stops = [x for x in case_record(run_dir, "session-attached-stop-record.jsonl") if x["kind"] == "stop"]
    assert all(x["term_rc"] == 0 and "SIGKILL was needed" in x["term_out"] for x in stops), stops
    assert arms["control"][0] == "PASS", arms


def test_attached_stop_a_term_that_cannot_run_leaves_that_arm_inconclusive(fake, tmp_path):
    ats(fake, tmp_path, FAKE_CLAUDE_NOSPAWN='["terminal"]')
    ats_run(fake)
    arms, run_dir = idle_arms(fake)
    assert arms["terminal"][0] == "INCONCLUSIVE", arms
    assert "no live pid record" in arms["terminal"][1] and "could not be stopped as the fleet stops one" in arms["terminal"][1]
    # The look the person is asked for follows a watch, so an arm that was not watched asks for none.
    assert sum(e["kind"] == "manual" for e in ats_ledger(run_dir)) == 3


def test_attached_stop_a_sign_never_read_leaves_the_arm_inconclusive_not_passed(fake, tmp_path):
    ats(fake, tmp_path, roster=False)   # with no daemon roster, "no process" can never be told from "unreadable"
    ats_run(fake)
    arms, _ = idle_arms(fake)
    assert set(verdicts_of(arms).values()) == {"INCONCLUSIVE"}, arms
    assert "process could not be read at any poll" in arms["control"][1], arms


def test_attached_stop_without_a_terminal_the_attached_arms_are_inconclusive(fake, tmp_path):
    ats(fake, tmp_path, SEAM_PROBE_MANUAL_AUTO="0")   # the case runs with no controlling terminal
    ats_run(fake)
    arms, _ = idle_arms(fake)
    assert arms["terminal"][0] == "INCONCLUSIVE" and arms["agentview"][0] == "INCONCLUSIVE", arms
    assert "needs a terminal" in arms["terminal"][1] or "could not be asked" in arms["terminal"][1]


def test_attached_stop_a_first_turn_that_never_finishes_is_inconclusive(fake, tmp_path):
    ats(fake, tmp_path, FAKE_CLAUDE_REPLY="hmm", SEAM_PROBE_SESSION_WAIT="1")
    ats_run(fake)
    arms, _ = idle_arms(fake)
    assert set(verdicts_of(arms).values()) == {"INCONCLUSIVE"} and "no DONE" in arms["control"][1], arms


def test_attached_stop_skips_without_trust(fake, tmp_path):
    ats(fake, tmp_path)
    trust(fake)
    r = ats_run(fake)
    assert r.returncode == 6 and "Claude Code's trust" in r.stdout and not calls(fake, "--bg"), r.stdout
    assert (fake["sandbox"] / ATS / ".git").exists()


if __name__ == "__main__":
    # Run as test-seam-probe.py is, for the same reasons (its entry point says them): xdist workers,
    # one test at a time per worker, apply-suites.py's share of the CPUs beside other suites.
    workers = os.environ.get("DOTFILES_SUITE_WORKERS") or str(min(8, os.cpu_count() or 2))
    sys.exit(pytest.main([__file__, "-q", "-p", "no:cacheprovider", "-n", workers, "--maxschedchunk", "1",
                          *sys.argv[1:]]))


@pytest.mark.parametrize("tz", ["XXX-5", "XXX+5"], ids=["east", "west"])
def test_the_start_estimate_has_a_small_slack_and_ignores_the_time_zone(tmp_path, monkeypatch, tz):
    # A stand-in `ps`, in the time zone it is given, and no /proc: as on macOS.
    born = int(time.time())
    stub = tmp_path / "ps"
    stub.write_text("#!%s\nimport time\nprint(time.strftime('%%a %%b %%d %%H:%%M:%%S %%Y', time.localtime(%d)))\n"
                    % (sys.executable, born))
    stub.chmod(0o755)
    monkeypatch.setenv("PATH", "%s%s%s" % (tmp_path, os.pathsep, os.environ["PATH"]))
    monkeypatch.setenv("TZ", tz)
    no_proc = tmp_path / "no-proc"
    assert sp.process_start(os.getpid(), no_proc) == time.strftime("%a %b %d %H:%M:%S %Y", time.gmtime(born))
    assert not sp.started_after(os.getpid(), {"startedAt": (born - 3) * 1000}, no_proc)
    assert sp.started_after(os.getpid(), {"startedAt": (born - 20) * 1000}, no_proc)


def test_a_doubted_record_leaves_the_reading_unsettled_and_says_what_to_do(fake, tmp_path, monkeypatch):
    pr = stale_record(fake, tmp_path, 1000)
    for k, v in fake["env"].items():
        monkeypatch.setenv(k, v)
    code, text = sp.process_reading(UUID_A)
    assert code == sp.EV_UNREAD and "may still run" in text and "ps -p %d" % pr.pid in text, (code, text)


def test_ctrl_c_signals_no_group_whose_number_another_user_holds(monkeypatch):
    sent = []

    def refused(pid, sig):
        raise PermissionError
    monkeypatch.setattr(os, "kill", refused)
    monkeypatch.setattr(os, "killpg", lambda pid, sig: sent.append(pid))
    sp.kill_group(type("Reaped", (), {"pid": 4999999, "returncode": -2})())
    assert sent == []
