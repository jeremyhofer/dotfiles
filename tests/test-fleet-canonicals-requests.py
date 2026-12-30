#!/usr/bin/env -S uv run --script
# /// script
# requires-python = ">=3.15"
# dependencies = ["pytest==8.4.2", "pytest-xdist==3.8.0"]
# ///
"""Tests for `fleet-canonicals request` and `fleet-canonicals serve-requests`, the lifecycle request
queue, and for the session snapshot the same implementation writes (home/private_dot_local/bin/
executable_fleet-canonicals-queue, run through executable_fleet-canonicals).

Run: python3 tests/apply-suites.py run suite-fleet-canonicals-requests
 or: uv run --script tests/test-fleet-canonicals-requests.py [-k <pattern>]

THE RUNNER'S CHECKS ARE ITS CONTAINMENT. It runs outside every sandbox, on a file anyone with write
access to the queue can write, so every check has a PLANTED request it must refuse and a CONTROL the
same check lets through. A test names the check it plants against in its label (the `check` field of
the result file). Do not weaken a refusal case to a control-only case: the refusal is the point.

Nothing here reaches a real session or real state. The fleet record, the state directory, the
sessions listing, the transcripts, the usage files, the pid records, /proc, the trust check and the
`claude` binary are fixtures under one scratch directory; the `claude` stub records what it was asked.

HOW THIS RUNS FAST (the shell suite it replaced took two minutes)
=================================================================
* In parallel. The cases share nothing: each has its own state, queue, listing and config. pytest-xdist
  runs them on several workers (-n, set in the entry point at the end of this file).
* Without a process per call to the queue. Most cases load the queue file as a Python module
  (importlib, as the image-bump suite does) and call its `cmd_request` / `cmd_serve` with the
  environment a run would have; the module reads its paths from the environment when it is loaded,
  so each case loads its own copy. The queue still runs the real `fleet-decl`, `hostname`, the
  `claude` stub and the real `fleet-canonicals` verbs (up, down, refresh) as processes, exactly as
  the runner does; only the interpreter start of `fleet-canonicals -> python3 -> queue` is skipped.
* A virtual clock where a case waited for time to pass (a waiting request's `since`), and a
  resume wait of 0 where a case waited for a process that never comes.

WHAT IN-PROCESS CANNOT SEE: the layer between the machine and the queue. CONTRACT tests
(`test_contract_*`) run the real chain `fleet-canonicals -> python3 -> queue` as
processes: the verbs a user types, the PATH a launched session receives, the runner lock, `--loop`
and its signals.

PARITY AND MUTANTS
==================
Each check of the shell suite is kept: its label is the message of the assertion that replaced it,
and tests/test-fleet-canonicals-requests.parity.md maps every label to a pytest id.

A MUTANT is a copy of the queue (for WAIT_MUTANTS, of fleet-wait) with one exact find-and-replace that
disables one check on purpose. MUTANTS (at the end of this file) lists each with the test that must fail
against it; the meta-test runs that test against that copy in a child pytest, via FLEET_CANONICALS_QUEUE
(the variable `fleet-canonicals` itself reads to find the queue, and that the cases here use to load it;
for fleet-wait, FLEET_WAIT_BIN). A check
whose test has never been seen to fail is of unknown value; the table is how each is seen to fail.
The mutants run only in the nightly run (RUN_MUTANTS=1, `tests/apply-suites.py nightly`); a normal run through
this file's own entry point deselects the tests marked `mutant`.
"""
import calendar
import contextlib
import fcntl
import hashlib
import importlib.machinery
import importlib.util
import io
import json
import os
import re
import shlex
import shutil
import signal
import socket
import stat
import subprocess
import sys
import tempfile
import threading
import time
from pathlib import Path

import pytest
from source_dir import source_path  # noqa: E402

# No machine-global git config reaches the scratch repositories below.
GIT_ENV = {"GIT_CONFIG_GLOBAL": str(Path(__file__).resolve().parent / "git-isolated.gitconfig"),
           "GIT_CONFIG_NOSYSTEM": "1"}

HERE = Path(__file__).resolve().parent
BIN = HERE.parent / source_path("private_dot_local") / "bin"
TOOL = BIN / "executable_fleet-canonicals"
DECL = BIN / "executable_fleet-decl"
# The meta-test points FLEET_CANONICALS_QUEUE at a mutated copy of the queue (see MUTANTS).
QUEUE_SRC = Path(os.environ.get("FLEET_CANONICALS_QUEUE") or BIN / "executable_fleet-canonicals-queue")
# $TMPDIR as the machine gives it, read before any test changes it. Not resolved: the shell suite
# used it as given, and that is how macOS's /var symlink reaches the code under test.
ORIGINAL_TMP = tempfile.gettempdir()
HOST = subprocess.run(["hostname"], capture_output=True, text=True).stdout.strip() or socket.gethostname()
FAKE_PID = 4999991  # above any pid_max, so a stop of it can never reach a real process
NOW_SOURCES = ("time",)


def _clean_path():
    """PATH without the directory of this interpreter: `uv run --script` puts its environment first,
    and the queue is meant to hand its children the caller's PATH without it."""
    own = os.path.realpath(os.path.dirname(sys.executable))
    parts = [d for d in os.environ.get("PATH", "").split(os.pathsep) if d and os.path.realpath(d) != own]
    return os.pathsep.join(parts)


CLEAN_PATH = _clean_path()


class Result:
    def __init__(self, status, out):
        self.status, self.out = status, out

    def __repr__(self):
        return "status %s\n%s" % (self.status, self.out)


# ================================================================= the world (once per worker)

CLAUDE_STUB = r"""#!/bin/sh
# A slow machine, for the case that reproduces one: every call takes this long (seconds; default none).
sleep "${CLAUDE_STUB_DELAY:-0}"
printf '%s\n' "$*" >> "$CLAUDE_LOG"
printf '%s\n' "$PATH" > "$CLAUDE_LOG.path"
case "$1" in
  --version) printf '%s (Claude Code)\n' "${CLAUDE_STUB_VERSION:-2.1.332}" ;;
  --bg)    # `fleet-canonicals resume`'s wake: exactly `--bg --resume <uuid> <prompt>`. The fixture's
           # transcript for a row is named by the row's id, so the uuid IS the id. The stand-in also
           # records the directory it was started in. Anything else (a flag) would start a COPY, which
           # the fixture cannot show, so it records the call and changes nothing.
           pwd >> "$CLAUDE_LOG.cwd"
           # The launch's arguments one per NUL, so a case can read the prompt whole (the log line above
           # splits a multi-line prompt across lines).
           printf '%s\0' "$@" > "$CLAUDE_LOG.argv"
           # The retired context cap as the launch handed it on (a case shows no launch inherits it).
           printf '%s\n' "${CLAUDE_AUTOCOMPACT_PCT_OVERRIDE-<unset>}" > "$CLAUDE_LOG.cap"
           # A launch that fails, for the case that shows a failed start is not counted as seen.
           [ -n "${CLAUDE_STUB_FAIL:-}" ] && exit "$CLAUDE_STUB_FAIL"
           # A row whose id is not a string (LAUNCH_ODD_ID, as JSON), listed only from the launch on, for the
           # cases that meet one in a listing read after it.
           if [ -n "${LAUNCH_ODD_ID:-}" ]; then
             jq --argjson id "$LAUNCH_ODD_ID" --arg n "$LAUNCH_ODD_NAME" '. + [{id: $id, name: $n, state: "working", sessionId: "odd-sid", cwd: .[0].cwd, kind: "background", startedAt: 9600, live: true}]' "$AGENTS" > "$AGENTS.n" && mv "$AGENTS.n" "$AGENTS"
           fi
           rid=$3
           # A started process leaves Claude Code's pid record, begun now (second precision plus 999, so
           # never before the launch) with a pid above pid_max, so only its start time can show it live.
           rec() { printf '{"pid":4999955,"sessionId":"%s","name":"%s","kind":"bg","status":"idle","startedAt":%s}\n' "$1" "$(jq -r --arg i "$rid" '.[] | select(.id == $i) | .name' "$AGENTS")" "$(( $(date +%s) * 1000 + 999 ))" > "$FLEET_PID_RECORD_DIR/stub-$1.json"; }
           if [ "$#" -eq 4 ] && [ "$2" = --resume ]; then
             if [ -n "${WAKE_STARTS_COPY:-}" ]; then
               # Claude Code started a COPY: a new id with a process, the old row left stopped.
               jq --arg i "$3" '. + [(.[] | select(.id == $i) | .id = "cp-new" | .sessionId = "cp-new-sid" | .state = "working" | .live = true | .startedAt = 9000)]' "$AGENTS" > "$AGENTS.n" && mv "$AGENTS.n" "$AGENTS"
               rec cp-new-sid
             elif [ -n "${WAKE_NO_PROCESS:-}" ]; then
               jq --arg i "$3" 'map(if .id == $i then .state = "working" | .live = true else . end)' "$AGENTS" > "$AGENTS.n" && mv "$AGENTS.n" "$AGENTS"
             else
               jq --arg i "$3" 'map(if .id == $i then .state = "working" | .live = true else . end)' "$AGENTS" > "$AGENTS.n" && mv "$AGENTS.n" "$AGENTS"
               # A woken session runs under the daemon, so its roster lists a worker for it, and Claude
               # Code writes its pid record (the listing's rows carry no pid).
               sid=$(jq -r --arg i "$3" '.[] | select(.id == $i) | .sessionId' "$AGENTS")
               rec "$sid"
               jq --arg sid "$sid" '.workers[$sid] = {pid: 1, sessionId: $sid}' "$ROSTER" > "$ROSTER.n" && mv "$ROSTER.n" "$ROSTER"
             fi
           fi
           # A copy launched by `resume --fork` (more than the wake's four arguments): when a case names a new
           # row, the launch adds it, begun now, as a started session does (at 9000, or FORK_NEW_STARTED).
           if [ "$#" -ne 4 ] && [ -n "${FORK_NEW_ID:-}" ]; then
             jq --arg id "$FORK_NEW_ID" --arg n "$FORK_NEW_NAME" --argjson s "${FORK_NEW_STARTED:-9000}" '. + [{id: $id, name: $n, state: "working", sessionId: ($id + "-sid"), cwd: .[0].cwd, kind: "background", startedAt: $s, live: true}]' "$AGENTS" > "$AGENTS.n" && mv "$AGENTS.n" "$AGENTS"
           fi ;;
  rm)      # A slow stop, for the case that reproduces a loaded machine (seconds; default none).
           sleep "${CLAUDE_STUB_RM_DELAY:-0}"
           # The removed session's process exits too: drop its fixture pid records and /proc entries.
           sid=$(jq -r --arg i "$2" '.[] | select(.id == $i) | .sessionId' "$AGENTS")
           for r in "$FLEET_PID_RECORD_DIR"/*.json; do
             [ -f "$r" ] && [ "$(jq -r .sessionId "$r")" = "$sid" ] && { p=$(jq -r .pid "$r"); rm -f "$r"; rm -f "$FLEET_PROC_ROOT/$p/stat"; }
           done
           jq --arg i "$2" 'map(select(.id != $i))' "$AGENTS" > "$AGENTS.n" && mv "$AGENTS.n" "$AGENTS" ;;
esac
exit 0
"""
TRUST_STUB = """#!/bin/sh
cat "$TRUST_NAMES"; exit "$(cat "$TRUST_RC")"
"""
# A `sleep` that returns at once, for the one case that waits out a fixed fifteen-second loop.
FAST_SLEEP = "#!/bin/sh\nexit 0\n"

RECORD = """projects:
  alpha:
    scope: alpha
    canonical: alpha-canonical
    canonicalIdentity: "the canonical session for alpha"
    canonicalLaunchDir: alpha
    canonicalLaunchModel: opus
    canonicalMachines: [{host}]
  beta:
    scope: beta
    canonical: beta-canonical
    canonicalIdentity: "the canonical session for beta"
    canonicalLaunchDir: beta
    canonicalLaunchModel: opus
    canonicalMachines: [{host}]
  gamma:
    scope: gamma
    canonical: gamma-canonical
    canonicalIdentity: "the canonical session for gamma"
    canonicalLaunchDir: gamma
    canonicalLaunchModel: opus
    canonicalMachines: [{host}]
    leakPolicy: private
  director:
    scope: director
    canonical: director-canonical
    canonicalIdentity: "the director seat"
    canonicalLaunchDir: director
    canonicalLaunchModel: opus
    canonicalMachines: [{host}]
  elsewhere:
    scope: elsewhere
    canonical: elsewhere-canonical
    canonicalIdentity: "a canonical another machine runs"
    canonicalLaunchDir: elsewhere
    canonicalLaunchModel: opus
    canonicalMachines: [some-other-host]
"""


def _write_exe(path, text):
    path.write_text(text)
    path.chmod(0o755)


@pytest.fixture(scope="session", autouse=True)
def world():
    """What every case only reads, made once per worker: the fleet record, the stubs, a launch
    directory and a handoff file per seat, and a handoff POINTER per seat recorded by the real
    `fleet-canonicals handoff --set` (a case copies the pointers into its own state directory)."""
    if not shutil.which("jq"):
        pytest.fail("jq is required")
    s = Path(tempfile.mkdtemp(prefix="fcq-world-", dir=ORIGINAL_TMP))
    (s / "bin").mkdir()
    os.symlink(DECL, s / "bin" / "fleet-decl")
    _write_exe(s / "bin" / "claude-stub", CLAUDE_STUB)
    _write_exe(s / "bin" / "trust-stub", TRUST_STUB)
    (s / "fast").mkdir()
    _write_exe(s / "fast" / "sleep", FAST_SLEEP)
    (s / "rec.yaml").write_text(RECORD.format(host=HOST))
    (s / "state-template").mkdir()
    env = {k: v for k, v in os.environ.items() if not k.startswith(("FLEET_", "CLAUDE_"))}
    env.update(FLEET_STATE=str(s / "state-template"), PATH=str(s / "bin") + os.pathsep + CLEAN_PATH)
    for n in ("alpha", "beta", "gamma", "director"):
        (s / n).mkdir()
        (s / (n + ".handoff.md")).write_text("handoff for %s\n" % n)
        p = subprocess.run([str(TOOL), "handoff", n + "-canonical", "--set", str(s / (n + ".handoff.md"))],
                           env=env, capture_output=True, text=True)
        assert p.returncode == 0, p.stdout + p.stderr
    # The handoff gate dates a document whose name carries no stamp by the commit that added it, so
    # these plain-named handoffs are committed (now, after every transcript's start).
    genv = dict(os.environ, **GIT_ENV)
    for cmd in (["init", "-q"], ["add", "--", "."], ["commit", "-q", "-m", "handoffs"]):
        subprocess.run(["git", "-C", str(s)] + cmd, check=True, env=genv, capture_output=True)
    yield s
    shutil.rmtree(s, ignore_errors=True)


def load_queue(path=None):
    """The queue file as a module. It reads its paths from the environment as it is loaded."""
    path = path or QUEUE_SRC
    loader = importlib.machinery.SourceFileLoader("fleet_canonicals_queue", str(path))
    spec = importlib.util.spec_from_loader("fleet_canonicals_queue", loader)
    mod = importlib.util.module_from_spec(spec)
    loader.exec_module(mod)
    return mod


class Fleet:
    """One case's world: a state directory, queue, sessions listing, config and so on, all new."""

    def __init__(self, root, world, monkeypatch):
        self.T, self.S, self.mp = root, world, monkeypatch
        T = root
        self.state = T / "state"
        self.Q = T / "requests"     # $FLEET_REQUESTS: one folder per requester (qp)
        self.audit = self.Q / "audit.jsonl"
        self.config = T / "config"
        self.agents = T / "agents.json"
        self.log = T / "claude.log"
        self.roster = T / "roster.json"
        self.pids, self.proc, self.jobs = T / "pids", T / "proc", T / "jobs"
        self.transcripts = T / "transcripts" / "p"
        self.usage = T / "run" / "claude-usage"
        self.trust_rc, self.trust_names = T / "trust.rc", T / "trust.names"
        self.snap = self.state / "sessions.json"
        for d in (self.transcripts, self.usage, self.pids, self.proc, T / "tmproots", T / "home"):
            d.mkdir(parents=True, exist_ok=True)
        shutil.copytree(world / "state-template", self.state)
        # The seats are declared and have never run (no listing row, no transcript). The handoff gate
        # accepts only the first-launch handoff `init` writes, in this state's stub directory, for such
        # a seat, so each case points its seats at one. A case that records its own pointer overrides it.
        (self.state / "stub-handoffs").mkdir()
        for n in ("alpha", "beta", "gamma", "director"):
            f = self.state / "stub-handoffs" / ("2026-01-01-000000-%s-canonical-first-launch.md" % n)
            f.write_text("first-launch handoff for %s\n" % n)
            (self.state / (n + "-canonical.handoff")).write_text("%s\n# set-at %s\n" % (f, int(time.time())))
        self.Q.mkdir()      # a request folder that is named and missing reads as a lost record of stops
        self.config.write_text("")
        self.log.write_text("")
        self.agents.write_text("[]")
        self.roster.write_text('{"workers":{}}')
        self.trust_rc.write_text("0\n")
        self.trust_names.write_text("")
        for k in [k for k in os.environ if k.startswith(("FLEET_", "CLAUDE_"))]:
            monkeypatch.delenv(k)
        # On macOS a launch over SSH is refused, so the SSH session a run happens to be in must not
        # reach a case. The launch fragment's default is under HOME, which is the fixture's below.
        monkeypatch.delenv("SSH_CONNECTION", raising=False)
        # A suite run inside a Claude Code sandbox inherits its marker, which would read every case as
        # sandboxed; the cases that test it set it themselves.
        monkeypatch.delenv("SANDBOX_RUNTIME", raising=False)
        env = {
            "HOME": T / "home", "XDG_STATE_HOME": T / "xdg-state", "XDG_CONFIG_HOME": T / "xdg-config",
            "FLEET_RECORD": world / "rec.yaml", "FLEET_DEVEL_ROOT": world, "FLEET_ROOT": world,
            "FLEET_STATE": self.state, "FLEET_REQUESTS": self.Q, "FLEET_TMPROOT_PREFIX": T / "tmproots",
            "FLEET_HANDOFFS_SEARCH": world, "FLEET_TRANSCRIPT_DIR": T / "transcripts",
            "XDG_RUNTIME_DIR": T / "run", "FLEET_CANONICALS_CONFIG": self.config,
            "FLEET_RESUME_WAIT": "0",
            # On macOS a launch also asks `launchctl managername` for its login session unless this is
            # set; empty turns the check off, so a run over SSH (Background) or at the screen agrees.
            "FLEET_MANAGERNAME_CMD": "",
            "FLEET_PID_RECORD_DIR": self.pids, "FLEET_PROC_ROOT": self.proc, "FLEET_JOBS_DIR": self.jobs,
            "FLEET_DAEMON_ROSTER": self.roster, "ROSTER": self.roster,
            "FLEET_AGENTS_JSON_CMD": "jq -c map(select(.live)) %s" % self.agents,
            "FLEET_AGENTS_JSON_ALL_CMD": "cat %s" % self.agents,
            "CLAUDE_LOG": self.log, "AGENTS": self.agents,
            "FLEET_CLAUDE_CMD": world / "bin" / "claude-stub",
            # Every launch first runs `fleet-repo update`; `true` keeps it off any real checkout.
            "FLEET_REPO_CMD": "true",
            "FLEET_HELP_TEXT": BIN.parent / "share" / "fleet-canonicals" / "help.txt",
            "FLEET_TRUST_CHECK_CMD": world / "bin" / "trust-stub",
            "TRUST_NAMES": self.trust_names, "TRUST_RC": self.trust_rc,
            # The real override reader, not a stub: it reads XDG_STATE_HOME as set above.
            "CLAUDE_USAGE_OVERRIDE_CMD": BIN / "executable_claude-usage-override",
            "FLEET_CANONICALS_BIN": str(TOOL), "FLEET_CANONICALS_QUEUE": QUEUE_SRC,
            "PATH": str(world / "bin") + os.pathsep + CLEAN_PATH,
            # No sandbox-lock tool: the machine's own would answer for this fixture HOME.
            "SANDBOX_LOCK_CMD": T / "no-sandbox-lock",
        }
        for k, v in env.items():
            monkeypatch.setenv(k, str(v))
        self.path = env["PATH"]
        self.q = load_queue()
        # Every machine runs the snapshot timer, and a missing snapshot refuses (since 2026-11-17), so
        # each case starts with a fresh one holding no seats: a seat it does not list is read
        # directly, as before the snapshot existed. It is retaken before each run, as the timer
        # would, until the case writes its own or removes it (no_snapshot).
        self._default_snapshot()

    # ---- the default snapshot
    DEFAULT_SNAPSHOT_MARK = "fixtureDefault"

    def _default_snapshot(self):
        tmp = Path(str(self.snap) + ".fixture")
        tmp.write_text(json.dumps({"version": 1, "takenAt": int(time.time()), "seats": {},
                                   self.DEFAULT_SNAPSHOT_MARK: True}))
        tmp.replace(self.snap)

    def _retake_default_snapshot(self):
        """Retake the default snapshot if it is still the one in place; True when it was retaken.
        A case's own snapshot, or one the tool wrote, is never replaced: the file must be unchanged
        between the read and the write."""
        try:
            before = self.snap.stat()
            if not json.loads(self.snap.read_text()).get(self.DEFAULT_SNAPSHOT_MARK):
                return False
            now = self.snap.stat()
            if (now.st_ino, now.st_mtime_ns) != (before.st_ino, before.st_mtime_ns):
                return False
            self._default_snapshot()
            return True
        except (OSError, ValueError):
            return False

    @contextlib.contextmanager
    def _snapshot_timer(self):
        """While a command runs, retake the default snapshot every half second, as a machine's
        snapshot timer keeps the real one fresh. Without it a pass of several requests outlasted the
        45 s snapshot-max-age on a slow Mac, and its last `up` refused (2026-11-30). It stops for good
        at the first snapshot that is not the default."""
        self._retake_default_snapshot()
        stop = threading.Event()

        def tick():
            while not stop.wait(0.5):
                if not self._retake_default_snapshot():
                    return
        t = threading.Thread(target=tick, daemon=True)
        t.start()
        try:
            yield
        finally:
            stop.set()
            t.join()

    def no_snapshot(self):
        self.snap.unlink(missing_ok=True)

    # ---- running things
    def call(self, fn, *args, timer=True):
        """Run a function of the queue module in this process; its exit becomes a status. timer=False
        runs it without the snapshot timer: for the snapshot command, which writes the snapshot
        itself, and whose write the timer could otherwise replace between its check and its own
        write (seen under load, 2026-11-30)."""
        out, err = io.StringIO(), io.StringIO()
        status = 0
        timing = self._snapshot_timer() if timer else contextlib.nullcontext()
        with timing, contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            try:
                status = fn(*args) or 0
            except SystemExit as e:
                status = e.code if isinstance(e.code, int) else 1
        return Result(status, out.getvalue() + err.getvalue())

    def request(self, *argv):
        return self.call(self.q.cmd_request, list(argv))

    def serve(self):
        """One pass of the runner, in this process. Returns what it printed."""
        r = self.call(self.q.cmd_serve, [])
        assert r.status == 0, r
        return r.out

    def snapshot(self):
        return self.call(self.q.cmd_snapshot, [], timer=False)

    def fc(self, *args, env=None, timeout=300):
        """The real `fleet-canonicals` as a process; stdout and stderr together, as 2>&1 had them."""
        timing = contextlib.nullcontext() if args[:1] == ("snapshot",) else self._snapshot_timer()
        with timing:
            p = subprocess.run([str(TOOL), *map(str, args)], stdin=subprocess.DEVNULL,
                               stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True,
                               timeout=timeout, env=dict(os.environ, **(env or {})))
        return Result(p.returncode, p.stdout)

    # ---- the queue
    def queued(self):
        return sorted(self.Q.glob("*/*.request.json")) if self.Q.is_dir() else []

    DEFAULT_FOLDER = "alpha-canonical"

    def qp(self, rid, kind, folder=None):
        """The path of request RID's KIND file (request, running, served, cancelled, result): in the
        folder that already holds a file of RID, else FOLDER, else DEFAULT_FOLDER. The folder is made."""
        if folder is None:
            hits = sorted(self.Q.glob("*/%s.*.json" % rid)) if self.Q.is_dir() else []
            folder = hits[0].parent.name if hits else self.DEFAULT_FOLDER
        (self.Q / folder).mkdir(parents=True, exist_ok=True)
        return self.Q / folder / ("%s.%s.json" % (rid, kind))

    def plant(self, rid, verb, name, requester, age=0, folder=None):
        """Write a request file directly, as a sandboxed writer could, bypassing every check
        `request` makes, so only the runner stands between it and the verb. It goes into the
        requester's own folder unless FOLDER names another (a forgery)."""
        self.qp(rid, "request", folder or requester).write_text(json.dumps(
            {"id": rid, "time": int(time.time()) - age, "verb": verb, "name": name,
             "reason": "test", "requester": requester}))

    def result_doc(self, rid):
        try:
            return json.loads(self.qp(rid, "result").read_text())
        except (OSError, ValueError):
            return {}

    def result(self, rid, key):
        return self.result_doc(rid).get(key) or ""

    def expect(self, rid, outcome, check, label):
        got = (self.result(rid, "outcome"), self.result(rid, "check"))
        assert got == (outcome, check), "%s (outcome %r, check %r; wanted %r, %r): %s" % (
            label, got[0], got[1], outcome, check, self.result_doc(rid))

    def set_config(self, text):
        self.config.write_text(text + "\n")

    def audit_lines(self):
        return [json.loads(l) for l in self.audit.read_text().splitlines()] if self.audit.exists() else []

    def add_audit(self, **entry):
        self.Q.mkdir(parents=True, exist_ok=True)
        with open(self.audit, "a") as fh:
            fh.write(json.dumps(entry) + "\n")

    def claude_calls(self):
        return self.log.read_text()

    # ---- the sessions listing, transcripts, pid records, roster
    def _rows(self):
        return json.loads(self.agents.read_text())

    def has_run(self, name):
        """A seat with a listing row is a seat that ran: its pointer goes back to the world's handoff, a
        committed document the gate can date against that session (the first-launch handoff is only for
        a seat that never ran)."""
        ptr = self.state / (name + ".handoff")
        if "first-launch" in ptr.read_text():     # not one the case recorded itself
            shutil.copy(self.S / "state-template" / (name + ".handoff"), ptr)

    def live_row(self, rid, name, state, session, **extra):
        self.has_run(name)
        rows = self._rows()
        rows.append(dict({"id": rid, "name": name, "state": state, "sessionId": session, "cwd": str(self.T / "home"),
                          "kind": "background", "startedAt": 1000, "live": True}, **extra))
        self.agents.write_text(json.dumps(rows))

    def done_row(self, rid, name, session):
        """A row that is not live: the live listing leaves it out, the full one has it."""
        self.has_run(name)
        rows = self._rows()
        rows.append({"id": rid, "name": name, "state": "done", "sessionId": session, "cwd": str(self.T / "home"),
                     "kind": "background", "startedAt": 1000})
        self.agents.write_text(json.dumps(rows))

    def stopped_row(self, rid, name):
        self.done_row(rid, name, "x")

    def edit_rows(self, fn):
        rows = self._rows()
        for r in rows:
            fn(r)
        self.agents.write_text(json.dumps(rows))

    def transcript(self, session, kind):
        lines = [{"type": "user", "message": {"role": "user", "content": "go"}, "timestamp": "2026-11-08T01:00:00Z"}]
        if kind == "ended":
            lines += [{"type": "assistant", "message": {"role": "assistant", "stop_reason": "end_turn"},
                       "timestamp": "2026-11-08T01:00:05Z"},
                      {"type": "system", "subtype": "turn_duration", "timestamp": "2026-11-08T01:00:06Z"},
                      {"type": "last-prompt"}]
        else:
            lines += [{"type": "assistant", "message": {"role": "assistant", "stop_reason": "tool_use"},
                       "timestamp": "2026-11-08T01:00:05Z"},
                      {"type": "user", "message": {"role": "user", "content": [{"type": "tool_result"}]},
                       "timestamp": "2026-11-08T01:00:09Z"}]
        (self.transcripts / (session + ".jsonl")).write_text("".join(json.dumps(l) + "\n" for l in lines))

    def future_transcript(self, session):
        """A transcript that began in 2099, so no recorded handoff is newer than the session."""
        lines = [{"type": "user", "message": {"role": "user", "content": "go"}, "timestamp": "2099-01-01T00:00:00Z"},
                 {"type": "system", "subtype": "turn_duration", "timestamp": "2099-01-01T00:00:06Z"}]
        (self.transcripts / (session + ".jsonl")).write_text("".join(json.dumps(l) + "\n" for l in lines))

    def roster_worker(self, session):
        d = json.loads(self.roster.read_text())
        d["workers"][session[:8]] = {"pid": 1, "sessionId": session}
        self.roster.write_text(json.dumps(d))

    def pid_record(self, pid, name, procstart, **extra):
        """A Claude Code per-process record naming a canonical (its process is not alive until
        `proc_alive` gives it a /proc entry)."""
        (self.pids / ("%s.json" % pid)).write_text(json.dumps(dict(
            {"pid": pid, "sessionId": "s", "kind": "bg", "name": name, "procStart": procstart, "status": "idle"}, **extra)))

    def proc_alive(self, pid, start):
        """A /proc/<pid>/stat whose field 22 is `start`."""
        (self.proc / str(pid)).mkdir(parents=True, exist_ok=True)
        (self.proc / str(pid) / "stat").write_text("%s (claude) S 1 1 1 0 -1 4194560 1 0 0 0 0 0 0 0 20 0 1 0 %s 1000 100\n" % (pid, start))

    def pid_for(self, pid, name, session, status):
        """A live pid record for a session: the record and its /proc entry."""
        (self.pids / ("%s.json" % pid)).write_text(json.dumps(
            {"pid": pid, "sessionId": session, "kind": "bg", "name": name, "procStart": "555", "status": status}))
        (self.proc / str(pid)).mkdir(parents=True, exist_ok=True)
        (self.proc / str(pid) / "stat").write_text("%s (claude) S 1 1 1 0 -1 0 0 0 0 0 0 0 0 0 20 0 1 0 555 1 1\n" % pid)

    def set_handoff(self, name, target):
        r = self.fc("handoff", name, "--set", target)
        assert r.status == 0, r

    def write_snapshot(self, age, name, state, why="fixture", **extra):
        seat = dict({"state": state, "why": why}, **extra)
        self.snap.write_text(json.dumps({"version": 1, "takenAt": int(time.time()) - age, "seats": {name: seat}}))

    def snap_seat(self, name):
        try:
            return json.loads(self.snap.read_text())["seats"][name]["state"]
        except (OSError, ValueError, KeyError):
            return "absent"


@pytest.fixture
def fleet(world, monkeypatch):
    root = Path(tempfile.mkdtemp(prefix="fcq-test-", dir=ORIGINAL_TMP))
    monkeypatch.chdir(root)
    yield Fleet(root, world, monkeypatch)
    shutil.rmtree(root, ignore_errors=True)


def audit_for(fl, rid):
    return [a for a in fl.audit_lines() if a.get("id") == rid]


# ================================================================= request

def test_request_queues_one_file(fleet):
    """Through the real chain: the verb a user types."""
    r = fleet.fc("request", "up", "alpha-canonical", "--reason", "start of day", "--as", "alpha-canonical")
    files = fleet.queued()
    assert r.status == 0 and len(files) == 1, "request queues one file (rc=%s): %s" % (r.status, r.out)
    doc = json.loads(files[0].read_text())
    assert [doc[k] for k in ("verb", "name", "requester", "reason")] == ["up", "alpha-canonical", "alpha-canonical", "start of day"], \
        "the request records verb, name, requester and reason: %s" % doc
    assert 0 <= time.time() - doc["time"] < 30, "the request records when it was written"
    assert not list(fleet.Q.glob("*/.tmp-*")), "request leaves no temp file behind (written then renamed)"


@pytest.mark.parametrize("verb", ["dedupe", "clean", "place"])
def test_request_refuses_verb(fleet, verb):
    r = fleet.request(verb, "alpha-canonical", "--reason", "x", "--as", "alpha-canonical")
    # The refusal must be the verb check's own: a self-request is also refused by request-own-verbs,
    # so a bare non-zero exit stays green with the verb check removed (its mutant, below).
    assert r.status != 0 and "cannot be requested" in r.out and not fleet.queued(), \
        "request refuses verb '%s': %s" % (verb, r.out)


@pytest.mark.parametrize("flag", ["--force", "--stub"])
def test_request_refuses_flag(fleet, flag):
    r = fleet.request("refresh", "alpha-canonical", "--reason", "x", "--as", "alpha-canonical", flag)
    assert r.status != 0 and "never accepted" in r.out and not fleet.queued(), \
        "request refuses %s (rc=%s): %s" % (flag, r.status, r.out)


def test_request_refuses_a_canonical_declared_for_another_machine(fleet):
    r = fleet.request("up", "elsewhere-canonical", "--reason", "x", "--as", "alpha-canonical")
    assert r.status != 0 and "not declared for this machine" in r.out, \
        "request refuses a canonical declared for another machine (rc=%s): %s" % (r.status, r.out)


def test_request_refuses_an_undeclared_name(fleet):
    r = fleet.request("up", "nosuch-canonical", "--reason", "x", "--as", "alpha-canonical")
    assert r.status != 0 and not fleet.queued(), "request refuses an undeclared name: %s" % r.out


def test_request_requires_a_reason(fleet):
    r = fleet.request("up", "alpha-canonical", "--as", "alpha-canonical")
    assert r.status != 0 and "--reason" in r.out, "request requires --reason (rc=%s): %s" % (r.status, r.out)
    ok = fleet.request("up", "alpha-canonical", "--reason", "start of day", "--as", "alpha-canonical")
    assert ok.status == 0, "(control) the same request with a reason is queued: %s" % ok.out


def test_request_without_a_requester_is_refused(fleet):
    r = fleet.request("up", "alpha-canonical", "--reason", "x")
    assert r.status != 0 and "--as" in r.out, \
        "request refuses when the requester cannot be told and --as is absent (rc=%s): %s" % (r.status, r.out)


def test_request_never_touch_default(fleet):
    r = fleet.request("refresh", "director-canonical", "--reason", "x", "--as", "director-canonical")
    assert r.status != 0 and "never-touch" in r.out and not fleet.queued(), \
        "request refuses a never-touch canonical (the default list), and nothing lands (rc=%s): %s" % (r.status, r.out)


def test_request_never_touch_configured(fleet):
    fleet.set_config("never-touch = gamma-canonical")
    r = fleet.request("up", "director-canonical", "--reason", "x", "--as", "director-canonical")
    assert r.status == 0, "the never-touch list is the config's when the key is set (rc=%s): %s" % (r.status, r.out)
    r = fleet.request("up", "gamma-canonical", "--reason", "x", "--as", "director-canonical")
    assert r.status != 0 and "never-touch" in r.out, \
        "request refuses a configured never-touch name (rc=%s): %s" % (r.status, r.out)


SESSION = "11111111-2222-3333-4444-555555555555"


def _inside_beta(fleet, monkeypatch):
    (fleet.usage / (SESSION + ".json")).write_text(
        json.dumps({"session_id": SESSION, "session_name": "beta-canonical", "seven_day_pct": 1}))
    monkeypatch.setenv("CLAUDE_CODE_SESSION_ID", SESSION)


def test_request_records_the_calling_sessions_name(fleet, monkeypatch):
    _inside_beta(fleet, monkeypatch)
    r = fleet.request("down", "beta-canonical", "--reason", "park")
    files = fleet.queued()
    assert r.status == 0 and files and json.loads(files[0].read_text())["requester"] == "beta-canonical", \
        "request records the calling session's canonical name as the requester (rc=%s): %s" % (r.status, r.out)


def test_request_as_cannot_contradict_the_calling_session(fleet, monkeypatch):
    _inside_beta(fleet, monkeypatch)
    r = fleet.request("down", "alpha-canonical", "--reason", "x", "--as", "director-canonical")
    assert r.status != 0 and "running inside 'beta-canonical'" in r.out, \
        "--as cannot name someone other than the calling session (rc=%s): %s" % (r.status, r.out)
    ok = fleet.request("down", "alpha-canonical", "--reason", "x", "--as", "beta-canonical")
    assert ok.status == 0, "(control) --as naming the calling session itself is accepted: %s" % ok.out


def test_request_refuses_a_second_request_for_a_queued_canonical(fleet):
    first = fleet.request("up", "gamma-canonical", "--reason", "x", "--as", "gamma-canonical")
    assert first.status == 0, "(control) the first request is queued: %s" % first.out
    r = fleet.request("up", "gamma-canonical", "--reason", "y", "--as", "gamma-canonical")
    assert r.status != 0 and "already queued" in r.out, \
        "request refuses a second request for a canonical already queued (rc=%s): %s" % (r.status, r.out)
    other = fleet.request("up", "alpha-canonical", "--reason", "y", "--as", "alpha-canonical")
    assert other.status == 0, "(control) a request for another canonical is not held up by it: %s" % other.out


# ================================================================= follow
# `follow <name>` chains what the hub did by hand after a seat parks: read the handoff's "What follows
# this park" line, place, queue refresh or down, and wait for the result. `fleet-canonicals` is a
# STUB here for `place` only (a case decides what place prints, returns and leaves behind); every
# other verb, `handoff` included, is the real tool, so the pointer the case records is the one
# follow resolves.

PLACE_STUB = """#!/bin/sh
if [ "$1" = place ]; then
  printf '%s\\n' "$*" >> "$PLACE_LOG"
  printf '%s\\n' "PLACE-STUB-OUTPUT"
  [ -z "$PLACE_ACTION" ] || sh -c "$PLACE_ACTION"
  exit "${PLACE_RC:-0}"
fi
exec "$REAL_TOOL" "$@"
"""

LINE1 = "**What follows this park: (1) refresh now, to continue working.** Nothing waits on a time."
LINE2 = "**What follows this park: (2) stop, brought back up tomorrow morning.** Back at 08:00."
LINE3 = "**What follows this park: (3) stop.**"
HUB = "director-canonical"


def _follow_setup(fleet, monkeypatch, line=LINE1, pad=0, staged=False, place_rc=0, place_action="",
                  name="alpha-canonical", record=True):
    """A seat's handoff with `line` after `pad` filler lines, pointed at by the seat's pointer (inside
    the staging directory when `staged`), and `place` stubbed. Returns the handoff's path."""
    where = fleet.state / "handoff-staging" if staged else fleet.state / "stub-handoffs"
    where.mkdir(parents=True, exist_ok=True)
    f = where / ("2026-11-19-0400-%s-park.md" % name)
    body = ["# Park", "", "**Supersedes:** nothing"] + ["filler %d" % i for i in range(pad)]
    if line:
        body.append(line)
    f.write_text("\n".join(body) + "\n")
    if record:
        fleet.set_handoff(name, f)
        # The seat has a live session, started in the transcript's first second, so the freshness
        # gate follow runs can date the pointer against it (recorded just now: after the start).
        fleet.live_row("fw000001", name, "idle", "s-fw")
        fleet.transcript("s-fw", "ended")
    stub = fleet.T / "fc-stub"
    _write_exe(stub, PLACE_STUB)
    fleet.place_log = fleet.T / "place.log"
    fleet.place_log.write_text("")
    for k, v in (("FLEET_CANONICALS_BIN", stub), ("REAL_TOOL", TOOL), ("PLACE_LOG", fleet.place_log),
                 ("PLACE_RC", place_rc), ("PLACE_ACTION", place_action)):
        monkeypatch.setenv(k, str(v))
    fleet.q.FOLLOW_POLL = 0.02
    return f


def _follow(fleet, *argv):
    return fleet.call(fleet.q.cmd_follow, list(argv))


def _placements(fleet, monkeypatch, *stamps):
    """alpha's one file in a handoffs repository, one placement commit for each stamp, at that time."""
    d = fleet.T / "handoffs"
    d.mkdir()
    f = d / "alpha-canonical.md"
    env = dict(os.environ, GIT_CONFIG_GLOBAL=os.devnull, GIT_CONFIG_NOSYSTEM="1", GIT_AUTHOR_NAME="t",
               GIT_AUTHOR_EMAIL="t@example.invalid", GIT_COMMITTER_NAME="t", GIT_COMMITTER_EMAIL="t@example.invalid")
    subprocess.run(["git", "-C", str(d), "init", "-q"], check=True, env=env)
    for n, stamp in enumerate(stamps):
        f.write_text("park %d\n" % n)
        at = dict(env, GIT_AUTHOR_DATE="@%d +0000" % stamp, GIT_COMMITTER_DATE="@%d +0000" % stamp)
        subprocess.run(["git", "-C", str(d), "add", f.name], check=True, env=at)
        subprocess.run(["git", "-C", str(d), "commit", "-q", "-m", "docs(handoffs): place from staging", "-m",
                        "placed: %s-alpha-canonical-park.md" % _stamp(stamp)], check=True, env=at)
    monkeypatch.setenv("FLEET_HANDOFFS_DIR", str(d))
    monkeypatch.setenv("FLEET_HANDOFFS_REPO", str(d))   # git is asked about this checkout only
    return f


def test_the_queue_dates_a_seats_one_file_by_its_latest_placement(fleet, monkeypatch):
    f = _placements(fleet, monkeypatch, TRANSCRIPT_START - 7200, TRANSCRIPT_START + 600)
    fleet.set_handoff("alpha-canonical", f)
    _pointer_set_at(fleet, "alpha-canonical", TRANSCRIPT_START + 900)
    fleet.transcript("s-fw", "ended")
    why = fleet.q.handoff_since_start("alpha-canonical", "s-fw")
    assert why is None, why


def test_the_queue_sees_a_newer_park_placed_as_the_seats_one_file(fleet, monkeypatch):
    _placements(fleet, monkeypatch, TRANSCRIPT_START + 900)
    older = fleet.state / "handoff-staging" / ("%s-alpha-canonical-park.md" % _stamp(TRANSCRIPT_START + 300))
    older.parent.mkdir(exist_ok=True)
    older.write_text("older\n")
    fleet.set_handoff("alpha-canonical", older)
    _pointer_set_at(fleet, "alpha-canonical", TRANSCRIPT_START + 1200)
    fleet.transcript("s-fw", "ended")
    why = fleet.q.handoff_since_start("alpha-canonical", "s-fw")
    assert why and "a newer handoff" in why, why


def _placed_by_place(fleet, f):
    """What a real `place` does to a staged file: copy it to the seat's one file in the handoffs directory
    and repoint."""
    dest = fleet.T / "handoffs" / "alpha-canonical.md"
    return "mkdir -p '%s' && cp '%s' '%s' && '%s' handoff alpha-canonical --set '%s' >/dev/null" % (
        dest.parent, f, dest, TOOL, dest)


ANSWER_WITHIN = 300.0   # seconds a runner thread waits for a request: a hang guard, not a pace


def _answer(fleet, docs, delay=0.3, poll=0.02, within=ANSWER_WITHIN):
    """A runner's part, from a thread: once a request is queued, write each result document in turn.
    It waits on a deadline, not a count of polls. Queueing runs the real fleet-decl, which on the
    loaded work Mac took longer than the 10 s that 500 polls of 0.02 s gave; the thread then
    returned without a word and `follow` waited out its window for a result that never came
    (2026-11-30). Giving up now says so on stderr, which pytest shows with the failing test."""
    def work():
        t_end = time.monotonic() + within
        while not (reqs := fleet.queued()):
            if time.monotonic() >= t_end:
                print("_answer: nothing was queued within %g s, so no result was written" % within, file=sys.stderr)
                return
            time.sleep(poll)
        rid = reqs[0].name[:-len(".request.json")]
        for d in docs:
            tmp = fleet.Q / (".tmp-" + rid)
            tmp.write_text(json.dumps(dict(d, id=rid)))
            os.replace(tmp, fleet.qp(rid, "result"))
            time.sleep(delay)
    t = threading.Thread(target=work, daemon=True)
    t.start()
    return t


DONE = {"outcome": "done", "check": None, "output": "refreshed alpha-canonical\nnew session up"}


def test_answer_waits_on_a_deadline_not_a_count_of_polls(fleet, monkeypatch):
    # The queue reads empty for more polls than the old bound of 500, as a slow fleet-decl makes it.
    real, n = fleet.queued, [0]
    def slow():
        n[0] += 1
        return [] if n[0] <= 600 else real()
    monkeypatch.setattr(fleet, "queued", slow)
    _follow_setup(fleet, monkeypatch, LINE1)
    _answer(fleet, [DONE], poll=0.001)
    r = _follow(fleet, "alpha-canonical", "--as", HUB, "--wait", "15")
    assert r.status == 0 and n[0] > 600, "the runner kept polling past 500 and answered (rc=%s, polls %d): %s" % (r.status, n[0], r.out)


def _queued_doc(fleet):
    files = fleet.queued()
    assert len(files) == 1, "one request is queued: %s" % files
    return json.loads(files[0].read_text())


def test_follow_refresh_places_queues_and_reports_the_served_result(fleet, monkeypatch):
    f = _follow_setup(fleet, monkeypatch, LINE1, staged=True)
    monkeypatch.setenv("PLACE_ACTION", _placed_by_place(fleet, f))
    _answer(fleet, [DONE])
    r = _follow(fleet, "alpha-canonical", "--as", HUB)
    doc = _queued_doc(fleet)
    assert r.status == 0, "follow of a (1) line, served done, exits 0: %s" % r
    assert [doc[k] for k in ("verb", "name", "requester")] == ["refresh", "alpha-canonical", HUB], \
        "follow of (1) queues a refresh from the hub: %s" % doc
    assert doc["reason"] == "follow: alpha-canonical.md says (1)", "the reason names the handoff and the line: %s" % doc
    assert fleet.place_log.read_text().strip() == "place", "place ran once, without --dry-run"
    assert "PLACE-STUB-OUTPUT" in r.out and "new session up" in r.out, "place's output and the verb's are shown: %s" % r.out


@pytest.mark.parametrize("line,n", [(LINE2, "2"), (LINE3, "3")])
def test_follow_stop_lines_queue_a_down(fleet, monkeypatch, line, n):
    _follow_setup(fleet, monkeypatch, line)
    _answer(fleet, [DONE])
    r = _follow(fleet, "alpha-canonical", "--as", HUB)
    doc = _queued_doc(fleet)
    assert r.status == 0 and doc["verb"] == "down" and doc["reason"].endswith("says (%s)" % n), \
        "follow of a (%s) line queues a down (rc=%s): %s %s" % (n, r.status, doc, r.out)
    assert ("request up" in r.out) == (n == "2"), "only (2) reminds the hub of the return: %s" % r.out


# A seat that stages again while `follow` is acting on its park: the successor must not start on the
# handoff the newer one replaces. `stage` holds the seat's stage lock while it writes; `follow` takes
# it at the moment of placing, re-reads what it read, and keeps it until the request is queued.

FORMS = HERE.parent / source_path("dot_config") / "handing-over-work" / "forms.json"


def _restaged_draft(fleet, f):
    draft = fleet.T / "restage.md"
    draft.write_text("# Park again\n\nSupersedes `%s`.\n%s\n\n## What follows\n%s\n\n## Read first\n- none\n\n"
                     "## Next step\n- none\n\n## Not written elsewhere\n- none\n" % (f.name, "", LINE3))
    return draft


def _stage(fleet, draft):
    return fleet.fc("stage", "alpha-canonical", draft)


def _stage_lock(fleet):
    return fleet.state / "alpha-canonical.stage.lock"


def _lock_is_held(path):
    try:
        os.close(_hold_lock(path))
    except BlockingIOError:
        return True
    return False


def _between_read_and_place(fleet, monkeypatch, act):
    """ACT() runs after `follow` has read the handoff's line and before it places."""
    real = fleet.q.park_measure

    def hooked(*args):
        act()
        return real(*args)
    monkeypatch.setattr(fleet.q, "park_measure", hooked)


def _refused_nothing_placed(fleet, r, why):
    assert r.status == 1 and why in r.out and "Nothing was" in r.out, r
    assert not fleet.queued(), "nothing is queued"
    assert fleet.place_log.read_text() == "", "place is not run"


def test_follow_refuses_a_handoff_restaged_after_it_read_it(fleet, monkeypatch):
    monkeypatch.setenv("HANDING_OVER_WORK_FORMS", str(FORMS))
    f = _follow_setup(fleet, monkeypatch, LINE1, staged=True)
    monkeypatch.setenv("PLACE_ACTION", _placed_by_place(fleet, f))
    staged = []
    _between_read_and_place(fleet, monkeypatch, lambda: staged.append(_stage(fleet, _restaged_draft(fleet, f))))
    r = _follow(fleet, "alpha-canonical", "--as", HUB, "--wait", "0")
    assert staged and staged[0].status == 0, "the restage itself succeeds: %s" % staged
    _refused_nothing_placed(fleet, r, "changed after follow read it")


def test_follow_refuses_a_staged_file_edited_after_it_read_it(fleet, monkeypatch):
    f = _follow_setup(fleet, monkeypatch, LINE1, staged=True)
    monkeypatch.setenv("PLACE_ACTION", _placed_by_place(fleet, f))
    _between_read_and_place(fleet, monkeypatch, lambda: f.write_text(f.read_text() + "one more line\n"))
    r = _follow(fleet, "alpha-canonical", "--as", HUB, "--wait", "0")
    _refused_nothing_placed(fleet, r, "changed after follow read it")


def test_follow_queues_nothing_when_the_pointer_moves_during_place(fleet, monkeypatch):
    f = _follow_setup(fleet, monkeypatch, LINE1, staged=True)
    other = fleet.T / "handoffs" / "2026-11-19-0500-alpha-canonical-park.md"
    # Written during place: present before, the gate would refuse it as a newer handoff than the pointer's.
    monkeypatch.setenv("PLACE_ACTION", _placed_by_place(fleet, f) + " && cp '%s' '%s' && '%s' handoff "
                       "alpha-canonical --set '%s' >/dev/null" % (f, other, TOOL, other))
    r = _follow(fleet, "alpha-canonical", "--as", HUB, "--wait", "0")
    assert r.status == 1 and "changed after follow read it" in r.out and "Nothing was queued" in r.out, r
    assert not fleet.queued(), "nothing is queued"


@pytest.mark.parametrize("flags", [("--wait", "0"), ("--dry-run",)])
def test_follow_refuses_while_a_stage_is_being_written(fleet, monkeypatch, flags):
    _follow_setup(fleet, monkeypatch, LINE1)
    fd = _hold_lock(_stage_lock(fleet))
    try:
        r, took = _bounded(lambda: _follow(fleet, "alpha-canonical", "--as", HUB, *flags), 60,
                           lambda: os.close(fd))
    finally:
        with contextlib.suppress(OSError):
            os.close(fd)
    _refused_nothing_placed(fleet, r, "being staged")
    assert took >= 1.9, "it waited its bound first: %s" % took


def test_follow_holds_the_stage_lock_from_place_until_the_request_is_queued(fleet, monkeypatch):
    f = _follow_setup(fleet, monkeypatch, LINE1, staged=True)
    seen = fleet.T / "lock-at-place"
    probe = ("python3 -c \"import fcntl,os,sys\nfd=os.open(sys.argv[1],os.O_RDONLY)\n"
             "fcntl.flock(fd,fcntl.LOCK_EX|fcntl.LOCK_NB)\" '%s' 2>/dev/null && echo free > '%s' || echo held > '%s'"
             % (_stage_lock(fleet), seen, seen))
    monkeypatch.setenv("PLACE_ACTION", probe + "; " + _placed_by_place(fleet, f))
    held = {}
    real_enqueue, real_wait = fleet.q.enqueue, fleet.q.follow_wait

    def enqueue(*args, **kw):
        held["enqueue"] = _lock_is_held(_stage_lock(fleet))
        return real_enqueue(*args, **kw)

    def wait(*args):
        held["wait"] = _lock_is_held(_stage_lock(fleet))
        return real_wait(*args)
    monkeypatch.setattr(fleet.q, "enqueue", enqueue)
    monkeypatch.setattr(fleet.q, "follow_wait", wait)
    _answer(fleet, [DONE])
    r = _follow(fleet, "alpha-canonical", "--as", HUB)
    assert r.status == 0, r
    assert seen.read_text() == "held\n", "held while place runs"
    assert held == {"enqueue": True, "wait": False}, "held at the queueing, free while follow waits: %s" % held


def _plant(fleet, kind):
    lock = _stage_lock(fleet)
    lock.unlink(missing_ok=True)      # the fixture's own `handoff --set` took it
    other = fleet.T / "other-file"
    other.write_text("keep\n")
    if kind == "symlink":
        lock.symlink_to(other)
    elif kind == "fifo":
        os.mkfifo(lock)
    elif kind == "hard link":
        os.link(other, lock)
    else:
        lock.mkdir()
    return other


@pytest.mark.parametrize("kind", ["symlink", "fifo", "hard link", "directory"])
def test_a_planted_stage_lock_refuses_follow_and_stage_without_hanging(fleet, monkeypatch, kind):
    monkeypatch.setenv("HANDING_OVER_WORK_FORMS", str(FORMS))
    f = _follow_setup(fleet, monkeypatch, LINE1, staged=True)
    other = _plant(fleet, kind)
    r, _ = _bounded(lambda: _follow(fleet, "alpha-canonical", "--as", HUB, "--wait", "0"), 60, lambda: None)
    _refused_nothing_placed(fleet, r, "stage lock")
    r, _ = _bounded(lambda: _stage(fleet, _restaged_draft(fleet, f)), 60, lambda: None)
    assert r.status != 0 and "stage lock" in r.out and "Nothing was staged" in r.out, r
    assert other.read_text() == "keep\n"
    assert sorted((fleet.state / "handoff-staging").iterdir()) == [f], "nothing new is staged"


def test_stage_waits_for_the_stage_lock_and_gives_up_at_its_bound(fleet, monkeypatch):
    monkeypatch.setenv("HANDING_OVER_WORK_FORMS", str(FORMS))
    monkeypatch.setenv("FLEET_STAGE_LOCK_WAIT", "0.3")
    f = _follow_setup(fleet, monkeypatch, LINE1, staged=True)
    draft = _restaged_draft(fleet, f)
    fd = _hold_lock(_stage_lock(fleet))
    r, _ = _bounded(lambda: _stage(fleet, draft), 60, lambda: os.close(fd))
    assert r.status != 0 and "Nothing was staged" in r.out and "stage again" in r.out, r
    monkeypatch.setenv("FLEET_STAGE_LOCK_WAIT", "60")
    threading.Timer(1.0, os.close, (fd,)).start()
    r, _ = _bounded(lambda: _stage(fleet, draft), 90, lambda: None)
    assert r.status == 0, "it stages once the lock is free: %s" % r


LINE_LIVE = "**What follows this park: (1) refresh now, held: the human is working live with this seat.**"


# A seat that has not yet staged its new park still points at the handoff it STARTED from. That
# document describes the sitting before, so its "What follows" line says nothing about this park:
# follow refuses (it does not poll for a better one) and leaves the staging directory and the queue
# as they were. It asks the same question as `handoff --check`, the gate refresh and down run.

def _recorded_at(fleet, epoch):
    """Re-stamp the seat's pointer as recorded at `epoch`; the session started at TRANSCRIPT_START."""
    _pointer_set_at(fleet, "alpha-canonical", epoch)


@pytest.mark.parametrize("flags", [("--wait", "0.3"), ("--dry-run",), ("--wait", "0")])
def test_follow_refuses_a_handoff_older_than_the_live_sessions_start(fleet, monkeypatch, flags):
    _follow_setup(fleet, monkeypatch, LINE1)
    _recorded_at(fleet, TRANSCRIPT_START - 3600)
    r = _follow(fleet, "alpha-canonical", "--as", HUB, *flags)
    assert r.status == 1 and "PREDATES the session" in r.out, \
        "a pointer recorded before the session started is refused (rc=%s): %s" % (r.status, r.out)
    assert "Nothing was placed or queued" in r.out and "stage" in r.out, \
        "the refusal says nothing was done and what the seat must do: %s" % r.out
    assert "the handoff gate refused" in r.out and "'alpha-canonical' has not parked" not in r.out, \
        "the refusal names the gate, then the gate's own reason: %s" % r.out
    assert r.out.index("the handoff gate refused") < r.out.index("PREDATES the session"), r.out
    assert not fleet.queued(), "nothing is queued"
    assert fleet.place_log.read_text() == "", "place is not run"


def test_follow_of_a_handoff_recorded_after_the_sessions_start_is_not_refused(fleet, monkeypatch):
    # The control for the case above: the same seat and session, the pointer recorded after the start
    # (the document is stamped before the pointer, as `stage` leaves it).
    _follow_setup(fleet, monkeypatch, LINE1)
    _recorded_at(fleet, int(time.time()))
    r = _follow(fleet, "alpha-canonical", "--as", HUB, "--dry-run")
    assert r.status == 0 and "would request refresh alpha-canonical" in r.out, \
        "a handoff recorded after the start is followed (rc=%s): %s" % (r.status, r.out)


def test_follow_asks_the_check_handoff_check_runs(fleet, monkeypatch):
    # One check, not two: what `handoff --check` calls NOT READY, follow refuses, and what it calls
    # READY, follow does not.
    _follow_setup(fleet, monkeypatch, LINE1)
    for at, ready in ((TRANSCRIPT_START - 3600, False), (int(time.time()), True)):
        _recorded_at(fleet, at)
        c = fleet.fc("handoff", "--check", "alpha-canonical")
        r = _follow(fleet, "alpha-canonical", "--as", HUB, "--dry-run")
        assert (c.status == 0) is ready and (r.status == 0) is ready, \
            "check rc=%s, follow rc=%s (ready=%s): %s %s" % (c.status, r.status, ready, c.out, r.out)


def test_follow_refuses_a_working_live_line_before_place(fleet, monkeypatch):
    _follow_setup(fleet, monkeypatch, LINE_LIVE)
    r = _follow(fleet, "alpha-canonical", "--as", HUB, "--wait", "0.2")
    assert r.status == 1 and "working live" in r.out and "--human-ok" in r.out, \
        "a working-live line is refused, naming the flag (rc=%s): %s" % (r.status, r.out)
    assert not fleet.queued() and fleet.place_log.read_text() == "", "nothing is queued and place did not run"


def test_follow_a_working_live_line_on_the_humans_ok_queues_the_refresh(fleet, monkeypatch):
    _follow_setup(fleet, monkeypatch, LINE_LIVE)
    _answer(fleet, [DONE])
    r = _follow(fleet, "alpha-canonical", "--as", HUB, "--human-ok")
    doc = _queued_doc(fleet)
    assert r.status == 0 and doc["verb"] == "refresh", \
        "with --human-ok the line is followed (rc=%s): %s %s" % (r.status, doc, r.out)


# A line that says the human is NOT working with the seat is followed: the hold reads an affirmative
# statement or the skill's `held:` marker, never the two words alone (director-canonical, 2026-12-06
# 20:27: a park saying "Jeremy is not working live with this seat" was refused).
LINES_NOT_LIVE = [
    "**What follows this park: (1) refresh now.** Jeremy is not working live with this seat (no message",
    "**What follows this park: (1) refresh now.** The human isn't working live with it tonight.",
    "**What follows this park: (1) refresh now.** Jeremy is no longer working live with this seat.",
]
# Held either way: the marker alone, an affirmative after a negated clause, and the plain statement.
LINES_LIVE = [
    "**What follows this park: (1) refresh now, held: the human is with this seat.**",
    "**What follows this park: (1) refresh now.** Not idle; Jeremy is working live with this seat.",
    "**What follows this park: (1) refresh now.** Jeremy is working live with this seat.",
]


@pytest.mark.parametrize("line", LINES_NOT_LIVE)
def test_follow_a_line_saying_the_human_is_not_working_live_is_followed(fleet, monkeypatch, line):
    _follow_setup(fleet, monkeypatch, line)
    _answer(fleet, [DONE])
    r = _follow(fleet, "alpha-canonical", "--as", HUB)
    doc = _queued_doc(fleet)
    assert r.status == 0 and doc["verb"] == "refresh", \
        "a negated working-live line is followed without --human-ok (rc=%s): %s %s" % (r.status, doc, r.out)


@pytest.mark.parametrize("line", LINES_LIVE)
def test_follow_a_held_or_affirmative_live_line_is_refused(fleet, monkeypatch, line):
    _follow_setup(fleet, monkeypatch, line)
    r = _follow(fleet, "alpha-canonical", "--as", HUB, "--wait", "0.2")
    assert r.status == 1 and "--human-ok" in r.out, \
        "a held or affirmative live line is refused (rc=%s): %s" % (r.status, r.out)
    assert not fleet.queued() and fleet.place_log.read_text() == "", "nothing is queued and place did not run"


def test_follow_a_handoff_with_no_line_is_refused_before_place(fleet, monkeypatch):
    _follow_setup(fleet, monkeypatch, line="")
    r = _follow(fleet, "alpha-canonical", "--as", HUB, "--wait", "0.2")
    assert r.status != 0 and "What follows this park" in r.out and "ask the seat" in r.out, \
        "a handoff with no line is refused, saying what to ask for (rc=%s): %s" % (r.status, r.out)
    assert not fleet.queued() and fleet.place_log.read_text() == "", "nothing is queued and place did not run"


def test_follow_a_line_after_the_first_fifteen_is_refused(fleet, monkeypatch):
    _follow_setup(fleet, monkeypatch, LINE1, pad=12)   # 3 header lines + 12 filler = line 16
    r = _follow(fleet, "alpha-canonical", "--as", HUB, "--wait", "0.2")
    assert r.status != 0 and not fleet.queued() and fleet.place_log.read_text() == "", \
        "a line on line 16 is refused with nothing queued and place not run (rc=%s): %s" % (r.status, r.out)


def test_follow_a_line_on_the_fifteenth_line_is_read(fleet, monkeypatch):
    _follow_setup(fleet, monkeypatch, LINE1, pad=11)   # 3 header lines + 11 filler = line 15
    _answer(fleet, [DONE])
    # follow's own window: a 0.2 s one failed whenever the answer came later, as it does under load.
    r = _follow(fleet, "alpha-canonical", "--as", HUB)
    assert r.status == 0, "(control) a line on line 15 is read: %s" % r


def test_follow_two_lines_are_refused(fleet, monkeypatch):
    f = _follow_setup(fleet, monkeypatch, LINE1)
    f.write_text(f.read_text() + LINE3 + "\n")
    r = _follow(fleet, "alpha-canonical", "--as", HUB, "--wait", "0.2")
    assert r.status != 0 and not fleet.queued() and fleet.place_log.read_text() == "", \
        "a handoff naming two lines is refused (rc=%s): %s" % (r.status, r.out)


def test_follow_by_a_non_hub_requester_is_refused_before_any_side_effect(fleet, monkeypatch):
    _follow_setup(fleet, monkeypatch, LINE1)
    r = _follow(fleet, "alpha-canonical", "--as", "beta-canonical", "--wait", "0.2")
    assert r.status != 0 and "request-any" in r.out, \
        "a requester outside request-any may not follow another seat's park (rc=%s): %s" % (r.status, r.out)
    assert not fleet.queued() and fleet.place_log.read_text() == "", "nothing is queued and place did not run"


def test_follow_refuses_a_never_touch_or_undeclared_name(fleet, monkeypatch):
    _follow_setup(fleet, monkeypatch, LINE1)
    for name in ("director-canonical", "nosuch-canonical", "elsewhere-canonical"):
        r = _follow(fleet, name, "--as", HUB)
        assert r.status != 0 and not fleet.queued(), "follow refuses %s (rc=%s): %s" % (name, r.status, r.out)
    assert fleet.place_log.read_text() == "", "place did not run"


def test_follow_refuses_a_canonical_with_a_request_already_queued(fleet, monkeypatch):
    _follow_setup(fleet, monkeypatch, LINE1)
    fleet.plant("r-held", "refresh", "alpha-canonical", HUB)
    r = _follow(fleet, "alpha-canonical", "--as", HUB)
    assert r.status != 0 and "already queued" in r.out and fleet.place_log.read_text() == "", \
        "follow refuses a seat with a request already queued, before place (rc=%s): %s" % (r.status, r.out)
    assert len(fleet.queued()) == 1, "no second request is queued"


def test_follow_propagates_a_missing_handoff_pointer(fleet, monkeypatch):
    _follow_setup(fleet, monkeypatch, LINE1, record=False)
    (fleet.state / "alpha-canonical.handoff").unlink()
    r = _follow(fleet, "alpha-canonical", "--as", HUB)
    # The freshness check follow runs first names it ("no handoff is recorded"); `handoff` itself, run
    # after it, would say "no handoff recorded".
    assert r.status != 0 and "no handoff" in r.out and "recorded" in r.out and not fleet.queued() \
        and fleet.place_log.read_text() == "", \
        "a seat with no resolvable pointer stops follow before place (rc=%s): %s" % (r.status, r.out)
    # The refusal says the gate refused and gives the gate's own reason; it does not claim the seat
    # has not parked, which is not why a seat with no pointer at all is refused.
    assert "the handoff gate refused" in r.out and "'alpha-canonical' has not parked" not in r.out, \
        "the refusal names the gate, not a guessed cause: %s" % r.out


def test_follow_stops_when_place_leaves_the_pointer_in_staging(fleet, monkeypatch):
    _follow_setup(fleet, monkeypatch, LINE1, staged=True, place_rc=1)
    r = _follow(fleet, "alpha-canonical", "--as", HUB, "--wait", "0.2")
    assert r.status != 0 and "was not placed" in r.out and "PLACE-STUB-OUTPUT" in r.out, \
        "a pointer still in staging after place stops follow (rc=%s): %s" % (r.status, r.out)
    assert not fleet.queued(), "nothing is queued"


def test_follow_continues_when_place_reports_judgment_for_another_seat(fleet, monkeypatch):
    f = _follow_setup(fleet, monkeypatch, LINE1, staged=True, place_rc=1)
    monkeypatch.setenv("PLACE_ACTION", _placed_by_place(fleet, f))
    _answer(fleet, [DONE])
    r = _follow(fleet, "alpha-canonical", "--as", HUB)
    assert r.status == 0 and "needing judgment" in r.out, \
        "place exiting 1 with this seat placed is a note, not a stop (rc=%s): %s" % (r.status, r.out)


def test_follow_hands_place_the_seats_stage_lock(fleet, monkeypatch):
    # `place` writes a pointer only under the seat's stage lock, which `follow` holds while it runs it.
    f = _follow_setup(fleet, monkeypatch, LINE1, staged=True)
    handed = fleet.T / "handed"
    monkeypatch.setenv("PLACE_ACTION", _placed_by_place(fleet, f)
                       + " && printf '%%s' \"$FLEET_STAGE_LOCK_FD\" > %s"
                       " && [ -e \"/dev/fd/${FLEET_STAGE_LOCK_FD#*:}\" ]" % shlex.quote(str(handed)))
    _answer(fleet, [DONE])
    r = _follow(fleet, "alpha-canonical", "--as", HUB)
    assert r.status == 0, "rc=%s: %s" % (r.status, r.out)
    assert re.fullmatch(r"alpha-canonical:[0-9]+", handed.read_text()), \
        "place is told the seat and the open descriptor: %r" % handed.read_text()


def _follow_with_place_line(fleet, monkeypatch, tag, seat, *argv):
    """follow of alpha-canonical where `place` prints one TAG line about SEAT; (the line, the result)."""
    f = _follow_setup(fleet, monkeypatch, LINE1, staged=True, place_rc=1)
    line = "%-15s %s  (to put it right, run the way out)" % (tag, seat)
    monkeypatch.setenv("PLACE_ACTION", _placed_by_place(fleet, f) + " && printf '%%s\\n' '%s'" % line)
    return line, _follow(fleet, "alpha-canonical", "--as", HUB, *argv)


@pytest.mark.parametrize("argv", [(), ("--dry-run",)])
def test_follow_stops_at_an_older_handoff_in_force_for_its_own_seat(fleet, monkeypatch, argv):
    line, r = _follow_with_place_line(fleet, monkeypatch, "OLDER-IN-FORCE", "alpha-canonical", "--wait", "0.2", *argv)
    assert r.status != 0 and "Nothing was queued" in r.out, "follow stops (rc=%s): %s" % (r.status, r.out)
    assert r.out.count(line) == 2, "place's line, with its way out, is repeated in the refusal: %s" % r.out
    assert not fleet.queued(), "nothing is queued"


# A longer name that begins with the seat's is another seat's.
@pytest.mark.parametrize("seat", ["beta-canonical", "alpha-canonical-extra"])
@pytest.mark.parametrize("tag", ["OLDER-IN-FORCE", "NOT-REPOINTED", "BY-HAND"])
def test_follow_goes_on_past_another_seats_pointer_line(fleet, monkeypatch, tag, seat):
    _answer(fleet, [DONE])
    _line, r = _follow_with_place_line(fleet, monkeypatch, tag, seat)
    assert r.status == 0 and len(fleet.queued()) == 1, "the refresh is queued (rc=%s): %s" % (r.status, r.out)
    assert "(not this seat's)" in r.out and "this seat's own" not in r.out, "the note: %s" % r.out


def test_follow_dry_run_goes_on_past_another_seats_older_line(fleet, monkeypatch):
    _line, r = _follow_with_place_line(fleet, monkeypatch, "OLDER-IN-FORCE", "alpha-canonical-extra", "--dry-run")
    assert r.status == 0 and "would request" in r.out and not fleet.queued(), "rc=%s: %s" % (r.status, r.out)


@pytest.mark.parametrize("outcome", ["refused", "failed"])
def test_follow_a_refused_or_failed_result_exits_1_and_shows_the_check(fleet, monkeypatch, outcome):
    _follow_setup(fleet, monkeypatch, LINE1)
    _answer(fleet, [{"outcome": outcome, "check": "working", "detail": "alpha-canonical is working"}])
    r = _follow(fleet, "alpha-canonical", "--as", HUB)
    assert r.status == 1 and outcome in r.out and "working" in r.out and "alpha-canonical is working" in r.out, \
        "a %s result exits 1 and shows its check and detail (rc=%s): %s" % (outcome, r.status, r.out)


def test_follow_keeps_waiting_through_a_waiting_result(fleet, monkeypatch):
    _follow_setup(fleet, monkeypatch, LINE1)
    _answer(fleet, [{"outcome": "waiting", "check": "working", "detail": "busy", "since": 1}, DONE], delay=0.3)
    r = _follow(fleet, "alpha-canonical", "--as", HUB, "--wait", "10")
    assert r.status == 0, "a waiting result is polled past, then done exits 0 (rc=%s): %s" % (r.status, r.out)
    assert r.out.count("still working") == 1, "the waiting line is printed once: %s" % r.out


def test_follow_times_out_with_exit_2_and_names_the_result_path(fleet, monkeypatch):
    _follow_setup(fleet, monkeypatch, LINE1)
    r = _follow(fleet, "alpha-canonical", "--as", HUB, "--wait", "0.3")
    rid = _queued_doc(fleet)["id"]
    assert r.status == 2 and "still pending" in r.out and rid + ".result.json" in r.out, \
        "no result in time exits 2 naming where it will appear (rc=%s): %s" % (r.status, r.out)


def test_follow_dry_run_queues_nothing_and_gives_place_dry_run(fleet, monkeypatch):
    _follow_setup(fleet, monkeypatch, LINE2)
    r = _follow(fleet, "alpha-canonical", "--as", HUB, "--dry-run")
    assert r.status == 0 and "would request down alpha-canonical (the handoff says (2))" in r.out \
        and "What follows this park: (2)" in r.out, "--dry-run says what it would request (rc=%s): %s" % (r.status, r.out)
    assert not fleet.queued(), "--dry-run queues nothing"
    assert fleet.place_log.read_text().split() == ["place", "--dry-run"], "place is given --dry-run"


def test_follow_wait_zero_queues_and_returns_without_polling(fleet, monkeypatch):
    _follow_setup(fleet, monkeypatch, LINE1)
    fleet.q.FOLLOW_POLL = 1000   # a poll would hang the case
    r = _follow(fleet, "alpha-canonical", "--as", HUB, "--wait", "0")
    rid = _queued_doc(fleet)["id"]
    assert r.status == 0 and rid + ".result.json" in r.out, \
        "--wait 0 queues, exits 0 and says where the result will appear (rc=%s): %s" % (r.status, r.out)


@pytest.mark.parametrize("wait", [None, "0.5"])
def test_follow_of_the_callers_own_seat_queues_and_returns_without_waiting(fleet, monkeypatch, wait):
    # Waiting on its own request keeps the calling session `working`, which the runner never serves,
    # so the request goes stale (director-canonical, 2026-12-07 13:14). The default wait is shrunk so a
    # follow that does wait fails with its timeout instead of hanging the case.
    fleet.set_config("never-touch =")
    monkeypatch.setattr(fleet.q, "FOLLOW_WAIT", 0.5)
    _follow_setup(fleet, monkeypatch, LINE1, name=HUB)
    r = _follow(fleet, HUB, "--as", HUB, *(("--wait", wait) if wait else ()))
    doc = _queued_doc(fleet)
    assert r.status == 0 and [doc[k] for k in ("verb", "name", "requester")] == ["refresh", HUB, HUB], \
        "a seat following its own park queues and exits 0 at once (rc=%s): %s %s" % (r.status, doc, r.out)
    assert doc["id"] + ".result.json" in r.out and "end this turn on a statement" in r.out, \
        "it says where the result will appear and how the turn must end: %s" % r.out


# `follow --message` carries a message into the refresh it queues, as `request refresh --message` does, under the
# same limits. A down starts no session, so a message on a stop line is refused before anything is placed.

def test_follow_message_rides_on_the_refresh_it_queues(fleet, monkeypatch):
    _follow_setup(fleet, monkeypatch, LINE1)
    r = _follow(fleet, "alpha-canonical", "--as", HUB, "--wait", "0", "--message", "read the new plan first")
    doc = _queued_doc(fleet)
    assert r.status == 0 and doc["verb"] == "refresh" and doc["message"] == "read the new plan first", \
        "the queued refresh carries the message (rc=%s): %s %s" % (r.status, doc, r.out)
    assert "message  read the new plan first" in r.out, "follow echoes the message as request does: %s" % r.out


def test_follow_message_file_is_read_and_stripped(fleet, monkeypatch):
    _follow_setup(fleet, monkeypatch, LINE1)
    mf = fleet.T / "order.txt"
    mf.write_text("\nread the new plan first\nthen proceed\n\n")
    r = _follow(fleet, "alpha-canonical", "--as", HUB, "--wait", "0", "--message-file", str(mf))
    assert r.status == 0 and _queued_doc(fleet)["message"] == "read the new plan first\nthen proceed", r


def test_follow_without_a_message_queues_none(fleet, monkeypatch):
    _follow_setup(fleet, monkeypatch, LINE1)
    _follow(fleet, "alpha-canonical", "--as", HUB, "--wait", "0")
    assert "message" not in _queued_doc(fleet), "control: no --message, no message key"


def test_follow_message_reaches_the_prompt_of_the_served_refresh(fleet, monkeypatch):
    _follow_setup(fleet, monkeypatch, LINE1)
    r = _follow(fleet, "alpha-canonical", "--as", HUB, "--wait", "0", "--message", "mind the gate\nthen proceed")
    rid = _queued_doc(fleet)["id"]
    fleet.serve()
    assert fleet.result(rid, "outcome") == "done", "the runner serves the follow's refresh: %s %s" % (r.out, fleet.result_doc(rid))
    assert "Order from %s:\nmind the gate\nthen proceed" % HUB in fleet.claude_calls(), fleet.claude_calls()


# `request refresh` places the seat's staged handoffs in the requester's own session, as `follow` does, so
# the hub runs no `place` by hand after it. Only that seat's: `place --seat <name>`. It runs after every
# check and before the request is written. The runner places nothing: it runs outside every sandbox, and
# a placement commits through the handoffs repository's hooks.

def _written_before_place(fleet):
    """A PLACE_ACTION that records, in place's log, any request file already written when place runs."""
    return "for f in '%s'/*/*.request.json; do [ -e \"$f\" ] && echo WRITTEN-BEFORE-PLACE >> '%s'; done; true" % (
        fleet.Q, fleet.place_log)


def test_request_refresh_places_the_seats_staged_handoffs_before_writing_the_request(fleet, monkeypatch):
    f = _follow_setup(fleet, monkeypatch, LINE1, staged=True)
    monkeypatch.setenv("PLACE_ACTION", _written_before_place(fleet) + "; " + _placed_by_place(fleet, f))
    r = fleet.request("refresh", "alpha-canonical", "--reason", "parked", "--as", HUB)
    assert r.status == 0 and len(fleet.queued()) == 1, "the refresh is queued: %s" % r
    assert fleet.place_log.read_text().strip() == "place --seat alpha-canonical", \
        "place ran once, for that seat only, before the request was written: %r" % fleet.place_log.read_text()
    assert "PLACE-STUB-OUTPUT" in r.out and "NOT PLACED" not in r.out, "place's output is shown: %s" % r.out
    assert fleet.q.follow_handoff("alpha-canonical")[1].splitlines()[-1] == str(fleet.T / "handoffs" / "alpha-canonical.md"), \
        "the seat's pointer names the placed copy"


def test_request_refresh_whose_placement_fails_is_still_written_and_says_not_placed(fleet, monkeypatch):
    # A commit gate in the handoffs repository refuses the copy: the request is written anyway, and the
    # session the runner starts reads the staged copy, as it did before `request` placed.
    f = _follow_setup(fleet, monkeypatch, LINE1, staged=True, place_rc=1)
    r = fleet.request("refresh", "alpha-canonical", "--reason", "parked", "--as", HUB)
    assert r.status == 0 and len(fleet.queued()) == 1, "a failed placement does not stop the request: %s" % r
    assert "NOT PLACED %s" % f.name in r.out and "place exited 1" in r.out, \
        "the output names the handoff left in staging: %s" % r.out


def test_a_refused_refresh_request_places_nothing(fleet, monkeypatch):
    _follow_setup(fleet, monkeypatch, LINE1, staged=True)
    fleet.plant("r-held", "refresh", "alpha-canonical", HUB)
    r = fleet.request("refresh", "alpha-canonical", "--reason", "again", "--as", HUB)
    assert r.status != 0 and "already queued" in r.out and fleet.place_log.read_text() == "", \
        "a refresh refused for a queued request places nothing (rc=%s): %s" % (r.status, r.out)
    r = fleet.request("refresh", "nosuch-canonical", "--reason", "parked", "--as", HUB)
    assert r.status != 0 and fleet.place_log.read_text() == "", \
        "a refresh of an undeclared seat places nothing (rc=%s): %s" % (r.status, r.out)
    assert len(fleet.queued()) == 1, "nothing more is queued"


@pytest.mark.parametrize("verb", ["down", "up", "resume"])
def test_request_of_another_verb_places_nothing(fleet, monkeypatch, verb):
    _follow_setup(fleet, monkeypatch, LINE1, staged=True)
    r = fleet.request(verb, "alpha-canonical", "--reason", "test", "--as", HUB)
    assert fleet.place_log.read_text() == "", "a requested %s runs no place (rc=%s): %s" % (verb, r.status, r.out)


def test_a_served_refresh_runs_no_place(fleet, monkeypatch):
    f = _follow_setup(fleet, monkeypatch, LINE1, staged=True)
    fleet.plant("r-np", "refresh", "alpha-canonical", HUB)
    fleet.serve()
    assert fleet.result("r-np", "outcome"), "the runner served the refresh: %s" % fleet.result_doc("r-np")
    assert fleet.place_log.read_text() == "", "the runner ran no place: %r" % fleet.place_log.read_text()
    assert str(f) in fleet.claude_calls(), "the session starts from the staged copy: %s" % fleet.claude_calls()


@pytest.mark.parametrize("line", [LINE2, LINE3])
def test_follow_message_on_a_stop_line_is_refused_before_place(fleet, monkeypatch, line):
    _follow_setup(fleet, monkeypatch, line)
    r = _follow(fleet, "alpha-canonical", "--as", HUB, "--message", "hello")
    assert r.status == 1 and "--message" in r.out and "down" in r.out and "Nothing was placed or queued" in r.out, r
    assert not fleet.queued() and fleet.place_log.read_text() == "", "nothing is placed or queued"


@pytest.mark.parametrize("text,ok", [("x" * 6000, True), ("x" * 6001, False),
                                     ("\n".join(["l"] * 40), True), ("\n".join(["l"] * 41), False)],
                         ids=["6000-chars", "6001-chars", "40-lines", "41-lines"])
def test_follow_message_holds_requests_limits(fleet, monkeypatch, text, ok):
    _follow_setup(fleet, monkeypatch, LINE1)
    r = _follow(fleet, "alpha-canonical", "--as", HUB, "--wait", "0", "--message", text)
    if ok:
        assert r.status == 0 and _queued_doc(fleet)["message"] == text, r
    else:
        assert r.status == 2 and "6000" in r.out and "40" in r.out and not fleet.queued() \
            and fleet.place_log.read_text() == "", "over a limit: refused with exit 2, nothing placed or queued: %s" % r


@pytest.mark.parametrize("argv,why", [(["--message", "a", "--message-file", "f"], "not both"),
                                      (["--message", "  "], "--message needs a value"),
                                      (["--message-file"], "--message-file needs a value"),
                                      (["--message-file", "/nonexistent/order.txt"], "cannot read --message-file")],
                         ids=["both", "blank", "no-path", "unreadable"])
def test_follow_message_bad_arguments_are_refused(fleet, monkeypatch, argv, why):
    _follow_setup(fleet, monkeypatch, LINE1)
    r = _follow(fleet, "alpha-canonical", "--as", HUB, *argv)
    assert r.status != 0 and why in r.out and not fleet.queued() and fleet.place_log.read_text() == "", (argv, r)


def test_follow_message_empty_file_is_refused(fleet, monkeypatch):
    _follow_setup(fleet, monkeypatch, LINE1)
    mf = fleet.T / "empty.txt"
    mf.write_text("\n \n")
    r = _follow(fleet, "alpha-canonical", "--as", HUB, "--message-file", str(mf))
    assert r.status == 1 and "empty" in r.out and not fleet.queued() and fleet.place_log.read_text() == "", r


def test_follow_dry_run_names_the_message(fleet, monkeypatch):
    _follow_setup(fleet, monkeypatch, LINE1)
    r = _follow(fleet, "alpha-canonical", "--as", HUB, "--dry-run", "--message", "read the new plan first")
    assert r.status == 0 and "with the message: read the new plan first" in r.out and not fleet.queued(), r


def test_follow_help_names_the_message_options(fleet, monkeypatch):
    r = _follow(fleet, "--help")
    assert "--message" in r.out and "--message-file" in r.out and "6000" in r.out, r.out


def test_contract_follow_dry_run_through_the_real_chain(fleet, monkeypatch):
    """fleet-canonicals -> python3 -> queue -> the real `handoff` and `place --dry-run`."""
    _follow_setup(fleet, monkeypatch, LINE1)
    monkeypatch.setenv("FLEET_CANONICALS_BIN", str(TOOL))
    (fleet.T / "handoffs").mkdir(exist_ok=True)
    monkeypatch.setenv("FLEET_HANDOFFS_DIR", str(fleet.T / "handoffs"))
    r = fleet.fc("follow", "alpha-canonical", "--dry-run", "--as", HUB)
    assert r.status == 0 and "would request refresh alpha-canonical (the handoff says (1))" in r.out, \
        "the real verb dispatches follow and its dry run reads the handoff (rc=%s): %s" % (r.status, r.out)
    assert not fleet.queued(), "the dry run queued nothing"


# ================================================================= park signals
# Before a refresh, `follow` and `request refresh` weigh four signals for the seat: (a) its context is
# under park-early-pct of its window; (b) the session that parked lasted under park-short-minutes;
# (c) this park's (b) holds and the seat's last audited refresh recorded (b) too; (d) the park text
# names the context gate while the snapshot reads under the high level. Two print one line: (a) with
# (b), (a) or (b) with gate text, or (b) on two refreshes running. The
# measure rides in a sidecar beside the request (<id>.park.json), never in the request, and the runner
# copies a valid one into a served result and its audit line. The refresh goes ahead either way.

PARK_GATE_LINE = "Parked at 20% at the context gate, so the next session starts clean."
PARK_AB = ("PARK LOOKS WRONG: alpha-canonical: (a) 84k of 1000k, under 25%; "
           "(b) the session lasted 5 min, under 15 min")
PARK_AD = "PARK LOOKS WRONG: alpha-canonical: (a) 84k of 1000k, under 25%; (d) the park text names the context gate"


def _iso(epoch):
    return time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime(epoch))


def _park_snapshot(fleet, tokens, window=1000000, session="s-fw", name="alpha-canonical", ctx=None):
    """A fresh snapshot naming the seat live, with its context as `snapshot` records it (or CTX, raw)."""
    ctx = ctx if ctx is not None else {
        "tokens": tokens, "window": window, "percent": round(100 * tokens / window, 1),
        "windowSource": "measured", "sessionId": session, "at": _iso(time.time())}
    fleet.snap.write_text(json.dumps({"version": 1, "takenAt": int(time.time()), "seats": {
        name: {"state": "live", "why": "fixture", "listed": True, "pids": [], "sessionIds": [session],
               "context": ctx}}}))


def _short_session(fleet, session="s-short", minutes=5):
    """A transcript whose first entry is MINUTES ago: a session that has run that long."""
    lines = [{"type": "user", "message": {"role": "user", "content": "go"}, "timestamp": _iso(time.time() - 60 * minutes)},
             {"type": "assistant", "message": {"role": "assistant", "stop_reason": "end_turn"},
              "timestamp": _iso(time.time())}]
    (fleet.transcripts / (session + ".jsonl")).write_text("".join(json.dumps(l) + "\n" for l in lines))


def _with_gate_text(f, text=PARK_GATE_LINE):
    f.write_text(f.read_text() + text + "\n")


def _sidecar(fleet, rid):
    """The park measure beside request RID, or None when there is none."""
    hits = sorted(fleet.Q.glob("*/%s.park.json" % rid))
    return json.loads(hits[0].read_text()) if hits else None


def test_park_one_signal_alone_prints_nothing(fleet, monkeypatch):
    # (a) alone: 84k of a 1000k window, a session that began long ago, a park text that names no gate.
    _follow_setup(fleet, monkeypatch, LINE1)
    _park_snapshot(fleet, 84000)
    _answer(fleet, [DONE])
    r = _follow(fleet, "alpha-canonical", "--as", HUB)
    doc = _queued_doc(fleet)
    side = _sidecar(fleet, doc["id"]) or {}
    assert r.status == 0 and doc["verb"] == "refresh", "the refresh is queued: %s" % r
    assert "PARK LOOKS WRONG" not in r.out and "park_looks_wrong" not in side, \
        "one signal alone prints nothing and carries no line: %s %s" % (r.out, side)
    assert side.get("park_early") is True and side.get("park_short") is False, \
        "the sidecar records what was measured, for the next park's signal (c): %s" % side
    assert not set(doc) & {"park_early", "park_short", "park_looks_wrong"}, \
        "the request's own shape is unchanged: %s" % doc


def test_park_two_signals_print_the_line_and_the_refresh_still_runs(fleet, monkeypatch):
    # (a) and (b): 84k of 1000k, in a session five minutes old. Through `request refresh` and the runner.
    _follow_setup(fleet, monkeypatch, LINE1)
    _short_session(fleet)
    _park_snapshot(fleet, 84000, session="s-short")
    r = fleet.request("refresh", "alpha-canonical", "--reason", "parked", "--as", HUB)
    assert r.status == 0 and PARK_AB in r.out, "two signals print the line, and the request is queued: %s" % r
    doc = _queued_doc(fleet)
    rid = doc["id"]
    assert (_sidecar(fleet, rid) or {}).get("park_looks_wrong") == PARK_AB, "the sidecar carries the line"
    # The fixture retakes no snapshot after the stop, so the refresh fails after it; a short wait keeps
    # the test quick. What it shows is that the runner ran the refresh rather than refusing it.
    monkeypatch.setenv("FLEET_REFRESH_SNAPSHOT_WAIT", "1")
    fleet.serve()
    res = fleet.result_doc(rid)
    assert res.get("outcome") != "refused" and "stopping alpha-canonical" in res.get("output", "") \
        and res.get("park_looks_wrong") == PARK_AB, \
        "the runner serves the refresh and its result carries the line: %s" % res
    (line,) = audit_for(fleet, rid)
    assert line.get("park_looks_wrong") == PARK_AB and line.get("park_short") is True, \
        "the audit line carries the line and the measures: %s" % line


def _earlier_queue(fleet, monkeypatch, rev="5b70c80"):
    """The queue as it stood before the sidecar existed, loaded from git, as a runner not yet updated.
    A full clone has that commit, so failing to show it fails the test; only a shallow clone skips."""
    rel = QUEUE_SRC.resolve().relative_to(HERE.parent / source_path())    # that commit has it at the top
    p = subprocess.run(["git", "-C", str(HERE.parent), "show", "%s:%s" % (rev, rel.as_posix())],
                       capture_output=True, text=True)
    if p.returncode != 0:
        shallow = subprocess.run(["git", "-C", str(HERE.parent), "rev-parse", "--is-shallow-repository"],
                                 capture_output=True, text=True).stdout.strip()
        if shallow == "true":
            pytest.skip("a shallow clone lacks the earlier runner's commit %s: %s" % (rev, p.stderr.strip()))
        pytest.fail("git cannot show the earlier runner at %s in a full clone: %s" % (rev, p.stderr.strip()))
    old = fleet.T / "old-bin" / "executable_fleet-canonicals-queue"
    old.parent.mkdir()
    old.write_text(p.stdout)
    return load_queue(old)


def test_a_runner_that_predates_the_sidecar_serves_the_refresh_and_ignores_it(fleet, monkeypatch):
    # A machine whose requester is updated before its runner: the request it writes must still be
    # served, and the sidecar beside it neither served nor refused.
    _follow_setup(fleet, monkeypatch, LINE1)
    _short_session(fleet)
    _park_snapshot(fleet, 84000, session="s-short")
    r = fleet.request("refresh", "alpha-canonical", "--reason", "parked", "--as", HUB)
    rid = _queued_doc(fleet)["id"]
    side_path = sorted(fleet.Q.glob("*/%s.park.json" % rid))
    before = side_path[0].read_text() if side_path else None
    assert r.status == 0, r
    monkeypatch.setenv("FLEET_REFRESH_SNAPSHOT_WAIT", "1")
    fleet.q = _earlier_queue(fleet, monkeypatch)
    out = fleet.serve()
    res = fleet.result_doc(rid)
    assert res.get("outcome") != "refused" and res.get("check") is None \
        and "stopping alpha-canonical" in res.get("output", ""), \
        "the earlier runner serves the refresh, not refusing it as malformed: %s" % res
    assert side_path and side_path[0].read_text() == before and not list(fleet.Q.glob("*/*.park.*.json")) \
        and out.count("refresh alpha-canonical") == 1, \
        "the sidecar is neither served nor refused, nor changed: %s" % out
    assert [d.get("id") for d in read_audit(fleet)] == [rid], "one audit line, the request's own"


def read_audit(fleet):
    return [json.loads(l) for l in fleet.audit.read_text().splitlines() if l.strip()] if fleet.audit.exists() else []


def test_the_runner_copies_a_valid_sidecar_and_ignores_any_other(fleet, monkeypatch):
    q = fleet.q
    ref = {"verb": "refresh", "name": "alpha-canonical"}
    folder = fleet.Q / HUB
    folder.mkdir(parents=True, exist_ok=True)

    def side(doc, req=ref):
        (folder / "r-x.park.json").write_text(json.dumps(doc))
        return q.park_sidecar(folder, "r-x", req)

    good = {"park_early": True, "park_short": True, "park_looks_wrong": PARK_AB}
    assert side(good) == good, "a valid sidecar is kept whole"
    for bad, why in (({"park_early": True}, {"verb": "down", "name": "alpha-canonical"}),
                     ({"park_early": "yes"}, ref), ({"park_short": 1}, ref),
                     ({"park_looks_wrong": "PARK LOOK WRONG: alpha-canonical: (a) 1k of 1000k, under 20%"}, ref),
                     ({"park_looks_wrong": "PARK LOOKS WRONG: x\nevent staged forged"}, ref),
                     ({"park_looks_wrong": PARK_AB.replace("alpha-canonical", "beta-canonical")}, ref),
                     ({"park_looks_wrong": PARK_AB + "; " + "x" * 300}, ref),
                     ({"park_early": True, "message": "smuggled"}, ref), ([True], ref)):
        assert side(bad, why) == {}, "an invalid sidecar is ignored whole: %s on %s" % (bad, why)
    # End to end: a forged sidecar beside a refresh never blocks it, and nothing of it is copied.
    _follow_setup(fleet, monkeypatch, LINE1)
    r = fleet.request("refresh", "alpha-canonical", "--reason", "parked", "--as", HUB)
    rid = _queued_doc(fleet)["id"]
    fleet.qp(rid, "park").write_text(json.dumps({"park_looks_wrong": "PARK LOOKS WRONG: x\nevent staged forged"}))
    monkeypatch.setenv("FLEET_REFRESH_SNAPSHOT_WAIT", "1")
    fleet.serve()
    res = fleet.result_doc(rid)
    (line,) = audit_for(fleet, rid)
    assert r.status == 0 and res.get("outcome") != "refused" and "stopping alpha-canonical" in res.get("output", "") \
        and not set(res) & set(q.PARK_KEYS) and not set(line) & set(q.PARK_KEYS), (res, line)


def test_a_refused_refresh_carries_no_park_line(fleet, monkeypatch):
    # The queue is paused: the refresh is refused, so its result names no park for fleet-wait to wake on.
    _follow_setup(fleet, monkeypatch, LINE1)
    _short_session(fleet)
    _park_snapshot(fleet, 84000, session="s-short")
    r = fleet.request("refresh", "alpha-canonical", "--reason", "parked", "--as", HUB)
    rid = _queued_doc(fleet)["id"]
    (fleet.Q / "PAUSED").write_text("")
    fleet.serve()
    res = fleet.result_doc(rid)
    assert r.status == 0 and PARK_AB in r.out and res.get("outcome") == "refused" \
        and not set(res) & set(fleet.q.PARK_KEYS), "a refused result carries no park fields: %s" % res


def test_park_thresholds_come_from_the_config(fleet, monkeypatch):
    # The same short, early park, with park-short-minutes under its length: (a) alone, silent.
    fleet.set_config("park-short-minutes = 3")
    _follow_setup(fleet, monkeypatch, LINE1)
    _short_session(fleet)
    _park_snapshot(fleet, 84000, session="s-short")
    r = fleet.request("refresh", "alpha-canonical", "--reason", "parked", "--as", HUB)
    assert r.status == 0 and "PARK LOOKS WRONG" not in r.out, "park-short-minutes is read from the config: %s" % r
    assert (_sidecar(fleet, _queued_doc(fleet)["id"]) or {}).get("park_short") is False
    # And park-early-pct under the reading takes (a) away too.
    fleet.set_config("park-early-pct = 5")
    assert fleet.q.park_check("alpha-canonical", None)[1].get("park_early") is False


def test_park_text_naming_the_gate_under_the_high_level_is_caught(fleet, monkeypatch):
    # The fault the check exists for: a park text saying the session parked at the context gate at
    # "20%", where the snapshot `status` reads says 84k of 1000k (8.4%). `follow` printed the line in the
    # hub's own session, so it marks the park seen for that session's fleet-wait.
    _inside(fleet, monkeypatch, HUB)
    f = _follow_setup(fleet, monkeypatch, LINE1)
    _with_gate_text(f)
    _park_snapshot(fleet, 84000)
    _answer(fleet, [DONE])
    r = _follow(fleet, "alpha-canonical", "--as", HUB)
    assert r.status == 0 and PARK_AD in r.out, "follow prints the line and queues the refresh: %s" % r
    rid = _queued_doc(fleet)["id"]
    assert (_sidecar(fleet, rid) or {}).get("park_looks_wrong") == PARK_AD
    assert rid in _mark_ids(fleet), "follow marks the park it printed, for its own fleet-wait: %s" % _mark(fleet)


def test_park_text_naming_the_gate_past_the_high_level_is_silent(fleet, monkeypatch):
    # The control: the same park text where the snapshot reads 300k of 1000k, at the gate in truth.
    f = _follow_setup(fleet, monkeypatch, LINE1)
    _with_gate_text(f)
    _park_snapshot(fleet, 300000)
    _answer(fleet, [DONE])
    r = _follow(fleet, "alpha-canonical", "--as", HUB)
    assert r.status == 0 and "PARK LOOKS WRONG" not in r.out, "a park at the gate in truth prints nothing: %s" % r


# A park starts at the high level, so one between watch and high is early. Each case gives the config,
# the tokens read of a 1000k window, and the percent the line names, or None where the signal is absent.
PARK_HIGH_CASES = [
    pytest.param("", 249000, 25, id="just-under-high"),
    pytest.param("", 250000, None, id="at-high"),
    pytest.param("context-high-pct = 30", 299000, 30, id="just-under-a-moved-high"),
    pytest.param("context-high-pct = 30", 300000, None, id="at-a-moved-high"),
    # The watch level above the reading, and the reading past high: a check that reads watch fires.
    pytest.param("context-watch-pct = 40", 300000, None, id="past-high-under-a-moved-watch")]


@pytest.mark.parametrize("config,tokens,under", PARK_HIGH_CASES)
def test_park_signal_a_holds_under_the_high_level(fleet, config, tokens, under):
    # In a five-minute session, (b) holds in every case, so the line prints exactly where (a) holds.
    fleet.set_config(config)
    _short_session(fleet)
    _park_snapshot(fleet, tokens, session="s-short")
    line, fields = fleet.q.park_check("alpha-canonical", None)
    assert fields.get("park_short") is True, "the control: (b) holds: %s" % fields
    want = "" if under is None else (
        "PARK LOOKS WRONG: alpha-canonical: (a) %dk of 1000k, under %d%%; "
        "(b) the session lasted 5 min, under 15 min" % (tokens // 1000, under))
    assert line == want and fields.get("park_early") is (under is not None), (line, fields)


@pytest.mark.parametrize("config,tokens,under", PARK_HIGH_CASES)
def test_park_signal_d_holds_under_the_high_level(fleet, config, tokens, under):
    # park-early-pct = 5 keeps (a) absent, and (b) holds, so the line prints exactly where (d) holds.
    fleet.set_config("park-early-pct = 5\n" + config)
    _short_session(fleet)
    _park_snapshot(fleet, tokens, session="s-short")
    f = fleet.T / "gate.md"
    f.write_text("# Park\n\n" + PARK_GATE_LINE + "\n")
    line, fields = fleet.q.park_check("alpha-canonical", f)
    assert fields.get("park_short") is True and fields.get("park_early") is False, "the control: %s" % fields
    want = "" if under is None else ("PARK LOOKS WRONG: alpha-canonical: (b) the session lasted 5 min, "
                                     "under 15 min; (d) the park text names the context gate")
    assert line == want, (line, fields)


@pytest.mark.parametrize("variable,value,tokens", [("FLEET_CONTEXT_HIGH_PCT", "30", 270000),
                                                   ("FLEET_PARK_EARLY_PCT", "40", 300000)])
def test_park_levels_read_their_variables(fleet, monkeypatch, variable, value, tokens):
    # Each reading is past the default high level of 25, so only the variable makes the park early.
    monkeypatch.setenv(variable, value)
    _short_session(fleet)
    _park_snapshot(fleet, tokens, session="s-short")
    line, fields = fleet.q.park_check("alpha-canonical", None)
    assert fields.get("park_early") is True and "under %s%%;" % value in line, (line, fields)


@pytest.mark.parametrize("early,tokens,is_early", [
    pytest.param(40, 350000, True, id="set-above-high"),
    pytest.param(20, 250000, False, id="set-below-high")])
def test_park_early_pct_stands_above_or_below_the_high_level(fleet, early, tokens, is_early):
    # park-early-pct replaces the high level for (a), whichever of the two is larger.
    fleet.set_config("context-high-pct = 30\npark-early-pct = %d" % early)
    _short_session(fleet)
    _park_snapshot(fleet, tokens, session="s-short")
    line, fields = fleet.q.park_check("alpha-canonical", None)
    assert fields.get("park_early") is is_early and ("under %d%%;" % early in line) is is_early, (line, fields)


def test_a_park_at_a_natural_break_between_watch_and_high_prints_nothing(fleet, monkeypatch):
    # 220k of 1000k, a long session, a park text that names no gate: (a) alone, recorded and silent.
    _follow_setup(fleet, monkeypatch, LINE1)
    _park_snapshot(fleet, 220000)
    r = fleet.request("refresh", "alpha-canonical", "--reason", "parked", "--as", HUB)
    side = _sidecar(fleet, _queued_doc(fleet)["id"]) or {}
    assert r.status == 0 and "PARK LOOKS WRONG" not in r.out and "park_looks_wrong" not in side, r
    assert side.get("park_early") is True, "between watch and high is early: %s" % side


def test_park_text_saying_it_did_not_park_at_the_gate_is_not_d(fleet, monkeypatch):
    # A negated sentence is not the gate: (a) alone, silent.
    f = _follow_setup(fleet, monkeypatch, LINE1)
    _with_gate_text(f, "Parked for the usage window, not at the context gate.")
    _park_snapshot(fleet, 84000)
    r = fleet.request("refresh", "alpha-canonical", "--reason", "parked", "--as", HUB)
    assert r.status == 0 and "PARK LOOKS WRONG" not in r.out, "a negated gate sentence is not (d): %s" % r
    assert not fleet.q.park_text_names_gate(f)


def test_park_two_short_sessions_in_a_row_are_signal_c(fleet, monkeypatch):
    # The seat's previous park (its served refresh's audit line) was short too: (b) and (c).
    fleet.add_audit(at=int(time.time()) - 600, id="r-prev", verb="refresh", name="alpha-canonical",
                    requester=HUB, outcome="done", check=None, park_short=True, park_early=False)
    _follow_setup(fleet, monkeypatch, LINE1)
    _short_session(fleet)
    _park_snapshot(fleet, 300000, session="s-short")
    r = fleet.request("refresh", "alpha-canonical", "--reason", "parked", "--as", HUB)
    assert r.status == 0 and ("PARK LOOKS WRONG: alpha-canonical: (b) the session lasted 5 min, under 15 min; "
                              "(c) its last two sessions were both short") in r.out, r


def test_park_two_early_parks_in_a_row_neither_short_print_nothing(fleet, monkeypatch):
    # (c) counts short sessions only: an early park after an early park, both long, is (a) alone.
    fleet.add_audit(at=int(time.time()) - 600, id="r-prev", verb="refresh", name="alpha-canonical",
                    requester=HUB, outcome="done", check=None, park_short=False, park_early=True)
    _follow_setup(fleet, monkeypatch, LINE1)
    _park_snapshot(fleet, 84000)
    r = fleet.request("refresh", "alpha-canonical", "--reason", "parked", "--as", HUB)
    assert r.status == 0 and "PARK LOOKS WRONG" not in r.out, "two early parks in a row are not (c): %s" % r


def test_park_unreadable_sources_count_as_absent(fleet, monkeypatch):
    # No readable snapshot, no transcript, no audit: no signal, no line, and no failure.
    _follow_setup(fleet, monkeypatch, LINE1)
    fleet.snap.write_text("not json")
    line, fields = fleet.q.park_check("alpha-canonical", None)
    assert line == "" and fields == {}, (line, fields)


@pytest.mark.parametrize("ctx", [
    '{"tokens": 84000, "window": 1000000, "percent": NaN, "sessionId": "s-x"}',
    '{"tokens": Infinity, "window": 1000000, "percent": 8.4, "sessionId": "s-x"}',
    '{"tokens": 84000, "window": Infinity, "percent": 8.4, "sessionId": "s-x"}',
    '{"tokens": 84000, "window": 1000000, "percent": "8.4", "sessionId": "s-x"}',
    '{"tokens": 84000, "window": 0, "percent": 8.4, "sessionId": "s-x"}'])
def test_park_a_snapshot_value_that_is_no_number_counts_as_absent(fleet, monkeypatch, ctx):
    _follow_setup(fleet, monkeypatch, LINE1)
    fleet.snap.write_text('{"version": 1, "takenAt": %d, "seats": {"alpha-canonical": {"state": "live", '
                          '"sessionIds": ["s-x"], "context": %s}}}' % (int(time.time()), ctx))
    line, fields = fleet.q.park_check("alpha-canonical", None)
    assert line == "" and "park_early" not in fields, (line, fields)


def test_park_a_fault_in_the_check_never_stops_the_refresh(fleet, monkeypatch):
    _follow_setup(fleet, monkeypatch, LINE1)

    def boom(*_a, **_k):
        raise RuntimeError("a fault in the measure")
    monkeypatch.setattr(fleet.q, "park_check", boom)
    r = fleet.request("refresh", "alpha-canonical", "--reason", "parked", "--as", HUB)
    doc = _queued_doc(fleet)
    assert r.status == 0 and doc["verb"] == "refresh" and _sidecar(fleet, doc["id"]) is None, \
        "the refresh is queued with every signal absent: %s" % r


def test_park_a_stubbed_refresh_leaves_no_record(fleet, monkeypatch):
    # `--stub` never passes the queue, so no park measure is written for one.
    _follow_setup(fleet, monkeypatch, LINE1)
    _short_session(fleet)
    _park_snapshot(fleet, 84000, session="s-short")
    r = fleet.request("refresh", "alpha-canonical", "--stub", "--reason", "x", "--as", HUB)
    assert r.status != 0 and not fleet.queued() and not list(fleet.Q.glob("*/*.park.json")), r
    # And a refresh whose park text is the handoff `--stub` generated: that seat wrote no park, so it is
    # not weighed and gets no sidecar.
    f = _follow_setup(fleet, monkeypatch, LINE1)
    f.write_text("# Handoff -- alpha-canonical, STUB (now)\n\nGenerated by `fleet-canonicals --stub`. "
                 "**No substantive handoff was written for the\n" + PARK_GATE_LINE + "\n")
    r = fleet.request("refresh", "alpha-canonical", "--reason", "parked", "--as", HUB)
    rid = _queued_doc(fleet)["id"]
    assert r.status == 0 and "PARK LOOKS WRONG" not in r.out and _sidecar(fleet, rid) is None, r


def test_park_a_staged_early_refresh_warns(fleet, monkeypatch):
    # A seat that staged its park and is refreshed before the hub placed it: the staged text is read.
    f = _follow_setup(fleet, monkeypatch, LINE1, staged=True)
    _with_gate_text(f)
    _park_snapshot(fleet, 84000)
    r = fleet.request("refresh", "alpha-canonical", "--reason", "parked", "--as", HUB)
    rid = _queued_doc(fleet)["id"]
    assert r.status == 0 and PARK_AD in r.out and (_sidecar(fleet, rid) or {}).get("park_looks_wrong") == PARK_AD, r


def test_a_down_request_carries_no_park_signals(fleet, monkeypatch):
    _follow_setup(fleet, monkeypatch, LINE1)
    _short_session(fleet)
    _park_snapshot(fleet, 84000, session="s-short")
    r = fleet.request("down", "alpha-canonical", "--reason", "done", "--as", HUB)
    doc = _queued_doc(fleet)
    assert r.status == 0 and "PARK LOOKS WRONG" not in r.out and _sidecar(fleet, doc["id"]) is None, (r, doc)


def test_the_earlier_runner_missing_from_a_full_clone_fails_rather_than_skips(fleet, monkeypatch):
    if subprocess.run(["git", "-C", str(HERE.parent), "rev-parse", "--is-shallow-repository"],
                      capture_output=True, text=True).stdout.strip() != "false":
        pytest.skip("only a full clone can show that a missing commit fails")
    try:
        _earlier_queue(fleet, monkeypatch, rev="0000000000000000000000000000000000000000")
    except pytest.fail.Exception:
        return
    except pytest.skip.Exception:
        pytest.fail("a full clone that cannot show the earlier runner skipped the test instead of failing it")
    pytest.fail("a commit that does not exist loaded a runner")


# ---- park: what the runner reads, and how it reads it
DEEP = "[" * 1000000 + "]" * 1000000   # nested past the parser's depth: json.loads raises RecursionError


def _release(paths):
    """Open each FIFO for writing and close it, so a reader blocked opening one gets an end of file."""
    for f in paths:
        try:
            os.close(os.open(f, os.O_WRONLY | os.O_NONBLOCK))
        except OSError:
            pass


def _serve_bounded(fleet, fifos=(), timeout=30):
    """One runner pass in a thread, bounded: a pass that has not ended after TIMEOUT seconds fails the
    test, after any FIFO it may be blocked on is released so that the thread ends."""
    box = {}

    def run():
        try:
            box["r"] = fleet.call(fleet.q.cmd_serve, [])
        except BaseException as e:      # noqa: BLE001 -- raised again below, in the test's thread
            box["e"] = e
    t = threading.Thread(target=run, daemon=True)
    t.start()
    t.join(timeout)
    hung = t.is_alive()
    while t.is_alive():
        _release(fifos)
        t.join(1)
    assert not hung, "the runner pass did not end within %ss: it blocked on a FIFO" % timeout
    if "e" in box:
        raise box["e"]
    assert box["r"].status == 0, box["r"]
    return box["r"].out


def _queued_refresh(fleet, monkeypatch):
    _follow_setup(fleet, monkeypatch, LINE1)
    _short_session(fleet)
    _park_snapshot(fleet, 84000, session="s-short")
    r = fleet.request("refresh", "alpha-canonical", "--reason", "parked", "--as", HUB)
    assert r.status == 0, r
    monkeypatch.setenv("FLEET_REFRESH_SNAPSHOT_WAIT", "1")
    return _queued_doc(fleet)["id"]


def test_a_nested_sidecar_never_stops_the_result_or_the_audit_line(fleet, monkeypatch):
    rid = _queued_refresh(fleet, monkeypatch)
    fleet.qp(rid, "park").write_text(DEEP)
    _serve_bounded(fleet)
    res = fleet.result_doc(rid)
    assert res.get("outcome") != "refused" and "stopping alpha-canonical" in res.get("output", "") \
        and not set(res) & set(fleet.q.PARK_KEYS), "the refresh is served, with no park fields: %s" % res
    assert len(audit_for(fleet, rid)) == 1, "its audit line is written, so the rate limits count it"


def test_a_fifo_sidecar_never_hangs_the_runner(fleet, monkeypatch):
    rid = _queued_refresh(fleet, monkeypatch)
    side = fleet.qp(rid, "park")
    side.unlink()
    os.mkfifo(side)
    _serve_bounded(fleet, [side])
    res = fleet.result_doc(rid)
    assert res.get("outcome") != "refused" and not set(res) & set(fleet.q.PARK_KEYS), res
    assert len(audit_for(fleet, rid)) == 1


def _other_request(fleet):
    fleet.plant("r-other", "up", "gamma-canonical", "gamma-canonical")
    return "r-other"


def test_a_nested_request_is_refused_and_the_pass_goes_on(fleet, monkeypatch):
    _follow_setup(fleet, monkeypatch, LINE1)
    other = _other_request(fleet)
    fleet.qp("r-deep", "request", HUB).write_text(DEEP)
    _serve_bounded(fleet)
    res = fleet.result_doc("r-deep")
    assert res.get("outcome") == "refused" and res.get("check") == "shape", \
        "a request nested past the parser's depth is refused as malformed: %s" % res
    assert len(audit_for(fleet, "r-deep")) == 1 and fleet.result_doc(other).get("outcome"), \
        "it has an audit line, and the other request in the pass has its result"


def test_a_fifo_request_is_refused_and_the_pass_goes_on(fleet, monkeypatch):
    _follow_setup(fleet, monkeypatch, LINE1)
    other = _other_request(fleet)
    fifo = fleet.qp("r-fifo", "request", HUB)
    os.mkfifo(fifo)
    _serve_bounded(fleet, [fifo])
    res = fleet.result_doc("r-fifo")
    assert res.get("outcome") == "refused" and res.get("check") == "shape", res
    assert len(audit_for(fleet, "r-fifo")) == 1 and fleet.result_doc(other).get("outcome")


def test_an_oversized_request_is_refused(fleet, monkeypatch):
    _follow_setup(fleet, monkeypatch, LINE1)
    fleet.qp("r-big", "request", HUB).write_text(json.dumps(
        {"id": "r-big", "time": int(time.time()), "verb": "up", "name": "gamma-canonical", "reason": "x" * (5 << 20),
         "requester": HUB}))
    _serve_bounded(fleet)
    assert fleet.result_doc("r-big").get("check") == "shape"


def test_a_nested_mark_never_stops_follow_marking_its_park(fleet, monkeypatch):
    # Where the mark is now, and where it was kept before it moved to the requester's own folder.
    folder = fleet.Q / HUB
    folder.mkdir(parents=True, exist_ok=True)
    (folder / "park-marks.json").write_text(DEEP)
    (fleet.state / "park-marks").mkdir(parents=True, exist_ok=True)
    (fleet.state / "park-marks" / ("fleet-wait.%s.json" % HUB)).write_text(DEEP)
    fleet.q.mark_park_seen(HUB, "r-1")
    assert json.loads((folder / "park-marks.json").read_text()) == {"offset": None, "ids": ["r-1"]}


def test_two_writers_of_one_mark_keep_both_ids(fleet, monkeypatch):
    # Each writer is slowed between reading the mark and renaming its new copy over it: without the
    # lock, the second reads the mark before the first replaced it, and one id is lost.
    folder = fleet.Q / HUB
    folder.mkdir(parents=True, exist_ok=True)
    real = os.replace

    def slow(a, b, *k, **kw):
        time.sleep(0.3)
        return real(a, b, *k, **kw)
    monkeypatch.setattr(fleet.q.os, "replace", slow)
    ts = [threading.Thread(target=fleet.q.mark_park_seen, args=(HUB, "r-%d" % i)) for i in range(2)]
    for t in ts:
        t.start()
    for t in ts:
        t.join(10)
    monkeypatch.setattr(fleet.q.os, "replace", real)
    assert _mark_ids(fleet) == ["r-0", "r-1"], _mark(fleet)


def test_request_refresh_marks_the_park_it_printed(fleet, monkeypatch):
    # In the hub's own session: the session that saw the line is the requester.
    _inside(fleet, monkeypatch, HUB)
    rid = _queued_refresh(fleet, monkeypatch)
    assert rid in _mark_ids(fleet), "request refresh marks the park it printed, as follow does: %s" % _mark(fleet)


def test_the_park_line_is_printed_only_once_the_request_is_queued(fleet, monkeypatch):
    _queued_refresh(fleet, monkeypatch)
    r = fleet.request("refresh", "alpha-canonical", "--reason", "again", "--as", HUB)
    assert r.status != 0 and "already queued" in r.out and "PARK LOOKS WRONG" not in r.out, \
        "a request refused as pending prints no park line: %s" % r


def test_a_sidecar_that_cannot_be_written_is_said_and_the_refresh_still_queued(fleet, monkeypatch):
    _follow_setup(fleet, monkeypatch, LINE1)
    _short_session(fleet)
    _park_snapshot(fleet, 84000, session="s-short")
    real = fleet.q.write_atomic

    def refuse(path, doc, *a, **k):
        if str(path).endswith(".park.json"):
            raise PermissionError(13, "Permission denied")
        return real(path, doc, *a, **k)
    monkeypatch.setattr(fleet.q, "write_atomic", refuse)
    r = fleet.request("refresh", "alpha-canonical", "--reason", "parked", "--as", HUB)
    doc = _queued_doc(fleet)
    assert r.status == 0 and doc["verb"] == "refresh" and _sidecar(fleet, doc["id"]) is None, r
    assert r.out.count("this park was not weighed for the record") == 1 and "Permission denied" in r.out, r.out


def test_prune_removes_an_old_orphan_sidecar_and_keeps_a_young_one(fleet):
    folder = fleet.Q / HUB
    folder.mkdir(parents=True, exist_ok=True)
    old, young = folder / "r-old.park.json", folder / "r-young.park.json"
    for f in (old, young):
        f.write_text(json.dumps({"park_early": True}))
    t = int(time.time())
    os.utime(old, (t - fleet.q.RETAIN_SECONDS - 60,) * 2)
    fleet.q.prune(t)
    assert not old.exists() and young.exists()


def test_park_c_compares_with_the_last_audited_refresh_not_the_last_measured_one(fleet, monkeypatch):
    # 30 days ago a short refresh; yesterday a refresh with no measure; now a short one. The last refresh
    # recorded no (b), so this is (b) alone: no (c), and no line.
    t = int(time.time())
    fleet.add_audit(at=t - 30 * 86400, id="r-30d", verb="refresh", name="alpha-canonical", requester=HUB,
                    outcome="done", check=None, park_short=True, park_early=False)
    fleet.add_audit(at=t - 86400, id="r-1d", verb="refresh", name="alpha-canonical", requester=HUB,
                    outcome="done", check=None)
    _follow_setup(fleet, monkeypatch, LINE1)
    _short_session(fleet)
    _park_snapshot(fleet, 300000, session="s-short")
    line, fields = fleet.q.park_check("alpha-canonical", None)
    assert line == "" and fields.get("park_short") is True, (line, fields)


@pytest.mark.parametrize("text,gate", [
    ("No blockers. Parked at the context gate.", True),
    ("I didn't finish the port, so I parked at the context gate.", True),
    ("Next session: park at the context gate (20%).", False),
    ("Park at the context gate, as the high level says.", False),
    ("Parked for the usage window, not at the context gate.", False)])
def test_park_gate_text_is_a_past_park_negated_only_where_bound_to_it(fleet, text, gate):
    f = fleet.T / "gate.md"
    f.write_text("# Park\n\n" + text + "\n")
    assert fleet.q.park_text_names_gate(f) is gate, text


@pytest.mark.parametrize("ctx,cfg,keep", [
    # A negative token count: (a) is dropped, (b) is kept.
    ({"tokens": -5000, "window": 1000000, "percent": 8.4}, "", {"park_short": True}),
    # park-early-pct over 999: (a) is dropped, (b) is kept.
    ({"tokens": 84000, "window": 1000000, "percent": 8.4}, "park-early-pct = 1000", {"park_short": True})])
def test_park_one_bad_value_drops_only_the_signal_it_feeds(fleet, monkeypatch, ctx, cfg, keep):
    if cfg:
        fleet.set_config(cfg)
    _follow_setup(fleet, monkeypatch, LINE1)
    _short_session(fleet)
    _park_snapshot(fleet, 0, session="s-short", ctx=dict(ctx, sessionId="s-short", at=_iso(time.time())))
    line, fields = fleet.q.park_measure("alpha-canonical", None)
    assert line == "" and fields == keep, (line, fields)


def test_park_a_seat_name_outside_the_line_form_keeps_the_measures(fleet, monkeypatch):
    # The line cannot name such a seat in the exact form, so it is dropped; the measures are kept.
    _follow_setup(fleet, monkeypatch, LINE1)
    _short_session(fleet)
    _park_snapshot(fleet, 84000, session="s-short", name="alpha canonical")
    line, fields = fleet.q.park_measure("alpha canonical", None)
    assert line == "" and fields == {"park_early": True, "park_short": True}, (line, fields)


# ---- park: round 4 (bounded locks, the audit read forward, the snapshot read bounded)

def _inside(fleet, monkeypatch, name):
    """This process runs inside the session named NAME, as Claude Code's session id and the usage
    recorder say."""
    (fleet.usage / (SESSION + ".json")).write_text(
        json.dumps({"session_id": SESSION, "session_name": name, "seven_day_pct": 1}))
    monkeypatch.setenv("CLAUDE_CODE_SESSION_ID", SESSION)


def _mark(fleet, who=HUB):
    """The park mark in WHO's requester folder, or None when there is none."""
    f = fleet.Q / who / "park-marks.json"
    return json.loads(f.read_text()) if f.is_file() else None


def _mark_ids(fleet, who=HUB):
    """The ids in WHO's park mark, in either form it has had: a list of ids, or {"offset", "ids"}."""
    m = _mark(fleet, who)
    return m if isinstance(m, list) else (m or {}).get("ids") or []


def _hold_lock(path):
    """Hold an exclusive flock on PATH through a read-only descriptor, as any seat that can read the
    file can; returns the descriptor. Closing it frees the lock."""
    path.parent.mkdir(parents=True, exist_ok=True)
    path.touch()
    fd = os.open(path, os.O_RDONLY)
    fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
    return fd


def _bounded(fn, timeout, release):
    """FN() in a thread, bounded: when it has not ended after TIMEOUT seconds, RELEASE() frees what it
    blocks on, so the thread ends, and the test fails. Returns (FN's value, seconds it took)."""
    box = {}

    def run():
        try:
            box["r"] = fn()
        except BaseException as e:      # noqa: BLE001 -- raised again below, in the test's thread
            box["e"] = e
    t0 = time.monotonic()
    t = threading.Thread(target=run, daemon=True)
    t.start()
    t.join(timeout)
    hung = t.is_alive()
    took = time.monotonic() - t0
    if hung:
        release()
        t.join(30)
    assert not hung, "it did not end within %ss: a lock or a FIFO held it without a bound" % timeout
    if "e" in box:
        raise box["e"]
    return box["r"], took


def test_a_held_mark_lock_delays_marking_a_park_two_seconds_at_most(fleet):
    # Any seat that can read the requester folder can hold the mark's lock. The mark is then written
    # without it after 2 s, said in one stderr line; only the requester can write the folder.
    fd = _hold_lock(fleet.Q / HUB / ".park-marks.lock")
    try:
        r, took = _bounded(lambda: fleet.call(fleet.q.mark_park_seen, HUB, "r-1", timer=False), 10,
                           lambda: os.close(fd))
    finally:
        with contextlib.suppress(OSError):
            os.close(fd)
    assert 2 <= took < 4 and r.out.count("was locked by another process for 2s") == 1, (took, r)
    assert _mark_ids(fleet) == ["r-1"], _mark(fleet)


def test_a_held_withdraw_lock_delays_a_cancel_two_seconds_at_most(fleet):
    rid = _queue_one(fleet)
    fd = _hold_lock(fleet.Q / "gamma-canonical" / ".withdraw.lock")
    try:
        r, took = _bounded(lambda: fleet.request("cancel", rid, "--as", "gamma-canonical"), 15,
                           lambda: os.close(fd))
    finally:
        with contextlib.suppress(OSError):
            os.close(fd)
    assert r.status == 0 and fleet.qp(rid, "cancelled").is_file() and 2 <= took < 5, (took, r)
    assert r.out.count("was held by another process for 2s; going on without it") == 1, r.out


def test_a_seat_holding_its_own_withdraw_lock_never_hangs_the_runner(fleet):
    # main's runner took this lock without a bound, under .serve.lock: a seat that planted a
    # *.cancelled.json in its own folder and held its lock stopped every pass until killed.
    fleet.plant("r-held", "up", "gamma-canonical", "gamma-canonical")
    os.replace(fleet.qp("r-held", "request"), fleet.qp("r-held", "cancelled"))
    fd = _hold_lock(fleet.Q / "gamma-canonical" / ".withdraw.lock")
    try:
        r, took = _bounded(lambda: fleet.call(fleet.q.cmd_serve, [], timer=False), 15, lambda: os.close(fd))
    finally:
        with contextlib.suppress(OSError):
            os.close(fd)
    assert r.status == 0 and 2 <= took < 8, (took, r)
    # The pass ended because the wait for the lock ran out, and says so: the tool waited the whole 2 s
    # and went on without the lock. A pass that never took the lock, or took it silently, shows neither.
    assert r.out.count("was held by another process for 2s; going on without it") == 1, r.out
    assert [a.get("outcome") for a in audit_for(fleet, "r-held")] == ["cancelled"], fleet.audit_lines()


def _fifo_snapshot(fleet):
    fleet.snap.unlink()
    os.mkfifo(fleet.snap)
    return [fleet.snap]


def test_a_fifo_at_the_snapshot_never_hangs_the_runner(fleet):
    # main's check_snapshot read the snapshot with a blocking open: every seat may write the state
    # folder, so a FIFO there stopped the pass at the first request that reached the check.
    fleet.plant("r-fifo-snap", "up", "gamma-canonical", "gamma-canonical")
    fifos = _fifo_snapshot(fleet)
    r, _ = _bounded(lambda: fleet.call(fleet.q.cmd_serve, [], timer=False), 20, lambda: _release(fifos))
    assert r.status == 0, r
    fleet.expect("r-fifo-snap", "refused", "snapshot", "a snapshot that is not a regular file is refused")
    assert "is not a regular file of at most 16 MiB" in fleet.result("r-fifo-snap", "detail"), fleet.result("r-fifo-snap", "detail")


def test_a_fifo_at_the_snapshot_never_hangs_the_presence_guards_read(fleet):
    fifos = _fifo_snapshot(fleet)
    ids, _ = _bounded(fleet.q.snapshot_session_ids, 10, lambda: _release(fifos))
    assert ids == {}, ids


def test_a_fifo_at_the_snapshot_never_hangs_request_refresh(fleet, monkeypatch):
    _follow_setup(fleet, monkeypatch, LINE1)
    fifos = _fifo_snapshot(fleet)
    r, _ = _bounded(lambda: fleet.call(fleet.q.cmd_request, ["refresh", "alpha-canonical", "--reason", "parked",
                                                             "--as", HUB], timer=False), 60,
                    lambda: _release(fifos))
    assert r.status == 0 and _queued_doc(fleet)["verb"] == "refresh", r


def test_a_fifo_at_the_snapshot_never_hangs_follow(fleet, monkeypatch):
    _follow_setup(fleet, monkeypatch, LINE1)
    fifos = _fifo_snapshot(fleet)
    r, _ = _bounded(lambda: fleet.call(fleet.q.cmd_follow, ["alpha-canonical", "--as", HUB, "--wait", "0"],
                                       timer=False), 60, lambda: _release(fifos))
    assert _queued_doc(fleet)["verb"] == "refresh", r


SNAPSHOT_CAP = 16 * 1024 * 1024     # the cap every reader of the snapshot has: 16 MiB, read as a regular file


def _snapshot_of_size(fleet, size):
    """The fleet's snapshot rewritten to exactly SIZE bytes: the same document and one padding field."""
    doc = json.loads(fleet.snap.read_text())
    doc["pad"] = ""
    doc["pad"] = "x" * (size - len(json.dumps(doc).encode()))
    text = json.dumps(doc)
    assert len(text.encode()) == size
    fleet.snap.write_text(text)


def test_the_snapshot_read_takes_a_file_of_16_mib_and_refuses_one_byte_more(fleet):
    _snapshot_of_size(fleet, SNAPSHOT_CAP)
    assert isinstance(fleet.q.read_snapshot(), dict), "a snapshot of exactly the cap is read"
    _snapshot_of_size(fleet, SNAPSHOT_CAP + 1)
    assert fleet.q.read_snapshot() is None, "a snapshot one byte over the cap is refused"


def test_the_snapshot_read_stops_at_the_cap_and_never_reads_a_large_file_whole(fleet, monkeypatch):
    # A sparse file of 64 MiB costs no disk. A reader with no cap would read all of it.
    with open(fleet.snap, "wb") as fh:
        fh.truncate(4 * SNAPSHOT_CAP)
    got = []
    real_read = os.read
    monkeypatch.setattr(os, "read", lambda fd, n: (lambda b: (got.append(len(b)), b)[1])(real_read(fd, n)))
    snap = fleet.q.read_snapshot()
    monkeypatch.undo()
    assert snap is None, snap
    assert sum(got) == SNAPSHOT_CAP + 1, "it read the cap and one byte more, and stopped: %d bytes" % sum(got)


def test_a_snapshot_over_the_cap_refuses_a_request_and_says_why(fleet):
    fleet.plant("r-big-snap", "up", "gamma-canonical", "gamma-canonical")
    _snapshot_of_size(fleet, SNAPSHOT_CAP + 1)
    r = fleet.call(fleet.q.cmd_serve, [], timer=False)
    assert r.status == 0, r
    fleet.expect("r-big-snap", "refused", "snapshot", "a snapshot over the cap is refused")
    assert "is not a regular file of at most 16 MiB" in fleet.result("r-big-snap", "detail"), fleet.result_doc("r-big-snap")


def _run_status(fleet):
    p = subprocess.run([str(TOOL), "status"], stdin=subprocess.DEVNULL, stdout=subprocess.PIPE,
                       stderr=subprocess.STDOUT, text=True, env=dict(os.environ), timeout=60)
    return p.returncode, p.stdout


def test_fleet_canonicals_reads_the_snapshot_to_16_mib_and_refuses_one_byte_more(fleet):
    # The tool's own reader (read_regular) has its own cap, so it has its own test. A file at the cap
    # is read and refused for its age, not for its size; one byte over is refused for its size.
    size_msg = "is not a regular file of at most 16 MiB"
    _snapshot_of_size(fleet, SNAPSHOT_CAP)
    rc, out = _run_status(fleet)
    assert size_msg not in out, "a snapshot of exactly the cap is read (rc=%s): %s" % (rc, out)
    _snapshot_of_size(fleet, SNAPSHOT_CAP + 1)
    rc, out = _run_status(fleet)
    assert rc != 0 and size_msg in out, "a snapshot one byte over the cap is refused (rc=%s): %s" % (rc, out)


def test_park_a_session_id_that_is_no_safe_id_reaches_no_glob(fleet, monkeypatch):
    # The snapshot names the session; every seat may write it, so "*" there would glob every
    # transcript. It is not a safe id, so (b) is absent.
    _follow_setup(fleet, monkeypatch, LINE1)
    _short_session(fleet)
    _park_snapshot(fleet, 84000, session="*")
    line, fields = fleet.q.park_check("alpha-canonical", None)
    assert "park_short" not in fields and fields.get("park_early") is True, (line, fields)


def test_a_requesters_long_fields_never_make_a_long_audit_line(fleet, monkeypatch):
    # Each field the runner copies from a request is cut to 128 characters, refused or served, and a
    # refusal's detail with it: a requester cannot push other lines out of a reader's read.
    big = "x" * (1 << 20)
    fleet.qp("r-long-verb", "request", "gamma-canonical").write_text(json.dumps(
        {"id": "r-long-verb", "time": int(time.time()), "verb": big, "name": "gamma-canonical", "reason": "r",
         "requester": "gamma-canonical", "message": big, "handoff": big}))
    fleet.qp("r-long-name", "request", "gamma-canonical").write_text(json.dumps(
        {"id": "r-long-name", "time": int(time.time()), "verb": "up", "name": "n" * 5000, "reason": "r",
         "requester": "gamma-canonical"}))
    fleet.qp("r-list-verb", "request", "gamma-canonical").write_text(json.dumps(
        {"id": "r-list-verb", "time": int(time.time()), "verb": ["y" * 5000] * 50, "name": "gamma-canonical",
         "reason": "r", "requester": "gamma-canonical"}))
    _refresh_with(fleet, "m" * 5000, rid="r-long-msg")
    monkeypatch.setenv("FLEET_REFRESH_SNAPSHOT_WAIT", "1")
    fleet.serve()
    raw = fleet.audit.read_text().splitlines()
    assert len(raw) == 4 and all(len(l) < 4096 for l in raw), [len(l) for l in raw]
    for rid in ("r-long-verb", "r-long-name", "r-list-verb"):
        (line,) = audit_for(fleet, rid)
        assert line.get("outcome") == "refused", line
    (served,) = audit_for(fleet, "r-long-msg")
    assert served.get("message") == "m" * 128 and fleet.result("r-long-msg", "message") == "m" * 5000, served


def _audit_text(lines):
    return "".join(json.dumps(d, sort_keys=True) + "\n" for d in lines)


def test_a_4063_character_audit_line_is_read_whole_across_a_piece_boundary(fleet):
    # The longest real audit line is 4,063 characters. The audit is read in 64 KiB pieces; this line
    # starts 2,000 bytes before the first piece ends, so it is cut by the read and must come back
    # whole. read_audit gives what the whole-file read gave, and last_park finds the line.
    q = fleet.q
    lines, size = [], 0
    piece = 64 * 1024      # the reader's piece, AUDIT_PIECE
    while size < piece - 2000:
        d = {"at": 1000 + len(lines), "id": "r-f%04d" % len(lines), "verb": "up", "name": "beta-canonical",
             "outcome": "done", "check": None, "pad": "p" * 200}
        lines.append(d)
        size += len(json.dumps(d, sort_keys=True)) + 1
    long = {"at": 99999, "id": "r-long", "verb": "refresh", "name": "alpha-canonical", "outcome": "done",
            "check": None, "park_short": True, "message": ""}
    long["message"] = "z" * (4063 - len(json.dumps(long, sort_keys=True)))
    assert len(json.dumps(long, sort_keys=True)) == 4063
    lines.append(long)
    lines.append({"at": 5, "id": "r-after", "verb": "down", "name": "gamma-canonical", "outcome": "done", "check": None})
    fleet.Q.mkdir(parents=True, exist_ok=True)
    fleet.audit.write_text(_audit_text(lines))
    assert size < piece < size + 4064, "the line straddles the first piece's end"
    assert q.read_audit() == lines
    assert q.last_park("alpha-canonical") == long


def test_an_audit_line_over_64_kib_is_skipped_and_counted(fleet):
    q = fleet.q
    lines = [{"at": 1, "id": "r-a", "verb": "up", "name": "beta-canonical", "outcome": "done", "check": None},
             {"at": 2, "id": "r-huge", "verb": "up", "name": "beta-canonical", "outcome": "done", "check": None,
              "pad": "h" * (65 * 1024)},
             {"at": 3, "id": "r-b", "verb": "refresh", "name": "alpha-canonical", "outcome": "done", "check": None,
              "park_short": True}]
    fleet.Q.mkdir(parents=True, exist_ok=True)
    fleet.audit.write_text(_audit_text(lines))
    box = {}

    def read():
        box["audit"], box["last"] = q.read_audit(), q.last_park("alpha-canonical")
    r = fleet.call(read, timer=False)
    assert box["audit"] == [lines[0], lines[2]] and box["last"] == lines[2], box
    assert r.out.count("skipped 1 audit line(s) over 64 KiB") == 2, \
        "each read says what it skipped, once: %s" % r.out


def test_a_terminals_as_writes_no_park_mark(fleet, monkeypatch):
    # The line was printed in a terminal, not to the hub's session: the hub's fleet-wait must still
    # wake on it, so `request refresh --as <hub>` from a terminal marks nothing.
    rid = _queued_refresh(fleet, monkeypatch)
    assert (_sidecar(fleet, rid) or {}).get("park_looks_wrong") == PARK_AB
    assert rid not in _mark_ids(fleet), _mark(fleet)


def test_follow_from_a_terminal_writes_no_park_mark(fleet, monkeypatch):
    f = _follow_setup(fleet, monkeypatch, LINE1)
    _with_gate_text(f)
    _park_snapshot(fleet, 84000)
    r = _follow(fleet, "alpha-canonical", "--as", HUB, "--wait", "0")
    rid = _queued_doc(fleet)["id"]
    assert r.status == 0 and PARK_AD in r.out and rid not in _mark_ids(fleet), (r, _mark(fleet))


def test_an_over_cap_mark_is_said_and_rewritten_with_only_the_new_id_and_no_offset(fleet):
    folder = fleet.Q / HUB
    folder.mkdir(parents=True, exist_ok=True)
    (folder / "park-marks.json").write_text(json.dumps({"offset": 7, "ids": ["r-%07d" % i for i in range(40000)]}))
    r = fleet.call(fleet.q.mark_park_seen, HUB, "r-new", timer=False)
    assert r.out.count("is over 256 KiB; rewriting it with only the new id and no offset") == 1, r.out
    assert _mark(fleet) == {"offset": None, "ids": ["r-new"]}, _mark(fleet)


def test_a_symlinked_mark_lock_is_refused_and_its_target_never_made(fleet):
    # open(lock, "a") follows a link and creates what it points at. The requester folder is the seat's own,
    # so the name may be a link it planted.
    folder = fleet.Q / HUB
    folder.mkdir(parents=True, exist_ok=True)
    target = fleet.Q.parent / "mark-lock-target"
    (folder / ".park-marks.lock").symlink_to(target)
    r = fleet.call(fleet.q.mark_park_seen, HUB, "r-1", timer=False)
    assert not target.exists() and _mark(fleet) is None, (r, _mark(fleet))
    assert r.out.count("refusing the park mark lock") == 1, r.out


def test_a_fifo_as_the_mark_lock_is_refused_without_blocking(fleet):
    # open(lock, "a") on a FIFO with no reader blocks for ever.
    folder = fleet.Q / HUB
    folder.mkdir(parents=True, exist_ok=True)
    fifo = folder / ".park-marks.lock"
    os.mkfifo(fifo)
    r, _ = _bounded(lambda: fleet.call(fleet.q.mark_park_seen, HUB, "r-1", timer=False), 10,
                    lambda: _release([fifo]))
    assert _mark(fleet) is None and r.out.count("refusing the park mark lock") == 1, (r, _mark(fleet))


def test_a_hard_linked_mark_lock_is_refused_and_the_other_file_never_locked(fleet):
    # A hard link to another file would be locked as if it were the seat's own, as withdraw_lock refuses.
    folder = fleet.Q / HUB
    folder.mkdir(parents=True, exist_ok=True)
    other = fleet.Q.parent / "mark-lock-other"
    other.write_text("keep")
    os.link(other, folder / ".park-marks.lock")
    r = fleet.call(fleet.q.mark_park_seen, HUB, "r-1", timer=False)
    assert _mark(fleet) is None and r.out.count("refusing the park mark lock") == 1, (r, _mark(fleet))
    assert "2 links" in r.out and other.read_text() == "keep", r.out


@pytest.mark.parametrize("text", [
    "Parked early, below the context gate.",
    "Parked before the context gate, for the usage window.",
    "I parked.The context gate fired after."])
def test_park_gate_text_of_the_read_is_not_a_park_at_the_gate(fleet, text):
    # The three texts the read of the check's third round named: a park placed short of the gate
    # ("below", "before"), and two sentences with no space after the stop.
    f = fleet.T / "gate.md"
    f.write_text("# Park\n\n" + text + "\n")
    assert fleet.q.park_text_names_gate(f) is False, text
    # Positive control, through the same file and reader: a park at the gate is named, so the False
    # above is the text's and not a reader that answers False for everything.
    f.write_text("# Park\n\nParked at the context gate.\n")
    assert fleet.q.park_text_names_gate(f) is True


@pytest.mark.parametrize("text", [
    "Parked, as planned before, at the context gate.",
    "Parked at 18%, below my usual level, at the context gate.",
    "Parked at 18%, below the usual level, at the context gate.",
    "Parked, under the new rule, at the context gate.",
    "Parked short of time, at the context gate.",
    "Parked just short of 25% at the context gate.",
    "Parked under pressure at the context gate."])
def test_a_bare_before_or_below_elsewhere_in_the_sentence_does_not_silence_a_park_at_the_gate(fleet, text):
    f = fleet.T / "gate.md"
    f.write_text("# Park\n\n" + text + "\n")
    assert fleet.q.park_text_names_gate(f) is True, text


@pytest.mark.parametrize("text", [
    "Parked well before the context gate.",
    "Parked early, below the 20% context gate.",
    "Parked before it reached the context gate.",
    "Parked at 22%, under the context gate.",
    "Parked at 22%, short of the context gate."])
def test_before_or_below_that_leads_to_the_gate_places_the_park_short_of_it(fleet, text):
    f = fleet.T / "gate.md"
    f.write_text("# Park\n\n" + text + "\n")
    assert fleet.q.park_text_names_gate(f) is False, text


# ---- an id or a name is never cut in an audit line (round 6)

LONG_ID = "20261221T000000Z-" + "a" * 150      # 167 characters


def test_a_withdrawn_file_with_an_id_over_128_characters_is_recorded_once_in_three_passes(fleet):
    # An earlier form matched the whole id but wrote the cut one, so each pass found no line for the file and
    # wrote another (3 passes, 3 lines).
    fleet.plant(LONG_ID, "up", "gamma-canonical", "gamma-canonical")
    os.replace(fleet.qp(LONG_ID, "request"), fleet.qp(LONG_ID, "cancelled"))
    for _ in range(3):
        fleet.serve()
    [line] = fleet.audit_lines()
    assert line["outcome"] == "cancelled" and line["id"] == LONG_ID[:128] and line["id_cut"] is True, line
    assert line["id_sha256"] == hashlib.sha256(LONG_ID.encode()).hexdigest(), line


def test_a_withdrawn_file_with_an_id_of_128_characters_keeps_its_whole_id_and_is_recorded_once(fleet):
    rid = ("20261221T000000Z-" + "b" * 150)[:128]
    fleet.plant(rid, "up", "gamma-canonical", "gamma-canonical")
    os.replace(fleet.qp(rid, "request"), fleet.qp(rid, "cancelled"))
    for _ in range(3):
        fleet.serve()
    [line] = fleet.audit_lines()
    assert line["id"] == rid and "id_cut" not in line, line


def test_two_withdrawn_files_with_the_same_first_128_characters_are_each_recorded_once(fleet):
    ids = [LONG_ID + "x", LONG_ID + "y"]
    for rid in ids:
        fleet.plant(rid, "up", "gamma-canonical", "gamma-canonical")
        os.replace(fleet.qp(rid, "request"), fleet.qp(rid, "cancelled"))
    for _ in range(2):
        fleet.serve()
    assert sorted(a["id_sha256"] for a in fleet.audit_lines()) == \
        sorted(hashlib.sha256(i.encode()).hexdigest() for i in ids), fleet.audit_lines()


def test_a_request_with_an_id_over_128_characters_is_refused_and_recorded_once_with_the_id_cut_and_marked(fleet):
    fleet.plant(LONG_ID, "up", "gamma-canonical", "gamma-canonical")
    for _ in range(3):
        fleet.serve()
    fleet.expect(LONG_ID, "refused", "shape", "an id over 128 characters is refused at intake")
    assert "over the 128" in fleet.result(LONG_ID, "detail"), fleet.result_doc(LONG_ID)
    [line] = fleet.audit_lines()
    assert line["id"] == LONG_ID[:128] and line["id_cut"] is True and len(json.dumps(line)) < 2500, line


def test_an_id_of_128_characters_is_not_cut_or_marked_in_its_audit_line(fleet):
    rid = ("20261221T000000Z-" + "c" * 150)[:128]
    fleet.plant(rid, "up", "gamma-canonical", "gamma-canonical")
    fleet.serve()
    [line] = fleet.audit_lines()
    assert line["id"] == rid and "id_cut" not in line, line


def _long_requester(n):
    return ("r" * n)


def test_an_adhoc_name_over_128_characters_is_refused_by_request_and_by_the_runner(fleet):
    _root, proj = _adhoc_root(fleet)
    who = _long_requester(102)             # adhoc- + 102 + -<15>-<4> = 129
    fleet.set_config("request-any = %s" % who)
    r = _adhoc(fleet, d=proj, requester=who)
    assert r.status == 1 and "128" in r.out and "Nothing was queued" in r.out and not fleet.queued(), r
    name = _plant_adhoc(fleet, "r-ah-129", proj, requester=who)
    assert len(name) == 129
    fleet.serve()
    fleet.expect("r-ah-129", "refused", "shape", "the runner refuses an ad hoc name over 128")
    assert "--bg" not in fleet.claude_calls(), fleet.claude_calls()
    [line] = audit_for(fleet, "r-ah-129")
    assert line["name"] == name[:128] and line["name_cut"] is True, line
    fleet.serve()
    assert len(audit_for(fleet, "r-ah-129")) == 1


def test_request_down_works_for_the_longest_adhoc_name_intake_accepts(fleet):
    _root, proj = _adhoc_root(fleet)
    who = _long_requester(101)             # the name is exactly 128 characters
    fleet.set_config("request-any = %s" % who)
    r = _adhoc(fleet, d=proj, requester=who)
    assert r.status == 0, r
    [doc] = _queued_adhoc(fleet)
    name = doc["name"]
    assert len(name) == 128 and len(doc["id"]) <= 128, (len(name), len(doc["id"]))
    fleet.serve()
    fleet.expect(doc["id"], "done", "", "a 128-character ad hoc name is served")
    [line] = audit_for(fleet, doc["id"])
    assert line["name"] == name and "name_cut" not in line, "the name is never cut: %s" % line
    _adhoc_live_row(fleet, "ah000128", name, "s-ah128")
    d = fleet.request("down", name, "--reason", "done", "--as", who)
    assert d.status == 0, d
    [down] = [json.loads(p.read_text()) for p in fleet.queued()]
    assert len(down["id"]) <= 128 and down["name"] == name, down
    fleet.serve()
    assert "rm ah000128" in fleet.claude_calls(), fleet.claude_calls()


def test_a_fifo_at_the_snapshot_never_hangs_fleet_canonicals_status(fleet):
    # snapshot_doc read the file with a blocking open and read(): a FIFO under its name hung every verb.
    # Its own process group: the tool runs under uv, so a hung one is ended by killing the group.
    fifos = _fifo_snapshot(fleet)
    p = subprocess.Popen([str(TOOL), "status"], stdin=subprocess.DEVNULL, stdout=subprocess.PIPE,
                         stderr=subprocess.STDOUT, text=True, env=dict(os.environ), start_new_session=True)
    try:
        out, _ = p.communicate(timeout=30)
    except subprocess.TimeoutExpired:
        os.killpg(p.pid, signal.SIGKILL)
        p.communicate(timeout=10)
        _release(fifos)
        pytest.fail("status did not end within 30 s: the snapshot read blocked on a FIFO")
    assert p.returncode != 0 and "is not a regular file of at most 16 MiB" in out, (p.returncode, out)


# ================================================================= request cancel
# `request cancel <id|name>` withdraws a request nobody has picked up. The runner claims a request by
# renaming <id>.request.json to <id>.running.json; cancel claims it by renaming it to
# <id>.cancelled.json. A rename of a file that is gone fails, so of the two exactly one succeeds.

def _queue_one(fleet, name="gamma-canonical", requester="gamma-canonical", verb="up"):
    r = fleet.request(verb, name, "--reason", "x", "--as", requester)
    assert r.status == 0, "(setup) the request is queued: %s" % r.out
    return _queued_doc(fleet)["id"]


def test_cancel_by_id_withdraws_a_queued_request_and_records_who_and_when(fleet):
    rid = _queue_one(fleet)
    r = fleet.request("cancel", rid, "--as", "gamma-canonical")
    assert r.status == 0 and "cancelled" in r.out, "the requester cancels its own request (rc=%s): %s" % (r.status, r.out)
    assert not fleet.queued() and (fleet.qp(rid, "cancelled")).is_file(), \
        "the request leaves the queue for <id>.cancelled.json: %s" % sorted(p.name for p in fleet.Q.iterdir())
    doc = fleet.result_doc(rid)
    assert doc.get("outcome") == "cancelled" and doc.get("cancelled_by") == "gamma-canonical" \
        and doc.get("name") == "gamma-canonical" and doc.get("verb") == "up" and abs(doc.get("at", 0) - time.time()) < 60, \
        "the result file says cancelled, by whom and when, in the served shape: %s" % doc
    assert audit_for(fleet, rid) == [], "the cancel writes no audit line: the audit is the runner's, in a root no seat can write"
    fleet.serve()
    audit = audit_for(fleet, rid)
    assert len(audit) == 1 and audit[0].get("outcome") == "cancelled" and audit[0].get("cancelled_by") == "gamma-canonical", \
        "one audit line says cancelled: %s" % audit
    fleet.serve()
    assert fleet.claude_calls() == "" and len(audit_for(fleet, rid)) == 1, \
        "a pass after the cancel runs nothing and writes nothing more: %s" % fleet.claude_calls()


def test_cancel_by_name_withdraws_that_seats_queued_request(fleet):
    rid = _queue_one(fleet)
    other = fleet.request("up", "alpha-canonical", "--reason", "x", "--as", "alpha-canonical")
    assert other.status == 0, "(setup) %s" % other.out
    r = fleet.request("cancel", "gamma-canonical", "--as", "gamma-canonical")
    assert r.status == 0 and (fleet.qp(rid, "cancelled")).is_file(), "cancel by name (rc=%s): %s" % (r.status, r.out)
    assert len(fleet.queued()) == 1 and "alpha-canonical" in fleet.queued()[0].name, \
        "another seat's request is left queued (control): %s" % fleet.queued()


def test_cancel_by_name_with_several_queued_lists_their_ids_and_cancels_none(fleet):
    fleet.plant("r-a", "up", "gamma-canonical", "gamma-canonical")
    fleet.plant("r-b", "down", "gamma-canonical", "gamma-canonical")
    r = fleet.request("cancel", "gamma-canonical", "--as", "gamma-canonical")
    assert r.status == 1 and "r-a" in r.out and "r-b" in r.out and len(fleet.queued()) == 2, \
        "several queued requests for a name are listed, not guessed at (rc=%s): %s" % (r.status, r.out)
    ok = fleet.request("cancel", "r-b", "--as", "gamma-canonical")
    assert ok.status == 0 and [p.name for p in fleet.queued()] == ["r-a.request.json"], \
        "(control) the id picks one: %s" % ok.out


def test_cancel_who_may(fleet):
    rid = _queue_one(fleet)
    no = fleet.request("cancel", rid, "--as", "beta-canonical")
    assert no.status == 1 and "request-any" in no.out and len(fleet.queued()) == 1, \
        "another seat may not cancel it (rc=%s): %s" % (no.status, no.out)
    unnamed = fleet.request("cancel", rid)
    assert unnamed.status == 1 and "cannot tell who" in unnamed.out and len(fleet.queued()) == 1, \
        "a caller that cannot be named may not cancel (rc=%s): %s" % (unnamed.status, unnamed.out)
    hub = fleet.request("cancel", rid, "--as", HUB)
    assert hub.status == 0 and (fleet.qp(rid, "cancelled")).is_file(), \
        "(control) a request-any requester may (rc=%s): %s" % (hub.status, hub.out)
    assert fleet.result_doc(rid).get("cancelled_by") == HUB, "and the result names the hub: %s" % fleet.result_doc(rid)


def test_cancel_as_cannot_contradict_the_calling_session(fleet, monkeypatch):
    rid = _queue_one(fleet)
    _inside_beta(fleet, monkeypatch)
    r = fleet.request("cancel", rid, "--as", "gamma-canonical")
    assert r.status == 1 and "running inside 'beta-canonical'" in r.out and len(fleet.queued()) == 1, \
        "--as cannot name someone other than the calling session (rc=%s): %s" % (r.status, r.out)


def test_cancel_refuses_a_running_request_naming_its_state(fleet):
    fleet.plant("r-run", "refresh", "gamma-canonical", "gamma-canonical")
    os.replace(fleet.qp("r-run", "request"), fleet.qp("r-run", "running"))
    for target in ("r-run", "gamma-canonical"):
        r = fleet.request("cancel", target, "--as", "gamma-canonical")
        assert r.status == 1 and "running" in r.out and (fleet.qp("r-run", "running")).is_file() \
            and not (fleet.qp("r-run", "cancelled")).exists(), \
            "a running request is refused by %s, naming its state (rc=%s): %s" % (target, r.status, r.out)
    assert not fleet.result_doc("r-run") and not audit_for(fleet, "r-run"), "refusing writes no result and no audit line"


def test_cancel_refuses_what_is_not_queued(fleet):
    fleet.plant("r-done", "up", "gamma-canonical", "gamma-canonical")
    fleet.serve()
    for target, word in (("r-done", "served"), ("r-nosuch", "no request"), ("gamma-canonical", "no queued request")):
        r = fleet.request("cancel", target, "--as", "gamma-canonical")
        assert r.status == 1 and word in r.out, "cancel of %s says %r (rc=%s): %s" % (target, word, r.status, r.out)
    again = _queue_one(fleet)
    assert fleet.request("cancel", again, "--as", "gamma-canonical").status == 0, "(control) a fresh one cancels"
    twice = fleet.request("cancel", again, "--as", "gamma-canonical")
    assert twice.status == 1 and "already cancelled" in twice.out, "a second cancel is refused: %s" % twice.out
    for bad in ("../x", "a/b", ".hidden", ""):
        r = fleet.request("cancel", bad, "--as", "gamma-canonical")
        assert r.status != 0 and "Traceback" not in r.out, "a path-shaped argument is refused (%r): %s" % (bad, r.out)


def test_cancel_usage_errors_exit_two(fleet):
    for argv in (["cancel"], ["cancel", "a", "b"], ["cancel", "a", "--bogus"], ["cancel", "a", "--reason", "x"]):
        r = fleet.request(*argv)
        assert r.status == 2 and "request cancel <id|name>" in r.out, "request %s is a usage error that shows the usage (rc=%s): %s" % (argv, r.status, r.out)


def test_the_runner_never_claims_a_cancelled_request(fleet):
    """The runner read its snapshot, then the request was cancelled, then it came to serve it."""
    rid = _queue_one(fleet)
    ctx = fleet.q.Pass(fleet.q.config())
    assert fleet.request("cancel", rid, "--as", "gamma-canonical").status == 0
    path = fleet.qp(rid, "request")
    with contextlib.redirect_stdout(io.StringIO()):
        fleet.q.serve_one(path, ctx)
    assert fleet.claude_calls() == "" and not (fleet.qp(rid, "running")).exists() \
        and not (fleet.qp(rid, "served")).exists(), "the runner did not claim or serve it"
    fleet.serve()
    assert fleet.result_doc(rid).get("outcome") == "cancelled" and len(audit_for(fleet, rid)) == 1, \
        "its cancelled result stands, with the one audit line: %s" % fleet.result_doc(rid)


def test_a_cancel_that_loses_the_claim_race_refuses_and_the_request_runs(fleet, monkeypatch):
    """The runner claims between cancel's look and cancel's rename: the rename fails, cancel says running."""
    rid = _queue_one(fleet)
    real = os.replace
    def claim_first(src, dst):
        if str(dst).endswith(".cancelled.json"):
            real(fleet.qp(rid, "request"), fleet.qp(rid, "running"))   # the runner's claim
        return real(src, dst)
    monkeypatch.setattr(fleet.q.os, "replace", claim_first)
    r = fleet.request("cancel", rid, "--as", "gamma-canonical")
    monkeypatch.setattr(fleet.q.os, "replace", real)
    assert r.status == 1 and "running" in r.out and not (fleet.qp(rid, "cancelled")).exists() \
        and (fleet.qp(rid, "running")).is_file(), \
        "cancel and claim never both succeed: the claim stands (rc=%s): %s" % (r.status, r.out)
    assert not fleet.result_doc(rid) and not audit_for(fleet, rid), "the losing cancel writes nothing"


def _killed_mid_withdraw(fleet, rid, audit_written):
    """The state a withdraw leaves when it is killed after its rename (2026-12-05 02:05Z: Jeremy stopped
    a director's `follow`, and the request sat renamed `cancelled` under a `waiting` result, with no
    audit line). The rename is the claim, so the request is withdrawn; only its record is missing."""
    fleet.plant(rid, "down", "alpha-canonical", HUB)
    (fleet.qp(rid, "result")).write_text(json.dumps(
        {"id": rid, "outcome": "waiting", "check": "human-recent", "detail": "x", "since": int(time.time())}))
    os.replace(fleet.qp(rid, "request"), fleet.qp(rid, "cancelled"))
    if audit_written:
        fleet.q.append_audit({"at": int(time.time()), "id": rid, "verb": "down", "name": "alpha-canonical",
                              "requester": HUB, "outcome": "cancelled", "check": None})


@pytest.mark.parametrize("audit_written", [False, True], ids=["before-its-audit-line", "after-its-audit-line"])
def test_a_withdraw_killed_partway_is_recorded_by_the_next_pass(fleet, audit_written):
    _killed_mid_withdraw(fleet, "r-kw", audit_written)
    fleet.serve()
    doc = fleet.result_doc("r-kw")
    assert doc.get("outcome") == "cancelled" and doc.get("verb") == "down" and doc.get("name") == "alpha-canonical", \
        "the runner records the withdrawn request as cancelled: %s" % doc
    assert [a.get("outcome") for a in audit_for(fleet, "r-kw")] == ["cancelled"], \
        "exactly one audit line says cancelled: %s" % audit_for(fleet, "r-kw")
    assert fleet.claude_calls() == "", "nothing ran"
    fleet.serve()
    assert len(audit_for(fleet, "r-kw")) == 1, "a later pass records nothing more"


# A seat can write its own request folder, so it can plant a link named `.withdraw.lock`. Both opens of
# that lock (the cancel's and the runner's) must follow no link, truncate nothing, and refuse.
VICTIM_TEXT = "content a withdraw lock must never truncate\n"


def _plant_lock(fleet, rid, kind):
    """A queued request, and a `.withdraw.lock` in its folder that is a LINK of KIND to a file in the
    fixture (both inside the fixture's own temporary folder)."""
    victim = fleet.T / "victim.txt"
    victim.write_text(VICTIM_TEXT)
    fleet.plant(rid, "up", "gamma-canonical", "gamma-canonical")
    lock = fleet.qp(rid, "request").parent / ".withdraw.lock"
    if kind == "symlink":
        os.symlink(victim, lock)
    else:
        os.link(victim, lock)
    return victim, lock


@pytest.mark.parametrize("kind", ["symlink", "hardlink"])
def test_cancel_refuses_a_planted_lock_link_and_truncates_nothing(fleet, kind):
    victim, lock = _plant_lock(fleet, "r-ln", kind)
    r = fleet.request("cancel", "r-ln", "--as", "gamma-canonical")
    assert r.status == 1 and "refusing the withdraw lock" in r.out and "Traceback" not in r.out, \
        "a linked lock is refused, and said so (rc=%s): %s" % (r.status, r.out)
    assert victim.read_text() == VICTIM_TEXT, "the link's target is untouched: %r" % victim.read_text()
    assert fleet.qp("r-ln", "request").is_file() and not fleet.qp("r-ln", "cancelled").exists(), \
        "the request was not withdrawn"


@pytest.mark.parametrize("kind", ["symlink", "hardlink"])
def test_the_runner_refuses_a_planted_lock_link_and_goes_on_to_other_folders(fleet, kind):
    victim, lock = _plant_lock(fleet, "r-ln", kind)
    os.replace(fleet.qp("r-ln", "request"), fleet.qp("r-ln", "cancelled"))
    _killed_mid_withdraw(fleet, "r-ok", False)    # another requester's folder, with a sound lock
    fleet.serve()                                  # asserts the pass itself did not fail
    assert victim.read_text() == VICTIM_TEXT, "the link's target is untouched: %r" % victim.read_text()
    assert audit_for(fleet, "r-ln") == [], "the folder with the linked lock is skipped"
    assert [a.get("outcome") for a in audit_for(fleet, "r-ok")] == ["cancelled"], \
        "the other folder is still recorded: %s" % audit_for(fleet, "r-ok")
    err = io.StringIO()
    with contextlib.redirect_stderr(err):
        fleet.q.record_unrecorded_cancels()
    assert "refusing the withdraw lock" in err.getvalue() and "gamma-canonical" in err.getvalue(), \
        "the runner says which folder it skipped: %r" % err.getvalue()
    assert victim.read_text() == VICTIM_TEXT


def test_the_withdraw_lock_is_a_regular_private_file_and_a_cancel_still_records(fleet):
    rid = _queue_one(fleet)
    r = fleet.request("cancel", rid, "--as", "gamma-canonical")
    assert r.status == 0, "(rc=%s): %s" % (r.status, r.out)
    lock = fleet.qp(rid, "cancelled").parent / ".withdraw.lock"
    st = lock.lstat()
    assert stat.S_ISREG(st.st_mode) and st.st_nlink == 1 and stat.S_IMODE(st.st_mode) == 0o600, \
        "the lock is a regular file of mode 0600 with one link: %o" % st.st_mode
    assert fleet.result_doc(rid).get("outcome") == "cancelled", "the cancel recorded its result"
    lock.write_text("kept")
    fleet.serve()
    assert lock.read_text() == "kept", "a lock that exists is opened without truncation"
    assert len(audit_for(fleet, rid)) == 1, "the runner recorded the cancel"


def test_a_follow_waiting_on_a_cancelled_request_reports_it(fleet, monkeypatch):
    _follow_setup(fleet, monkeypatch, LINE1)
    _answer(fleet, [{"outcome": "cancelled", "check": None, "detail": "withdrawn by someone"}])
    r = _follow(fleet, "alpha-canonical", "--as", HUB, "--wait", "15")
    assert r.status == 1 and "cancelled" in r.out and "Traceback" not in r.out, \
        "follow reads a cancelled result as an outcome, not a wait (rc=%s): %s" % (r.status, r.out)


def test_help_names_the_cancel_verb(fleet):
    for argv in (["--help"], ["request", "--help"]):
        r = fleet.fc(*argv)
        assert r.status == 0 and "request cancel <id|name>" in r.out, "%s names cancel (rc=%s): %s" % (argv, r.status, r.out[:300])


# ---- follow withdraws its own request when interrupted

def _follow_process(fleet, monkeypatch):
    """`fleet-canonicals follow` as a process with no runner at all, so nothing ever serves it."""
    _follow_setup(fleet, monkeypatch, LINE1)
    monkeypatch.setenv("FLEET_CANONICALS_BIN", str(fleet.T / "fc-stub"))
    out, err = open(fleet.T / "follow.out", "w"), open(fleet.T / "follow.err", "w")
    proc = subprocess.Popen([str(TOOL), "follow", "alpha-canonical", "--as", HUB, "--wait", "120"],
                            stdin=subprocess.DEVNULL, stdout=out, stderr=err, env=dict(os.environ))
    assert _waitfor(LOADED_WAIT, lambda: fleet.queued() or proc.poll() is not None), "follow queued its request"
    assert proc.poll() is None, "follow is waiting: %s %s" % ((fleet.T / "follow.out").read_text(), (fleet.T / "follow.err").read_text())
    time.sleep(0.5)   # past the print of "queued", into the wait
    return proc


def _finish(proc, fleet):
    try:
        rc = proc.wait(timeout=20)
    except subprocess.TimeoutExpired:
        proc.kill()
        proc.wait()
        rc = 99
    return rc, (fleet.T / "follow.out").read_text(), (fleet.T / "follow.err").read_text()


@pytest.mark.parametrize("sig", [signal.SIGINT, signal.SIGTERM])
def test_contract_follow_interrupted_while_waiting_withdraws_its_request(fleet, monkeypatch, sig):
    proc = _follow_process(fleet, monkeypatch)
    rid = _queued_doc(fleet)["id"]
    proc.send_signal(sig)
    rc, out, err = _finish(proc, fleet)
    assert rc == 128 + sig, "follow exits 128 + the signal (got %s): %s %s" % (rc, out, err)
    assert not fleet.queued() and (fleet.qp(rid, "cancelled")).is_file(), \
        "the request is no longer queued: %s" % sorted(p.name for p in fleet.Q.iterdir())
    doc = fleet.result_doc(rid)
    assert doc.get("outcome") == "cancelled" and "withdrawn: follow was interrupted" in str(doc.get("detail")) \
        and doc.get("cancelled_by") == HUB, "the result says why: %s" % doc
    fleet.serve()
    assert [a.get("outcome") for a in audit_for(fleet, rid)] == ["cancelled"], "the runner's audit line says cancelled"
    said = [l for l in out.splitlines() if "withdrawn" in l]
    assert len(said) == 1 and "interrupted" in said[0], "one line says so: %s" % out
    assert "Traceback" not in err, "no traceback: %s" % err
    fleet.serve()
    assert fleet.claude_calls() == "", "a later pass runs nothing"


def test_contract_follow_interrupted_after_the_runner_claimed_says_it_is_running(fleet, monkeypatch):
    proc = _follow_process(fleet, monkeypatch)
    rid = _queued_doc(fleet)["id"]
    os.replace(fleet.qp(rid, "request"), fleet.qp(rid, "running"))
    proc.send_signal(signal.SIGTERM)
    rc, out, err = _finish(proc, fleet)
    assert rc == 128 + signal.SIGTERM, "follow exits 128 + the signal (got %s): %s %s" % (rc, out, err)
    assert (fleet.qp(rid, "running")).is_file() and not (fleet.qp(rid, "cancelled")).exists(), \
        "a claimed request is left alone"
    assert "running" in out and "not withdrawn" in out and "Traceback" not in err, "it says so: %s %s" % (out, err)


# ================================================================= serve: the verb and the shape

def test_serve_a_valid_request_runs_its_verb(fleet):
    fleet.plant("r-ok", "up", "alpha-canonical", "alpha-canonical")
    out = fleet.serve()
    fleet.expect("r-ok", "done", "", "a valid up request is served: the verb runs")
    assert "--bg -n alpha-canonical" in fleet.claude_calls(), \
        "the served up launches through the verb, as declared: %s / %s" % (fleet.claude_calls(), out)
    assert (fleet.qp("r-ok", "served")).is_file() and not (fleet.qp("r-ok", "request")).exists(), \
        "a served request leaves the queue"
    assert "fleet-canonicals up alpha-canonical exited 0" in fleet.result("r-ok", "output"), \
        "the result carries the verb's output: %s" % fleet.result("r-ok", "output")
    last = fleet.audit_lines()[-1]
    assert [last.get(k) for k in ("id", "outcome", "verb", "name", "requester")] == \
        ["r-ok", "done", "up", "alpha-canonical", "alpha-canonical"], "an audit line is appended per request: %s" % last
    fleet.serve()
    assert len(fleet.audit_lines()) == 1, "a second pass serves nothing twice"


# ---- the queue guard: the requester is the folder (since 2026-12-05)
# A seat's sandbox may write its own folder alone, so the folder is the one thing a writer cannot choose.
# These are the runner's half; the sandbox and file-tool half is planted from a relaunched seat.

def test_serve_refuses_a_request_naming_another_requester_than_its_folder(fleet):
    # The forgery a seat CAN write: a file in its own folder that claims to be the hub's, asking to stop a
    # peer. Its control is the same request written to the hub's own folder, which is served.
    fleet.plant("r-forged", "up", "beta-canonical", HUB, folder="alpha-canonical")
    fleet.plant("r-honest", "up", "gamma-canonical", HUB)
    fleet.serve()
    fleet.expect("r-forged", "refused", "folder", "a request whose requester field is not its folder is refused as forged")
    assert "'alpha-canonical/'" in fleet.result(rid="r-forged", key="detail"), fleet.result_doc("r-forged")
    assert [a.get("check") for a in audit_for(fleet, "r-forged")] == ["folder"], "the forgery is audited"
    assert "-n beta-canonical" not in fleet.claude_calls(), "nothing was started for the forgery: %s" % fleet.claude_calls()
    fleet.expect("r-honest", "done", "", "control: the hub's request in the hub's folder is served")


def test_serve_never_runs_a_request_outside_every_requester_folder(fleet):
    # A file in the root is in no requester's folder, and the runner never reads it. A dot folder is no
    # requester's name, so a request in one is refused as forged, and audited.
    fleet.Q.mkdir(parents=True, exist_ok=True)
    doc = {"id": "r-root", "time": int(time.time()), "verb": "up", "name": "alpha-canonical", "reason": "t", "requester": HUB}
    (fleet.Q / "r-root.request.json").write_text(json.dumps(doc))
    (fleet.Q / ".hidden").mkdir()
    (fleet.Q / ".hidden" / "r-dot.request.json").write_text(json.dumps(dict(doc, id="r-dot")))
    fleet.serve()
    assert fleet.claude_calls() == "", "neither was served: %s" % fleet.claude_calls()
    assert (fleet.Q / "r-root.request.json").is_file() and audit_for(fleet, "r-root") == [], "the root file is left as it was, unread"
    assert [a.get("check") for a in audit_for(fleet, "r-dot")] == ["folder"], "the dot folder's request is refused as forged: %s" % fleet.audit_lines()


def test_request_writes_into_the_requesters_own_folder(fleet):
    r = fleet.request("up", "gamma-canonical", "--reason", "x", "--as", "gamma-canonical")
    q = fleet.queued()
    assert r.status == 0 and len(q) == 1 and q[0].parent == fleet.Q / "gamma-canonical", \
        "the request lands in its requester's folder (rc=%s): %s %s" % (r.status, q, r.out)


def test_request_without_a_grant_for_its_folder_says_why(fleet):
    # Inside a seat launched before the guard, or a session not launched as a seat, the folder cannot be
    # written. A read-only root stands in for the sandbox; the control is the same request once writable.
    fleet.Q.mkdir(parents=True, exist_ok=True)
    fleet.Q.chmod(0o555)
    try:
        r = fleet.request("up", "gamma-canonical", "--reason", "x", "--as", "gamma-canonical")
    finally:
        fleet.Q.chmod(0o755)
    assert r.status == 1 and "cannot write" in r.out and "own request folder" in r.out and "Traceback" not in r.out, \
        "a request with no grant is refused, saying why (rc=%s): %s" % (r.status, r.out)
    assert fleet.request("up", "gamma-canonical", "--reason", "x", "--as", "gamma-canonical").status == 0, \
        "control: the same request is queued once the folder can be written"


def test_cancel_of_a_request_in_a_folder_it_cannot_write_says_why(fleet):
    # The hub may cancel any request, but inside a sandbox only its own folder is writable.
    rid = _queue_one(fleet)
    folder = fleet.Q / "gamma-canonical"
    folder.chmod(0o555)
    try:
        r = fleet.request("cancel", rid, "--as", HUB)
    finally:
        folder.chmod(0o755)
    assert r.status == 1 and "cannot withdraw" in r.out and "Traceback" not in r.out and fleet.queued(), \
        "a cancel that cannot write the folder is refused, saying why, and the request stays (rc=%s): %s" % (r.status, r.out)
    assert fleet.request("cancel", rid, "--as", HUB).status == 0, "control: the hub cancels it once it can write there"


def test_serve_carries_the_old_audit_over_once(fleet):
    # The rate limits count from the audit, so moving it must not reset them: the first pass copies the
    # old file when the new one is absent, and never again.
    old = fleet.state / "requests-audit.jsonl"
    old.write_text(json.dumps({"at": int(time.time()), "id": "r-old", "verb": "up", "name": "alpha-canonical",
                               "requester": HUB, "outcome": "done", "check": None}) + "\n")
    fleet.Q.mkdir(parents=True, exist_ok=True)
    fleet.serve()
    assert [a.get("id") for a in fleet.audit_lines()] == ["r-old"], "the old history is carried over: %s" % fleet.audit_lines()
    old.write_text("")
    fleet.serve()
    assert [a.get("id") for a in fleet.audit_lines()] == ["r-old"], "and only once: %s" % fleet.audit_lines()


def test_serve_refuses_a_malformed_request_or_verb(fleet):
    fleet.plant("r-verb", "dedupe", "alpha-canonical", "alpha-canonical")
    fleet.plant("r-flag", "refresh --force", "alpha-canonical", "alpha-canonical")
    fleet.plant("r-name", "up", "--stub", "alpha-canonical")
    fleet.plant("r-space", "up", "alpha canonical", "alpha-canonical")
    (fleet.qp("r-bad", "request")).write_text('{"id":"r-bad","verb":"up"}')
    (fleet.qp("r-junk", "request")).write_text("not json")
    (fleet.qp("r-time", "request")).write_text(json.dumps(
        {"id": "r-time", "time": "yesterday", "verb": "up", "name": "alpha-canonical", "reason": "test", "requester": "alpha-canonical"}))
    good = {"time": int(time.time()), "verb": "up", "name": "alpha-canonical", "reason": "test", "requester": "alpha-canonical"}
    (fleet.qp("r-extra", "request")).write_text(json.dumps(dict(good, id="r-extra", force=True)))
    (fleet.qp("r-blank", "request")).write_text(json.dumps(dict(good, id="r-blank", reason="  ")))
    (fleet.qp("r-misnamed", "request")).write_text(json.dumps(dict(good, id="r-other-id")))
    fleet.serve()
    fleet.expect("r-verb", "refused", "verb", "the runner refuses a verb outside the four")
    fleet.expect("r-flag", "refused", "verb", "the runner refuses --force smuggled into a verb")
    fleet.expect("r-name", "refused", "verb", "the runner refuses an option in place of a name")
    fleet.expect("r-space", "refused", "verb", "the runner refuses a name that is not a plain canonical name")
    fleet.expect("r-bad", "refused", "shape", "the runner refuses a request missing its fields")
    fleet.expect("r-junk", "refused", "shape", "the runner refuses a file that is not JSON")
    fleet.expect("r-time", "refused", "shape", "the runner refuses a request whose time is not an integer (new in the port)")
    fleet.expect("r-extra", "refused", "shape", "the runner refuses a request with a field beyond the six")
    fleet.expect("r-blank", "refused", "shape", "the runner refuses a request whose reason is blank")
    fleet.expect("r-misnamed", "refused", "shape", "the runner refuses a request whose id is not its file name")
    assert fleet.claude_calls() == "", "no refused request reached claude: %s" % fleet.claude_calls()


def test_serve_stop_on_everything(fleet):
    (fleet.Q / "director-canonical").mkdir(parents=True)
    (fleet.Q / "director-canonical" / "stops.jsonl").write_text(json.dumps(
        {"kind": "stop", "id": "s-all", "time": 0, "at": "x", "by": "director-canonical", "covers": "all",
         "why": "everything is wrong"}) + "\n")
    fleet.plant("r-s", "up", "alpha-canonical", "alpha-canonical")
    fleet.serve()
    fleet.expect("r-s", "refused", "stops", "a stop on everything refuses every request")


def test_serve_paused(fleet):
    fleet.Q.mkdir(parents=True, exist_ok=True)
    (fleet.Q / "PAUSED").write_text("")
    fleet.plant("r-p", "up", "alpha-canonical", "alpha-canonical")
    fleet.serve()
    fleet.expect("r-p", "refused", "paused", "a PAUSED file refuses every request")
    (fleet.Q / "PAUSED").unlink()
    fleet.plant("r-p2", "up", "alpha-canonical", "alpha-canonical")
    fleet.serve()
    fleet.expect("r-p2", "done", "", "with PAUSED removed the same request runs")


def test_serve_age(fleet):
    fleet.plant("r-old", "up", "alpha-canonical", "alpha-canonical", 660)
    fleet.plant("r-young", "up", "beta-canonical", "beta-canonical", 540)
    fleet.serve()
    fleet.expect("r-old", "refused", "age", "a request older than ten minutes is refused as stale")
    fleet.expect("r-young", "done", "", "a request nine minutes old still runs")


def test_serve_age_follows_the_config(fleet):
    fleet.set_config("request-max-age = 30")
    fleet.plant("r-cfg", "up", "alpha-canonical", "alpha-canonical", 60)
    fleet.serve()
    fleet.expect("r-cfg", "refused", "age", "request-max-age in the config sets the limit")


def test_serve_age_refuses_a_request_dated_in_the_future(fleet):
    fleet.plant("r-future", "up", "alpha-canonical", "alpha-canonical", -3600)
    fleet.serve()
    fleet.expect("r-future", "refused", "age", "a request dated an hour ahead is refused (new in the port)")


def test_serve_never_touch(fleet):
    fleet.plant("r-dir", "refresh", "director-canonical", "director-canonical")
    fleet.serve()
    fleet.expect("r-dir", "refused", "never-touch", "the runner refuses the never-touch canonical, whoever asks")
    fleet.set_config("never-touch =")
    fleet.plant("r-dir2", "up", "director-canonical", "director-canonical")
    fleet.serve()
    fleet.expect("r-dir2", "done", "", "an empty never-touch list lets it through")


def test_serve_declared_for_this_machine(fleet):
    fleet.plant("r-else", "up", "elsewhere-canonical", "elsewhere-canonical")
    fleet.plant("r-none", "up", "nosuch-canonical", "nosuch-canonical")
    fleet.serve()
    fleet.expect("r-else", "refused", "declared", "the runner refuses a canonical declared for another machine")
    fleet.expect("r-none", "refused", "declared", "the runner refuses a name the record does not declare")
    # The two reasons are distinct; an undeclared name reported as "not declared for this machine"
    # sends its reader to the wrong key of the record.
    assert "not a canonical the fleet record declares" in fleet.result_doc("r-none").get("detail", ""), \
        "an undeclared name is refused as undeclared, not as declared elsewhere: %s" % fleet.result_doc("r-none")


def _decl_stub(fleet, first, second):
    """A `fleet-decl` that answers `--canonical` with exit FIRST and `--canonical-list` with exit SECOND
    (the two reads `declared_here` makes), and points the queue at it."""
    stub = fleet.T / "decl-stub"
    stub.write_text('#!/bin/sh\ncase "$1" in\n  --canonical) echo "x"; exit %d ;;\n  --canonical-list) echo "%s"; exit %d ;;\nesac\nexit 99\n'
                    % (first, HOST, second))
    stub.chmod(0o755)
    fleet.mp.setenv("FLEET_DECL_CMD", str(stub))
    fleet.q = load_queue()


def test_declared_here_names_a_fleet_decl_failure_as_a_failure(fleet):
    # fleet-decl's exit 1 means "not declared" and 2 "unreadable"; anything else (a timeout 124, a missing
    # tool 127) is the tool failing, and reading it as "not a canonical the record declares" sends the
    # operator to the record instead of the tool.
    for first, second in ((124, 0), (127, 0), (0, 124), (0, 127)):
        _decl_stub(fleet, first, second)
        ok, why = fleet.q.declared_here("alpha-canonical")
        assert not ok and "fleet-decl failed (exit %d)" % (first or second) in why and "not a canonical" not in why \
            and "not declared for this machine" not in why, \
            "a fleet-decl exit of %d is named as the tool failing, not as an undeclared seat: %r" % (first or second, why)
    # The two meanings fleet-decl does give are kept.
    _decl_stub(fleet, 1, 0)
    assert "not a canonical the fleet record declares" in fleet.q.declared_here("alpha-canonical")[1]
    _decl_stub(fleet, 2, 0)
    assert "unreadable (fleet-decl exit 2)" in fleet.q.declared_here("alpha-canonical")[1]
    _decl_stub(fleet, 0, 1)
    assert "not declared for this machine" in fleet.q.declared_here("alpha-canonical")[1]
    _decl_stub(fleet, 0, 0)
    assert fleet.q.declared_here("alpha-canonical") == (True, "")


def test_in_sandbox_reads_the_sandbox_variable_or_the_bubblewrap_process(fleet, monkeypatch):
    # Claude Code sets SANDBOX_RUNTIME in a sandboxed command (verified on Linux; on macOS, where no
    # /proc shows a bwrap, it is the only test and is unverified until read on a Mac). Presence only.
    assert fleet.q.in_sandbox() is False, "neither test holds: not sandboxed"
    monkeypatch.setenv("SANDBOX_RUNTIME", "1")
    assert fleet.q.in_sandbox() is True, "SANDBOX_RUNTIME set: sandboxed, with no /proc entry (as on a Mac)"
    monkeypatch.setenv("SANDBOX_RUNTIME", "")
    assert fleet.q.in_sandbox() is True, "only its presence counts"
    monkeypatch.delenv("SANDBOX_RUNTIME")
    (fleet.proc / "1").mkdir()
    (fleet.proc / "1" / "comm").write_text("bwrap\n")
    assert fleet.q.in_sandbox() is True, "a bwrap pid 1 alone still reads sandboxed"


def test_a_pid_record_naming_pid_below_two_is_never_alive(fleet, monkeypatch):
    # No /proc, as on a Mac: existence is checked with a signal 0, and a record naming 0 (our own
    # process group) or 1 (init) must not reach it, nor read as a running session.
    sent = []
    monkeypatch.setattr(fleet.q.os, "kill", lambda pid, sig: sent.append((pid, sig)))
    monkeypatch.setattr(fleet.q, "PROC", fleet.T / "no-proc")
    assert fleet.q.pid_alive(0, "") is False and fleet.q.pid_alive(1, "") is False
    assert sent == [], "no signal for a pid below 2: %s" % sent
    assert fleet.q.pid_alive(2, "") is True and sent == [(2, 0)]


def test_serve_requester(fleet):
    fleet.plant("r-other", "up", "beta-canonical", "alpha-canonical")
    fleet.plant("r-dirq", "up", "gamma-canonical", "director-canonical")
    fleet.plant("r-mine", "up", "alpha-canonical", "alpha-canonical")
    fleet.serve()
    fleet.expect("r-other", "refused", "requester", "a canonical may not request another canonical's action")
    fleet.expect("r-mine", "done", "", "a canonical outside request-any may request its own action")
    fleet.expect("r-dirq", "done", "", "the director may request any canonical's action (request-any default)")
    fleet.set_config("request-any = owner")
    fleet.plant("r-own", "up", "beta-canonical", "owner")
    fleet.serve()
    fleet.expect("r-own", "done", "", "request-any in the config names who may act on anyone")


def test_serve_a_pass_that_outlasts_snapshot_max_age_still_reads_a_fresh_snapshot(fleet, monkeypatch):
    """On a slow Mac one pass of three requests outlasted the 45 s snapshot-max-age, and its last `up`
    refused "the session snapshot is 48s old" (2026-11-30). The machine's snapshot timer keeps the
    snapshot fresh while a pass runs, and so does the fixture. Here a 2 s limit and a stub that takes
    1.5 s a call make the pass outlast the limit."""
    monkeypatch.setenv("FLEET_SNAPSHOT_MAX_AGE", "2")
    monkeypatch.setenv("CLAUDE_STUB_DELAY", "1.5")
    fleet.plant("r-a", "up", "alpha-canonical", "alpha-canonical")
    fleet.plant("r-b", "up", "beta-canonical", "beta-canonical")
    fleet.plant("r-g", "up", "gamma-canonical", "gamma-canonical")
    fleet.serve()
    for rid in ("r-a", "r-b", "r-g"):
        fleet.expect(rid, "done", "", "every up in a pass longer than snapshot-max-age reads a fresh snapshot")


def test_serve_self_refresh(fleet):
    fleet.plant("r-self", "refresh", "alpha-canonical", "alpha-canonical")
    fleet.plant("r-hubr", "refresh", "beta-canonical", "director-canonical")
    fleet.serve()
    fleet.expect("r-self", "refused", "self-refresh", "a canonical's request to refresh itself is refused by default")
    fleet.expect("r-hubr", "done", "", "the hub's refresh of another canonical is not a self-refresh")
    fleet.set_config("allow-self-refresh = true")
    fleet.plant("r-self2", "refresh", "alpha-canonical", "alpha-canonical")
    fleet.serve()
    fleet.expect("r-self2", "done", "", "allow-self-refresh = true lets a self-refresh run, for the measurement")


def test_serve_self_down_is_allowed(fleet):
    fleet.plant("r-selfdown", "down", "alpha-canonical", "alpha-canonical")
    fleet.serve()
    fleet.expect("r-selfdown", "done", "", "a canonical may still request its own down")


def test_serve_request_own_verbs(fleet):
    # A domain can leave a seat's own refresh and down to request-any (Jeremy, 2026-12-12 09:16:
    # "we only have director perform refreshes ... so there is a mediator"), while a request-any
    # seat keeps its own refresh, which allow-self-refresh and an empty never-touch then let through.
    fleet.set_config("request-own-verbs = up resume init\nnever-touch =\nallow-self-refresh = true")
    fleet.plant("r-ownref", "refresh", "alpha-canonical", "alpha-canonical")
    fleet.plant("r-owndown", "down", "beta-canonical", "beta-canonical")
    fleet.plant("r-ownup", "up", "gamma-canonical", "gamma-canonical")
    fleet.plant("r-dirself", "refresh", "director-canonical", "director-canonical")
    fleet.serve()
    fleet.expect("r-ownref", "refused", "requester", "a seat's own refresh is refused when request-own-verbs leaves it out")
    fleet.expect("r-owndown", "refused", "requester", "a seat's own down is refused when request-own-verbs leaves it out")
    fleet.expect("r-ownup", "done", "", "a verb request-own-verbs names is still served for the seat itself")
    fleet.expect("r-dirself", "done", "", "a request-any seat's own refresh is not limited by request-own-verbs")
    fleet.plant("r-dirother", "refresh", "alpha-canonical", "director-canonical")
    fleet.serve()
    fleet.expect("r-dirother", "done", "", "the director still refreshes another seat")


def test_request_own_verbs_refuses_before_queueing(fleet):
    fleet.set_config("request-own-verbs = up resume init")
    r = fleet.request("refresh", "alpha-canonical", "--reason", "x", "--as", "alpha-canonical")
    assert r.status != 0 and "request-own-verbs" in r.out and not fleet.queued(), \
        "request refuses a seat's own refresh that request-own-verbs leaves out, and nothing lands (rc=%s): %s" % (r.status, r.out)
    r = fleet.request("refresh", "alpha-canonical", "--reason", "x", "--as", "director-canonical")
    assert r.status == 0, "request still queues the director's refresh of a seat (rc=%s): %s" % (r.status, r.out)


def test_serve_one_per_canonical_queued(fleet):
    fleet.plant("r-a1", "up", "alpha-canonical", "alpha-canonical")
    fleet.plant("r-a2", "up", "alpha-canonical", "alpha-canonical")
    fleet.serve()
    fleet.expect("r-a1", "done", "", "of two requests for one canonical, the first queued runs")
    fleet.expect("r-a2", "refused", "one-per-canonical", "the second request for the same canonical is refused")


def test_serve_one_per_canonical_running(fleet):
    fleet.plant("r-run", "up", "alpha-canonical", "alpha-canonical")
    (fleet.qp("r-run", "request")).rename(fleet.qp("r-run", "running"))
    fleet.plant("r-b", "up", "alpha-canonical", "alpha-canonical")
    fleet.plant("r-c", "up", "beta-canonical", "beta-canonical")
    fleet.serve()
    fleet.expect("r-b", "refused", "one-per-canonical", "a request is refused while one for the same canonical is marked running")
    fleet.expect("r-c", "done", "", "another canonical's request is not held up by it")


# ================================================================= serve: rate limits

def test_serve_rate_per_canonical(fleet):
    now = int(time.time())
    for _ in range(3):
        fleet.add_audit(at=now - 600, name="alpha-canonical", outcome="done")
    for _ in range(3):  # the shell suite gave beta ONE old action, under the limit of 3 either way
        fleet.add_audit(at=now - 7200, name="beta-canonical", outcome="done")
    for _ in range(3):
        fleet.add_audit(at=now - 600, name="beta-canonical", outcome="refused")
    fleet.plant("r-rate", "up", "alpha-canonical", "alpha-canonical")
    fleet.plant("r-rate2", "up", "beta-canonical", "beta-canonical")
    fleet.serve()
    fleet.expect("r-rate", "refused", "rate", "a fourth action for one canonical within the hour is refused")
    fleet.expect("r-rate2", "done", "", "refused requests and actions over an hour old do not count")


def test_serve_rate_per_canonical_two_actions_are_under_the_limit(fleet):
    now = int(time.time())
    for _ in range(2):
        fleet.add_audit(at=now - 600, name="alpha-canonical", outcome="done")
    fleet.plant("r-rate3", "up", "alpha-canonical", "alpha-canonical")
    fleet.serve()
    fleet.expect("r-rate3", "done", "", "a third action within the hour is still allowed (the boundary under the limit; new in the port)")


def _ten_actions(fleet, names="abcdefghij"):
    now = int(time.time())
    for n in names:
        fleet.add_audit(at=now - 300, name="%s-canonical" % n, outcome="done")


def test_serve_rate_fleet(fleet):
    _ten_actions(fleet)
    fleet.plant("r-fleet", "up", "gamma-canonical", "gamma-canonical")
    fleet.serve()
    fleet.expect("r-fleet", "refused", "rate", "an eleventh action for the fleet within the hour is refused")
    fleet.set_config("request-limit-fleet = 20")
    fleet.plant("r-fleet2", "up", "gamma-canonical", "gamma-canonical")
    fleet.serve()
    fleet.expect("r-fleet2", "done", "", "request-limit-fleet in the config raises the fleet limit")


def _thirteen_seats(fleet):
    """With no key, the fleet limit scales with the seats the record declares for THIS machine:
    max(10, 2 x seats), so one refresh round plus one recovery per seat fits. A 13-seat machine gets
    26; ten actions in the hour, the old fixed default, must not stop its eleventh."""
    text = (fleet.S / "rec.yaml").read_text()
    for n in ("s1", "s2", "s3", "s4", "s5", "s6", "s7", "s8", "s9"):
        text += ('  %s:\n    scope: %s\n    canonical: %s-canonical\n    canonicalIdentity: "%s"\n'
                 '    canonicalLaunchDir: %s\n    canonicalLaunchModel: opus\n    canonicalMachines: [%s]\n'
                 % (n, n, n, n, n, HOST))
    rec = fleet.T / "rec13.yaml"
    rec.write_text(text)
    fleet.mp.setenv("FLEET_RECORD", str(rec))
    p = subprocess.run([str(DECL), "--canonicals"], capture_output=True, text=True)
    assert len(p.stdout.split()) == 14, "the 13-seat fixture: %s" % p.stdout.split()


def test_serve_rate_fleet_scales_with_the_seats_declared_here(fleet):
    _thirteen_seats(fleet)
    _ten_actions(fleet)
    fleet.plant("r-fleet13", "up", "gamma-canonical", "gamma-canonical")
    fleet.serve()
    fleet.expect("r-fleet13", "done", "", "with 13 seats declared here, an eleventh action in the hour is not refused")


def test_serve_rate_fleet_limit_is_twice_the_seats(fleet):
    _thirteen_seats(fleet)
    now = int(time.time())
    for n in range(1, 27):
        fleet.add_audit(at=now - 300, name="x%d-canonical" % n, outcome="done")
    fleet.plant("r-fleet13b", "up", "gamma-canonical", "gamma-canonical")
    fleet.serve()
    fleet.expect("r-fleet13b", "refused", "rate", "...and its twenty-seventh is (26 = 2 x 13)")


# ================================================================= serve: init

def test_serve_init(fleet):
    """A never-launched seat, requested from inside a sandbox. Only a request-any requester can ask
    (the seat has no session to ask for itself), and the runner runs `init --up`, so it launches."""
    (fleet.state / "gamma-canonical.handoff").unlink()
    fleet.plant("r-init", "init", "gamma-canonical", "alpha-canonical")
    fleet.serve()
    fleet.expect("r-init", "refused", "requester", "a canonical cannot request another seat's init")
    fleet.plant("r-init2", "init", "gamma-canonical", "director-canonical")
    fleet.serve()
    fleet.expect("r-init2", "done", "", "a director's init request is served")
    pointer = fleet.fc("handoff", "gamma-canonical").out
    assert "--bg -n gamma-canonical" in fleet.claude_calls() and pointer.strip().endswith("first-launch.md"), \
        "the served init writes the first-launch handoff and launches the seat: %s / %s" % (fleet.claude_calls(), pointer)


def _init_with(fleet, rid, handoff=None):
    """gamma never ran, and its pointer names its written kickoff (committed in the world, a handoff
    tree): the seat the first-launch deadlock was about."""
    shutil.copy(fleet.S / "state-template" / "gamma-canonical.handoff", fleet.state / "gamma-canonical.handoff")
    doc = {"id": rid, "time": int(time.time()), "verb": "init", "name": "gamma-canonical", "reason": "test",
           "requester": "director-canonical"}
    if handoff is not None:
        doc["handoff"] = handoff
    fleet.qp(rid, "request", "director-canonical").write_text(json.dumps(doc))


def test_serve_init_with_a_handoff_starts_a_seat_whose_kickoff_is_recorded(fleet):
    """A never-launched seat whose kickoff is recorded: a plain init fails (it has a pointer), and
    `request init --handoff <kickoff>` reaches `init --handoff`, which wraps the kickoff and launches."""
    kick = str(fleet.S / "gamma.handoff.md")
    _init_with(fleet, "r-ih1")
    fleet.serve()
    fleet.expect("r-ih1", "failed", "", "control: a plain init over a recorded kickoff fails")
    assert "already has a handoff pointer" in fleet.result("r-ih1", "output"), fleet.result_doc("r-ih1")
    _init_with(fleet, "r-ih2", kick)
    fleet.serve()
    fleet.expect("r-ih2", "done", "", "an init request carrying the kickoff is served")
    pointer = fleet.fc("handoff", "gamma-canonical").out.strip()
    assert "--bg -n gamma-canonical" in fleet.claude_calls() and pointer.endswith("first-launch.md") \
        and kick in Path(pointer).read_text(), (fleet.claude_calls(), pointer)
    assert fleet.result("r-ih2", "handoff") == kick and fleet.audit_lines()[-1].get("handoff") == kick, \
        "the result and the audit line name the kickoff: %s" % fleet.audit_lines()[-1]


@pytest.mark.parametrize("handoff,why", [("relative/kickoff.md", "absolute"), ("", "non-empty"), (7, "non-empty")])
def test_serve_refuses_a_malformed_handoff(fleet, handoff, why):
    _init_with(fleet, "r-ih3", handoff)
    fleet.serve()
    fleet.expect("r-ih3", "refused", "shape", "a malformed handoff is refused")
    assert why in fleet.result("r-ih3", "detail"), fleet.result_doc("r-ih3")


def test_serve_refuses_a_handoff_on_a_verb_other_than_init(fleet):
    fleet.qp("r-ih4", "request", "director-canonical").write_text(json.dumps(
        {"id": "r-ih4", "time": int(time.time()), "verb": "up", "name": "gamma-canonical", "reason": "test",
         "requester": "director-canonical", "handoff": str(fleet.S / "gamma.handoff.md")}))
    fleet.serve()
    fleet.expect("r-ih4", "refused", "shape", "a handoff on an up request is refused")


def test_request_init_handoff_is_stored_absolute(fleet, monkeypatch):
    monkeypatch.chdir(fleet.S)
    r = fleet.request("init", "gamma-canonical", "--reason", "first launch", "--handoff", "gamma.handoff.md",
                      "--as", "director-canonical")
    assert r.status == 0, r
    doc = json.loads(fleet.queued()[0].read_text())
    # Absolute, and the same file: on macOS the working directory reads back physical (/private/var).
    assert doc["handoff"].startswith("/") and os.path.samefile(doc["handoff"], fleet.S / "gamma.handoff.md"), doc


@pytest.mark.parametrize("verb", ["up", "down", "refresh", "resume"])
def test_request_handoff_is_refused_on_a_verb_other_than_init(fleet, verb):
    r = fleet.request(verb, "gamma-canonical", "--reason", "r", "--handoff", "/x.md", "--as", "director-canonical")
    assert r.status == 2 and "--handoff" in r.out and not fleet.queued(), (verb, r)


# ================================================================= serve: usage and trust

def _usage_files(fleet, first, second, resets_first, resets_second, written=None):
    """Two usage files, "a" then "b". `written` gives each its written_at, as the status line's
    recorder writes it; without it neither carries one, and their mtimes order them ("b" newer)."""
    now = int(time.time())
    for i, (name, pct, resets) in enumerate((("a", first, resets_first), ("b", second, resets_second))):
        rec = {"session_name": "x", "seven_day_pct": pct, "seven_day_resets_at": resets}
        if written is not None:
            rec["written_at"] = written[i]
        f = fleet.usage / (name + ".json")
        f.write_text(json.dumps(rec))
        os.utime(f, (now - 600 + 300 * i, now - 600 + 300 * i))


def test_serve_usage(fleet):
    later = int(time.time()) + 86400
    _usage_files(fleet, 12, 85, later, later)
    fleet.plant("r-u1", "up", "alpha-canonical", "alpha-canonical")
    # The hub (request-any) manages the active sessions and their work, so its requests are not held
    # at the threshold (Jeremy, 2026-11-19 09:12); a seat's request for itself (r-u1) still is.
    fleet.plant("r-u2", "refresh", "beta-canonical", "director-canonical")
    fleet.plant("r-u3", "down", "gamma-canonical", "gamma-canonical")
    fleet.serve()
    fleet.expect("r-u1", "refused", "usage", "up is refused at 85% of the 7-day window (the newest file)")
    fleet.expect("r-u2", "done", "", "a request-any requester's refresh is not refused for usage")
    fleet.expect("r-u3", "done", "", "down is never refused for usage")
    fleet.plant("r-u6", "up", "gamma-canonical", "director-canonical")
    fleet.serve()
    fleet.expect("r-u6", "done", "", "a request-any requester's up is not refused for usage")
    fleet.set_config("request-usage-exempt = alpha-canonical")
    fleet.plant("r-u4", "up", "alpha-canonical", "alpha-canonical")
    fleet.serve()
    fleet.expect("r-u4", "done", "", "a canonical on the exempt list may still be started")


def test_serve_usage_reads_the_newest_file_not_the_highest(fleet):
    # The 7-day percent is the account's, so every session's file reports the same figure as of
    # when it was written, and the newest is the current one. A stopped session's file keeps the
    # figure it last saw: measured 2026-11-17, a file written at 08:36 held 99% after the window was
    # reset at 09:10 with its seven_day_resets_at unchanged, while live files read 1%, and every
    # refresh through the queue was refused.
    now = int(time.time())
    _usage_files(fleet, 99, 2, now + 86400, now + 86400, written=[now - 8000, now - 30])
    fleet.plant("r-u6", "up", "beta-canonical", "beta-canonical")
    fleet.serve()
    fleet.expect("r-u6", "done", "", "an older file's higher figure does not outvote the newest file")
    _usage_files(fleet, 2, 99, now + 86400, now + 86400, written=[now - 30, now - 8000])
    fleet.plant("r-u7", "up", "gamma-canonical", "gamma-canonical")
    fleet.serve()
    fleet.expect("r-u7", "done", "", "written_at, not the file's mtime, says which file is newest")
    _usage_files(fleet, 2, 90, now + 86400, now + 86400, written=[now - 8000, now - 30])
    fleet.plant("r-u8", "up", "alpha-canonical", "alpha-canonical")
    fleet.serve()
    fleet.expect("r-u8", "refused", "usage", "the newest file's figure is the one checked")


def test_serve_usage_ignores_a_window_that_already_reset(fleet):
    now = int(time.time())
    _usage_files(fleet, 84, 99, now + 86400, now - 60)
    fleet.plant("r-u5", "up", "alpha-canonical", "alpha-canonical")
    fleet.serve()
    fleet.expect("r-u5", "done", "", "a usage file whose window already reset is not read as current")


def _override(fleet, until_in, set_ago=60, **fields):
    """Write the usage override file the real reader reads, with `until` until_in seconds from now."""
    def iso(t):
        return time.strftime("%Y-%m-%dT%H:%M:%S+00:00", time.gmtime(t))
    t = int(time.time())
    rec = {"format": 1, "until": iso(t + until_in), "reason": "run to the limit this week",
           "set_by": "tester", "set_at": iso(t - set_ago)}
    rec.update(fields)
    p = fleet.T / "xdg-state" / "claude-usage" / "override"
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(json.dumps(rec))


def test_serve_usage_override_active(fleet):
    later = int(time.time()) + 86400
    _usage_files(fleet, 12, 97, later, later)
    _override(fleet, 3 * 86400)
    fleet.plant("r-o1", "up", "alpha-canonical", "alpha-canonical")
    fleet.plant("r-o2", "refresh", "beta-canonical", "director-canonical", age=3600)
    fleet.plant("r-o3", "up", "director-canonical", "director-canonical")
    fleet.serve()
    fleet.expect("r-o1", "done", "", "an active usage override lets a start through above the threshold")
    note = fleet.result("r-o1", "usage_override")
    assert "97%" in note and "not applied" in note and "run to the limit this week" in note, \
        "the served result says which window the override let it past: %s" % fleet.result_doc("r-o1")
    logged = [a for a in fleet.audit_lines() if a.get("id") == "r-o1"]
    assert logged and logged[0].get("usage_override") == note, "the journal records the override too: %s" % logged
    fleet.expect("r-o2", "refused", "age", "the override stands down the usage check only: a stale request is still refused")
    fleet.expect("r-o3", "refused", "never-touch", "the override stands down the usage check only: never-touch still holds")


def test_serve_usage_override_is_not_noted_below_the_threshold(fleet):
    later = int(time.time()) + 86400
    _usage_files(fleet, 40, 12, later, later)
    _override(fleet, 3 * 86400)
    fleet.plant("r-o4", "up", "alpha-canonical", "alpha-canonical")
    fleet.serve()
    fleet.expect("r-o4", "done", "", "below the threshold a start is served as ever")
    assert "usage_override" not in fleet.result_doc("r-o4"), \
        "with nothing to stand down, the result carries no override note: %s" % fleet.result_doc("r-o4")


def test_serve_usage_override_expired(fleet):
    later = int(time.time()) + 86400
    _usage_files(fleet, 12, 97, later, later)
    _override(fleet, -60, set_ago=3600)
    fleet.plant("r-o5", "up", "alpha-canonical", "alpha-canonical")
    fleet.serve()
    fleet.expect("r-o5", "refused", "usage", "an expired override is inert: the threshold refuses again")
    assert "expired at" in fleet.result("r-o5", "detail"), \
        "the refusal names the expired override: %s" % fleet.result_doc("r-o5")


def test_serve_usage_override_invalid(fleet):
    later = int(time.time()) + 86400
    _usage_files(fleet, 12, 97, later, later)
    _override(fleet, 3 * 86400, until="2099-01-01T00:00:00")  # no zone: malformed
    fleet.plant("r-o6", "up", "alpha-canonical", "alpha-canonical")
    fleet.serve()
    fleet.expect("r-o6", "refused", "usage", "a malformed override is not applied: the threshold refuses")
    assert "invalid" in fleet.result("r-o6", "detail") and "not applied" in fleet.result("r-o6", "detail"), \
        "the refusal reports the malformed override: %s" % fleet.result_doc("r-o6")


def test_serve_usage_override_reader_missing(fleet):
    later = int(time.time()) + 86400
    _usage_files(fleet, 12, 97, later, later)
    _override(fleet, 3 * 86400)
    fleet.mp.setenv("CLAUDE_USAGE_OVERRIDE_CMD", str(fleet.T / "no-such-reader"))
    fleet.plant("r-o7", "up", "alpha-canonical", "alpha-canonical")
    fleet.serve()
    fleet.expect("r-o7", "refused", "usage", "a reader that cannot run means no override, whatever the file says")
    assert "could not be read" in fleet.result("r-o7", "detail"), fleet.result_doc("r-o7")


def test_serve_trust(fleet):
    fleet.trust_rc.write_text("1\n")
    fleet.trust_names.write_text("beta\ngamma\n")
    fleet.plant("r-t1", "up", "beta-canonical", "beta-canonical")
    fleet.plant("r-t2", "up", "alpha-canonical", "alpha-canonical")
    fleet.plant("r-t3", "down", "gamma-canonical", "gamma-canonical")
    fleet.serve()
    fleet.expect("r-t1", "refused", "trust", "up is refused where claude-trust-check reports the directory untrusted")
    fleet.expect("r-t2", "done", "", "an untrusted neighbor does not refuse a trusted canonical")
    fleet.expect("r-t3", "done", "", "down needs no trust")


def test_serve_trust_unknown_state_fails_closed(fleet):
    fleet.trust_rc.write_text("3\n")
    fleet.plant("r-t4", "up", "alpha-canonical", "alpha-canonical")
    fleet.serve()
    fleet.expect("r-t4", "refused", "trust", "an unknown trust state refuses up (fail closed)")


# ================================================================= serve: working

def test_serve_working_waits_until_the_session_is_idle(fleet):
    fleet.live_row("aaaa1111", "alpha-canonical", "working", "s-alpha"); fleet.transcript("s-alpha", "ended")
    fleet.live_row("bbbb2222", "beta-canonical", "done", "s-beta"); fleet.transcript("s-beta", "working")
    fleet.live_row("cccc3333", "gamma-canonical", "done", "s-gamma"); fleet.transcript("s-gamma", "ended")
    fleet.plant("r-w1", "down", "alpha-canonical", "alpha-canonical")
    fleet.plant("r-w2", "refresh", "beta-canonical", "director-canonical")
    fleet.plant("r-w3", "down", "gamma-canonical", "gamma-canonical")
    fleet.serve()
    fleet.expect("r-w1", "waiting", "working", "down waits while the listing reports the session working")
    fleet.expect("r-w2", "waiting", "working", "refresh waits while the transcript's last turn has not ended")
    assert (fleet.qp("r-w1", "request")).is_file() and (fleet.qp("r-w2", "request")).is_file() \
        and not (fleet.qp("r-w1", "served")).exists(), "a waiting request stays queued: %s" % sorted(p.name for p in fleet.Q.iterdir())
    fleet.expect("r-w3", "done", "", "down of an idle session whose turn ended runs")
    assert fleet.result("r-w3", "admitted") == "listed 'done'; its last turn ended", \
        "...its result names the listed state that admitted it: %s" % fleet.result("r-w3", "admitted")
    calls = fleet.claude_calls()
    assert "rm cccc3333" in calls and "aaaa1111" not in calls and "bbbb2222" not in calls, \
        "only the idle session's row was removed: %s" % calls
    # a waiting request is served once the session is idle, and waiting writes no audit line
    since = fleet.result("r-w2", "since")
    assert not any(a.get("outcome") == "waiting" for a in fleet.audit_lines()), "waiting is not in the audit log"
    # Two seconds pass on the runner's clock (the shell suite slept one), so a `since` that was
    # rewritten each pass would differ.
    real_now = fleet.q.now
    fleet.q.now = lambda: real_now() + 2
    fleet.serve()
    assert since and fleet.result("r-w2", "since") == since, \
        "a second waiting pass keeps when the wait began: '%s' -> '%s'" % (since, fleet.result("r-w2", "since"))
    fleet.q.now = real_now
    fleet.transcript("s-beta", "ended")
    fleet.serve()
    fleet.expect("r-w2", "done", "", "a waiting refresh is served once the transcript's turn has ended")
    fleet.expect("r-w1", "waiting", "working", "a request for a session still working keeps waiting")
    fleet.edit_rows(lambda r: r.update(state="idle") if r["id"] == "aaaa1111" else None)
    fleet.serve()
    fleet.expect("r-w1", "done", "", "a waiting down is served once the listing reports the session idle")
    assert len(audit_for(fleet, "r-w1")) == 1, \
        "a request that waited gets one audit line, when it is served: %s" % fleet.audit_lines()


def test_serve_a_waiting_request_past_max_age_is_refused_stale(fleet):
    fleet.set_config("allow-self-refresh = true")
    fleet.live_row("ffff6666", "alpha-canonical", "working", "s-alpha"); fleet.transcript("s-alpha", "ended")
    fleet.plant("r-w6", "refresh", "alpha-canonical", "alpha-canonical", 590)
    fleet.serve()
    fleet.expect("r-w6", "waiting", "working", "a self-refresh while working waits")
    fleet.plant("r-w6", "refresh", "alpha-canonical", "alpha-canonical", 700)
    fleet.serve()
    fleet.expect("r-w6", "refused", "age", "a waiting request past request-max-age is refused stale")
    detail = fleet.result("r-w6", "detail")
    assert "had waited since" in detail and "is working" in detail and not (fleet.qp("r-w6", "request")).exists(), \
        "the stale refusal names the wait and consumes the request: %s" % detail


def test_serve_an_unreadable_transcript_refuses_a_stop(fleet):
    fleet.live_row("dddd4444", "alpha-canonical", "done", "s-missing")
    fleet.plant("r-w4", "down", "alpha-canonical", "alpha-canonical")
    fleet.serve()
    fleet.expect("r-w4", "refused", "working", "an unreadable transcript refuses a stop (fail closed)")


def test_serve_an_unreadable_sessions_list_refuses_a_stop(fleet):
    fleet.mp.setenv("FLEET_AGENTS_JSON_CMD", "false")
    fleet.plant("r-w5", "down", "alpha-canonical", "alpha-canonical")
    fleet.serve()
    fleet.expect("r-w5", "refused", "working", "an unreadable sessions list refuses a stop (fail closed)")


def test_serve_blocked_without_waiting_for_waits_and_says_so(fleet):
    fleet.live_row("bl000001", "alpha-canonical", "blocked", "s-bl"); fleet.transcript("s-bl", "ended"); fleet.roster_worker("s-bl")
    fleet.plant("r-bl", "down", "alpha-canonical", "alpha-canonical")
    fleet.serve()
    fleet.expect("r-bl", "waiting", "working", "a blocked session's stop waits")
    assert "no waitingFor" in fleet.result("r-bl", "detail"), \
        "the reason names a blocked state with no waitingFor: %s" % fleet.result("r-bl", "detail")


# parked signals: `blocked` with no waitingFor is idle only when the session's own pid record says
# idle AND its handoff was recorded after it started (the world records each handoff at its start)

def test_serve_parked_blocked_session_is_served(fleet):
    fleet.live_row("pk000001", "alpha-canonical", "blocked", "s-pk"); fleet.transcript("s-pk", "ended")
    fleet.pid_for(5101, "alpha-canonical", "s-pk", "idle")
    fleet.plant("r-pk1", "refresh", "alpha-canonical", "director-canonical")
    fleet.serve()
    fleet.expect("r-pk1", "done", "", "blocked with no waitingFor, idle by its own record and parked since it started, is served")
    adm = fleet.result("r-pk1", "admitted")
    assert "'blocked'" in adm and "parked" in adm, "...its result says the parked path admitted it: %s" % adm


def test_serve_blocked_session_whose_record_is_busy_waits(fleet):
    fleet.live_row("pk000002", "alpha-canonical", "blocked", "s-pk"); fleet.transcript("s-pk", "ended")
    fleet.pid_for(5102, "alpha-canonical", "s-pk", "busy")
    (fleet.jobs / "pk000002").mkdir(parents=True)
    (fleet.jobs / "pk000002" / "state.json").write_text(json.dumps(
        {"state": "blocked", "tempo": "blocked", "needs": "Decide: footer basis"}))
    fleet.plant("r-pk2", "refresh", "alpha-canonical", "director-canonical")
    fleet.serve()
    fleet.expect("r-pk2", "waiting", "working", "the same, but its own record says busy, still waits")
    detail = fleet.result("r-pk2", "detail")
    assert "not idle" in detail, "...and the reason says the session's record is not idle: %s" % detail
    assert "asked: Decide: footer basis" in detail, "...and quotes what its last turn asked: %s" % detail


def test_serve_blocked_session_parked_before_it_started_waits(fleet):
    fleet.live_row("pk000003", "alpha-canonical", "blocked", "s-un")
    fleet.pid_for(5103, "alpha-canonical", "s-un", "idle")
    fleet.future_transcript("s-un")
    # The document is stamped after the 2099 start (standard name), so only the pointer's own
    # recording time can refuse it: a plain-named file would be refused by its commit date instead.
    fleet.set_handoff("alpha-canonical", str(_doc(fleet, "staged", None, 4102444800)))
    fleet.plant("r-pk3", "refresh", "alpha-canonical", "director-canonical")
    fleet.serve()
    fleet.expect("r-pk3", "waiting", "working", "idle but not parked since it started (its handoff is older) still waits")
    assert "before the session started" in fleet.result("r-pk3", "detail"), \
        "...and the reason says the handoff predates the session: %s" % fleet.result("r-pk3", "detail")


# The equal-second boundary: a pointer recorded in the very second the session started does not show a
# park since the start, and the shell gate (`handoff_gate`) refuses it the same way (at or before).

def _park_pointer_at(fleet, epoch):
    (fleet.state / "alpha-canonical.handoff").write_text(
        "%s\n# set-at %d\n" % (fleet.S / "alpha.handoff.md", epoch))


def test_serve_pointer_recorded_in_the_start_second_waits(fleet):
    start = calendar.timegm(time.strptime("2026-11-08T01:00:00", "%Y-%m-%dT%H:%M:%S"))   # fleet.transcript's first entry
    fleet.live_row("pk000004", "alpha-canonical", "blocked", "s-eq"); fleet.transcript("s-eq", "ended")
    fleet.pid_for(5104, "alpha-canonical", "s-eq", "idle")
    _park_pointer_at(fleet, start)
    fleet.plant("r-pk4", "refresh", "alpha-canonical", "director-canonical")
    fleet.serve()
    fleet.expect("r-pk4", "waiting", "working", "a pointer recorded at exactly the session's start second is not a park since")
    assert "recorded before the session started" in fleet.result("r-pk4", "detail"), fleet.result("r-pk4", "detail")


def test_serve_pointer_recorded_one_second_after_the_start_is_served(fleet):
    start = calendar.timegm(time.strptime("2026-11-08T01:00:00", "%Y-%m-%dT%H:%M:%S"))
    fleet.live_row("pk000005", "alpha-canonical", "blocked", "s-eq"); fleet.transcript("s-eq", "ended")
    fleet.pid_for(5105, "alpha-canonical", "s-eq", "idle")
    _park_pointer_at(fleet, start + 1)
    fleet.plant("r-pk5", "refresh", "alpha-canonical", "director-canonical")
    fleet.serve()
    fleet.expect("r-pk5", "done", "", "the same one second later is a park since the start (control)")


# the handoff DOCUMENT, not only the pointer: a standard name (YYYY-MM-DD-HHMM-<seat>-park|checkpoint.md)
# is read, only to refuse, in the same terms as the gate in fleet-canonicals

TRANSCRIPT_START = 1794099600   # 2026-11-08T01:00:00Z, the start `transcript()` writes


def _stamp(epoch):
    return time.strftime("%Y-%m-%d-%H%M", time.localtime(epoch))


def _parked_blocked(fleet, label):
    fleet.live_row(label, "alpha-canonical", "blocked", "s-pk"); fleet.transcript("s-pk", "ended")
    fleet.pid_for(5200, "alpha-canonical", "s-pk", "idle")


def _doc(fleet, where, name, epoch, seat="alpha-canonical", kind="park", suffix=""):
    d = fleet.state / "handoff-staging" if where == "staged" else fleet.T / "placed"
    d.mkdir(parents=True, exist_ok=True)
    f = d / ("%s-%s-%s%s.md" % (_stamp(epoch), seat, kind, suffix) if name is None else name)
    f.write_text("handoff\n")
    return f


def _serve_one(fleet, rid):
    fleet.plant(rid, "refresh", "alpha-canonical", "director-canonical")
    fleet.serve()


def test_serve_a_pointer_naming_a_document_stamped_before_the_session_waits(fleet):
    _parked_blocked(fleet, "dc000001")
    fleet.set_handoff("alpha-canonical", str(_doc(fleet, "staged", None, TRANSCRIPT_START - 7200)))
    _serve_one(fleet, "r-dc1")
    fleet.expect("r-dc1", "waiting", "working", "a pointer recorded now naming a document stamped before the start waits")
    assert "written before the session started" in fleet.result("r-dc1", "detail"), fleet.result_doc("r-dc1")


def test_serve_a_document_stamped_in_the_start_minute_is_served(fleet):
    _parked_blocked(fleet, "dc000002")
    fleet.set_handoff("alpha-canonical", str(_doc(fleet, "staged", None, TRANSCRIPT_START)))
    _serve_one(fleet, "r-dc2")
    fleet.expect("r-dc2", "done", "", "a standard document stamped in the start's own minute passes")


# WORK SINCE THE PARK: a seat that parked and then kept working in the same session. The gate refuses
# when MORE than 40 distinct main-thread tool calls are timestamped after the document's date (the
# shell gate in fleet-canonicals makes the same check).

def _iso(epoch):
    return time.strftime("%Y-%m-%dT%H:%M:%S.250Z", time.gmtime(epoch))


def _work_after_park(fleet, after, before=0, sidechain=0, dup_lines=0):
    """The session's transcript for a seat parked at TRANSCRIPT_START + 600: it opens at
    TRANSCRIPT_START, has `before` tool calls dated before the document, `after` after it (the first
    `sidechain` of them isSidechain: true), and `dup_lines` extra lines repeating one after-call's id
    (one assistant message split across lines). Returns the document, pointed at."""
    doc = _doc(fleet, "staged", None, TRANSCRIPT_START + 600)
    doc_e = int(time.mktime(time.strptime(_stamp(TRANSCRIPT_START + 600), "%Y-%m-%d-%H%M")))

    def call(i, ts, side, mid, tid):
        return {"type": "assistant", "isSidechain": side, "timestamp": _iso(ts),
                "message": {"id": mid, "content": [{"type": "text", "text": "x"},
                                                   {"type": "tool_use", "id": tid}]}}
    lines = [{"type": "user", "isSidechain": False, "timestamp": "2026-11-08T01:00:00Z",
              "message": {"role": "user", "content": "go"}}]
    lines += [call(i, doc_e - 300 - i, False, "mb%d" % i, "tb%d" % i) for i in range(before)]
    lines += [call(i, doc_e + 60 + i, i < sidechain, "ma%d" % i, "ta%d" % i) for i in range(after)]
    lines += [call(0, doc_e + 400 + i, False, "ma%d" % sidechain, "ta%d" % sidechain) for i in range(dup_lines)]
    lines += [{"type": "assistant", "isSidechain": False, "timestamp": _iso(doc_e + 900),
               "message": {"role": "assistant", "stop_reason": "end_turn", "content": []}},
              {"type": "system", "subtype": "turn_duration", "timestamp": _iso(doc_e + 901)},
              {"type": "last-prompt"}]   # the turn ended, as `transcript(..., "ended")` writes it
    (fleet.transcripts / "s-pk.jsonl").write_text("".join(json.dumps(l) + "\n" for l in lines))
    fleet.set_handoff("alpha-canonical", str(doc))
    return doc


def test_serve_a_session_with_41_tool_calls_after_its_park_waits(fleet):
    _parked_blocked(fleet, "wk100001")
    _work_after_park(fleet, 41)
    _serve_one(fleet, "r-wp1")
    fleet.expect("r-wp1", "waiting", "working", "41 main-thread tool calls after the document's date wait")
    detail = fleet.result("r-wp1", "detail")
    assert "41" in detail and "40" in detail and "--force" in detail, detail


def test_serve_a_session_with_exactly_40_tool_calls_after_its_park_is_served(fleet):
    _parked_blocked(fleet, "wk100002")
    _work_after_park(fleet, 40)
    _serve_one(fleet, "r-wp2")
    fleet.expect("r-wp2", "done", "", "exactly 40 tool calls after the document's date pass (the boundary)")


def test_serve_only_tool_calls_after_the_document_date_count(fleet):
    _parked_blocked(fleet, "wk100003")
    _work_after_park(fleet, 40, before=5)
    _serve_one(fleet, "r-wp3")
    fleet.expect("r-wp3", "done", "", "41+ tool calls in all, 40 after the document's date, pass")


def test_serve_sidechain_tool_calls_do_not_count(fleet):
    _parked_blocked(fleet, "wk100004")
    _work_after_park(fleet, 41, sidechain=1)
    _serve_one(fleet, "r-wp4")
    fleet.expect("r-wp4", "done", "", "41 after the date, one of them a sidechain, pass")


def test_serve_a_message_split_across_lines_counts_its_tool_call_once(fleet):
    _parked_blocked(fleet, "wk100005")
    _work_after_park(fleet, 40, dup_lines=5)
    _serve_one(fleet, "r-wp5")
    fleet.expect("r-wp5", "done", "", "45 lines carrying 40 distinct tool_use ids pass")


# a document whose name carries no stamp is dated by the commit that ADDED it, never by the pointer's
# own time (a pointer recorded after the start can name an old file)

NS_NAME = "2026-09-19-fleet-park-context-architecture.md"   # the real shape: no HHMM, no seat


def _commit(d, name, epoch):
    """Commit `name` in the repository at `d` (made if absent) with commit time `epoch`."""
    env = dict(os.environ, GIT_AUTHOR_DATE="@%d +0000" % epoch, GIT_COMMITTER_DATE="@%d +0000" % epoch, **GIT_ENV)
    if not (d / ".git").is_dir():
        subprocess.run(["git", "-C", str(d), "init", "-q"], check=True, env=env)
    subprocess.run(["git", "-C", str(d), "add", "--", name], check=True, env=env)
    subprocess.run(["git", "-C", str(d), "commit", "-q", "-m", "add " + name], check=True, env=env)


def _nonstandard(fleet, label, epoch=None, repo=True):
    """A plain-named handoff the pointer names; committed at `epoch` when `epoch` is given."""
    _parked_blocked(fleet, label)
    d = fleet.T / "nsrepo"; d.mkdir(exist_ok=True)
    fleet.set_config("handoffs = %s\nhandoffs-repo = %s" % (d, d))     # git is asked about this checkout only
    (d / NS_NAME).write_text("handoff\n")
    if repo and epoch is not None:
        _commit(d, NS_NAME, epoch)
    fleet.set_handoff("alpha-canonical", str(d / NS_NAME))


def test_serve_a_non_standard_document_committed_before_the_session_waits(fleet):
    _nonstandard(fleet, "ns000001", TRANSCRIPT_START - 7200)
    _serve_one(fleet, "r-ns1")
    fleet.expect("r-ns1", "waiting", "working", "a pointer recorded now naming a plain-named file committed before the start waits")
    detail = fleet.result("r-ns1", "detail")
    assert "before the session started" in detail and "committed" in detail, detail


def test_serve_a_non_standard_document_committed_after_the_start_is_served(fleet):
    _nonstandard(fleet, "ns000002", TRANSCRIPT_START + 600)
    _serve_one(fleet, "r-ns2")
    fleet.expect("r-ns2", "done", "", "a plain-named file committed after the start passes (control)")


def test_serve_a_non_standard_document_added_before_the_start_then_moved_waits(fleet):
    _nonstandard(fleet, "ns000005", TRANSCRIPT_START - 7200)
    d = fleet.T / "nsrepo"
    env = dict(os.environ, GIT_AUTHOR_DATE="@%d +0000" % (TRANSCRIPT_START + 600),
               GIT_COMMITTER_DATE="@%d +0000" % (TRANSCRIPT_START + 600), **GIT_ENV)
    (d / "moved").mkdir()
    subprocess.run(["git", "-C", str(d), "mv", NS_NAME, "moved/" + NS_NAME], check=True, env=env)
    subprocess.run(["git", "-C", str(d), "commit", "-q", "-m", "move"], check=True, env=env)
    fleet.set_handoff("alpha-canonical", str(d / "moved" / NS_NAME))
    _serve_one(fleet, "r-ns5")
    fleet.expect("r-ns5", "waiting", "working", "a plain-named file added before the start and moved after it waits")
    detail = fleet.result("r-ns5", "detail")
    assert "before the session started" in detail, detail


def test_serve_a_non_standard_document_outside_a_repository_waits_naming_force(fleet):
    _nonstandard(fleet, "ns000003", None)
    _serve_one(fleet, "r-ns3")
    fleet.expect("r-ns3", "waiting", "working", "a plain-named file that cannot be dated waits")
    detail = fleet.result("r-ns3", "detail")
    assert "cannot be dated" in detail and "--force" in detail, detail


def test_serve_a_non_standard_document_never_committed_waits_naming_force(fleet):
    _nonstandard(fleet, "ns000004", None)
    subprocess.run(["git", "-C", str(fleet.T / "nsrepo"), "init", "-q"], check=True, env=dict(os.environ, **GIT_ENV))
    _serve_one(fleet, "r-ns4")
    fleet.expect("r-ns4", "waiting", "working", "a plain-named file in a repository but never committed waits")
    detail = fleet.result("r-ns4", "detail")
    assert "cannot be dated" in detail and "--force" in detail, detail


def test_serve_a_park_stamped_after_its_pointer_was_recorded_waits(fleet):
    # `stage` records the pointer right after it stamps, so a genuine park's stamp is never after the
    # pointer's set-at; a later stamp would put the document's date past the session's work.
    _parked_blocked(fleet, "dc000007")
    fleet.set_handoff("alpha-canonical", str(_doc(fleet, "staged", None, int(time.time()) + 3600)))
    _serve_one(fleet, "r-dc7")
    fleet.expect("r-dc7", "waiting", "working", "a document stamped after the pointer was recorded waits")
    detail = fleet.result("r-dc7", "detail")
    assert "after the pointer was recorded" in detail and "--force" in detail, detail


def test_serve_a_park_stamped_in_the_pointers_own_minute_is_served(fleet):
    _parked_blocked(fleet, "dc000008")
    fleet.set_handoff("alpha-canonical", str(_doc(fleet, "staged", None, int(time.time()))))
    _serve_one(fleet, "r-dc8")
    fleet.expect("r-dc8", "done", "", "a stamp in the set-at minute passes (control)")


def test_serve_a_newer_standard_handoff_than_the_recorded_one_waits(fleet):
    _parked_blocked(fleet, "dc000003")
    target = fleet.S / "alpha.handoff.md"
    fleet.set_handoff("alpha-canonical", str(target))
    newer = _doc(fleet, "staged", None, int(time.time()) + 3600)
    _serve_one(fleet, "r-dc3")
    fleet.expect("r-dc3", "waiting", "working", "a standard file stamped after the pointer was set waits")
    detail = fleet.result("r-dc3", "detail")
    assert "newer handoff" in detail and "handoff alpha-canonical --set %s" % newer in detail, detail


def test_serve_a_newer_placed_handoff_than_a_standard_target_waits(fleet):
    _parked_blocked(fleet, "dc000004")
    fleet.set_config("handoffs = %s" % (fleet.T / "placed"))
    fleet.set_handoff("alpha-canonical", str(_doc(fleet, "staged", None, TRANSCRIPT_START + 600)))
    _doc(fleet, "placed", None, TRANSCRIPT_START + 1800)
    _serve_one(fleet, "r-dc4")
    fleet.expect("r-dc4", "waiting", "working", "a newer file in the configured handoffs directory waits")
    assert "newer handoff" in fleet.result("r-dc4", "detail"), fleet.result_doc("r-dc4")


def test_serve_non_standard_target_with_no_newer_standard_file_is_served(fleet):
    _parked_blocked(fleet, "dc000005")
    target = fleet.S / "alpha.handoff.md"
    fleet.set_handoff("alpha-canonical", str(target))
    _doc(fleet, "staged", None, int(time.time()) - 7200)
    _serve_one(fleet, "r-dc5")
    fleet.expect("r-dc5", "done", "", "an older standard file does not stop a plain target")


def test_serve_a_placed_and_staged_copy_of_the_target_are_not_newer(fleet):
    _parked_blocked(fleet, "dc000006")
    fleet.set_config("handoffs = %s" % (fleet.T / "placed"))
    staged = _doc(fleet, "staged", None, TRANSCRIPT_START + 600)
    _doc(fleet, "placed", staged.name, 0)
    fleet.set_handoff("alpha-canonical", str(staged))
    _serve_one(fleet, "r-dc6")
    fleet.expect("r-dc6", "done", "", "the same basename staged and placed never triggers the newer check")


def test_serve_other_seats_and_non_standard_names_are_not_read(fleet):
    _parked_blocked(fleet, "dc000007")
    target = fleet.S / "alpha.handoff.md"
    fleet.set_handoff("alpha-canonical", str(target))
    later = int(time.time()) + 3600
    _doc(fleet, "staged", None, later, seat="beta-canonical")
    _doc(fleet, "staged", None, later, seat="x-alpha-canonical")
    _doc(fleet, "staged", None, later, suffix="-notes")
    _serve_one(fleet, "r-dc7")
    fleet.expect("r-dc7", "done", "", "another seat's file, a longer seat name ending with this one and a "
                 "-park-notes.md name are not read")


def test_serve_blocked_with_a_real_waiting_for_waits(fleet):
    fleet.live_row("pk000004", "alpha-canonical", "blocked", "s-pk", waitingFor="permission prompt")
    fleet.transcript("s-pk", "ended")
    fleet.pid_for(5104, "alpha-canonical", "s-pk", "idle")
    fleet.plant("r-pk4", "refresh", "alpha-canonical", "director-canonical")
    fleet.serve()
    fleet.expect("r-pk4", "waiting", "working", "a blocked session with a real waitingFor still waits, parked or not")
    assert "waiting for permission prompt" in fleet.result("r-pk4", "detail"), \
        "...and the reason quotes its waitingFor: %s" % fleet.result("r-pk4", "detail")


# stopped and parked: `blocked` with no waitingFor and NO live process (the idle stop leaves the row
# listed) is served only when no live pid record holds the name, the daemon roster lists no worker
# for the session, and its handoff names a placed file recorded after the session started

def test_serve_stopped_and_parked_blocked_session_is_served(fleet):
    fleet.live_row("st000001", "alpha-canonical", "blocked", "s-st"); fleet.transcript("s-st", "ended")
    fleet.plant("r-st1", "refresh", "alpha-canonical", "director-canonical")
    fleet.serve()
    fleet.expect("r-st1", "done", "", "blocked, no process, no roster worker, parked since it started: the refresh is served")


def test_serve_stopped_but_the_roster_lists_a_worker_waits(fleet):
    fleet.live_row("st000002", "alpha-canonical", "blocked", "s-st"); fleet.transcript("s-st", "ended"); fleet.roster_worker("s-st")
    fleet.plant("r-st2", "refresh", "alpha-canonical", "director-canonical")
    fleet.serve()
    fleet.expect("r-st2", "waiting", "working", "the same, but the daemon roster lists a worker for it: waits")
    assert "roster lists a running worker" in fleet.result("r-st2", "detail"), \
        "...and the reason names the roster worker: %s" % fleet.result("r-st2", "detail")


def test_serve_stopped_but_a_live_pid_record_holds_the_name_waits(fleet):
    fleet.live_row("st000003", "alpha-canonical", "blocked", "s-st"); fleet.transcript("s-st", "ended")
    fleet.pid_for(5301, "alpha-canonical", "s-other", "idle")
    fleet.plant("r-st3", "refresh", "alpha-canonical", "director-canonical")
    fleet.serve()
    fleet.expect("r-st3", "waiting", "working", "the same, but a live pid record holds the name: waits")
    assert "live process still holds the name" in fleet.result("r-st3", "detail"), \
        "...and the reason names the live process: %s" % fleet.result("r-st3", "detail")


def test_serve_stopped_but_never_parked_waits(fleet):
    fleet.live_row("st000004", "alpha-canonical", "blocked", "s-sx")
    fleet.future_transcript("s-sx")
    fleet.plant("r-st4", "refresh", "alpha-canonical", "director-canonical")
    fleet.serve()
    fleet.expect("r-st4", "waiting", "working", "stopped, but its handoff predates the session (never parked): waits")
    assert "before the session started" in fleet.result("r-st4", "detail"), \
        "...and the reason says the handoff predates it: %s" % fleet.result("r-st4", "detail")


def test_serve_stopped_with_a_real_waiting_for_waits(fleet):
    fleet.live_row("st000005", "alpha-canonical", "blocked", "s-st", waitingFor="permission prompt")
    fleet.transcript("s-st", "ended")
    fleet.plant("r-st5", "refresh", "alpha-canonical", "director-canonical")
    fleet.serve()
    fleet.expect("r-st5", "waiting", "working", "stopped and parked, but a real waitingFor: waits")


def test_serve_an_unreadable_roster_waits(fleet):
    fleet.live_row("st000006", "alpha-canonical", "blocked", "s-st"); fleet.transcript("s-st", "ended")
    fleet.roster.unlink()
    fleet.plant("r-st6", "refresh", "alpha-canonical", "director-canonical")
    fleet.serve()
    fleet.expect("r-st6", "waiting", "working", "an unreadable daemon roster waits (fail closed)")
    detail = fleet.result("r-st6", "detail")
    assert "roster" in detail and "cannot be read" in detail, "...and the reason names the roster: %s" % detail


def test_serve_a_pointer_outside_the_placed_handoffs_waits(fleet):
    outside = fleet.T / "outside.md"
    outside.write_text("a draft\n")
    fleet.set_handoff("alpha-canonical", outside)
    fleet.live_row("st000007", "alpha-canonical", "blocked", "s-st"); fleet.transcript("s-st", "ended")
    fleet.plant("r-st7", "refresh", "alpha-canonical", "director-canonical")
    fleet.serve()
    fleet.expect("r-st7", "waiting", "working", "stopped, but the pointer names a file outside the placed handoffs: waits")
    assert "not under the placed handoffs" in fleet.result("r-st7", "detail"), \
        "...and the reason says it is not a placed copy: %s" % fleet.result("r-st7", "detail")


def test_serve_refresh_fails_loudly_when_another_process_still_holds_the_name(fleet):
    """After the stop, a live process that still holds the name is waited for, then refused loudly,
    rather than handed to a launch that would refuse halfway through. `refresh` waits fifteen
    iterations of `sleep 1` for that; the case runs it with a `sleep` that returns at once."""
    fleet.live_row("rf000001", "alpha-canonical", "idle", "s-rf"); fleet.transcript("s-rf", "ended")
    fleet.pid_for(5201, "alpha-canonical", "s-other", "idle")
    fleet.plant("r-rf", "refresh", "alpha-canonical", "director-canonical")
    fleet.mp.setenv("PATH", str(fleet.S / "fast") + os.pathsep + os.environ["PATH"])
    fleet.serve()
    fleet.expect("r-rf", "failed", "", "a refresh whose name another live process still holds after the stop fails")
    assert "was stopped but a live process still holds the name" in fleet.result("r-rf", "output"), \
        "...saying the stop took but another process still holds the name: %s" % fleet.result("r-rf", "output")


def test_the_request_a_stopped_refresh_prints_brings_the_seat_up(fleet, monkeypatch):
    """A served refresh that stopped the seat and kept its row for the roster ends with a request. Once the
    roster has cleared, that request, run as printed and served, starts the seat."""
    proc = subprocess.Popen([shutil.which("sleep"), "300"])
    threading.Thread(target=proc.wait, daemon=True).start()
    try:
        fleet.live_row("rl000001", "alpha-canonical", "idle", "s-rl"); fleet.transcript("s-rl", "ended")
        fleet.pid_for(proc.pid, "alpha-canonical", "s-rl", "idle")
        fleet.roster.write_text(json.dumps({"workers": {"w": {"sessionId": "s-rl"}}}))
        monkeypatch.setenv("FLEET_ROSTER_WAIT", "1")
        fleet.plant("r-rl", "refresh", "alpha-canonical", "director-canonical")
        fleet.serve()
        fleet.expect("r-rl", "failed", "", "the roster still lists the stopped session")
        assert proc.wait(timeout=10) is not None and "--bg" not in fleet.claude_calls(), "stopped, not started"
    finally:
        proc.kill()
    last = fleet.result("r-rl", "output").rstrip("\n").split("\n")[-1].strip()
    words = shlex.split(last)
    assert words[:2] == ["fleet-canonicals", "request"], "the last line is a request: %s" % fleet.result("r-rl", "output")
    fleet.roster.write_text('{"workers":{}}')
    (fleet.pids / ("%s.json" % proc.pid)).unlink(missing_ok=True)     # Claude Code removes it when its process ends
    r = fleet.request(*words[2:])
    assert r.status == 0, r
    before = {p.name for p in fleet.queued()}
    fleet.serve()
    rid = min(before)[: -len(".request.json")]
    fleet.expect(rid, "done", "", "the printed request is served")
    assert "--bg" in fleet.claude_calls(), "and the seat comes up: %s" % fleet.claude_calls()


# live-process: a live process holds the name while the sessions list has no live row for it

def test_serve_up_is_refused_while_a_live_process_holds_the_name(fleet):
    fleet.pid_record(4242, "alpha-canonical", "777"); fleet.proc_alive(4242, 777)
    fleet.plant("r-lp1", "up", "alpha-canonical", "alpha-canonical")
    fleet.serve()
    fleet.expect("r-lp1", "refused", "live-process", "up is refused while a live process holds the name the list omits")
    assert "pid 4242" in fleet.result("r-lp1", "detail") and fleet.claude_calls() == "", \
        "the refusal names the pid and nothing was launched: '%s', claude: %s" % (fleet.result("r-lp1", "detail"), fleet.claude_calls())


def test_serve_resume_is_refused_while_a_live_process_holds_the_name(fleet):
    fleet.stopped_row("eeee5555", "alpha-canonical")
    fleet.pid_record(4242, "alpha-canonical", "777"); fleet.proc_alive(4242, 777)
    fleet.plant("r-lp2", "resume", "alpha-canonical", "alpha-canonical")
    fleet.serve()
    fleet.expect("r-lp2", "refused", "live-process", "resume is refused while a live process holds the name")


def test_serve_a_reused_pid_does_not_refuse_up(fleet):
    fleet.pid_record(4242, "alpha-canonical", "777"); fleet.proc_alive(4242, 999)
    fleet.plant("r-lp3", "up", "alpha-canonical", "alpha-canonical")
    fleet.serve()
    fleet.expect("r-lp3", "done", "", "a reused pid (start time differs) does not refuse up")


def test_serve_a_record_whose_pid_is_gone_does_not_refuse_up(fleet):
    fleet.pid_record(4242, "alpha-canonical", "777")
    fleet.plant("r-lp4", "up", "alpha-canonical", "alpha-canonical")
    fleet.serve()
    fleet.expect("r-lp4", "done", "", "a record whose pid is gone does not refuse up")


def test_serve_a_live_process_under_another_name_does_not_refuse_up(fleet):
    fleet.pid_record(4242, "beta-canonical", "777"); fleet.proc_alive(4242, 777)
    fleet.plant("r-lp5", "up", "alpha-canonical", "alpha-canonical")
    fleet.serve()
    fleet.expect("r-lp5", "done", "", "a live process under another name does not refuse up")


def test_serve_a_live_process_the_list_shows_is_left_to_the_working_check(fleet):
    fleet.live_row("cccc3333", "alpha-canonical", "idle", "s-alpha"); fleet.transcript("s-alpha", "ended")
    fleet.pid_record(4242, "alpha-canonical", "777"); fleet.proc_alive(4242, 777)
    fleet.plant("r-lp6", "down", "alpha-canonical", "alpha-canonical")
    fleet.serve()
    fleet.expect("r-lp6", "done", "", "a live process the list does show is left to the working check")


# A `working` row with no waitingFor. Measured: a turn end sometimes writes no final job state, so the
# listing says `working` for a session that is idle. It counts as idle only when the session's own pid
# record says `idle` AND its transcript's last turn ended; either alone is not enough.

def test_serve_stuck_working_row_with_an_idle_record_and_an_ended_turn_is_served(fleet):
    fleet.live_row("wk000001", "alpha-canonical", "working", "s-wk"); fleet.transcript("s-wk", "ended")
    fleet.pid_for(FAKE_PID, "alpha-canonical", "s-wk", "idle")
    fleet.plant("r-wk1", "refresh", "alpha-canonical", "director-canonical")
    fleet.serve()
    fleet.expect("r-wk1", "done", "", "a working row with an idle pid record and an ended turn is served")
    adm = fleet.result("r-wk1", "admitted")
    assert "'working'" in adm and "idle" in adm and "ended" in adm, \
        "...its result says the stuck-working path admitted it: %s" % adm


def test_serve_working_row_whose_record_says_shell_waits(fleet):
    fleet.live_row("wk000002", "alpha-canonical", "working", "s-wk"); fleet.transcript("s-wk", "ended")
    fleet.pid_for(FAKE_PID, "alpha-canonical", "s-wk", "shell")
    fleet.plant("r-wk2", "refresh", "alpha-canonical", "director-canonical")
    fleet.serve()
    fleet.expect("r-wk2", "waiting", "working", "a working row whose pid record says shell waits")
    detail = fleet.result("r-wk2", "detail")
    assert "'shell'" in detail and "not idle" in detail and fleet.claude_calls() == "", \
        "...the reason names the pid record's status and nothing was stopped: %s; claude: %s" % (detail, fleet.claude_calls())


def test_serve_working_row_with_an_idle_record_but_an_unfinished_turn_waits(fleet):
    fleet.live_row("wk000003", "alpha-canonical", "working", "s-wk"); fleet.transcript("s-wk", "working")
    fleet.pid_for(FAKE_PID, "alpha-canonical", "s-wk", "idle")
    fleet.plant("r-wk3", "refresh", "alpha-canonical", "director-canonical")
    fleet.serve()
    fleet.expect("r-wk3", "waiting", "working", "a working row with an idle record but a turn that has not ended waits")
    assert "last turn has not ended" in fleet.result("r-wk3", "detail"), \
        "...the reason names the transcript: %s" % fleet.result("r-wk3", "detail")


def test_serve_working_row_with_no_pid_record_waits(fleet):
    fleet.live_row("wk000004", "alpha-canonical", "working", "s-wk"); fleet.transcript("s-wk", "ended")
    fleet.plant("r-wk4", "refresh", "alpha-canonical", "director-canonical")
    fleet.serve()
    fleet.expect("r-wk4", "waiting", "working", "a working row with no pid record at all waits")


def test_serve_working_row_whose_record_says_busy_waits(fleet):
    fleet.live_row("wk000005", "alpha-canonical", "working", "s-wk"); fleet.transcript("s-wk", "ended")
    fleet.pid_for(FAKE_PID, "alpha-canonical", "s-wk", "busy")
    fleet.plant("r-wk5", "refresh", "alpha-canonical", "director-canonical")
    fleet.serve()
    fleet.expect("r-wk5", "waiting", "working", "a working row whose pid record says busy waits")


def test_serve_working_row_with_a_waiting_for_waits_whatever_the_record_says(fleet):
    fleet.live_row("wk000006", "alpha-canonical", "working", "s-wk", waitingFor="permission prompt")
    fleet.transcript("s-wk", "ended")
    fleet.pid_for(FAKE_PID, "alpha-canonical", "s-wk", "idle")
    fleet.plant("r-wk6", "refresh", "alpha-canonical", "director-canonical")
    fleet.serve()
    fleet.expect("r-wk6", "waiting", "working", "a working row with a waitingFor waits whatever its record says")


# A seat whose job went `done` while its process lives is left out of the live listing but is in the
# full one. refresh and down act on it when the process is idle and its turn ended; up and resume
# still refuse it.

def _done_seat(fleet, n, turn, status):
    session = "dn00000%d-sess" % n
    fleet.done_row("dn00000%d" % n, "alpha-canonical", session)
    if turn:
        fleet.transcript(session, turn)
    if status:
        fleet.pid_for(FAKE_PID, "alpha-canonical", session, status)


def test_serve_refresh_of_a_done_seat_with_an_idle_process(fleet):
    _done_seat(fleet, 1, "ended", "idle")
    fleet.plant("r-dn1", "refresh", "alpha-canonical", "director-canonical")
    fleet.serve()
    fleet.expect("r-dn1", "done", "", "a refresh of a done seat with a live, idle process is served")
    adm = fleet.result("r-dn1", "admitted")
    assert "no live row" in adm and "idle" in adm, "...its result says the unlisted-process path admitted it: %s" % adm
    calls = fleet.claude_calls()
    assert "rm dn000001" in calls and "--bg" in calls, \
        "...the launcher removed the unlisted job and relaunched the seat: %s; %s" % (calls, fleet.result("r-dn1", "output"))
    lines = calls.splitlines()
    first_rm = next(i for i, l in enumerate(lines) if "rm dn000001" in l)
    first_bg = next(i for i, l in enumerate(lines) if "--bg" in l)
    assert first_rm < first_bg, "...and stopped it before launching: %s" % calls


def test_serve_refresh_of_a_done_seat_whose_process_is_busy_waits(fleet):
    _done_seat(fleet, 2, "ended", "busy")
    fleet.plant("r-dn2", "refresh", "alpha-canonical", "director-canonical")
    fleet.serve()
    fleet.expect("r-dn2", "waiting", "live-process", "a refresh of a done seat whose process is busy is not served")
    assert fleet.claude_calls() == "", "...and nothing was stopped: %s" % fleet.claude_calls()


def test_serve_down_of_a_done_seat_with_a_background_shell_waits(fleet):
    _done_seat(fleet, 3, "ended", "shell")
    fleet.plant("r-dn3", "down", "alpha-canonical", "director-canonical")
    fleet.serve()
    fleet.expect("r-dn3", "waiting", "live-process", "a down of a done seat with a background shell running is not served")


def test_serve_done_seat_with_an_idle_record_but_an_unfinished_turn_waits(fleet):
    _done_seat(fleet, 4, "working", "idle")
    fleet.plant("r-dn4", "refresh", "alpha-canonical", "director-canonical")
    fleet.serve()
    fleet.expect("r-dn4", "waiting", "live-process", "a done seat whose record is idle but whose turn has not ended waits")


def test_serve_done_seat_with_an_unreadable_transcript_is_refused(fleet):
    _done_seat(fleet, 5, None, "idle")
    fleet.plant("r-dn5", "refresh", "alpha-canonical", "director-canonical")
    fleet.serve()
    fleet.expect("r-dn5", "refused", "live-process", "a done seat whose transcript cannot be read is refused (fail closed)")


def test_serve_down_of_a_done_seat_with_an_idle_process(fleet):
    _done_seat(fleet, 6, "ended", "idle")
    fleet.plant("r-dn6", "down", "alpha-canonical", "director-canonical")
    fleet.serve()
    fleet.expect("r-dn6", "done", "", "a down of a done seat with a live, idle process is served")
    calls = fleet.claude_calls()
    assert "rm dn000006" in calls and "--bg" not in calls, "...it was stopped and not relaunched: %s" % calls


def test_serve_up_still_refuses_a_done_seat_whose_process_lives(fleet):
    _done_seat(fleet, 7, "ended", "idle")
    fleet.plant("r-dn7", "up", "alpha-canonical", "director-canonical")
    fleet.serve()
    fleet.expect("r-dn7", "refused", "live-process", "up still refuses a done seat whose process lives, idle or not")


def test_serve_resume_still_refuses_a_done_seat_whose_process_lives(fleet):
    _done_seat(fleet, 8, "ended", "idle")
    fleet.plant("r-dn8", "resume", "alpha-canonical", "director-canonical")
    fleet.serve()
    fleet.expect("r-dn8", "refused", "live-process", "resume still refuses a done seat whose process lives")


# ================================================================= serve: resume

# The queue serves a resume by running `fleet-canonicals resume <name>`, the wake in place: exactly
# `claude --bg --resume <uuid> <prompt>` from the row's recorded directory, done only when the SAME id
# is listed with a process again. The stand-in `claude` names a row's transcript by the row's id, so the
# uuid the verb passes is the id.
RESUME_PROMPT = ("Resumed by fleet-canonicals. Your handoff may be stale -- rely on your own context. Confirm in "
                 "one line what you were working on before this resume.")


def test_serve_resume_of_a_stopped_session(fleet):
    fleet.stopped_row("eeee5555", "alpha-canonical"); fleet.transcript("eeee5555", "ended")
    fleet.plant("r-r1", "resume", "alpha-canonical", "alpha-canonical")
    fleet.serve()
    fleet.expect("r-r1", "done", "", "resume of a stopped session runs and the session is live again")
    assert fleet.claude_calls().strip() == "--bg --resume eeee5555 %s" % RESUME_PROMPT, \
        "resume wakes the canonical's last session with a flagless resume, not `claude respawn`: %s" % fleet.claude_calls()
    out = fleet.result("r-r1", "output")
    assert "fleet-canonicals resume alpha-canonical exited 0" in out and "woken in place, same id" in out, \
        "...by running `fleet-canonicals resume`: %s" % out
    assert os.path.realpath((fleet.log.parent / "claude.log.cwd").read_text().strip()) == os.path.realpath(str(fleet.T / "home")), \
        "...from the row's recorded directory: %s" % (fleet.log.parent / "claude.log.cwd").read_text()
    fleet.plant("r-r2", "resume", "alpha-canonical", "alpha-canonical")
    fleet.serve()
    fleet.expect("r-r2", "refused", "working", "resume is refused while the session is running")


def test_serve_resume_with_no_listed_session_fails(fleet):
    fleet.plant("r-r3", "resume", "alpha-canonical", "alpha-canonical")
    fleet.serve()
    fleet.expect("r-r3", "failed", "", "resume with no listed session fails, naming up")
    assert "nothing to resume. Use `up`" in fleet.result("r-r3", "output"), \
        "...and the failure (the verb's own) names up: %s" % fleet.result("r-r3", "output")


# resume of a LISTED row whose process is provably gone (measured 2026-11-08): the idle stop leaves
# a session listed, often `blocked`, with nothing running it. Served whatever its state once no live
# pid record holds the name and the daemon roster lists no worker; a live process is refused.

@pytest.mark.parametrize("state", ["blocked", "idle", "done"])
def test_serve_resume_of_a_listed_row_with_no_process(fleet, state):
    fleet.live_row("gn-" + state, "alpha-canonical", state, "s-gn"); fleet.transcript("s-gn", "ended"); fleet.transcript("gn-" + state, "ended")
    fleet.plant("r-gn-" + state, "resume", "alpha-canonical", "director-canonical")
    fleet.serve()
    fleet.expect("r-gn-" + state, "done", "",
                 "resume of a listed '%s' row with no process and no roster worker is served" % state)
    if state == "done":
        assert fleet.claude_calls().strip() == "--bg --resume gn-done %s" % RESUME_PROMPT, \
            "...and it wakes the listed row in place: %s" % fleet.claude_calls()
        assert "woken in place, same id" in fleet.result("r-gn-done", "output"), \
            "...and `fleet-canonicals resume` confirms by the same id's process, not by the row it already saw: %s" % fleet.result("r-gn-done", "output")


def test_serve_resume_of_a_listed_row_the_snapshot_reads_stopped(fleet):
    # The queue admits a listed row with no process behind it, and the snapshot names exactly that case
    # `stopped`. The verb the queue runs must pass its own snapshot gate on it, or the two disagree and a
    # request the queue served would be refused by the verb: this is the agreement.
    fleet.live_row("sn-blocked", "alpha-canonical", "blocked", "s-sn"); fleet.transcript("s-sn", "ended"); fleet.transcript("sn-blocked", "ended")
    fleet.write_snapshot(5, "alpha-canonical", "stopped", "listed (blocked), but no live pid record holds the name and the daemon roster lists no worker")
    fleet.plant("r-sn1", "resume", "alpha-canonical", "director-canonical")
    fleet.serve()
    fleet.expect("r-sn1", "done", "", "a listed-but-processless row the snapshot reads stopped is woken, not refused by the verb")
    assert fleet.claude_calls().strip() == "--bg --resume sn-blocked %s" % RESUME_PROMPT, fleet.claude_calls()


def test_serve_resume_of_a_listed_row_with_a_live_pid_record_is_refused(fleet):
    fleet.live_row("gb000001", "alpha-canonical", "blocked", "s-gb"); fleet.transcript("s-gb", "ended")
    fleet.pid_for(5401, "alpha-canonical", "s-gb", "idle")
    fleet.plant("r-gb1", "resume", "alpha-canonical", "director-canonical")
    fleet.serve()
    fleet.expect("r-gb1", "refused", "working", "resume of a listed 'blocked' row is refused while a live pid record holds the name")
    detail = fleet.result("r-gb1", "detail")
    assert "listed 'blocked'" in detail and "live process still holds the name" in detail and fleet.claude_calls() == "", \
        "...naming the process, and nothing was respawned: '%s', claude: %s" % (detail, fleet.claude_calls())


def test_serve_resume_of_a_listed_row_with_a_roster_worker_is_refused(fleet):
    fleet.live_row("gb000002", "alpha-canonical", "blocked", "s-gb"); fleet.transcript("s-gb", "ended"); fleet.roster_worker("s-gb")
    fleet.plant("r-gb2", "resume", "alpha-canonical", "director-canonical")
    fleet.serve()
    fleet.expect("r-gb2", "refused", "working", "resume of a listed 'blocked' row is refused while the daemon roster lists its worker")
    assert "roster lists a running worker" in fleet.result("r-gb2", "detail"), \
        "...naming the roster worker: %s" % fleet.result("r-gb2", "detail")


def test_serve_resume_is_refused_when_the_roster_cannot_be_read(fleet):
    fleet.live_row("gb000003", "alpha-canonical", "blocked", "s-gb"); fleet.transcript("s-gb", "ended")
    fleet.roster.unlink()
    fleet.plant("r-gb3", "resume", "alpha-canonical", "director-canonical")
    fleet.serve()
    fleet.expect("r-gb3", "refused", "working", "resume is refused when the daemon roster cannot be read (fail closed)")


def test_serve_resume_is_refused_for_a_row_with_no_session_id(fleet):
    fleet.live_row("gb000004", "alpha-canonical", "blocked", ""); fleet.transcript("s-gb", "ended")
    fleet.plant("r-gb4", "resume", "alpha-canonical", "director-canonical")
    fleet.serve()
    fleet.expect("r-gb4", "refused", "working", "resume is refused for a listed row with no session id to look up")


def test_serve_a_wake_that_brings_no_process_up_fails(fleet):
    fleet.live_row("gf000001", "alpha-canonical", "blocked", "s-gf"); fleet.transcript("s-gf", "ended"); fleet.transcript("gf000001", "ended")
    fleet.plant("r-gf1", "resume", "alpha-canonical", "director-canonical")
    fleet.mp.setenv("WAKE_NO_PROCESS", "1")
    fleet.serve()
    fleet.expect("r-gf1", "failed", "", "a wake that brings no process up fails, though the row was listed all along")
    assert "did not come back" in fleet.result("r-gf1", "output"), \
        "...saying the session did not come back: %s" % fleet.result("r-gf1", "output")


def test_serve_a_wake_that_starts_a_copy_fails_and_closes_nothing(fleet):
    # Claude Code started a copy under a new id: the request is not `done`, and nothing is closed.
    fleet.stopped_row("cp000001", "alpha-canonical"); fleet.transcript("cp000001", "ended")
    fleet.mp.setenv("WAKE_STARTS_COPY", "1")
    fleet.plant("r-cp1", "resume", "alpha-canonical", "director-canonical")
    fleet.serve()
    fleet.expect("r-cp1", "failed", "", "a wake that starts a copy is not done")
    out = fleet.result("r-cp1", "output")
    assert "COPY as id cp-new" in out and "Nothing was closed" in out and not any("rm" == l.split(" ")[0] for l in fleet.claude_calls().splitlines()), \
        "...and is reported as a copy, with nothing closed: %s / %s" % (out, fleet.claude_calls())


# ================================================================= serve: the runner lock

def test_serve_a_second_runner_leaves_the_queue_to_the_first(fleet):
    fleet.plant("r-l", "up", "alpha-canonical", "alpha-canonical")
    ready = fleet.T / "locked"
    holder = subprocess.Popen([sys.executable, "-c",
                               "import fcntl,sys,time; f=open(sys.argv[1],'w'); fcntl.flock(f,fcntl.LOCK_EX);"
                               " open(sys.argv[2],'w').close(); time.sleep(30)",
                               str(fleet.Q / ".serve.lock"), str(ready)])
    try:
        for _ in range(100):
            if ready.exists():
                break
            time.sleep(0.1)
        assert ready.exists(), "the lock holder did not start"
        out = fleet.serve()
        assert (fleet.qp("r-l", "request")).is_file() and "another runner" in out, \
            "a second runner does not serve a queue another holds: %s" % out
    finally:
        holder.kill()
        holder.wait()
    fleet.serve()
    fleet.expect("r-l", "done", "", "once the lock is free the request is served")


# ================================================================= contract: the real chain

def test_child_env_keeps_the_interpreters_directory_outside_a_virtual_environment():
    """On the plain python3 (macOS's is /usr/bin/python3), the directory of
    sys.executable is a system one every child needs. child_env() once stripped it unconditionally,
    a step meant only for uv's environment, which would have left the runner's children without
    /usr/bin. This suite runs inside uv's environment, so the check starts the BASE interpreter.
    The child puts its OWN directory on PATH, as realpath(dirname(sys.executable)) gives it: the
    parent cannot know it, because on Homebrew's framework Python sys.base_prefix/bin and the
    directory of the sys.executable the child reports resolve to different places."""
    base = Path(sys.base_prefix) / "bin" / "python3"
    if not base.exists():
        pytest.skip(f"no base interpreter at {base}")
    code = ("import sys, os, importlib.machinery, importlib.util\n"
            "l = importlib.machinery.SourceFileLoader('fcq', sys.argv[1])\n"
            "m = importlib.util.module_from_spec(importlib.util.spec_from_loader('fcq', l))\n"
            "l.exec_module(m)\n"
            "own = os.path.realpath(os.path.dirname(sys.executable))\n"
            "os.environ['PATH'] = own + os.pathsep + os.environ.get('PATH', '')\n"
            "kept = [d for d in m.child_env()['PATH'].split(os.pathsep) if d and os.path.realpath(d) == own]\n"
            "print('kept' if kept else 'stripped')\n")
    env = dict(os.environ)
    env.pop("VIRTUAL_ENV", None)
    # -I ignores PYTHONPYCACHEPREFIX, so without -X the loaded queue's bytecode is written beside it,
    # into the tree, where Nx cannot hash it (verify-task-io's UNDECLARED-READ, nightly 2026-12-02).
    prefix = os.environ.get("PYTHONPYCACHEPREFIX") or os.path.join(tempfile.gettempdir(), "suites-pycache")
    p = subprocess.run([str(base), "-I", "-X", "pycache_prefix=" + prefix, "-c", code, str(QUEUE_SRC)],
                       stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True, timeout=60, env=env)
    assert p.returncode == 0, p.stdout
    assert p.stdout.strip() == "kept", "child_env() stripped the plain interpreter's directory from PATH: " + p.stdout


def test_child_env_strips_its_own_environment_inside_a_virtual_environment(monkeypatch):
    """The other half of the case above: run inside a virtual environment (`uv run --script`, as this
    suite is), child_env() drops that environment's bin from PATH, so a session the runner launches
    does not get uv's python3 first. The runner reaches this branch only when it is started that way,
    which `fleet-canonicals` no longer does (it loads the queue in process on the plain python3), so
    no end-to-end case exercises it; this one calls it where the branch runs."""
    if sys.prefix == sys.base_prefix:
        pytest.skip("not inside a virtual environment, so child_env() has nothing of its own to strip")
    own = os.path.realpath(os.path.dirname(sys.executable))
    monkeypatch.setenv("PATH", own + os.pathsep + "/usr/bin")
    parts = [d for d in load_queue().child_env()["PATH"].split(os.pathsep) if d]
    assert own not in [os.path.realpath(d) for d in parts], "child_env() kept its own environment's bin: %s" % parts
    assert "/usr/bin" in parts, "child_env() dropped a directory that is not its own: %s" % parts


def test_sibling_runs_the_tool_by_its_path_not_through_an_interpreter(tmp_path, monkeypatch):
    """The queue starts `fleet-canonicals` as the file it finds beside itself, with no `bash` in front:
    the tool is not bash for long. Every other case names it in FLEET_CANONICALS_BIN, so this is the
    one that reads `sibling()`'s own choice, with a non-bash tool beside the queue."""
    monkeypatch.delenv("FLEET_CANONICALS_BIN", raising=False)
    tool = tmp_path / "executable_fleet-canonicals"
    tool.write_text("#!/usr/bin/env python3\nimport sys\nprint('ran', *sys.argv[1:])\n")
    tool.chmod(0o755)
    q = load_queue()
    monkeypatch.setattr(q, "HERE", tmp_path)
    cmd = q.sibling("fleet-canonicals", "FLEET_CANONICALS_BIN")
    assert cmd == [str(tool)], "the tool is run as its own path, not %r" % cmd
    p = subprocess.run(cmd + ["status"], capture_output=True, text=True)
    assert (p.returncode, p.stdout.strip()) == (0, "ran status"), p.stdout + p.stderr



def test_contract_a_launch_inherits_the_callers_path(fleet):
    """What the runner starts gets the runner's caller's PATH, without uv's environment for the queue.
    The chain here is the real one: the tool, python3, the queue, the claude stub."""
    fleet.plant("r-env", "up", "alpha-canonical", "alpha-canonical")
    r = fleet.fc("serve-requests")
    fleet.expect("r-env", "done", "", "up runs (the PATH case's control)")
    seen = Path(str(fleet.log) + ".path").read_text().strip()
    assert seen == os.environ["PATH"], \
        "a launch inherits exactly the caller's PATH, not the queue's uv environment: %s\nwanted %s\n%s" % (seen, os.environ["PATH"], r)


def test_contract_serve_requests_prints_one_line_per_request(fleet):
    fleet.plant("r-c1", "up", "alpha-canonical", "alpha-canonical")
    fleet.plant("r-c2", "up", "beta-canonical", "alpha-canonical")
    r = fleet.fc("serve-requests")
    assert r.status == 0, r
    lines = r.out.splitlines()
    assert lines[0].startswith("done     up alpha-canonical (from alpha-canonical)") and \
        lines[1].startswith("refused  up beta-canonical (from alpha-canonical) -- requester:"), r.out


# Upper bounds, not durations: each returns as soon as its condition holds, so a generous bound costs
# nothing on an idle machine. 15 s and 20 s failed on a work Mac at load 40-55 (2026-11-12).
LOADED_WAIT = 90


def _waitfor(seconds, fn):
    for _ in range(int(seconds * 10)):
        if fn():
            return True
        time.sleep(0.1)
    return False


def _stop_loop(proc):
    proc.send_signal(signal.SIGTERM)
    try:
        return proc.wait(timeout=8)
    except subprocess.TimeoutExpired:
        proc.kill()
        proc.wait()
        return 99


def _start_loop(fleet):
    out, err = open(fleet.T / "loop.out", "w"), open(fleet.T / "loop.err", "w")
    return subprocess.Popen([str(TOOL), "serve-requests", "--loop", "--interval", "1"],
                            stdin=subprocess.DEVNULL, stdout=out, stderr=err, env=dict(os.environ))


def test_contract_loop_serves_each_pass_and_ends_on_sigterm(fleet):
    """--loop: one pass, then another every --interval seconds, until SIGTERM/SIGINT; every wait bounded."""
    fleet.plant("l-1", "up", "alpha-canonical", "alpha-canonical")
    proc = _start_loop(fleet)
    try:
        def served(rid):
            return (fleet.qp(rid, "result")).is_file()
        debug = lambda: (fleet.T / "loop.out").read_text() + (fleet.T / "loop.err").read_text()
        assert _waitfor(LOADED_WAIT, lambda: served("l-1")), "--loop serves the queue on its first pass: %s" % debug()
        fleet.plant("l-2", "up", "beta-canonical", "beta-canonical")
        assert _waitfor(LOADED_WAIT, lambda: served("l-2")), "--loop serves a request that arrives after the first pass (a second pass ran): %s" % debug()
    finally:
        rc = _stop_loop(proc)
    assert rc == 0, "SIGTERM ends --loop with status 0 (99: had to be killed; got %s)" % rc
    assert (fleet.T / "loop.err").read_text() == "", \
        "SIGTERM leaves nothing on stderr (no traceback): %s" % (fleet.T / "loop.err").read_text()
    done = [l for l in (fleet.T / "loop.out").read_text().splitlines() if l.startswith("done ")]
    assert len(done) == 2, "--loop's per-pass output is the one-shot output, one line per served request: %s" % done


def test_contract_loop_survives_a_failed_pass(fleet):
    """A pass that fails is reported and does not end the loop: the lock file is a directory, so the
    pass cannot open it; once it is removed the next pass serves."""
    (fleet.Q / ".serve.lock").mkdir(parents=True)
    fleet.plant("l-3", "up", "gamma-canonical", "gamma-canonical")
    proc = _start_loop(fleet)
    try:
        err = fleet.T / "loop.err"
        assert _waitfor(LOADED_WAIT, lambda: "pass failed" in err.read_text()), "a failing pass is reported on stderr: %s" % err.read_text()
        assert proc.poll() is None, "the loop is still running after a failed pass"
        (fleet.Q / ".serve.lock").rmdir()
        assert _waitfor(LOADED_WAIT, lambda: (fleet.qp("l-3", "result")).is_file()), "a later pass serves once the fault clears: %s" % err.read_text()
    finally:
        rc = _stop_loop(proc)
    assert rc == 0, "SIGTERM after a failed pass still ends the loop with status 0 (got %s)" % rc


def test_contract_serve_requests_usage_errors(fleet):
    r = fleet.fc("serve-requests", "--interval", "1")
    assert r.status != 0 and "--loop" in r.out, "--interval without --loop is a usage error (rc=%s): %s" % (r.status, r.out)
    r = fleet.fc("serve-requests", "--loop", "--interval", "0")
    assert r.status != 0, "--interval must be positive: %s" % r.out
    r = fleet.fc("serve-requests", "extra")
    assert r.status != 0, "serve-requests still takes no other arguments: %s" % r.out


# ================================================================= the session-state snapshot
# `snapshot`, run outside every sandbox by a timer, writes each seat's state to sessions.json; the
# readers use a fresh one and refuse a missing or stale one. Every source is a fixture.

def test_snapshot_states(fleet):
    fleet.live_row("11111111", "alpha-canonical", "idle", "sa")
    fleet.pid_record(4242, "alpha-canonical", "800"); fleet.proc_alive(4242, 800)
    fleet.pid_record(4343, "beta-canonical", "900"); fleet.proc_alive(4343, 900)
    r = fleet.snapshot()
    states = {n: fleet.snap_seat(n) for n in ("alpha-canonical", "beta-canonical", "gamma-canonical", "elsewhere-canonical")}
    assert r.status == 0 and states == {"alpha-canonical": "live", "beta-canonical": "live",
                                        "gamma-canonical": "dead", "elsewhere-canonical": "absent"}, \
        "snapshot: listed and pid-record seats live, the rest dead, other machines' seats absent (rc=%s): %s / %s" % (
            r.status, r.out, states)


def test_snapshot_unreadable_list_is_unknown_never_dead(fleet):
    fleet.pid_record(4343, "beta-canonical", "900"); fleet.proc_alive(4343, 900)
    fleet.mp.setenv("FLEET_AGENTS_JSON_CMD", "false")
    fleet.snapshot()
    assert fleet.snap_seat("gamma-canonical") == "unknown" and fleet.snap_seat("beta-canonical") == "live", \
        "snapshot: an unreadable sessions list makes an unseen seat unknown, never dead: %s" % fleet.snap.read_text()


# A listed seat whose process is provably gone (no live pid record holds the name, and the daemon
# roster, read, lists no worker) is `stopped`, not `live`: measured 2026-11-08 (12:14), keystone and
# life listed `blocked` with no process while `status` read both OK. Without proof it stays `live`.

def test_snapshot_a_listed_seat_with_no_process_is_stopped(fleet):
    fleet.live_row("st000001", "gamma-canonical", "blocked", "s-st")
    fleet.snapshot()
    assert fleet.snap_seat("gamma-canonical") == "stopped", \
        "snapshot: listed, no live pid record, no roster worker reads stopped: %s" % fleet.snap.read_text()


def test_snapshot_a_listed_seat_with_a_roster_worker_is_live(fleet):
    fleet.live_row("st000002", "gamma-canonical", "blocked", "s-st"); fleet.roster_worker("s-st")
    fleet.snapshot()
    assert fleet.snap_seat("gamma-canonical") == "live", \
        "snapshot: a listed seat the roster lists as a worker is live (control): %s" % fleet.snap.read_text()


def test_snapshot_a_slow_snapshot_is_never_overwritten_by_the_fixture_s_default(fleet, monkeypatch):
    """The fixture's timer checks that the default is still in place, then replaces it; a tool write
    landing between the two was overwritten under load (land check, 2026-11-30). Slowed here so the
    timer's replace lands after the tool's write: the snapshot command must run with no timer."""
    fleet.live_row("st000003", "gamma-canonical", "blocked", "s-st"); fleet.roster_worker("s-st")
    take = fleet.q.take_snapshot
    monkeypatch.setattr(fleet.q, "take_snapshot", lambda *a: (time.sleep(1.2), take(*a))[1])
    default = fleet._default_snapshot
    monkeypatch.setattr(fleet, "_default_snapshot", lambda: (time.sleep(1.0), default())[1])
    fleet.snapshot()
    assert fleet.snap_seat("gamma-canonical") == "live", \
        "snapshot: the tool's own snapshot survives the fixture's timer: %s" % fleet.snap.read_text()


def test_snapshot_a_listed_seat_with_an_unreadable_roster_stays_live(fleet):
    fleet.live_row("st000003", "gamma-canonical", "blocked", "s-st")
    fleet.roster.write_text("not json {")
    fleet.snapshot()
    assert fleet.snap_seat("gamma-canonical") == "live", \
        "snapshot: with the roster unreadable, a listed seat cannot be proved stopped (control): %s" % fleet.snap.read_text()


def test_snapshot_an_unreadable_roster_makes_an_unseen_seat_unknown_never_dead(fleet):
    fleet.roster.write_text("not json {")
    fleet.snapshot()
    assert fleet.snap_seat("gamma-canonical") == "unknown", \
        "snapshot: an unreadable roster makes an unseen seat unknown, never dead: %s" % fleet.snap.read_text()


# A pid record that cannot be parsed is an unread source, as an unreadable roster is: an unseen seat
# reads unknown, never dead, and a listed one is never proved stopped on its account. The record could
# be the very seat's own (Claude Code rewrites a live seat's record in place).

def test_snapshot_an_unparseable_pid_record_makes_an_unseen_seat_unknown_never_dead(fleet):
    (fleet.pids / "9001.json").write_text('{"pid": 9001, "name": "gamma-can')
    fleet.snapshot()
    assert fleet.snap_seat("gamma-canonical") == "unknown", \
        "snapshot: an unparseable pid record makes an unseen seat unknown, never dead: %s" % fleet.snap.read_text()
    assert json.loads(fleet.snap.read_text())["sources"]["pidRecords"] == "error", \
        "...and the pid source is recorded as unread: %s" % fleet.snap.read_text()


def test_snapshot_an_unparseable_pid_record_never_proves_a_listed_seat_stopped(fleet):
    fleet.live_row("st000009", "gamma-canonical", "blocked", "s-st")
    (fleet.pids / "9002.json").write_text("not json {")
    fleet.snapshot()
    assert fleet.snap_seat("gamma-canonical") == "live", \
        "snapshot: with a pid record unparseable, a listed seat cannot be proved stopped: %s" % fleet.snap.read_text()


def test_snapshot_valid_pid_records_leave_the_states_unchanged(fleet):
    fleet.pid_record(4242, "alpha-canonical", "800"); fleet.proc_alive(4242, 800)
    fleet.snapshot()
    assert (fleet.snap_seat("alpha-canonical"), fleet.snap_seat("gamma-canonical")) == ("live", "dead") \
        and json.loads(fleet.snap.read_text())["sources"]["pidRecords"] == "ok", \
        "snapshot: all pid records valid, the states and the source are as before (control): %s" % fleet.snap.read_text()


def test_serve_stopped_with_an_unparseable_pid_record_waits(fleet):
    # process_gone: the record that cannot be read could be the one holding the name.
    fleet.live_row("st000010", "alpha-canonical", "blocked", "s-st"); fleet.transcript("s-st", "ended")
    (fleet.pids / "9003.json").write_text('{"pid": 9003, "na')
    fleet.plant("r-st10", "refresh", "alpha-canonical", "director-canonical")
    fleet.serve()
    fleet.expect("r-st10", "waiting", "working", "no process visible, but a pid record cannot be read: waits")
    assert "cannot be read" in fleet.result("r-st10", "detail"), fleet.result("r-st10", "detail")


def test_status_and_up_name_a_listed_stopped_seat(fleet):
    fleet.live_row("st000004", "gamma-canonical", "blocked", "s-st")
    fleet.snapshot()
    r, line = _status_line(fleet, "gamma-canonical")
    assert r.status != 0 and "LISTED-STOPPED" in line and "OK" not in line \
        and "fleet-canonicals refresh gamma-canonical" in line, \
        "status: a listed seat the snapshot shows stopped reads LISTED-STOPPED, naming refresh (rc=%s): %s" % (r.status, r.out)
    r = fleet.fc("up", "gamma-canonical", "--dry-run")
    assert r.status != 0 and re.search(r"REFUSED.*gamma-canonical.*not running.*refresh gamma-canonical", r.out, re.S) \
        and "would start" not in r.out, \
        "up: a listed seat the snapshot shows stopped is refused, naming refresh (rc=%s): %s" % (r.status, r.out)


def test_up_refuses_a_seat_the_snapshot_reads_stopped_though_unlisted_here(fleet):
    fleet.write_snapshot(5, "gamma-canonical", "stopped", "listed (blocked), but no live pid record (fixture)")
    r = fleet.fc("up", "gamma-canonical", "--dry-run")
    assert r.status != 0 and re.search(r"REFUSED.*gamma-canonical.*not running", r.out, re.S) and "would start" not in r.out, \
        "up: a seat the snapshot reads stopped, missing from the listing here, is refused (rc=%s): %s" % (r.status, r.out)


def test_status_a_snapshot_stopped_seat_missing_from_the_listing_reads_listed_stopped(fleet):
    # The sessions list here has no row for the seat (the sandbox case), the snapshot says stopped.
    fleet.write_snapshot(5, "gamma-canonical", "stopped", "listed (blocked), but no live pid record (fixture)")
    r, line = _status_line(fleet, "gamma-canonical")
    assert r.status != 0 and "LISTED-STOPPED" in line and "MISSING" not in line \
        and "retry after the next snapshot" in line and "request refresh" not in line, \
        "status: an unlisted seat the snapshot reads stopped is LISTED-STOPPED, not MISSING (rc=%s): %s" % (r.status, r.out)


# resume decides liveness from `kill -0` on the row's pid, which a sandbox cannot see; the snapshot
# is the second signal. The row's pid below is not running, so only the snapshot can say live.

def _resume_row(fleet, name, pid):
    fleet.done_row("rs000001", name, "s-rs"); fleet.transcript("rs000001", "ended")   # the wake names the transcript's uuid
    rows = fleet._rows()
    rows[-1]["pid"] = pid
    fleet.agents.write_text(json.dumps(rows))


def test_resume_refuses_when_the_snapshot_says_live_though_the_pid_is_not_running(fleet):
    _resume_row(fleet, "gamma-canonical", 2999999)
    fleet.write_snapshot(5, "gamma-canonical", "live", "pid 2999999 (fixture)")
    for extra in ([], ["--dry-run"]):
        r = fleet.fc("resume", "gamma-canonical", *extra)
        assert r.status != 0 and re.search(r"REFUSED.*gamma-canonical.*running", r.out, re.S) \
            and "would wake" not in r.out and "waking" not in r.out, \
            "resume %s: a snapshot-live seat is refused before waking (rc=%s): %s" % (extra, r.status, r.out)


def test_resume_refuses_when_the_snapshot_says_unknown(fleet):
    _resume_row(fleet, "gamma-canonical", None)
    fleet.write_snapshot(5, "gamma-canonical", "unknown", "no readable source (fixture)")
    r = fleet.fc("resume", "gamma-canonical", "--dry-run")
    assert r.status != 0 and re.search(r"REFUSED.*gamma-canonical.*UNKNOWN", r.out, re.S) and "would wake" not in r.out, \
        "resume: an unknown seat is refused (rc=%s): %s" % (r.status, r.out)


def test_resume_of_a_snapshot_stopped_seat_proceeds(fleet):
    _resume_row(fleet, "gamma-canonical", None)
    fleet.write_snapshot(5, "gamma-canonical", "stopped", "listed (done), but no live pid record (fixture)")
    r = fleet.fc("resume", "gamma-canonical", "--dry-run")
    assert r.status == 0 and "would wake" in r.out, \
        "resume: a snapshot-stopped seat still takes the wake path (rc=%s): %s" % (r.status, r.out)


def test_resume_refuses_a_missing_snapshot(fleet):
    _resume_row(fleet, "gamma-canonical", None)
    fleet.no_snapshot()
    r = fleet.fc("resume", "gamma-canonical", "--dry-run")
    assert r.status != 0 and "no session snapshot" in r.out and "would wake" not in r.out, \
        "resume refuses a missing snapshot (rc=%s): %s" % (r.status, r.out)


def test_snapshot_an_absent_roster_reads_an_unlisted_seat_dead(fleet):
    # Pins the deliberate reading: no roster file means no daemon has written one.
    fleet.roster.unlink()
    fleet.snapshot()
    seat = json.loads(fleet.snap.read_text())
    assert seat["sources"]["roster"] == "absent" and fleet.snap_seat("gamma-canonical") == "dead", \
        "snapshot: an absent roster, an unlisted seat with no live pid record is dead: %s" % fleet.snap.read_text()


def test_snapshot_an_absent_roster_never_reads_a_listed_seat_stopped(fleet):
    # A listed seat is stopped only when the roster was READ; absent leaves it live.
    fleet.roster.unlink()
    fleet.live_row("st000005", "gamma-canonical", "blocked", "s-st")
    fleet.snapshot()
    assert fleet.snap_seat("gamma-canonical") == "live", \
        "snapshot: an absent roster cannot prove a listed seat stopped: %s" % fleet.snap.read_text()


def test_snapshot_refuses_inside_a_sandbox(fleet):
    fleet.no_snapshot()
    (fleet.proc / "1").mkdir()
    (fleet.proc / "1" / "comm").write_text("bwrap\n")
    r = fleet.snapshot()
    assert r.status != 0 and "inside a sandbox" in r.out and not fleet.snap.exists(), \
        "snapshot refuses inside a sandbox and writes nothing (rc=%s): %s" % (r.status, r.out)


# The snapshot names its seats from four reads of the whole record rather than several per seat (a
# 29-seat machine took about 15 s a pass that way, 2026-11-12). It must name exactly the seats the
# per-seat test, declared_here(), accepts, in the record's order.
EDGE_SEATS = """  block:
    scope: block
    canonical: block-canonical
    canonicalLaunchDir: block
    canonicalMachines:
      - some-other-host
      - {host}
  nodir:
    scope: nodir
    canonical: nodir-canonical
    canonicalMachines: [{host}]
  nomachines:
    scope: nomachines
    canonical: nomachines-canonical
    canonicalLaunchDir: nomachines
  scalarmachine:
    scope: scalarmachine
    canonical: scalarmachine-canonical
    canonicalLaunchDir: scalarmachine
    canonicalMachines: {host}
  twice1:
    scope: twice1
    canonical: twice-canonical
    canonicalLaunchDir: twice1
    canonicalMachines: [{host}]
  twice2:
    scope: twice2
    canonical: twice-canonical
    canonicalLaunchDir: twice2
    canonicalMachines: [{host}]
"""


def test_snapshot_seats_are_the_per_seat_test_in_record_order(fleet):
    rec = fleet.T / "rec-edges.yaml"
    rec.write_text((fleet.S / "rec.yaml").read_text() + EDGE_SEATS.format(host=HOST))
    fleet.mp.setenv("FLEET_RECORD", str(rec))
    r = fleet.snapshot()
    got = list(json.loads(fleet.snap.read_text())["seats"]) if r.status == 0 else r.out
    names = subprocess.run([str(DECL), "--canonicals"], capture_output=True, text=True).stdout.split()
    per_seat = [n for n in dict.fromkeys(names) if fleet.q.declared_here(n)[0]]
    want = ["alpha-canonical", "beta-canonical", "gamma-canonical", "director-canonical", "block-canonical"]
    assert per_seat == want and got == want, \
        "snapshot: the seats are the per-seat test's, in the record's order: a block-style machine " \
        "list counts; no launch directory, no machine list, a scalar machine, another machine and a " \
        "name two projects declare do not (per-seat %s, snapshot %s)" % (per_seat, got)


# status: a seat the snapshot shows live reads LIVE-UNLISTED, an unknown one UNKNOWN, never MISSING

def _status_line(fleet, name):
    r = fleet.fc("status")
    return r, next((l for l in r.out.splitlines() if l.startswith(name)), "")


def test_status_a_fresh_snapshots_live_seat_is_live_unlisted(fleet):
    fleet.write_snapshot(5, "gamma-canonical", "live", "pid 9999 (fixture)")
    r, line = _status_line(fleet, "gamma-canonical")
    assert "LIVE-UNLISTED" in line and "pid 9999" in line, \
        "status: a fresh snapshot's live seat is LIVE-UNLISTED: %s" % r.out


# A LIVE-UNLISTED row showed no user-active, so the hub could not see a human prompting that seat.
# Its session ids come from the snapshot's seat, and each is read as a listed row's is.
def test_status_a_live_unlisted_seat_shows_user_active(fleet):
    t = time.time()
    start = {"type": "assistant", "isSidechain": False, "timestamp": _iso(t - 7200),
             "message": {"role": "assistant", "stop_reason": "end_turn"}}
    _prompted(fleet, "s-hu", [start, _typed(180)])
    fleet.write_snapshot(5, "gamma-canonical", "live", "pid 9999 (fixture)", sessionIds=["s-hu"])
    r, line = _status_line(fleet, "gamma-canonical")
    assert "LIVE-UNLISTED" in line and "user-active 3m ago" in line, \
        "status: a LIVE-UNLISTED seat shows when a human last prompted it: %s" % r.out
    _prompted(fleet, "s-old", [start, _typed(3600)])
    fleet.write_snapshot(5, "gamma-canonical", "live", "pid 9999 (fixture)", sessionIds=["s-hu", "s-old"])
    r, line = _status_line(fleet, "gamma-canonical")
    assert "user-active 3m ago" in line, \
        "status: of two session ids, the one a human prompted last is shown: %s" % r.out
    fleet.write_snapshot(5, "gamma-canonical", "live", "pid 9999 (fixture)", sessionIds=[])
    r, line = _status_line(fleet, "gamma-canonical")
    assert "user-active ?" in line, "status: a LIVE-UNLISTED seat with no session id reads ?: %s" % r.out


def test_status_an_unknown_seat_reads_unknown_not_missing(fleet):
    fleet.write_snapshot(5, "gamma-canonical", "unknown", "no readable source: the sessions list could not be read")
    r, line = _status_line(fleet, "gamma-canonical")
    assert "UNKNOWN (no readable source" in line and "MISSING" not in line, \
        "status: an unknown seat reads UNKNOWN, not MISSING: %s" % r.out


def test_status_refuses_a_stale_snapshot(fleet):
    fleet.write_snapshot(100, "gamma-canonical", "dead")
    r = fleet.fc("status")
    assert r.status != 0 and re.search(r"snapshot is 1\d\ds old", r.out) and "fleet-canonicals-snapshot" in r.out, \
        "status refuses a stale snapshot, naming the timer (rc=%s): %s" % (r.status, r.out)
    assert "machine-log state fleet-canonicals-snapshot.timer" in r.out and "systemctl --user" not in r.out, \
        "the stale-snapshot hint names machine-log, which a session under the sandbox lock can run: %s" % r.out
    assert "a session without machine-log asks a seat that holds it, through the coordinator" in r.out, r.out


# A missing snapshot refuses as a stale one does. Until 2026-11-17 it fell back to
# the direct reads, which inside a sandbox read a live seat as MISSING; every machine now runs the
# snapshot timer, so a missing file means the timer is not running, and the refusal names it.

def test_status_refuses_a_missing_snapshot(fleet):
    fleet.no_snapshot()
    r = fleet.fc("status")
    assert r.status != 0 and "no session snapshot" in r.out and "fleet-canonicals-snapshot" in r.out \
        and "MISSING" not in r.out and "alpha-canonical" not in r.out, \
        "status refuses a missing snapshot, naming the timer, and reports no seat; nor does the refusal carry " \
        "the verdict word callers grep for (rc=%s): %s" % (r.status, r.out)
    assert "machine-log state fleet-canonicals-snapshot.timer" in r.out and "systemctl --user" not in r.out, \
        "the missing-snapshot hint names machine-log, not systemctl --user: %s" % r.out


# up: refuses a seat the snapshot shows live or unknown; a dead one starts

def test_up_refuses_a_seat_the_snapshot_reads_unknown(fleet):
    fleet.write_snapshot(5, "gamma-canonical", "unknown", "no readable source")
    out = fleet.fc("up", "gamma-canonical", "--dry-run").out
    assert re.search(r"REFUSED.*gamma-canonical.*UNKNOWN", out, re.S) and "would start" not in out, \
        "up refuses a seat the snapshot reads UNKNOWN: %s" % out


def test_up_refuses_a_seat_the_snapshot_shows_running(fleet):
    fleet.write_snapshot(5, "gamma-canonical", "live", "pid 9999 (fixture)")
    out = fleet.fc("up", "gamma-canonical", "--dry-run").out
    assert re.search(r"REFUSED.*gamma-canonical.*snapshot shows it running", out, re.S), \
        "up refuses a seat the snapshot shows running though the list omits it: %s" % out


# A seat started after the snapshot was taken reads dead in it, and a sandbox cannot see its process,
# so `up` would launch a duplicate. The pid records are readable from a sandbox and carry `name` and
# `startedAt` (epoch milliseconds, where the snapshot's takenAt is seconds): a record naming the seat,
# started after the snapshot, refuses. A record started before it (the snapshot saw it) does not.

def _started_record(fleet, name, started_ms, pid=7777):
    (fleet.pids / ("%s.json" % pid)).write_text(json.dumps(
        {"pid": pid, "sessionId": "s-new", "kind": "bg", "name": name, "procStart": "1", "status": "idle",
         "startedAt": started_ms}))


def test_up_refuses_a_dead_seat_whose_pid_record_started_after_the_snapshot(fleet):
    fleet.write_snapshot(30, "gamma-canonical", "dead")
    _started_record(fleet, "gamma-canonical", (int(time.time()) - 10) * 1000)
    out = fleet.fc("up", "gamma-canonical", "--dry-run").out
    assert re.search(r"REFUSED.*gamma-canonical.*started after the snapshot was taken", out, re.S) \
        and "would start" not in out and "fleet-canonicals request up gamma-canonical" in out, \
        "up refuses a dead seat whose pid record is newer than the snapshot: %s" % out


def test_up_launches_a_dead_seat_whose_pid_record_started_before_the_snapshot(fleet):
    fleet.write_snapshot(5, "gamma-canonical", "dead")
    _started_record(fleet, "gamma-canonical", (int(time.time()) - 60) * 1000)
    out = fleet.fc("up", "gamma-canonical", "--dry-run").out
    assert re.search(r"would start.*gamma-canonical", out, re.S) and "REFUSED" not in out, \
        "up still launches when the pid record predates the snapshot (control): %s" % out


def test_up_ignores_a_newer_pid_record_for_another_seat(fleet):
    fleet.write_snapshot(30, "gamma-canonical", "dead")
    _started_record(fleet, "alpha-canonical", (int(time.time()) - 10) * 1000)
    out = fleet.fc("up", "gamma-canonical", "--dry-run").out
    assert re.search(r"would start.*gamma-canonical", out, re.S) and "REFUSED" not in out, \
        "up is not refused by another seat's newer record (control): %s" % out


# status and resume read the same window: a seat started after the snapshot reads dead in it, and a
# direct read from a sandbox cannot see its process. status must not call it MISSING (the word that
# says "absent" and that an operator answers with `up`), and resume refuses as `up` does.

def test_status_a_dead_seat_with_a_newer_pid_record_is_starting_not_missing(fleet):
    fleet.write_snapshot(30, "gamma-canonical", "dead")
    _started_record(fleet, "gamma-canonical", (int(time.time()) - 10) * 1000)
    r, line = _status_line(fleet, "gamma-canonical")
    assert "STARTING" in line and "pid 7777" in line and "MISSING" not in line, \
        "status: a dead seat with a pid record newer than the snapshot is STARTING, not MISSING: %s" % r.out
    assert r.status != 0, "status: STARTING counts as unhealthy (rc=%s): %s" % (r.status, r.out)


def test_status_a_dead_seat_with_an_older_pid_record_still_reads_missing(fleet):
    fleet.write_snapshot(5, "gamma-canonical", "dead")
    _started_record(fleet, "gamma-canonical", (int(time.time()) - 60) * 1000)
    r, line = _status_line(fleet, "gamma-canonical")
    assert "MISSING" in line and "STARTING" not in line, \
        "status: a pid record the snapshot already saw does not make a dead seat STARTING (control): %s" % r.out


def test_resume_refuses_a_dead_seat_whose_pid_record_started_after_the_snapshot(fleet):
    fleet.write_snapshot(30, "gamma-canonical", "dead")
    _started_record(fleet, "gamma-canonical", (int(time.time()) - 10) * 1000)
    fleet.stopped_row("g0000001", "gamma-canonical"); fleet.transcript("g0000001", "ended")   # a stopped row: resume would wake it in place
    r = fleet.fc("resume", "gamma-canonical", "--dry-run")
    assert r.status != 0 and re.search(r"REFUSED.*gamma-canonical.*started after the snapshot was taken", r.out, re.S), \
        "resume refuses a dead seat whose pid record is newer than the snapshot (rc=%s): %s" % (r.status, r.out)


def test_resume_does_not_refuse_a_dead_seat_whose_pid_record_predates_the_snapshot(fleet):
    fleet.write_snapshot(5, "gamma-canonical", "dead")
    _started_record(fleet, "gamma-canonical", (int(time.time()) - 60) * 1000)
    fleet.stopped_row("g0000001", "gamma-canonical"); fleet.transcript("g0000001", "ended")   # a stopped row: resume would wake it in place
    r = fleet.fc("resume", "gamma-canonical", "--dry-run")
    assert r.status == 0 and "would wake" in r.out and "started after the snapshot was taken" not in r.out, \
        "resume is not refused by a record the snapshot already saw (control) (rc=%s): %s" % (r.status, r.out)


def _sandboxed(fleet):
    (fleet.proc / "1").mkdir(parents=True, exist_ok=True)
    (fleet.proc / "1" / "comm").write_text("bwrap\n")


def test_status_a_seat_absent_from_the_snapshot_reads_unknown_in_a_sandbox(fleet):
    fleet.write_snapshot(5, "beta-canonical", "dead")      # a fresh snapshot that lacks gamma-canonical
    _sandboxed(fleet)
    r, line = _status_line(fleet, "gamma-canonical")
    assert "UNKNOWN" in line and "snapshot" in line and "MISSING" not in line, \
        "status: from a sandbox, a seat the snapshot lacks is UNKNOWN naming the snapshot, not MISSING: %s" % r.out


def test_status_a_seat_absent_from_the_snapshot_still_reads_missing_outside_a_sandbox(fleet):
    fleet.write_snapshot(5, "beta-canonical", "dead")
    r, line = _status_line(fleet, "gamma-canonical")
    assert "MISSING" in line and "UNKNOWN" not in line, \
        "status: outside a sandbox the direct reads are trusted, so an absent seat reads MISSING (control): %s" % r.out


def test_refresh_refuses_an_unlisted_dead_seat_whose_pid_record_started_after_the_snapshot(fleet):
    _sandboxed(fleet)       # where the runner's list may show what this one hides
    fleet.write_snapshot(30, "gamma-canonical", "dead")
    _started_record(fleet, "gamma-canonical", (int(time.time()) - 10) * 1000)
    r = fleet.fc("refresh", "--dry-run", "--force", "fixture", "gamma-canonical")
    assert r.status != 0 and re.search(r"refresh: .*gamma-canonical.*started after the snapshot was taken", r.out, re.S) \
        and "would start" not in r.out and "fleet-canonicals request refresh gamma-canonical" in r.out, \
        "refresh refuses the same (rc=%s): %s" % (r.status, r.out)


# refresh's not-running branch reads the sessions list alone, which a sandbox can blind to a live
# seat; it then printed "not running ... would start" in a dry run while the real run's `up` refused.
# The snapshot is read before the note and the gate, so a rehearsal refuses what the real run would.
# --force keeps the handoff gate out of the comparison.

def test_refresh_refuses_an_unlisted_seat_the_snapshot_reads_live(fleet):
    _sandboxed(fleet)
    fleet.write_snapshot(5, "gamma-canonical", "live", "pid 9999 (fixture)")
    for extra in (["--dry-run"],):     # the real run refuses earlier, for the sandbox
        r = fleet.fc("refresh", *extra, "--force", "fixture", "gamma-canonical")
        assert r.status != 0 and re.search(r"refresh: .*gamma-canonical.*snapshot shows it running", r.out, re.S) \
            and "not running" not in r.out and "would start" not in r.out and "starting" not in r.out \
            and "fleet-canonicals request refresh gamma-canonical" in r.out, \
            "refresh %s: an unlisted seat the snapshot reads live is refused (rc=%s): %s" % (extra, r.status, r.out)


def test_refresh_refuses_an_unlisted_seat_the_snapshot_reads_unknown(fleet):
    fleet.write_snapshot(5, "gamma-canonical", "unknown", "no readable source (fixture)")
    r = fleet.fc("refresh", "--dry-run", "--force", "fixture", "gamma-canonical")
    assert r.status != 0 and re.search(r"refresh: .*gamma-canonical.*UNKNOWN", r.out, re.S) \
        and "would start" not in r.out, \
        "refresh: an unlisted seat the snapshot reads UNKNOWN is refused (rc=%s): %s" % (r.status, r.out)


def test_refresh_refuses_an_unlisted_seat_the_snapshot_reads_stopped(fleet):
    # Listed elsewhere with no process: only a refresh that can see the row can close it.
    _sandboxed(fleet)
    fleet.write_snapshot(5, "gamma-canonical", "stopped", "listed (blocked), but no live pid record (fixture)")
    r = fleet.fc("refresh", "--dry-run", "--force", "fixture", "gamma-canonical")
    assert r.status != 0 and re.search(r"refresh: .*gamma-canonical.*not running", r.out, re.S) \
        and "would start" not in r.out and "fleet-canonicals request refresh gamma-canonical" in r.out, \
        "refresh: an unlisted seat the snapshot reads stopped is refused (rc=%s): %s" % (r.status, r.out)


def test_refresh_launches_an_unlisted_seat_the_snapshot_reads_dead(fleet):
    fleet.write_snapshot(5, "gamma-canonical", "dead")
    r = fleet.fc("refresh", "--dry-run", "--force", "fixture", "gamma-canonical")
    assert r.status == 0 and "not running" in r.out and re.search(r"would start.*gamma-canonical", r.out, re.S), \
        "refresh: a seat the snapshot reads dead still launches (control) (rc=%s): %s" % (r.status, r.out)


# down's not-running path read the sessions list alone, so from a sandbox it printed "not running ...
# nothing to stop" (exit 0) for a seat the snapshot reads live. It reads the snapshot as refresh does.

@pytest.mark.parametrize("state, why, wording", [
    ("live", "pid 9999 (fixture)", r"snapshot shows it running"),
    ("unknown", "no readable source (fixture)", r"UNKNOWN"),
    ("stopped", "listed (blocked), but no live pid record (fixture)", r"not running"),
])
def test_down_refuses_an_unlisted_seat_the_snapshot_does_not_read_dead(fleet, state, why, wording):
    _sandboxed(fleet)
    fleet.write_snapshot(5, "gamma-canonical", state, why)
    for extra in (["--dry-run"],):
        r = fleet.fc("down", *extra, "gamma-canonical")
        assert r.status != 0 and re.search(r"down: .*gamma-canonical.*" + wording, r.out, re.S) \
            and "nothing to stop" not in r.out and "0 target(s)" not in r.out \
            and "fleet-canonicals request down gamma-canonical" in r.out, \
            "down %s: an unlisted seat the snapshot reads %s is refused (rc=%s): %s" % (extra, state, r.status, r.out)


def test_down_of_an_unlisted_seat_the_snapshot_reads_dead_says_nothing_to_stop(fleet):
    fleet.write_snapshot(5, "gamma-canonical", "dead")
    r = fleet.fc("down", "--dry-run", "gamma-canonical")
    assert r.status == 0 and "not running" in r.out and "nothing to stop" in r.out, \
        "down: a seat the snapshot reads dead is still reported not running (control) (rc=%s): %s" % (r.status, r.out)


def test_up_starts_a_seat_the_snapshot_reads_dead(fleet):
    fleet.write_snapshot(5, "gamma-canonical", "dead")
    out = fleet.fc("up", "gamma-canonical", "--dry-run").out
    assert re.search(r"would start.*gamma-canonical", out, re.S), "up starts a seat the snapshot reads dead (control): %s" % out


def test_up_and_clean_refuse_a_stale_snapshot(fleet):
    fleet.write_snapshot(100, "gamma-canonical", "dead")
    r = fleet.fc("up", "gamma-canonical", "--dry-run")
    assert r.status != 0 and re.search(r"snapshot is 1\d\ds old", r.out) and "would start" not in r.out, \
        "up refuses a stale snapshot (rc=%s): %s" % (r.status, r.out)
    r = fleet.fc("clean", "--dry-run")
    assert r.status != 0 and re.search(r"snapshot is 1\d\ds old", r.out), \
        "clean refuses a stale snapshot (rc=%s): %s" % (r.status, r.out)


def test_up_and_clean_refuse_a_missing_snapshot(fleet):
    fleet.no_snapshot()
    r = fleet.fc("up", "gamma-canonical", "--dry-run")
    assert r.status != 0 and "no session snapshot" in r.out and "would start" not in r.out, \
        "up refuses a missing snapshot (rc=%s): %s" % (r.status, r.out)
    r = fleet.fc("clean", "--dry-run")
    assert r.status != 0 and "no session snapshot" in r.out, \
        "clean refuses a missing snapshot (rc=%s): %s" % (r.status, r.out)


# the runner: a stale or missing snapshot refuses every request; a fresh one refuses starting an unknown seat

def test_serve_snapshot_stale(fleet):
    fleet.write_snapshot(100, "gamma-canonical", "dead")
    fleet.plant("r-snap1", "up", "gamma-canonical", "gamma-canonical")
    fleet.serve()
    fleet.expect("r-snap1", "refused", "snapshot", "the runner refuses a request while the snapshot is stale")


def test_serve_snapshot_missing(fleet):
    fleet.no_snapshot()
    fleet.plant("r-snap5", "up", "gamma-canonical", "gamma-canonical")
    fleet.serve()
    fleet.expect("r-snap5", "refused", "snapshot", "the runner refuses a request while there is no snapshot")
    doc = str(fleet.result_doc("r-snap5"))
    assert "machine-log state fleet-canonicals-snapshot.timer" in doc and "systemctl --user" not in doc, \
        "the refusal's hint names machine-log, which a session under the sandbox lock can run: %s" % doc
    assert "a session without machine-log asks a seat that holds it, through the coordinator" in doc, doc


def test_serve_snapshot_unknown_seat(fleet):
    fleet.write_snapshot(5, "gamma-canonical", "unknown", "no readable source")
    fleet.plant("r-snap2", "up", "gamma-canonical", "gamma-canonical")
    fleet.serve()
    fleet.expect("r-snap2", "refused", "snapshot", "the runner refuses starting a seat the snapshot reads UNKNOWN")


def test_serve_snapshot_fresh_and_dead_is_served(fleet):
    fleet.write_snapshot(5, "gamma-canonical", "dead")
    fleet.plant("r-snap3", "up", "gamma-canonical", "gamma-canonical")
    fleet.serve()
    fleet.expect("r-snap3", "done", "", "the runner serves it once the snapshot is fresh and the seat dead (control)")


def test_serve_snapshot_unknown_seat_may_still_be_stopped(fleet):
    fleet.write_snapshot(5, "gamma-canonical", "unknown", "no readable source")
    fleet.plant("r-snap4", "down", "gamma-canonical", "gamma-canonical")
    fleet.serve()
    fleet.expect("r-snap4", "done", "", "a seat the snapshot reads UNKNOWN may still be stopped (control; new in the port)")


# refresh: the snapshot that was current when refresh STOPPED the seat still lists the stopped
# process, so the relaunch must wait for one taken after the stop instead of refusing on it.
# Measured 2026-11-10 06:49: refresh stopped pid 11281, then `up` refused "the session snapshot
# shows it running" on a snapshot up to 15 s old, and the seat was left down.

def _refresh_fixture(fleet):
    fleet.live_row("rf000001", "gamma-canonical", "idle", "s"); fleet.transcript("s", "ended")
    fleet.pid_record(6101, "gamma-canonical", "600"); fleet.proc_alive(6101, 600)
    fleet.snap.write_text(json.dumps({"version": 1, "takenAt": int(time.time()), "seats": {"gamma-canonical": {
        "state": "live", "why": "listed (idle); pid 6101 (fixture)", "pids": [6101]}}}))


def test_refresh_a_pre_stop_snapshot_listing_the_stopped_pid_does_not_block_the_relaunch(fleet, slow_stop=None):
    _refresh_fixture(fleet)
    done = threading.Event()
    t = _snap_seat_after_the_stop(fleet, done, "dead")
    env = {"FLEET_REFRESH_SNAPSHOT_WAIT": str(LOADED_WAIT)}
    if slow_stop:
        env["CLAUDE_STUB_RM_DELAY"] = str(slow_stop)
    r = fleet.fc("refresh", "gamma-canonical", env=env)
    done.set()
    t.join()
    assert r.status == 0 and "started 1" in r.out and "REFUSED" not in r.out, \
        "refresh: a snapshot from before the stop that lists the stopped pid does not block the relaunch (rc=%s): %s" % (r.status, r.out)


def test_refresh_a_pre_stop_snapshot_does_not_block_the_relaunch_under_a_slow_stop(fleet):
    """The same with the stop taking 4 s. Its snapshot was once written on a fixed 3 s delay, which
    landed before the stop whenever the gate and the stop together took longer (post-apply on the
    workstation, 2026-11-23); nothing wrote again, so refresh waited out LOADED_WAIT and refused."""
    test_refresh_a_pre_stop_snapshot_listing_the_stopped_pid_does_not_block_the_relaunch(fleet, slow_stop=4)


def _snap_seat_after_the_stop(fleet, done, state):
    """Once the stub has removed gamma's row (the stop), write a fresh snapshot showing it in `state`
    every half second until `done` is set, as the snapshot timer would. A single write on a fixed delay
    raced the stop on a loaded machine (2026-11-13): written before refresh's stop, it predated it."""
    def write():
        deadline = time.time() + LOADED_WAIT
        while time.time() < deadline and not done.is_set():
            try:
                rows = json.loads(fleet.agents.read_text())
            except (OSError, ValueError):
                rows = None
            if rows is not None and not any(r.get("name") == "gamma-canonical" for r in rows):
                break
            time.sleep(0.1)
        while not done.is_set() and time.time() < deadline:
            tmp = Path(str(fleet.snap) + ".n")
            tmp.write_text(json.dumps({"version": 1, "takenAt": int(time.time()), "seats": {"gamma-canonical": {
                "state": state, "why": "fixture, after the stop", "pids": []}}}))
            tmp.replace(fleet.snap)
            time.sleep(0.5)
    t = threading.Thread(target=write)
    t.start()
    return t


def test_refresh_a_post_stop_snapshot_that_still_shows_the_seat_running_refuses(fleet, slow_stop=None):
    _refresh_fixture(fleet)
    done = threading.Event()
    t = _snap_seat_after_the_stop(fleet, done, "live")
    env = {"FLEET_REFRESH_SNAPSHOT_WAIT": str(LOADED_WAIT)}
    if slow_stop:
        env["CLAUDE_STUB_RM_DELAY"] = str(slow_stop)
    r = fleet.fc("refresh", "gamma-canonical", env=env)
    done.set()
    t.join()
    assert r.status != 0 and re.search(r"REFUSED.*snapshot shows it running", r.out, re.S) and "started 1" not in r.out, \
        "refresh: a snapshot taken AFTER the stop that still shows the seat running refuses (control) (rc=%s): %s" % (r.status, r.out)


def test_refresh_a_snapshot_over_the_cap_after_the_stop_is_never_retaken_and_refuses(fleet):
    # After the stop the snapshot is replaced by one over 16 MiB. The wait reads it as not retaken: it
    # waits the whole limit, then stops saying so, names the size, and launches nothing.
    _refresh_fixture(fleet)

    def write_over_the_cap():
        deadline = time.time() + LOADED_WAIT
        while time.time() < deadline:
            try:
                rows = json.loads(fleet.agents.read_text())
            except (OSError, ValueError):
                rows = None
            if rows is not None and not any(r.get("name") == "gamma-canonical" for r in rows):
                break
            time.sleep(0.1)
        # takenAt is after the stop, so a reader that took the file would call it retaken.
        doc = {"version": 1, "takenAt": int(time.time()) + 5, "seats": {"gamma-canonical": {"state": "live", "pids": []}}}
        doc["pad"] = "x" * (SNAPSHOT_CAP + 1 - len(json.dumps({**doc, "pad": ""}).encode()))
        tmp = Path(str(fleet.snap) + ".n")
        tmp.write_text(json.dumps(doc))
        tmp.replace(fleet.snap)
    t = threading.Thread(target=write_over_the_cap)
    t.start()
    r = fleet.fc("refresh", "gamma-canonical", env={"FLEET_REFRESH_SNAPSHOT_WAIT": "2"})
    t.join()
    assert r.status != 0 and "not retaken within 2s" in r.out and "or is not a\n  regular file of at most 16 MiB" in r.out \
        and "started 1" not in r.out and "waited" not in r.out, \
        "refresh: an over-cap snapshot after the stop is not retaken, and says so (rc=%s): %s" % (r.status, r.out)


def test_refresh_a_post_stop_snapshot_still_running_refuses_under_a_slow_stop(fleet):
    """The same control with the stop taking 4 s, as on a loaded work Mac (2026-11-13), where a
    snapshot written on a fixed 3 s delay predated the stop and the refusal never came."""
    test_refresh_a_post_stop_snapshot_that_still_shows_the_seat_running_refuses(fleet, slow_stop=4)


def test_refresh_with_no_snapshot_after_the_stop_refuses_naming_the_next_step(fleet):
    _refresh_fixture(fleet)
    r = fleet.fc("refresh", "gamma-canonical", env={"FLEET_REFRESH_SNAPSHOT_WAIT": "2"})
    assert r.status != 0 and "not retaken" in r.out and "fleet-canonicals up gamma-canonical" in r.out and "started 1" not in r.out, \
        "refresh: no snapshot after the stop within the wait refuses, naming the next step (rc=%s): %s" % (r.status, r.out)
    assert "machine-log state fleet-canonicals-snapshot.timer" in r.out and "systemctl --user" not in r.out, \
        "the refresh refusal's hint names machine-log, not systemctl --user: %s" % r.out


# refresh gates on the snapshot BEFORE it stops anything: its relaunch (`up`) refuses a stale or
# missing snapshot, so a refresh that stopped first would leave the seat down.

def _gamma_still_listed(fleet):
    return any(r.get("name") == "gamma-canonical" for r in json.loads(fleet.agents.read_text()))


def test_refresh_refuses_a_missing_snapshot_before_stopping(fleet):
    _refresh_fixture(fleet)
    fleet.no_snapshot()
    r = fleet.fc("refresh", "gamma-canonical", env={"FLEET_REFRESH_SNAPSHOT_WAIT": "2"})
    assert r.status != 0 and "no session snapshot" in r.out and _gamma_still_listed(fleet) \
        and "started 1" not in r.out, \
        "refresh: a missing snapshot refuses before the stop, leaving the seat running (rc=%s): %s" % (r.status, r.out)


def test_refresh_refuses_a_stale_snapshot_before_stopping(fleet):
    _refresh_fixture(fleet)
    fleet.write_snapshot(100, "gamma-canonical", "live", "pid 6101 (fixture)", pids=[6101])
    r = fleet.fc("refresh", "gamma-canonical", env={"FLEET_REFRESH_SNAPSHOT_WAIT": "2"})
    assert r.status != 0 and re.search(r"snapshot is 1\d\ds old", r.out) and _gamma_still_listed(fleet) \
        and "started 1" not in r.out, \
        "refresh: a stale snapshot refuses before the stop, leaving the seat running (rc=%s): %s" % (r.status, r.out)


# context use: the snapshot records each live seat's prompt size at its last main-thread reply
# (input + cache read + cache creation) against its window, and status flags 50% or more.

def _ctx_transcript(fleet, session, tokens, sidechain=None):
    """A transcript whose last main-thread reply's prompt was `tokens`, optionally followed by a
    larger subagent (sidechain) reply that must not count."""
    lines = [{"type": "user", "message": {"role": "user", "content": "go"}, "timestamp": "2026-11-10T11:00:00Z"},
             {"type": "assistant", "timestamp": "2026-11-10T11:00:05Z", "message": {
                 "role": "assistant", "stop_reason": "end_turn",
                 "usage": {"input_tokens": 1, "cache_creation_input_tokens": 100,
                           "cache_read_input_tokens": tokens - 101, "output_tokens": 50}}}]
    if sidechain:
        lines.append({"type": "assistant", "isSidechain": True, "timestamp": "2026-11-10T11:00:09Z",
                      "message": {"role": "assistant", "usage": {"input_tokens": sidechain, "output_tokens": 5}}})
    (fleet.transcripts / (session + ".jsonl")).write_text("".join(json.dumps(l) + "\n" for l in lines))


def _ctx(fleet, name, key=None):
    d = json.loads(fleet.snap.read_text())["seats"][name]["context"]
    if key is None:
        return d
    return None if d is None else d.get(key)


def _ctx_status(fleet, tokens, session="s-cx"):
    _ctx_transcript(fleet, session, tokens)
    fleet.snapshot()
    return _status_line(fleet, "alpha-canonical")[1]


def test_snapshot_context_is_the_last_main_thread_prompt(fleet):
    fleet.live_row("cx000001", "alpha-canonical", "idle", "s-cx"); fleet.roster_worker("s-cx")  # running: listed alone is not enough
    _ctx_transcript(fleet, "s-cx", 145600, sidechain=900000)
    fleet.snapshot()
    got = [_ctx(fleet, "alpha-canonical", k) for k in ("tokens", "window", "percent", "sessionId")]
    assert got == [145600, 200000, 72.8, "s-cx"], \
        "snapshot: a live seat's context is its last main-thread prompt against a 200k window; a later subagent reply is ignored: %s" % got
    assert _ctx(fleet, "beta-canonical") is None, \
        "snapshot: a dead seat has no context figure: %s" % _ctx(fleet, "beta-canonical")
    line = _status_line(fleet, "alpha-canonical")[1]
    assert "OK" in line and "context 72.8% (145k of 200k) CONTEXT-CRITICAL" in line, \
        "status: a seat at 72.8% shows its context and the CONTEXT-CRITICAL flag: %s" % line


def test_status_context_bands(fleet):
    fleet.live_row("cx000001", "alpha-canonical", "idle", "s-cx"); fleet.roster_worker("s-cx")  # running: listed alone is not enough
    line = _ctx_status(fleet, 39800)
    assert "context 19.9%" in line and "CONTEXT-" not in line, "status: 19.9%% is not flagged: %s" % line
    rc_low = fleet.fc("status").status
    line = _ctx_status(fleet, 145600)
    rc_high = fleet.fc("status").status
    assert rc_high == rc_low, "status: the flag does not change the exit code (advisory): %s flagged vs %s not" % (rc_high, rc_low)
    line = _ctx_status(fleet, 40000)
    assert re.search(r"context 20.*CONTEXT-WATCH", line) and "CONTEXT-HIGH" not in line, \
        "status: exactly 20%% is CONTEXT-WATCH (no reason to park), not HIGH: %s" % line
    # The default bands sit below compaction: the base pins a 400k auto-compact window, which compacts near
    # 367k, 36.7% of a 1M window. 20-25 watch, 25-35 high, 35+ critical.
    line = _ctx_status(fleet, 49800)
    assert re.search(r"context 24.9%.*CONTEXT-WATCH", line), "status: 24.9%% is still CONTEXT-WATCH: %s" % line
    line = _ctx_status(fleet, 50000)
    assert re.search(r"context 25.*CONTEXT-HIGH", line) and "CONTEXT-WATCH" not in line, "status: 25%% is CONTEXT-HIGH: %s" % line
    line = _ctx_status(fleet, 69800)
    assert re.search(r"context 34.9%.*CONTEXT-HIGH", line), "status: 34.9%% is still CONTEXT-HIGH: %s" % line
    line = _ctx_status(fleet, 70000)
    assert re.search(r"context 35.*CONTEXT-CRITICAL", line) and "CONTEXT-HIGH" not in line, "status: 35%% is CONTEXT-CRITICAL: %s" % line
    fleet.set_config("context-high-pct = 30")
    line = _ctx_status(fleet, 55000)
    assert re.search(r"context 27.5%.*CONTEXT-WATCH", line), "status: context-high-pct moves the band: %s" % line


def test_snapshot_records_each_seat_s_claude_version(fleet):
    fleet.pid_record(4242, "alpha-canonical", "800", version="2.1.319"); fleet.proc_alive(4242, 800)
    fleet.pid_record(4343, "beta-canonical", "900"); fleet.proc_alive(4343, 900)
    fleet.snapshot()
    d = json.loads(fleet.snap.read_text())
    got = (d.get("claudeInstalled"), d["seats"]["alpha-canonical"].get("claudeVersions"),
           d["seats"]["beta-canonical"].get("claudeVersions"), d["seats"]["gamma-canonical"].get("claudeVersions"))
    assert got == ("2.1.332", ["2.1.319"], [], []), \
        "snapshot: the installed build, each live seat's build from its pid record, none where a record has none: %s" % (got,)


def _claude_at(fleet, folder):
    """A `claude` command that is a link to the stub's copy at <folder>/9.8.7, the shape of the
    installer's layout when <folder> is `versions`; the stub answers `--version` with 2.1.332."""
    d = fleet.T / "claude-install" / folder
    d.mkdir(parents=True)
    build = d / "9.8.7"
    shutil.copy(fleet.S / "bin" / "claude-stub", build)
    link = fleet.T / ("claude-" + folder)
    link.symlink_to(build)
    return link


def test_snapshot_reads_the_installed_version_from_the_installer_layout(fleet):
    # The link resolves into a `versions` directory, to a file named by a version, so the version is
    # read from the name: 9.8.7, which the stub's own `--version` (2.1.332) would not say.
    fleet.mp.setenv("FLEET_CLAUDE_CMD", str(_claude_at(fleet, "versions")))
    assert fleet.q.installed_claude_version() == "9.8.7", "installed version: read from the installed file's name"
    assert "--version" not in fleet.log.read_text(), "installed version: reading it launches nothing"


def test_snapshot_runs_claude_when_the_layout_is_not_the_installer_s(fleet):
    # Control for the read above: the same link and name, in a directory that is not `versions`, is
    # not the installer's layout, so the answer is what `claude --version` says.
    fleet.mp.setenv("FLEET_CLAUDE_CMD", str(_claude_at(fleet, "elsewhere")))
    assert fleet.q.installed_claude_version() == "2.1.332", "installed version: another layout asks `claude --version`"


def test_hostname_is_read_only_where_the_hostname_on_path_is_the_systems(fleet):
    stub_dir = fleet.T / "hostname-bin"
    stub_dir.mkdir()
    _write_exe(stub_dir / "hostname", "#!/bin/sh\necho stub-host\n")
    fleet.mp.setenv("PATH", str(stub_dir) + os.pathsep + os.environ["PATH"])
    assert fleet.q.hostname() == "stub-host", "hostname: a `hostname` outside the system directories is run, and its answer used"
    fleet.mp.setenv("PATH", CLEAN_PATH)
    if shutil.which("hostname") and os.path.dirname(os.path.realpath(shutil.which("hostname"))) in fleet.q.SYSTEM_BIN_DIRS:
        assert fleet.q.hostname() == socket.gethostname(), "hostname: the system's own is read from the kernel (control)"


def test_status_flags_a_seat_on_another_claude_version(fleet):
    fleet.pid_record(4242, "alpha-canonical", "800", version="2.1.319"); fleet.proc_alive(4242, 800)
    fleet.snapshot()
    rc_old = fleet.fc("status").status
    line = _status_line(fleet, "alpha-canonical")[1]
    assert "claude 2.1.319 VERSION-DIFFERS (installed 2.1.332: refresh it)" in line, \
        "status: a seat on an older build than `claude --version` is flagged: %s" % line
    fleet.pid_record(4242, "alpha-canonical", "800", version="2.1.332")
    fleet.snapshot()
    rc_same = fleet.fc("status").status
    line = _status_line(fleet, "alpha-canonical")[1]
    assert "claude 2.1.332" in line and "VERSION-DIFFERS" not in line, \
        "status: a seat on the installed build shows it, unflagged (control): %s" % line
    assert rc_old == rc_same, "status: the flag is advisory and leaves the exit code alone: %s vs %s" % (rc_old, rc_same)


def test_snapshot_a_1m_model_is_measured_against_a_million_tokens(fleet):
    fleet.live_row("cx000001", "alpha-canonical", "idle", "s-cx"); fleet.roster_worker("s-cx")  # running: listed alone is not enough
    _ctx_transcript(fleet, "s-cx", 145600)
    rec = fleet.T / "rec1m.yaml"
    rec.write_text((fleet.S / "rec.yaml").read_text().replace("canonicalLaunchModel: opus\n", 'canonicalLaunchModel: "opus[1m]"\n'))
    fleet.mp.setenv("FLEET_RECORD", str(rec))
    fleet.snapshot()
    got = [_ctx(fleet, "alpha-canonical", k) for k in ("window", "percent")]
    assert got == [1000000, 14.6], "snapshot: a seat launched on a [1m] model is measured against 1,000,000 tokens: %s" % got


def _record_window(fleet, session, text):
    d = fleet.T / "xdg-state" / "claude-context-window"
    d.mkdir(parents=True, exist_ok=True)
    (d / session).write_text(text)


def test_snapshot_the_window_the_status_line_recorded_wins_over_the_model_and_the_key(fleet):
    """The status line records each session's measured window; it beats a `[1m]` suffix and the
    context-window key, and a missing or malformed file falls back exactly as before."""
    fleet.live_row("cx000001", "alpha-canonical", "idle", "s-cx"); fleet.roster_worker("s-cx")
    _ctx_transcript(fleet, "s-cx", 145600)
    # a recorded 1M window, on a seat whose model has no [1m] and whose key is the 200k default
    _record_window(fleet, "s-cx", "1000000\n")
    fleet.snapshot()
    got = [_ctx(fleet, "alpha-canonical", k) for k in ("window", "percent", "windowSource")]
    assert got == [1000000, 14.6, "measured"], "snapshot: a recorded window beats the 200k key: %s" % got
    # a recorded 500k window on a [1m] model: the measured value, not the suffix
    rec = fleet.T / "rec1m.yaml"
    rec.write_text((fleet.S / "rec.yaml").read_text().replace("canonicalLaunchModel: opus\n", 'canonicalLaunchModel: "opus[1m]"\n'))
    fleet.mp.setenv("FLEET_RECORD", str(rec))
    _record_window(fleet, "s-cx", "500000")
    fleet.snapshot()
    got = [_ctx(fleet, "alpha-canonical", k) for k in ("window", "windowSource")]
    assert got == [500000, "measured"], "snapshot: a recorded window beats a [1m] launch model: %s" % got
    # garbage falls back to the suffix, then (no suffix) to the key
    for junk in ("", "abc", "0", "-5", "1.5", "12 34", "1e6"):
        _record_window(fleet, "s-cx", junk)
        fleet.snapshot()
        got = [_ctx(fleet, "alpha-canonical", k) for k in ("window", "windowSource")]
        assert got == [1000000, "model"], "snapshot: a recorded %r falls back to the [1m] suffix: %s" % (junk, got)
    fleet.mp.setenv("FLEET_RECORD", str(fleet.S / "rec.yaml"))
    fleet.snapshot()
    got = [_ctx(fleet, "alpha-canonical", k) for k in ("window", "windowSource")]
    assert got == [200000, "config"], "snapshot: a garbage recording and no suffix falls back to the key: %s" % got
    (fleet.T / "xdg-state" / "claude-context-window" / "s-cx").unlink()
    fleet.snapshot()
    got = [_ctx(fleet, "alpha-canonical", k) for k in ("window", "windowSource")]
    assert got == [200000, "config"], "snapshot: no recording is today's behavior (control): %s" % got


def test_status_an_over_window_prompt_with_a_measured_window_does_not_say_to_set_the_key(fleet):
    fleet.live_row("cx000001", "alpha-canonical", "idle", "s-cx"); fleet.roster_worker("s-cx")
    _record_window(fleet, "s-cx", "200000")
    line = _ctx_status(fleet, 291452)
    assert "more than the 200k window" in line and "set context-window" not in line and "recorded" in line, \
        "status: a prompt over a MEASURED window does not point at the config key: %s" % line


def test_snapshot_a_prompt_larger_than_the_window_names_the_window_as_wrong(fleet):
    """A prompt larger than the assumed window proves the window value wrong, not the seat over 100%.
    Measured 2026-11-10: a seat launched as plain `opus` reached 291k tokens with no compaction, and
    status flagged it CONTEXT-HIGH at 145.7% of the 200k default."""
    fleet.live_row("cx000001", "alpha-canonical", "idle", "s-cx"); fleet.roster_worker("s-cx")  # running: listed alone is not enough
    line = _ctx_status(fleet, 291452)
    assert _ctx(fleet, "alpha-canonical", "percent") is None and _ctx(fleet, "alpha-canonical", "overWindow") is True, \
        "snapshot: a prompt larger than the window records no percent, and says so: %s" % _ctx(fleet, "alpha-canonical")
    assert "context 291k, more than the 200k window" in line and "CONTEXT-" not in line and "%" not in line, \
        "status: a prompt larger than the window names the window as wrong, never CONTEXT-HIGH: %s" % line


def test_snapshot_a_live_seat_with_no_readable_transcript_shows_a_question_mark(fleet):
    fleet.live_row("cx000001", "alpha-canonical", "idle", "s-cx"); fleet.roster_worker("s-cx")  # running: listed alone is not enough
    fleet.snapshot()
    line = _status_line(fleet, "alpha-canonical")[1]
    assert _ctx(fleet, "alpha-canonical") is None and "context ?" in line, \
        "a live seat with no readable transcript shows context ?, not a number: %s" % line


# ================================================================= hold while a human prompted
# A `down` or `refresh` is held while the target's last TYPED prompt is younger than
# HUMAN_RECENT_SECONDS: the age of that prompt stands in for "a human is attached", a signal the session
# record does not carry. Not held: a seat's request about itself, and a seat whose handoff pointer was
# recorded after that prompt (kept and narrowed by the operator, 2026-12-05). One check
# (check_human_recent) and one constant, with these tests.

def _typed(ago, text="please also check the log", **extra):
    return dict({"type": "user", "isSidechain": False, "timestamp": _iso(time.time() - ago),
                 "message": {"role": "user", "content": text}}, **extra)


def _prompted(fleet, session, entries):
    """A transcript whose last turn ended, with `entries` (oldest first) before its closing lines."""
    t = time.time()
    lines = list(entries) + [
        {"type": "assistant", "isSidechain": False, "timestamp": _iso(t - 1),
         "message": {"role": "assistant", "stop_reason": "end_turn"}},
        {"type": "system", "subtype": "turn_duration", "timestamp": _iso(t)},
        {"type": "last-prompt"}]
    (fleet.transcripts / (session + ".jsonl")).write_text("".join(json.dumps(l) + "\n" for l in lines))


def _pointer_set_at(fleet, name, epoch):
    """Re-stamp the seat's handoff pointer (same target) as recorded at `epoch`."""
    ptr = fleet.state / (name + ".handoff")
    target = next(l for l in ptr.read_text().splitlines() if l.strip() and not l.startswith("#"))
    ptr.write_text("%s\n# set-at %d\n" % (target, epoch))


def _mark_moved_off_alpha(fleet):
    """The presence mark refuses a stop of the seat the human is in before the 5-minute hold looks at it (the
    hold acts once the mark has moved to another seat or been cleared): the hold's cases clear alpha's mark."""
    _pm_record(fleet, HUB, "clear", "alpha-canonical", 0)


def _idle_alpha(fleet, entries):
    # The session starts two hours back (an untyped first entry) and its handoff pointer is stamped
    # after that start, as the handoff gate requires, and before every prompt a case writes (the oldest
    # is an hour old), so only a case about the pointer exempts the seat from the hold.
    t = time.time()
    fleet.live_row("hu000001", "alpha-canonical", "idle", "s-hu")
    _pointer_set_at(fleet, "alpha-canonical", int(t) - 3700)
    start = {"type": "assistant", "isSidechain": False, "timestamp": _iso(t - 7200),
             "message": {"role": "assistant", "stop_reason": "end_turn"}}
    _prompted(fleet, "s-hu", [start] + list(entries))


@pytest.mark.parametrize("verb", ["down", "refresh"])
def test_hold_a_stopping_verb_while_a_human_prompted_recently(fleet, verb):
    _idle_alpha(fleet, [_typed(180)])
    _mark_moved_off_alpha(fleet)
    fleet.plant("r-hu1", verb, "alpha-canonical", "director-canonical")
    fleet.serve()
    fleet.expect("r-hu1", "waiting", "human-recent", "%s waits while the last typed prompt is 3 minutes old" % verb)
    detail = fleet.result("r-hu1", "detail")
    assert "a human prompted 'alpha-canonical' 3m ago; held until the prompt is 5 minutes old" in detail, detail
    assert (fleet.qp("r-hu1", "request")).is_file() \
        and "rm hu000001" not in fleet.claude_calls(), "the request stays queued and nothing ran"
    assert not any(a.get("outcome") == "waiting" for a in fleet.audit_lines()), "waiting writes no audit line"


def test_hold_clears_when_the_prompt_is_old_enough(fleet):
    _idle_alpha(fleet, [_typed(301)])
    _mark_moved_off_alpha(fleet)
    fleet.plant("r-hu2", "down", "alpha-canonical", "director-canonical")
    fleet.serve()
    fleet.expect("r-hu2", "done", "", "a prompt 5 minutes and a second old no longer holds a down")


def test_hold_still_holds_at_four_minutes(fleet):
    _idle_alpha(fleet, [_typed(240)])
    got = fleet.q.check_human_recent({"verb": "down", "name": "alpha-canonical"}, fleet.q.Pass(fleet.q.config()), Path("x"))
    assert isinstance(got, fleet.q.Wait) and "4m ago" in got, got


def test_hold_is_not_applied_to_a_session_nobody_prompted(fleet):
    # The control: the transcript's one typed prompt is the fixture's old one.
    fleet.live_row("hu000002", "alpha-canonical", "idle", "s-hu"); fleet.transcript("s-hu", "ended")
    fleet.plant("r-hu3", "down", "alpha-canonical", "director-canonical")
    fleet.serve()
    fleet.expect("r-hu3", "done", "", "an old prompt holds nothing")


@pytest.mark.parametrize("verb", ["up", "resume", "init"])
def test_hold_applies_to_down_and_refresh_only(fleet, verb):
    _idle_alpha(fleet, [_typed(60)])
    ctx = fleet.q.Pass(fleet.q.config())
    req = {"verb": verb, "name": "alpha-canonical"}
    assert fleet.q.check_human_recent(req, ctx, Path("x")) is None, "%s is never held for a recent prompt" % verb
    held = fleet.q.check_human_recent({"verb": "down", "name": "alpha-canonical"}, ctx, Path("x"))
    assert isinstance(held, fleet.q.Wait), "control: the same transcript holds a down: %r" % held


NOT_TYPED = [
    ("a tool result", {"type": "user", "isSidechain": False, "message": {"role": "user", "content": [{"type": "tool_result", "content": "ok"}]}}),
    ("a meta entry", {"type": "user", "isSidechain": False, "isMeta": True, "message": {"role": "user", "content": "Caveat: the messages below were generated by the user"}}),
    ("a cross-session message", {"type": "user", "isSidechain": False, "message": {"role": "user", "content": '<cross-session-message from="x">hi</cross-session-message>'}}),
    ("a prefixed cross-session message", {"type": "user", "isSidechain": False, "message": {"role": "user", "content": 'Another Claude session sent a message:\n<cross-session-message from="x">hi'}}),
    ("a task notification", {"type": "user", "isSidechain": False, "message": {"role": "user", "content": [{"type": "text", "text": "<task-notification><status>completed</status></task-notification>"}]}}),
    ("a command output", {"type": "user", "isSidechain": False, "message": {"role": "user", "content": "<local-command-stdout>done</local-command-stdout>"}}),
    ("a command name", {"type": "user", "isSidechain": False, "message": {"role": "user", "content": "<command-name>/model</command-name>"}}),
    ("a subagent's prompt", {"type": "user", "isSidechain": True, "message": {"role": "user", "content": "search the repo"}}),
    ("an empty text", {"type": "user", "isSidechain": False, "message": {"role": "user", "content": "  "}}),
    ("a seat's kickoff", {"type": "user", "isSidechain": False, "message": {"role": "user", "content":
        "This session is alpha-canonical, the alpha seat, owner of a, b and c. The previous session's handoff "
        "is at /h/2026-12-06-1321-alpha-canonical-park.md: read it first and resume the work it describes. "
        "Reply with one line confirming you have resumed, then begin."}}),
    ("an interrupted turn", {"type": "user", "isSidechain": False, "message": {"role": "user", "content":
        [{"type": "text", "text": "[Request interrupted by user]"}]}}),
    ("an interrupted tool use", {"type": "user", "isSidechain": False, "message": {"role": "user", "content":
        "[Request interrupted by user for tool use]"}}),
]

# A launch text under the standing stops (test-fleet-canonicals-orders.py reads the texts the launcher itself
# composes). The mark knows it by the record of launches alone.
STOPS_HEAD = ("Standing stops. They hold for this whole session.\n=== BEGIN standing stops 0123456789abcdef "
              "(/q/director-canonical/standing-stops.md) ===\nNo push.\n=== END standing stops 0123456789abcdef "
              "===\n\n")
KICKOFF = next(e["message"]["content"] for label, e in NOT_TYPED if label == "a seat's kickoff")
LAUNCHED = STOPS_HEAD + KICKOFF


def _recorded(fleet, text, name="alpha-canonical"):
    fleet.state.mkdir(parents=True, exist_ok=True)
    path = fleet.state / (name + ".launches")
    path.write_text(hashlib.sha256(text.encode()).hexdigest() + "\n")
    return path


def test_presence_a_recorded_launch_text_is_not_typed(fleet):
    _recorded(fleet, LAUNCHED)
    assert fleet.q.typed_prompt_text(_typed(1, LAUNCHED + "\n")) == ""


@pytest.mark.parametrize("text", [
    pytest.param("why? " + LAUNCHED, id="typed-before"),
    pytest.param(LAUNCHED.replace("No push.\n", "No push.\nwhy?\n"), id="typed-inside"),
    pytest.param(LAUNCHED + "\nand then stop", id="typed-after"),
    pytest.param("[Request interrupted by user] stop that", id="typed-after-an-interruption"),
    pytest.param("[Request interrupted by user]\nwhy did it say [that]", id="typed-under-an-interruption"),
])
def test_presence_text_a_human_added_still_counts(fleet, text):
    _recorded(fleet, LAUNCHED)
    assert fleet.q.typed_prompt_text(_typed(1, text)) == text


def test_presence_a_recorded_text_that_no_launch_opens_still_counts(fleet):
    # Any seat can write the state folder: a record must not hide a short thing a person types.
    _recorded(fleet, "go on")
    assert fleet.q.typed_prompt_text(_typed(1, "go on")) == "go on"


@pytest.mark.parametrize("what", ["a-link", "a-folder"])
def test_presence_a_record_that_cannot_be_read_counts_the_text_as_typed(fleet, capsys, what):
    held = _recorded(fleet, LAUNCHED)
    held.rename(fleet.T / "elsewhere")
    if what == "a-link":
        held.symlink_to(fleet.T / "elsewhere")
    else:
        held.mkdir()
    assert fleet.q.typed_prompt_text(_typed(1, LAUNCHED)) == LAUNCHED
    assert fleet.q.typed_prompt_text(_typed(1, LAUNCHED)) == LAUNCHED
    said = [x for x in capsys.readouterr().err.split("\n") if str(held) in x]
    assert len(said) == 1, "one line says so, once: %s" % said


@pytest.mark.parametrize("label,entry", NOT_TYPED, ids=[l for l, _ in NOT_TYPED])
def test_hold_ignores_what_a_human_did_not_type(fleet, label, entry):
    # An old typed prompt, then a RECENT entry of the kind under test: only a typed prompt may hold.
    recent = dict(entry, timestamp=_iso(time.time() - 60))
    _idle_alpha(fleet, [_typed(3600), recent])
    ctx = fleet.q.Pass(fleet.q.config())
    got = fleet.q.check_human_recent({"verb": "down", "name": "alpha-canonical"}, ctx, Path("x"))
    assert got is None, "%s is not a typed prompt and must not hold a down: %r" % (label, got)


def test_hold_counts_a_typed_prompt_written_as_text_blocks(fleet):
    blocks = [{"type": "text", "text": "look at this"}, {"type": "image"}]
    _idle_alpha(fleet, [_typed(120, blocks)])
    got = fleet.q.check_human_recent({"verb": "refresh", "name": "alpha-canonical"}, fleet.q.Pass(fleet.q.config()), Path("x"))
    assert isinstance(got, fleet.q.Wait) and "2m ago" in got, "a prompt of text blocks counts: %r" % got


def test_hold_reads_the_newest_typed_prompt_not_the_oldest(fleet):
    _idle_alpha(fleet, [_typed(3600), _typed(240)])
    got = fleet.q.check_human_recent({"verb": "down", "name": "alpha-canonical"}, fleet.q.Pass(fleet.q.config()), Path("x"))
    assert isinstance(got, fleet.q.Wait) and "4m ago" in got, got


def test_hold_does_not_hold_when_the_transcript_cannot_be_read(fleet):
    fleet.live_row("hu000003", "alpha-canonical", "idle", "s-missing")    # no transcript file
    ctx = fleet.q.Pass(fleet.q.config())
    assert fleet.q.check_human_recent({"verb": "down", "name": "alpha-canonical"}, ctx, Path("x")) is None, \
        "no transcript: the hold does not apply (the working check refuses a stop it cannot read)"
    ctx2 = fleet.q.Pass(fleet.q.config())
    assert fleet.q.check_human_recent({"verb": "down", "name": "gamma-canonical"}, ctx2, Path("x")) is None, \
        "no listed session: the hold does not apply"


@pytest.mark.parametrize("verb", ["down", "refresh"])
def test_hold_never_holds_a_seats_own_request(fleet, verb):
    # The hold keeps another seat from stopping a session a human is using. A seat that asks to stop
    # itself has decided, usually because the human just told it to park: holding that request would
    # delay the refresh the human asked for, or (a prompt under five minutes old) let it go stale.
    _idle_alpha(fleet, [_typed(60)])
    ctx = fleet.q.Pass(fleet.q.config())
    own = fleet.q.check_human_recent({"verb": verb, "name": "alpha-canonical", "requester": "alpha-canonical"}, ctx, Path("x"))
    assert own is None, "a seat's own %s is not held for a recent prompt: %r" % (verb, own)
    other = fleet.q.check_human_recent({"verb": verb, "name": "alpha-canonical", "requester": "director-canonical"}, ctx, Path("x"))
    assert isinstance(other, fleet.q.Wait), "control: another seat's %s is held: %r" % (verb, other)


@pytest.mark.parametrize("verb", ["down", "refresh"])
def test_hold_never_holds_a_seat_that_recorded_its_handoff_after_the_prompt(fleet, verb):
    # 2026-12-05 17:14: `follow` on a seat that parked on its human's word was held 15 minutes, though
    # the seat had recorded its handoff after that word. A pointer stamped after the last typed prompt
    # means the seat decided on what the human last said; the stop carries that out.
    _idle_alpha(fleet, [_typed(120)])
    ctx = fleet.q.Pass(fleet.q.config())
    req = {"verb": verb, "name": "alpha-canonical", "requester": "director-canonical"}
    _pointer_set_at(fleet, "alpha-canonical", int(time.time()) - 60)
    assert fleet.q.check_human_recent(req, ctx, Path("x")) is None, \
        "a handoff recorded after the last typed prompt: %s is not held" % verb
    _pointer_set_at(fleet, "alpha-canonical", int(time.time()) - 180)
    held = fleet.q.check_human_recent(req, ctx, Path("x"))
    assert isinstance(held, fleet.q.Wait), "control: a handoff recorded before the prompt holds the %s: %r" % (verb, held)


def test_hold_holds_when_the_handoff_was_recorded_in_the_prompts_second(fleet):
    # "Newer than" is strict: a pointer stamped in the prompt's own second does not show the seat
    # decided after it.
    _idle_alpha(fleet, [_typed(120)])
    at = fleet.q.last_typed_prompt_at("s-hu")
    req = {"verb": "down", "name": "alpha-canonical", "requester": "director-canonical"}
    _pointer_set_at(fleet, "alpha-canonical", at)
    held = fleet.q.check_human_recent(req, fleet.q.Pass(fleet.q.config()), Path("x"))
    assert isinstance(held, fleet.q.Wait), "a pointer in the prompt's second holds: %r" % held
    _pointer_set_at(fleet, "alpha-canonical", at + 1)
    assert fleet.q.check_human_recent(req, fleet.q.Pass(fleet.q.config()), Path("x")) is None, \
        "control: a second later it does not"


def test_hold_holds_when_the_handoff_pointer_cannot_be_read(fleet):
    _idle_alpha(fleet, [_typed(120)])
    req = {"verb": "down", "name": "alpha-canonical", "requester": "director-canonical"}
    ptr = fleet.state / "alpha-canonical.handoff"
    target = ptr.read_text().splitlines()[0]
    for label, text in (("no pointer", None), ("no set-at stamp", target + "\n"),
                        ("a stamp that is not a number", target + "\n# set-at soon\n")):
        if text is None:
            ptr.unlink()
        else:
            ptr.write_text(text)
        got = fleet.q.check_human_recent(req, fleet.q.Pass(fleet.q.config()), Path("x"))
        assert isinstance(got, fleet.q.Wait), "%s: the hold stays: %r" % (label, got)


def test_serve_follows_a_park_recorded_after_the_prompt(fleet):
    # Through the runner: the same down a director queues after the seat parked is served at once.
    _idle_alpha(fleet, [_typed(120)])
    _mark_moved_off_alpha(fleet)
    _pointer_set_at(fleet, "alpha-canonical", int(time.time()) - 60)
    fleet.plant("r-hu4", "down", "alpha-canonical", "director-canonical")
    fleet.serve()
    fleet.expect("r-hu4", "done", "", "a down of a seat that parked after its human's last prompt is served")


def _aged(fleet, rid, age, check):
    """A request `age` seconds old whose last pass left it waiting on `check`."""
    (fleet.qp(rid, "result", HUB)).write_text(json.dumps(
        {"id": rid, "outcome": "waiting", "check": check, "detail": "x", "since": int(time.time()) - age}))
    return {"id": rid, "time": int(time.time()) - age, "verb": "down", "name": "alpha-canonical", "requester": HUB}


def test_a_request_held_for_a_human_prompt_lives_until_the_hold_can_end(fleet):
    # The waiting result promises "held until the prompt is 5 minutes old"; a request can wait on other
    # checks first, so its age at the hold's end can pass request-max-age (600 s). While the hold is
    # what it waits on, it is stale only past request-max-age plus the hold's length.
    ctx = fleet.q.Pass(fleet.q.config())
    assert fleet.q.check_age(_aged(fleet, "r-ag1", 660, "human-recent"), ctx, fleet.qp("r-ag1", "request")) is None, \
        "a request held 11 minutes for a human prompt is not stale"
    late = fleet.q.check_age(_aged(fleet, "r-ag2", 600 + 300 + 5, "human-recent"), ctx, fleet.qp("r-ag2", "request"))
    assert late and late.startswith("stale"), "past request-max-age plus the hold it is stale: %r" % late
    busy = fleet.q.check_age(_aged(fleet, "r-ag3", 660, "working"), ctx, fleet.qp("r-ag3", "request"))
    assert busy and busy.startswith("stale"), "control: a request waiting on a working seat is stale at 600 s: %r" % busy


def test_hold_constant_is_five_minutes(fleet):
    assert fleet.q.HUMAN_RECENT_SECONDS == 300


def test_help_and_header_say_the_hold_is_a_stand_in(fleet):
    h = " ".join(fleet.fc("help").out.split())
    assert "stand-in" in h and "last typed prompt" in h and "within the last 5 minutes" in h \
        and "recorded its handoff after that prompt" in h, "help names the hold, its length, its exemption and what it stands in for"


# ================================================================= a message carried to the resumed session

def test_message_is_stored_in_the_request_and_echoed(fleet):
    r = fleet.request("refresh", "alpha-canonical", "--reason", "picking up", "--message", "read the new plan first",
                      "--as", "director-canonical")
    assert r.status == 0 and "read the new plan first" in r.out, r
    doc = json.loads(fleet.queued()[0].read_text())
    assert doc["message"] == "read the new plan first", doc


def test_a_request_without_a_message_has_no_message_key(fleet):
    fleet.request("refresh", "alpha-canonical", "--reason", "picking up", "--as", "director-canonical")
    assert "message" not in json.loads(fleet.queued()[0].read_text())


def test_message_of_exactly_6000_characters_is_accepted_and_one_more_refused(fleet):
    ok = fleet.request("refresh", "alpha-canonical", "--reason", "r", "--message", "x" * 6000, "--as", "director-canonical")
    assert ok.status == 0, ok
    for p in fleet.queued():
        p.unlink()
    r = fleet.request("refresh", "alpha-canonical", "--reason", "r", "--message", "x" * 6001, "--as", "director-canonical")
    assert r.status == 2 and "6000" in r.out and "usage:" in r.out and not fleet.queued(), \
        "a longer message is refused with exit 2 and a usage line, never truncated: %s" % r


@pytest.mark.parametrize("verb", ["down", "init"])
def test_message_is_refused_on_a_verb_that_cannot_carry_it(fleet, verb):
    r = fleet.request(verb, "alpha-canonical", "--reason", "r", "--message", "hello", "--as", "director-canonical")
    assert r.status == 2 and "--message" in r.out and "carried only by up, refresh, resume" in r.out and not fleet.queued(), (verb, r)


def test_message_needs_a_value(fleet):
    r = fleet.request("refresh", "alpha-canonical", "--reason", "r", "--message", "  ", "--as", "director-canonical")
    assert r.status == 2 and not fleet.queued(), r


def _refresh_with(fleet, message, rid="r-m1", requester="director-canonical", name="beta-canonical", **extra):
    fleet.live_row("mm000001", name, "done", "s-mm"); fleet.transcript("s-mm", "ended")
    doc = {"id": rid, "time": int(time.time()), "verb": "refresh", "name": name, "reason": "test", "requester": requester}
    if message is not None:
        doc["message"] = message
    doc.update(extra)
    fleet.qp(rid, "request", requester).write_text(json.dumps(doc))


def test_message_reaches_the_prompt_of_the_refreshed_session(fleet):
    _refresh_with(fleet, "read the new plan first\nthen proceed")
    fleet.serve()
    fleet.expect("r-m1", "done", "", "a refresh carrying a message is served")
    calls = fleet.claude_calls()
    assert "Order from director-canonical:\nread the new plan first\nthen proceed" in calls, calls
    assert "resume the work it describes." in calls and calls.index("Order from") < calls.index("resume the work"), \
        "the order stands above the handoff sentence, delimited: %s" % calls


def test_a_message_is_accepted_on_a_resume_and_reaches_the_woken_session_prompt(fleet):
    # `--message` on a resume: queued, carried in the request, and appended to the wake's prompt the way a
    # refresh's reaches its kickoff prompt (from the runner only).
    fleet.stopped_row("mr000001", "beta-canonical"); fleet.transcript("mr000001", "ended")
    r = fleet.request("resume", "beta-canonical", "--reason", "back to work", "--message", "read the new plan first\nthen proceed",
                      "--as", "director-canonical")
    assert r.status == 0 and len(fleet.queued()) == 1, r
    assert json.loads(fleet.queued()[0].read_text())["message"] == "read the new plan first\nthen proceed"
    fleet.serve()
    rid = fleet.queued() == [] and next(iter(sorted(fleet.Q.glob("*/*.result.json")))).name[:-len(".result.json")]
    assert fleet.result(rid, "outcome") == "done", fleet.result_doc(rid)
    assert fleet.claude_calls().strip() == "--bg --resume mr000001 %s\n\nMessage from director-canonical:\nread the new plan first\nthen proceed" % RESUME_PROMPT, \
        "the message follows the wake's prompt, delimited: %s" % fleet.claude_calls()


def test_message_is_in_the_result_and_the_audit_line(fleet):
    _refresh_with(fleet, "mind the gate")
    fleet.serve()
    assert fleet.result("r-m1", "message") == "mind the gate", fleet.result_doc("r-m1")
    assert audit_for(fleet, "r-m1")[0].get("message") == "mind the gate", fleet.audit_lines()


def test_a_refresh_without_a_message_adds_nothing_to_the_prompt(fleet):
    _refresh_with(fleet, None)
    fleet.serve()
    fleet.expect("r-m1", "done", "", "control: a refresh with no message is served")
    assert "Message from" not in fleet.claude_calls(), fleet.claude_calls()
    assert "message" not in fleet.result_doc("r-m1") and "message" not in audit_for(fleet, "r-m1")[0]


@pytest.mark.parametrize("planted,why", [
    ({"verb": "down"}, "a message on a down"),
    ({"verb": "init"}, "a message on an init"),
    ({"message": "x" * 6001}, "a message over the cap"),
    ({"message": 7}, "a message that is not a string"),
    ({"message": "  "}, "an empty message"),
])
def test_the_runner_refuses_a_malformed_message(fleet, planted, why):
    _refresh_with(fleet, "fine")
    doc = json.loads((fleet.qp("r-m1", "request")).read_text())
    doc.update(planted)
    (fleet.qp("r-m1", "request")).write_text(json.dumps(doc))
    fleet.serve()
    fleet.expect("r-m1", "refused", "shape", why + " is refused by the shape check")


def test_a_message_in_the_environment_of_a_hand_typed_verb_is_ignored(fleet):
    # Only the runner (FLEET_VERB_FROM_RUNNER) may carry a message into a launch: a variable a person's
    # shell happens to hold must not reach a session's prompt.
    r = fleet.fc("up", "gamma-canonical", "--dry-run", env={"FLEET_VERB_MESSAGE": "sneak", "FLEET_VERB_MESSAGE_FROM": "x"})
    fleet.fc("up", "gamma-canonical", env={"FLEET_VERB_MESSAGE": "sneak", "FLEET_VERB_MESSAGE_FROM": "x"})
    assert "sneak" not in fleet.claude_calls() and "sneak" not in r.out, fleet.claude_calls()


def test_help_names_the_message_option(fleet):
    h = fleet.fc("help").out
    assert "--message" in h and "6000" in h, "help names the option and its cap"


# ================================================================= ad hoc sessions
# `request adhoc --dir D --model M --prompt-file F` starts an undeclared background session through the
# queue. It is a launch the fleet record does not describe, so every bound the record gave a seat is a
# check here instead: who may ask (request-any only), where it runs (a folder under the fleet root, after
# every link and `..` is resolved), on what (a tier the fleet accepts, never a default), with how much
# prompt, under what name (reserved, generated, never a declared canonical's), how many at once, and how
# it is stopped (`down`, which must find it although the record does not name it).

ADHOC_TASK = "Survey this checkout's tests.\nReport which ones are slow.\n"


def _adhoc_root(fleet):
    """This case's own fleet root (FLEET_ROOT) with one project folder in it, so a case can plant links
    and escapes beside it without touching the shared world. Returns (root, the project folder)."""
    # Resolved, because the runner refuses a stored folder that is not: on macOS the temporary
    # directory is under /var, a link to /private/var, and an unresolved plant reads as a repointed one.
    root = Path(os.path.realpath(fleet.T)) / "fleet-root"
    (root / "proj").mkdir(parents=True)
    fleet.mp.setenv("FLEET_ROOT", str(root))
    return root, root / "proj"


def _prompt_file(fleet, text=ADHOC_TASK, name="task.txt"):
    p = fleet.T / name
    p.write_text(text)
    return p


def _adhoc(fleet, *extra, d=None, model="sonnet", prompt=None, requester=HUB):
    """`request adhoc` in-process, with every required option unless a case drops or replaces one
    (pass None as a value to drop that option)."""
    argv = ["adhoc", "--reason", "a one-off survey", "--as", requester]
    if d is not None:
        argv += ["--dir", str(d)]
    if model is not None:
        argv += ["--model", model]
    argv += ["--prompt-file", str(prompt if prompt is not None else _prompt_file(fleet))]
    return fleet.request(*argv, *extra)


def _queued_adhoc(fleet):
    docs = [json.loads(p.read_text()) for p in fleet.queued()]
    return [d for d in docs if d.get("verb") == "adhoc"]


def _plant_adhoc(fleet, rid, d, model="sonnet", prompt=ADHOC_TASK, requester=HUB, name=None, folder=None):
    """An ad hoc request written straight into a folder, past every check `request` makes."""
    name = name or "adhoc-%s-%s-%s" % (requester, time.strftime("%Y%m%dT%H%M%S", time.gmtime()), os.urandom(2).hex())
    fleet.qp(rid, "request", folder or requester).write_text(json.dumps(
        {"id": rid, "time": int(time.time()), "verb": "adhoc", "name": name, "reason": "test",
         "requester": requester, "dir": str(d), "model": model, "prompt": prompt}))
    return name


def _adhoc_live_row(fleet, rid, name, session):
    """A listing row for a launched ad hoc session, idle with its last turn ended (a stub launch adds
    none, as a real `claude --bg` would)."""
    rows = fleet._rows()
    rows.append({"id": rid, "name": name, "state": "idle", "sessionId": session, "cwd": str(fleet.T),
                 "kind": "background", "startedAt": 1000, "live": True})
    fleet.agents.write_text(json.dumps(rows))
    fleet.transcript(session, "ended")


def _last_launch_argv(fleet):
    raw = Path(str(fleet.log) + ".argv").read_bytes()
    return [a.decode() for a in raw.split(b"\0")[:-1]]


def test_adhoc_request_is_refused_without_request_any(fleet):
    _root, proj = _adhoc_root(fleet)
    r = _adhoc(fleet, d=proj, requester="alpha-canonical")
    assert r.status == 1 and "request-any" in r.out and not fleet.queued(), \
        "a requester not in request-any cannot request an ad hoc session: %s" % r
    ok = _adhoc(fleet, d=proj)
    assert ok.status == 0 and len(_queued_adhoc(fleet)) == 1, "(control) the hub's request is queued: %s" % ok


def test_adhoc_serve_refuses_a_planted_request_from_outside_request_any(fleet):
    _root, proj = _adhoc_root(fleet)
    _plant_adhoc(fleet, "r-ah-peer", proj, requester="alpha-canonical")
    _plant_adhoc(fleet, "r-ah-hub", proj)
    fleet.serve()
    fleet.expect("r-ah-peer", "refused", "requester", "a planted ad hoc request from outside request-any is refused")
    fleet.expect("r-ah-hub", "done", "", "control: the hub's planted request is served")
    assert fleet.claude_calls().count("-n adhoc-") == 1, "only the hub's was launched: %s" % fleet.claude_calls()


def _escapes(fleet, root, proj):
    """Each way a --dir can name a folder outside the root, made on disk: (label, path)."""
    outside = fleet.T / "outside"
    outside.mkdir()
    (root / "link-out").symlink_to(outside)
    return [("outside", outside),
            ("dotdot", proj / ".." / ".." / "outside"),
            ("symlink", root / "link-out"),
            ("the root itself", proj / ".."),
            ("missing", root / "nosuch")]


@pytest.mark.parametrize("which", ["outside", "dotdot", "symlink", "the root itself", "missing"])
def test_adhoc_request_refuses_a_dir_outside_the_fleet_root(fleet, which):
    root, proj = _adhoc_root(fleet)
    d = dict(_escapes(fleet, root, proj))[which]
    r = _adhoc(fleet, d=d)
    assert r.status == 1 and "--dir" in r.out and not fleet.queued(), \
        "a --dir that is %s is refused at request: %s" % (which, r)


def test_adhoc_request_stores_the_resolved_dir(fleet):
    root, proj = _adhoc_root(fleet)
    (root / "link-in").symlink_to(proj)
    r = _adhoc(fleet, d=root / "link-in")
    assert r.status == 0, r
    assert _queued_adhoc(fleet)[0]["dir"] == os.path.realpath(proj), \
        "a link that stays inside the root is stored resolved, so the runner launches where it checked"


@pytest.mark.parametrize("which", ["outside", "dotdot", "symlink", "the root itself", "missing"])
def test_adhoc_serve_refuses_a_planted_dir_outside_the_fleet_root(fleet, which):
    root, proj = _adhoc_root(fleet)
    d = dict(_escapes(fleet, root, proj))[which]
    if which not in ("dotdot", "symlink"):
        # Resolved, so each case meets its own condition rather than the one for an unresolved path.
        d = os.path.realpath(d)
    _plant_adhoc(fleet, "r-ah-esc", d)
    fleet.serve()
    fleet.expect("r-ah-esc", "refused", "adhoc", "a planted --dir that is %s is refused by the runner" % which)
    assert "-n adhoc-" not in fleet.claude_calls(), "nothing was launched: %s" % fleet.claude_calls()


def test_adhoc_serve_refuses_a_planted_dir_with_a_link_inside_the_root(fleet):
    # The request stores a resolved path; one that still holds a link was not written by `request`, and the
    # link could be repointed between the check and the launch, so it is refused even where it lands inside.
    root, proj = _adhoc_root(fleet)
    (root / "link-in").symlink_to(proj)
    _plant_adhoc(fleet, "r-ah-lnk", root / "link-in")
    _plant_adhoc(fleet, "r-ah-real", proj)
    fleet.serve()
    fleet.expect("r-ah-lnk", "refused", "adhoc", "a planted dir that is not a resolved path is refused")
    fleet.expect("r-ah-real", "done", "", "control: the resolved path is served")


@pytest.mark.parametrize("model", [None, "", "gpt-5", "fable", "claude-fable-5-2", "OPUS"])
def test_adhoc_request_refuses_a_missing_or_unknown_model(fleet, model):
    _root, proj = _adhoc_root(fleet)
    r = _adhoc(fleet, d=proj, model=model)
    assert r.status != 0 and "--model" in r.out and not fleet.queued(), \
        "an ad hoc request with model %r is refused, with no default: %s" % (model, r)


@pytest.mark.parametrize("model", ["haiku", "sonnet", "opus"])
def test_adhoc_request_accepts_each_tier(fleet, model):
    _root, proj = _adhoc_root(fleet)
    r = _adhoc(fleet, d=proj, model=model)
    assert r.status == 0 and _queued_adhoc(fleet)[0]["model"] == model, "(control) tier %s is accepted: %s" % (model, r)


def test_adhoc_tiers_are_the_dispatch_hooks(fleet):
    # Not a list of its own: the tiers the subagent dispatch hook names when it refuses a dispatch.
    hook = (BIN / "executable_claude-dispatch-hook").read_text()
    assert "haiku, sonnet or opus" in hook, "the dispatch hook still names its tiers so"
    assert tuple(fleet.q.ADHOC_TIERS) == ("haiku", "sonnet", "opus"), fleet.q.ADHOC_TIERS


@pytest.mark.parametrize("model", ["gpt-5", "fable", ""])
def test_adhoc_serve_refuses_a_planted_unknown_model(fleet, model):
    _root, proj = _adhoc_root(fleet)
    _plant_adhoc(fleet, "r-ah-mod", proj, model=model)
    fleet.serve()
    check = "shape" if model == "" else "adhoc"
    fleet.expect("r-ah-mod", "refused", check, "a planted model %r is refused" % model)


def test_adhoc_prompt_is_bounded_and_never_cut(fleet):
    _root, proj = _adhoc_root(fleet)
    cap = fleet.q.ADHOC_PROMPT_MAX
    ok = _adhoc(fleet, d=proj, prompt=_prompt_file(fleet, "x" * cap, "max.txt"))
    assert ok.status == 0 and len(_queued_adhoc(fleet)[0]["prompt"]) == cap, "a prompt of exactly the cap is carried whole"
    for p in fleet.queued():
        p.unlink()
    r = _adhoc(fleet, d=proj, prompt=_prompt_file(fleet, "x" * (cap + 1), "over.txt"))
    assert r.status != 0 and str(cap) in r.out and not fleet.queued(), "one character more is refused: %s" % r
    for text, label in (("  \n", "a blank prompt"),):
        r = _adhoc(fleet, d=proj, prompt=_prompt_file(fleet, text, "blank.txt"))
        assert r.status != 0 and not fleet.queued(), "%s is refused: %s" % (label, r)
    r = _adhoc(fleet, d=proj, prompt=fleet.T / "nosuch.txt")
    assert r.status != 0 and not fleet.queued(), "a prompt file that cannot be read is refused: %s" % r


def test_adhoc_serve_refuses_a_planted_prompt_over_the_cap(fleet):
    _root, proj = _adhoc_root(fleet)
    _plant_adhoc(fleet, "r-ah-big", proj, prompt="x" * (fleet.q.ADHOC_PROMPT_MAX + 1))
    fleet.serve()
    fleet.expect("r-ah-big", "refused", "shape", "a planted prompt over the cap is refused by the shape check")


def test_adhoc_prompt_is_read_at_request_time(fleet):
    _root, proj = _adhoc_root(fleet)
    f = _prompt_file(fleet)
    assert _adhoc(fleet, d=proj, prompt=f).status == 0
    f.write_text("something else entirely\n")
    fleet.serve()
    assert "something else entirely" not in "\n".join(_last_launch_argv(fleet)), \
        "the launch carries the prompt as it was at request time, not the file as it is now"
    assert "Report which ones are slow." in _last_launch_argv(fleet)[-1]


def test_adhoc_valid_request_is_queued_served_audited_and_stopped_with_down(fleet):
    import hashlib
    _root, proj = _adhoc_root(fleet)
    r = _adhoc(fleet, d=proj, model="sonnet")
    assert r.status == 0, r
    [doc] = _queued_adhoc(fleet)
    name, rid = doc["name"], doc["id"]
    assert re.fullmatch(r"adhoc-director-canonical-\d{8}T\d{6}-[0-9a-f]{4}", name), \
        "the session gets a generated name under the reserved prefix, naming its requester: %s" % name
    assert doc["prompt"] == ADHOC_TASK.strip() and doc["dir"] == os.path.realpath(proj), doc
    fleet.serve()
    fleet.expect(rid, "done", "", "a valid ad hoc request is served")
    argv = _last_launch_argv(fleet)
    assert argv[:3] == ["--bg", "-n", name] and argv[argv.index("--model") + 1] == "sonnet", argv
    assert Path(str(fleet.log) + ".cwd").read_text().splitlines()[-1] == os.path.realpath(proj), \
        "it is launched in the requested folder"
    assert argv[-1].endswith(ADHOC_TASK.strip()) and name in argv[-1] and HUB in argv[-1], \
        "the prompt is the task, after a line naming the session and its requester: %r" % argv[-1]
    settings = json.loads(argv[argv.index("--settings") + 1])
    assert "Edit(/%s/**)" % str(fleet.Q) in settings["permissions"]["deny"], \
        "the session's file tools are denied the whole request queue: %s" % settings
    assert not (fleet.Q / name).exists(), "an ad hoc session gets no request folder of its own"
    sha = hashlib.sha256(ADHOC_TASK.strip().encode()).hexdigest()
    [line] = audit_for(fleet, rid)
    assert [line.get(k) for k in ("verb", "name", "requester", "outcome", "dir", "model", "prompt_sha256", "prompt_chars")] \
        == ["adhoc", name, HUB, "done", os.path.realpath(proj), "sonnet", sha, len(ADHOC_TASK.strip())], line
    assert "prompt" not in line, "the audit carries the prompt's hash and size, not its text: %s" % line
    # status sees it, though the record does not name it
    _adhoc_live_row(fleet, "ah000001", name, "s-ah1")
    st = fleet.fc("status")
    assert re.search(r"^%s\s+ADHOC" % re.escape(name), st.out, re.M), "status lists the live ad hoc session: %s" % st.out
    # and `down` stops it, through the queue
    d = fleet.request("down", name, "--reason", "done with it", "--as", HUB)
    assert d.status == 0, "a down of a recorded ad hoc session is queued: %s" % d
    fleet.serve()
    [dn] = [p for p in fleet.Q.glob("%s/*.result.json" % HUB) if json.loads(p.read_text()).get("verb") == "down"]
    res = json.loads(dn.read_text())
    assert res["outcome"] == "done", "the down is served: %s" % res
    assert "rm ah000001" in fleet.claude_calls(), "the session was stopped: %s" % fleet.claude_calls()
    assert not (fleet.state / (name + ".tmproot")).exists(), "its scratch-root record is cleared once it is gone"


def test_adhoc_down_of_an_unrecorded_adhoc_name_is_refused(fleet):
    # The name alone proves nothing: anyone can start a session called adhoc-*. Only one the audit records
    # the queue launching is stopped without a handoff gate.
    name = "adhoc-director-canonical-20261211T000000-beef"
    _adhoc_live_row(fleet, "ah000002", name, "s-ah2")
    r = fleet.request("down", name, "--reason", "x", "--as", HUB)
    assert r.status == 1 and not fleet.queued(), "request refuses a down of an unrecorded ad hoc name: %s" % r
    fleet.plant("r-ah-un", "down", name, HUB)
    fleet.serve()
    fleet.expect("r-ah-un", "refused", "declared", "the runner refuses a planted down of an unrecorded ad hoc name")
    t = fleet.fc("down", name)
    assert t.status != 0 and "rm ah000002" not in fleet.claude_calls(), \
        "from a terminal, the handoff gate still applies to an unrecorded one: %s" % t
    fleet.add_audit(at=int(time.time()) - 60, id="r-old", verb="adhoc", name=name, requester=HUB, outcome="done", check=None)
    t = fleet.fc("down", name)
    assert t.status == 0 and "rm ah000002" in fleet.claude_calls(), \
        "(control) once the audit records it, down stops it with no handoff: %s" % t


def test_adhoc_down_from_a_seat_is_refused(fleet):
    name = "adhoc-director-canonical-20261211T000000-cafe"
    fleet.add_audit(at=int(time.time()) - 60, id="r-old", verb="adhoc", name=name, requester=HUB, outcome="done", check=None)
    _adhoc_live_row(fleet, "ah000003", name, "s-ah3")
    fleet.plant("r-ah-seat", "down", name, "alpha-canonical")
    fleet.plant("r-ah-self", "down", name, name)
    fleet.serve()
    fleet.expect("r-ah-seat", "refused", "requester", "a seat outside request-any cannot stop an ad hoc session")
    fleet.expect("r-ah-self", "refused", "requester", "nor can a request claiming to be from the session itself")


@pytest.mark.parametrize("verb", ["up", "refresh", "resume", "init"])
def test_adhoc_name_takes_no_verb_but_down(fleet, verb):
    name = "adhoc-director-canonical-20261211T000000-f00d"
    fleet.add_audit(at=int(time.time()) - 60, id="r-old", verb="adhoc", name=name, requester=HUB, outcome="done", check=None)
    fleet.plant("r-ah-v", verb, name, HUB)
    fleet.serve()
    fleet.expect("r-ah-v", "refused", "declared", "a %s of an ad hoc session is refused" % verb)


def test_adhoc_name_is_reserved_and_names_its_requester(fleet):
    _root, proj = _adhoc_root(fleet)
    _plant_adhoc(fleet, "r-ah-decl", proj, name="alpha-canonical")
    _plant_adhoc(fleet, "r-ah-other", proj, name="adhoc-alpha-canonical-20261211T000000-0a1b")
    _plant_adhoc(fleet, "r-ah-shape", proj, name="adhoc-director-canonical-x")
    fleet.serve()
    fleet.expect("r-ah-decl", "refused", "declared", "an ad hoc launch under a declared canonical's name is refused")
    fleet.expect("r-ah-other", "refused", "declared", "an ad hoc name naming another requester is refused")
    fleet.expect("r-ah-shape", "refused", "declared", "an ad hoc name not of the generated shape is refused")
    assert "--bg" not in fleet.claude_calls(), fleet.claude_calls()


def test_adhoc_cap_refuses_the_next_one(fleet):
    _root, proj = _adhoc_root(fleet)
    fleet.set_config("request-adhoc-max = 1")
    _adhoc_live_row(fleet, "ah000004", "adhoc-director-canonical-20261211T000000-0001", "s-ah4")
    _plant_adhoc(fleet, "r-ah-cap", proj)
    fleet.serve()
    fleet.expect("r-ah-cap", "refused", "adhoc-cap", "a live ad hoc session at a cap of 1 refuses the next")
    fleet.set_config("request-adhoc-max = 2")
    _plant_adhoc(fleet, "r-ah-cap2", proj)
    fleet.serve()
    fleet.expect("r-ah-cap2", "done", "", "control: under the cap it is served")


def test_adhoc_cap_counts_launches_earlier_in_the_same_pass(fleet):
    # A launched session may not be listed yet when the next request is checked; the pass counts its own.
    _root, proj = _adhoc_root(fleet)
    fleet.set_config("request-adhoc-max = 1")
    _plant_adhoc(fleet, "r-ah-p1", proj, name="adhoc-director-canonical-20261211T000000-0aa1")
    _plant_adhoc(fleet, "r-ah-p2", proj, name="adhoc-director-canonical-20261211T000000-0aa2")
    fleet.serve()
    fleet.expect("r-ah-p1", "done", "", "the first is served")
    fleet.expect("r-ah-p2", "refused", "adhoc-cap", "the second, in the same pass, is at the cap")


def test_adhoc_cap_default_and_off(fleet):
    _root, proj = _adhoc_root(fleet)
    assert fleet.q.DEFAULTS["request-adhoc-max"] == "3", "the default cap is 3"
    for i in range(3):
        _adhoc_live_row(fleet, "ah00001%d" % i, "adhoc-director-canonical-20261211T000000-000%d" % i, "s-ah1%d" % i)
    _plant_adhoc(fleet, "r-ah-d", proj)
    fleet.serve()
    fleet.expect("r-ah-d", "refused", "adhoc-cap", "three live ad hoc sessions are at the default cap")
    fleet.set_config("request-adhoc-max = none")
    _plant_adhoc(fleet, "r-ah-n", proj)
    fleet.serve()
    fleet.expect("r-ah-n", "done", "", "request-adhoc-max = none sets no cap")
    fleet.set_config("request-adhoc-max = 0")
    _plant_adhoc(fleet, "r-ah-z", proj)
    fleet.serve()
    fleet.expect("r-ah-z", "refused", "adhoc-cap", "request-adhoc-max = 0 refuses every one")


def test_adhoc_kickoff_is_not_a_typed_prompt(fleet):
    # The kickoff the launch composes is not a human typing, so it must not hold a `down` for five minutes.
    _root, proj = _adhoc_root(fleet)
    _plant_adhoc(fleet, "r-ah-k", proj)
    fleet.serve()
    for record in fleet.state.glob("*.launches"):
        record.unlink()      # so that the fixed opening alone is read
    kickoff = _last_launch_argv(fleet)[-1]
    e = {"type": "user", "isSidechain": False, "timestamp": _iso(time.time()), "message": {"role": "user", "content": kickoff}}
    assert fleet.q.typed_prompt_text(e) == "", "the ad hoc kickoff is not counted as typed: %r" % kickoff[:120]


def test_adhoc_launch_verb_is_the_runners_alone(fleet):
    # Everything else about the call is valid, so only the runner's mark stands between it and a launch.
    _root, proj = _adhoc_root(fleet)
    args = ("adhoc", "adhoc-director-canonical-20261211T000000-0abc", "--dir", os.path.realpath(proj), "--model", "sonnet")
    env = {"FLEET_VERB_PROMPT": "go", "FLEET_VERB_MESSAGE_FROM": HUB}
    r = fleet.fc(*args, env=env)
    assert r.status != 0 and "--bg" not in fleet.claude_calls() and "run only by the request runner" in r.out, \
        "the launch verb refuses outside the runner, naming `request adhoc`: %s" % r
    ok = fleet.fc(*args, env=dict(env, FLEET_VERB_FROM_RUNNER="1"))
    assert ok.status == 0 and "-n adhoc-director-canonical-20261211T000000-0abc" in fleet.claude_calls(), \
        "(control) the same call from the runner launches: %s" % ok


def test_help_names_the_adhoc_request(fleet):
    h = fleet.fc("help").out
    assert "request adhoc" in h and "request-adhoc-max" in h, "help names the request and its cap"


# ================================================================= mutants

def make_mutant(directory, find, replace, src=None):
    """A copy of the queue (or of SRC) in `directory` with `find` replaced by `replace`. `find` must occur
    exactly once, so the mutant changes the one place it names; anything else fails the test, as
    does a replacement that leaves the text as it was."""
    src = src or QUEUE_SRC
    source = src.read_text()
    n = source.count(find)
    if n != 1:
        pytest.fail("mutant: %r occurs %d times in %s; it must occur exactly once" % (find, n, src.name))
    mutated = source.replace(find, replace)
    if mutated == source:
        pytest.fail("mutant: the replacement changed nothing")
    # One directory per mutant: Python caches a module's bytecode by path, size and modification
    # time to the second, so two mutants of the same size at one path could run the first's code.
    path = directory / (src.name if src != QUEUE_SRC else "fleet-canonicals-queue-mutant")
    if src != QUEUE_SRC:            # it loads the queue from beside itself
        shutil.copy2(QUEUE_SRC, directory / "executable_fleet-canonicals-queue")
    place_siblings(directory)       # first: a mutant of one of them must not be written over
    path.write_text(mutated)
    shutil.copymode(src, path)
    return path


def queue_siblings():
    """The companion tools the queue looks for beside its own file, by name, read from its source."""
    source = QUEUE_SRC.read_text()
    return sorted(set(re.findall(r'sibling(?:_module)?\("([a-z-]+)"', source))
                  | set(re.findall(r'HERE / "executable_([a-z-]+)"', source)))


def place_siblings(directory):
    """Copy the queue's companions beside a copy of it. Without them the copy reads a different
    world (no fleet-stop beside it refuses every start), and a test that fails for that would count
    a mutant as caught."""
    for name in queue_siblings():
        shutil.copy2(BIN / ("executable_" + name), directory / ("executable_" + name))


def run_one_test(nodeid, queue_path, directory, extra=None):
    """Run one test in a child pytest, with the queue loaded from `queue_path`: NODEID names a test
    of this file, or `<file>::<test>` one of a suite beside it that loads this one's fixtures."""
    file, _, test = nodeid.rpartition("::")
    path = HERE / file if file else Path(__file__).resolve()
    # TMPDIR as this run was given it: the child makes its own directories under it.
    env = dict(os.environ, FLEET_CANONICALS_QUEUE=str(queue_path), TMPDIR=ORIGINAL_TMP, **(extra or {}))
    p = subprocess.run([sys.executable, "-m", "pytest", "-q", "-rs", "-p", "no:cacheprovider",
                        "-o", "markers=mutant: a mutant meta-test, run in the landing lane only",
                        "%s::%s" % (path, test)],
                       env=env, cwd=str(HERE), capture_output=True, text=True)
    return p.returncode, p.stdout + p.stderr


def judge_mutant(status, output, name, description, test):
    """The verdict on one mutant from its child run. Status 1 with one failure: caught. A target
    that skipped on this machine (it needs a program not installed here, say) says nothing about
    the mutant either way, so the mutant skips with the target's reason rather than failing as
    uncaught; a machine where the target runs judges it. Anything else fails: a pass is a mutant
    not caught, and status 2 to 5 is an interrupted, broken or empty run, which says nothing."""
    if status == 0 and re.search(r"\b1 skipped\b", output) and not re.search(r"\b\d+ passed\b", output):
        why = re.search(r"^SKIPPED \[\d+\] (.*)$", output, re.M)
        pytest.skip("mutant %s: its target %s skipped on this machine (%s)"
                    % (name, test, why.group(1) if why else "no reason printed"))
    assert status == 1 and re.search(r"\b1 failed\b", output), \
        "mutant %s (%s) was not caught by %s:\n%s" % (name, description, test, output[-3000:])


def _check_off(name):
    """A mutant that disables a whole check: its function returns at once."""
    header = "def check_%s(req: dict, ctx: Pass, path: Path) -> str | None:\n" % name
    return header, header + "    return None\n"


def _off(check, description, test):
    find, replace = _check_off(check)
    return ("check-" + check.replace("_", "-"), description, find, replace, test)


MUTANTS = [
    # --- the runner's checks, each switched off whole (CHECKS in the queue, in its order)
    _off("shape", "a request missing its fields is served", "test_serve_refuses_a_malformed_request_or_verb"),
    _off("folder", "a request whose requester field is not its folder (a forgery) is served",
         "test_serve_refuses_a_request_naming_another_requester_than_its_folder"),
    _off("verb", "a verb outside the four, or an option smuggled in a verb or name, is served", "test_serve_refuses_a_malformed_request_or_verb"),
    _off("paused", "a PAUSED queue is served", "test_serve_paused"),
    _off("stops", "a request is served under a stop on everything", "test_serve_stop_on_everything"),
    _off("age", "a stale request is served", "test_serve_age"),
    _off("never_touch", "the never-touch canonical is acted on", "test_serve_never_touch"),
    _off("declared", "a canonical declared for another machine is acted on", "test_serve_declared_for_this_machine"),
    _off("requester", "a canonical may request another canonical's action", "test_serve_requester"),
    _off("self_refresh", "a canonical's request to refresh itself is served", "test_serve_self_refresh"),
    _off("one_per_canonical", "two requests for one canonical both run", "test_serve_one_per_canonical_queued"),
    _off("rate", "no rate limit", "test_serve_rate_per_canonical"),
    _off("usage", "starting verbs ignore the 7-day window", "test_serve_usage"),
    _off("trust", "an untrusted directory is launched into", "test_serve_trust"),
    _off("snapshot", "a stale snapshot is read as current", "test_serve_snapshot_stale"),
    _off("live_process", "up starts a second session beside a live process the list omits", "test_serve_up_is_refused_while_a_live_process_holds_the_name"),
    _off("working", "a working session is stopped", "test_serve_working_waits_until_the_session_is_idle"),
    _off("human_recent", "a down or refresh is served while a human prompted a minute ago", "test_hold_a_stopping_verb_while_a_human_prompted_recently[down]"),
    # --- the checks, one condition at a time
    ("hold-verbs", "the human-recent hold also applies to up and resume",
     "HOLD_VERBS = STOPPING ", 'HOLD_VERBS = STOPPING + ("up", "resume") #', "test_hold_applies_to_down_and_refresh_only[up]"),
    ("hold-tag", "a tagged entry (a cross-session message, a notification) counts as a typed prompt",
     'or re.match(r"<[A-Za-z]", text) ', "", "test_hold_ignores_what_a_human_did_not_type[a task notification]"),
    ("hold-boundary", "a prompt 4 minutes old no longer holds",
     "if 0 <= age < HUMAN_RECENT_SECONDS:", "if 0 <= age <= HUMAN_RECENT_SECONDS - 61:", "test_hold_still_holds_at_four_minutes"),
    ("hold-handoff", "a seat that recorded its handoff after the prompt is still held",
     "    if pointer is not None and pointer[1] > at:\n        return None\n", "",
     "test_hold_never_holds_a_seat_that_recorded_its_handoff_after_the_prompt[down]"),
    ("hold-handoff-strict", "a handoff recorded in the prompt's own second exempts the seat",
     "pointer[1] > at:", "pointer[1] >= at:", "test_hold_holds_when_the_handoff_was_recorded_in_the_prompts_second"),
    ("hold-handoff-any", "a handoff recorded before the prompt exempts the seat",
     "pointer[1] > at:", "pointer[1] > 0:",
     "test_hold_never_holds_a_seat_that_recorded_its_handoff_after_the_prompt[refresh]"),
    ("message-cap", "a message one character over the cap is accepted",
     "if len(text) > MESSAGE_MAX or lines > MESSAGE_MAX_LINES:",
     "if len(text) > MESSAGE_MAX + 1 or lines > MESSAGE_MAX_LINES:",
     "test_message_of_exactly_6000_characters_is_accepted_and_one_more_refused"),
    ("shape-time", "a request whose time is not an integer passes the shape check",
     'if not isinstance(req["time"], int):', 'if False:', "test_serve_refuses_a_malformed_request_or_verb"),
    ("verb-name-pattern", "a name with a space or a slash passes the verb check",
     'if not re.fullmatch(r"[A-Za-z0-9._-]+", req["name"]):', 'if False:', "test_serve_refuses_a_malformed_request_or_verb"),
    ("verb-option", "a verb or name starting with a dash passes",
     'if req["verb"].startswith("-") or req["name"].startswith("-") or " " in req["verb"]:', 'if False:',
     "test_serve_refuses_a_malformed_request_or_verb"),
    ("age-future", "a request dated in the future passes",
     "    if age < -60:\n", "    if False:\n", "test_serve_age_refuses_a_request_dated_in_the_future"),
    ("age-waited", "a stale refusal of a waiting request forgets the wait",
     'if prior.get("outcome") == "waiting":\n            why +=', 'if False:\n            why +=',
     "test_serve_a_waiting_request_past_max_age_is_refused_stale"),
    ("requester-any", "request-any is ignored",
     'req["requester"] == req["name"] or req["requester"] in as_list(ctx.cfg["request-any"])',
     'req["requester"] == req["name"] or False', "test_serve_requester"),
    ("own-verbs-runner", "the runner serves a seat's own verb that request-own-verbs leaves out",
     '    why = own_verb_problem(req["verb"], req["name"], req["requester"], ctx.cfg)\n    if why:\n        return why\n',
     '', "test_serve_request_own_verbs"),
    ("own-verbs-request", "request queues a seat's own verb that request-own-verbs leaves out",
     '        why = own_verb_problem(verb, name, requester, config())\n', '        why = None\n',
     "test_request_own_verbs_refuses_before_queueing"),
    ("own-verbs-hub", "a request-any seat's own refresh is limited by request-own-verbs",
     'if requester != name or requester in hubs:', 'if requester != name:', "test_serve_request_own_verbs"),
    ("self-refresh-config", "allow-self-refresh = true does not allow it",
     'if ctx.cfg["allow-self-refresh"].lower() == "true":', 'if False:', "test_serve_self_refresh"),
    ("one-per-running", "a request is served while one for the same canonical is marked running",
     '        if r and r.get("name") == req["name"]:\n            return (f"another request for \'{req[\'name\']}\' is marked running',
     '        if False:\n            return (f"another request for \'{req[\'name\']}\' is marked running',
     "test_serve_one_per_canonical_running"),
    ("one-per-queued", "an older queued request for the same canonical does not hold the second",
     'if p.name < path.name and r and r.get("name") == req["name"]:', 'if False:', "test_serve_one_per_canonical_queued"),
    ("rate-canonical", "the per-canonical limit is not applied",
     "    if len(mine) >= lc:\n", "    if False:\n", "test_serve_rate_per_canonical"),
    ("rate-fleet", "the fleet limit is not applied",
     "    if len(acted) >= lf:\n", "    if False:\n", "test_serve_rate_fleet"),
    ("rate-boundary", "the per-canonical limit refuses at one action fewer",
     "    if len(mine) >= lc:\n", "    if len(mine) >= lc - 1:\n", "test_serve_rate_per_canonical_two_actions_are_under_the_limit"),
    ("rate-counts-refusals", "refused requests count as actions",
     'if a.get("outcome") in ("done", "failed") and a.get("at", 0) > hour]', 'if a.get("outcome") and a.get("at", 0) > hour]',
     "test_serve_rate_per_canonical"),
    ("rate-hour", "actions of any age count",
     ' and a.get("at", 0) > hour]', ']', "test_serve_rate_per_canonical"),
    ("rate-fleet-floor", "the fleet limit ignores the seats declared here",
     "return max(FLEET_LIMIT_FLOOR, 2 * n) if n is not None else FLEET_LIMIT_FLOOR", "return FLEET_LIMIT_FLOOR",
     "test_serve_rate_fleet_scales_with_the_seats_declared_here"),
    ("rate-fleet-factor", "the fleet limit is three times the seats, not twice",
     "max(FLEET_LIMIT_FLOOR, 2 * n)", "max(FLEET_LIMIT_FLOOR, 3 * n)", "test_serve_rate_fleet_limit_is_twice_the_seats"),
    ("rate-fleet-config", "request-limit-fleet in the config is ignored",
     "    return as_int(cfg, \"request-limit-fleet\")\n", "    return FLEET_LIMIT_FLOOR\n", "test_serve_rate_fleet"),
    ("usage-threshold", "the 7-day window refuses one percent late",
     "if pct is not None and pct >= limit:", "if pct is not None and pct > limit:", "test_serve_usage"),
    ("usage-reset-window", "a usage file whose window already reset still counts",
     "        if isinstance(resets, (int, float)) and resets < t:\n            continue\n", "", 
     "test_serve_usage_ignores_a_window_that_already_reset"),
    ("usage-highest-wins", "the highest figure in any current file wins over the newest one",
     "        if best is None or key > best_key:\n", "        if best is None or float(pct) > best:\n",
     "test_serve_usage_reads_the_newest_file_not_the_highest"),
    ("usage-mtime-only", "a file's mtime is used even where it carries written_at",
     "        written = d.get(\"written_at\")\n", "        written = None\n",
     "test_serve_usage_reads_the_newest_file_not_the_highest"),
    ("usage-exempt", "request-usage-exempt is ignored",
     ' or req["name"] in as_list(ctx.cfg["request-usage-exempt"])', '', "test_serve_usage"),
    ("usage-hub-held", "a request-any requester's request is refused for usage like any other",
     '    if req.get("requester") in as_list(ctx.cfg["request-any"]):\n        return None\n', '',
     "test_serve_usage"),
    ("usage-verbs", "stopping verbs are refused for usage too",
     'if req["verb"] not in STARTING or ', 'if ', "test_serve_usage"),
    ("usage-override-ignored", "an active usage override is ignored",
     '        if ov["active"]:\n', '        if False:\n', "test_serve_usage_override_active"),
    ("usage-override-any-state", "an expired or invalid usage override is applied",
     'st["active"] = rc == 0 and st.get("state") == "active" and st.get("active") is True',
     'st["active"] = True', "test_serve_usage_override_invalid"),
    ("usage-override-reader-fails-open", "a reader that cannot run is read as an active override",
     '"state": "unknown", "active": False,', '"state": "unknown", "active": True,',
     "test_serve_usage_override_reader_missing"),
    ("trust-neighbor", "any untrusted directory refuses every launch",
     "        if proj is None or proj in untrusted:", "        if True:", "test_serve_trust"),
    ("trust-verbs", "down needs trust too",
     'if req["verb"] not in ("up", "resume", "init"):\n        return None\n', "if False:\n        return None\n", "test_serve_trust"),
    ("trust-fail-closed", "an unreadable trust state lets the launch through",
     '    return f"workspace trust could not be read (claude-trust-check exit {rc})"', "    return None",
     "test_serve_trust_unknown_state_fails_closed"),
    ("snapshot-unknown", "a seat the snapshot reads UNKNOWN is started",
     'if req["verb"] in STARTING and seat.get("state") == "unknown":', 'if False:', "test_serve_snapshot_unknown_seat"),
    ("snapshot-stopping", "a seat the snapshot reads UNKNOWN cannot be stopped",
     'if req["verb"] in STARTING and seat.get("state") == "unknown":', 'if seat.get("state") == "unknown":',
     "test_serve_snapshot_unknown_seat_may_still_be_stopped"),
    ("snapshot-age", "a stale snapshot is accepted",
     "    if ctx.t - taken > limit:\n", "    if False:\n", "test_serve_snapshot_stale"),
    ("snapshot-seats-machine-list", "the machine lists are read with plain --values, which prints a list whole",
     'machines = decl_pairs("--values-list", "canonicalMachines")', 'machines = decl_pairs("--values", "canonicalMachines")',
     "test_snapshot_seats_are_the_per_seat_test_in_record_order"),
    ("snapshot-seats-twice", "a name two projects declare is a seat",
     "if n and owners[n] == 1 and p in with_dir", "if n and p in with_dir",
     "test_snapshot_seats_are_the_per_seat_test_in_record_order"),
    ("snapshot-seats-launch-dir", "a seat with no launch directory is a seat",
     " and p in with_dir and p in here]", " and p in here]",
     "test_snapshot_seats_are_the_per_seat_test_in_record_order"),
    ("live-process-reused-pid", "a reused pid counts as the live process",
     "return not proc_start or (len(fields) > 19 and fields[19] == str(proc_start))", "return True",
     "test_serve_a_reused_pid_does_not_refuse_up"),
    ("live-process-gone-pid", "a record whose pid is gone counts as the live process",
     "        except (OSError, IndexError):\n            return False\n", "        except (OSError, IndexError):\n            return True\n",
     "test_serve_a_record_whose_pid_is_gone_does_not_refuse_up"),
    ("live-process-name", "any live process refuses",
     'if not isinstance(d, dict) or d.get("name") != name or not isinstance(d.get("pid"), int):\n            continue\n        if may_run(d, listed):\n            found.append',
     'if not isinstance(d, dict) or not isinstance(d.get("pid"), int):\n            continue\n        if may_run(d, listed):\n            found.append',
     "test_serve_a_live_process_under_another_name_does_not_refuse_up"),
    ("unlisted-busy", "a done seat whose process is busy is stopped",
     '    if not statuses or any(st != "idle" for st in statuses):\n        return Wait(f"\'{name}\' has no live row',
     '    if not statuses:\n        return Wait(f"\'{name}\' has no live row',
     "test_serve_refresh_of_a_done_seat_whose_process_is_busy_waits"),
    ("unlisted-turn", "a done seat whose turn has not ended is stopped",
     "        if not ended:\n            return Wait(f\"'{name}' has a live process (pid {pid}) with no live row",
     "        if False:\n            return Wait(f\"'{name}' has a live process (pid {pid}) with no live row",
     "test_serve_done_seat_with_an_idle_record_but_an_unfinished_turn_waits"),
    ("unlisted-transcript", "a done seat whose transcript cannot be read is stopped",
     "        if ended is None:\n            return (f\"'{name}' has a live process",
     "        if False:\n            return (f\"'{name}' has a live process",
     "test_serve_done_seat_with_an_unreadable_transcript_is_refused"),
    ("working-state", "any listed state counts as idle",
     'if state not in as_list(ctx.cfg["request-idle-states"]):', 'if False:',
     "test_serve_working_waits_until_the_session_is_idle"),
    ("working-list", "an unreadable sessions list lets a stop through",
     '        return "the sessions list (claude agents --json) could not be read, so work in flight cannot be ruled out"',
     "        return None", "test_serve_an_unreadable_sessions_list_refuses_a_stop"),
    ("working-transcript", "an unreadable transcript lets a stop through",
     "    if ended is None:\n        return f\"'{req['name']}''s transcript cannot be read",
     "    if False:\n        return f\"'{req['name']}''s transcript cannot be read",
     "test_serve_an_unreadable_transcript_refuses_a_stop"),
    ("working-turn", "a turn in progress does not hold a stop",
     "    if not ended:\n        return Wait(f\"'{req['name']}' is working: its transcript's last turn has not ended\")",
     "    if False:\n        return Wait(f\"'{req['name']}' is working: its transcript's last turn has not ended\")",
     "test_serve_working_row_with_an_idle_record_but_an_unfinished_turn_waits"),
    ("working-wait", "a busy session's request is refused instead of left queued",
     "    if isinstance(detail, Wait):\n", "    if False:\n", "test_serve_working_waits_until_the_session_is_idle"),
    ("working-since", "a waiting request forgets when its wait began",
     'since = prior.get("since") if prior.get("outcome") == "waiting" else None', "since = None",
     "test_serve_working_waits_until_the_session_is_idle"),
    ("working-stuck-no-record", "a working row with no pid record counts as idle",
     '    if not statuses:\n        return "no live pid record says the session is idle"',
     '    if False:\n        return "no live pid record says the session is idle"',
     "test_serve_working_row_with_no_pid_record_waits"),
    ("working-stuck-busy", "a working row whose pid record is not idle counts as idle",
     "    if any(st != \"idle\" for st in statuses):\n        return f\"the session's own pid record says '{', '.join(statuses)}', not idle\"\n    return None\n\n\ndef check_working",
     "    if False:\n        return f\"the session's own pid record says '{', '.join(statuses)}', not idle\"\n    return None\n\n\ndef check_working",
     "test_serve_working_row_whose_record_says_shell_waits"),
    ("working-waiting-for", "a blocked row with a waitingFor counts as parked",
     'if not ((state == "blocked" and not row.get("waitingFor") and parked is None)', 'if not ((state == "blocked" and parked is None)',
     "test_serve_blocked_with_a_real_waiting_for_waits"),
    ("parked-since-start", "a handoff recorded before the session started counts as parked",
     "    if set_at <= start:\n", "    if False:\n", "test_serve_blocked_session_parked_before_it_started_waits"),
    ("parked-placed", "a pointer outside the placed handoffs counts as parked",
     "if os.path.commonpath([root, os.path.realpath(target)]) != root:", "if False:",
     "test_serve_a_pointer_outside_the_placed_handoffs_waits"),
    ("parked-busy-record", "a blocked row whose pid record is busy counts as parked",
     '    if any(st != "idle" for st in statuses):\n        return f"the session\'s own pid record says \'{\', \'.join(statuses)}\', not idle"\n    return handoff_since_start(name, session_id)',
     '    return handoff_since_start(name, session_id)', "test_serve_blocked_session_whose_record_is_busy_waits"),
    ("gone-pid-record", "a live pid record does not count as a process behind the session",
     '    holders = live_pid_records(name, listed=(session_id,) if session_id else ())\n    if holders:\n        return f"a live process still holds the name ({holders[0]})"',
     '    holders = []\n    if holders:\n        return f"a live process still holds the name ({holders[0]})"',
     "test_serve_stopped_but_a_live_pid_record_holds_the_name_waits"),
    ("gone-roster-worker", "a roster worker does not count as a process behind the session",
     "    if session_id and session_id in ids:\n", "    if False:\n", "test_serve_stopped_but_the_roster_lists_a_worker_waits"),
    ("gone-roster-unreadable", "an unreadable roster reads as no workers",
     '    if ids is None:\n        return f"the daemon roster ({ROSTER}) cannot be read, so a running worker cannot be ruled out"\n',
     '    ids = ids if ids is not None else set()\n', "test_serve_an_unreadable_roster_waits"),
    ("gone-no-session", "a row with no session id counts as having no worker",
     "    if need_session and not session_id:\n", "    if False:\n", "test_serve_resume_is_refused_for_a_row_with_no_session_id"),
    ("resume-listed", "resume respawns a listed row whatever runs it",
     "        if gone is None:\n            req[\"_admitted\"] = f\"listed", "        if True:\n            req[\"_admitted\"] = f\"listed",
     "test_serve_resume_of_a_listed_row_with_a_live_pid_record_is_refused"),
    ("resume-message", "a resume cannot carry a message",
     'MESSAGE_VERBS = ("up", "refresh", "resume")', 'MESSAGE_VERBS = ("up", "refresh")',
     "test_a_message_is_accepted_on_a_resume_and_reaches_the_woken_session_prompt"),
    # --- the original checks' remaining conditions, each on its own: the rows above
    # switch each check off whole, which shows one case of it refused, not every condition in it
    ("shape-extra-field", "a request with a field beyond the six and the optional ones passes the shape check",
     "if not REQUEST_KEYS <= keys or not keys <= REQUEST_KEYS | OPTIONAL_KEYS:", "if not REQUEST_KEYS <= keys:",
     "test_serve_refuses_a_malformed_request_or_verb"),
    ("shape-blank-field", "a field that is an empty or blank string passes the shape check",
     "if not isinstance(req[k], str) or not req[k].strip():", "if not isinstance(req[k], str):",
     "test_serve_refuses_a_malformed_request_or_verb"),
    ("shape-id-file-name", "a request whose id is not its file name passes the shape check",
     "if path.name != f\"{req['id']}.request.json\":", "if False:", "test_serve_refuses_a_malformed_request_or_verb"),
    ("verb-allowlist", "a verb outside the five passes the verb check",
     'if req["verb"] not in VERBS:', 'if False:', "test_serve_refuses_a_malformed_request_or_verb"),
    ("declared-machine", "a canonical declared for another machine passes the declared check",
     "if rc != 0 or host not in machines.splitlines():", "if rc != 0:", "test_serve_declared_for_this_machine"),
    ("declared-undeclared", "a name the record does not declare passes the declared check",
     "    if rc != 0:\n        return False, f\"'{name}' is not a canonical the fleet record declares\"",
     "    if False:\n        return False, f\"'{name}' is not a canonical the fleet record declares\"",
     "test_serve_declared_for_this_machine"),
    ("declared-tool-failure", "a fleet-decl timeout is read as an undeclared canonical",
     "    if rc not in (0, 1):\n        return False, f\"fleet-decl failed (exit {rc}) reading canonicalLaunchDir for '{name}'\"\n",
     "    if False:\n        return False, ''\n", "test_declared_here_names_a_fleet_decl_failure_as_a_failure"),
    ("sandbox-variable", "the sandbox variable is not read",
     '    if "SANDBOX_RUNTIME" in os.environ:\n', "    if False:\n",
     "test_in_sandbox_reads_the_sandbox_variable_or_the_bubblewrap_process"),
    ("pid-below-two", "a record naming pid 0 or 1 reads as alive",
     "    if pid < 2:\n        return False", "    if False:\n        return False",
     "test_a_pid_record_naming_pid_below_two_is_never_alive"),
    ("requester-own", "a canonical's request for its own action is refused",
     'if req["requester"] == req["name"] or req["requester"] in as_list(ctx.cfg["request-any"]):',
     'if req["requester"] in as_list(ctx.cfg["request-any"]):', "test_serve_requester"),
    ("self-refresh-others", "the hub's refresh of another canonical is refused as a self-refresh",
     'if req["verb"] != "refresh" or req["requester"] != req["name"]:', 'if req["verb"] != "refresh":',
     "test_serve_self_refresh"),
    # --- the runner itself
    ("runner-lock", "two runners serve one queue",
     "            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)", "            pass", "test_serve_a_second_runner_leaves_the_queue_to_the_first"),
    ("runner-audit", "a served request leaves no audit line",
     "    append_audit(entry)\n    ctx.audit.append(entry)\n", "    ctx.audit.append(entry)\n", "test_serve_a_valid_request_runs_its_verb"),
    ("runner-init", "init does not launch the seat",
     'extra = ["--up"] if req["verb"] == "init" else []', "extra = []", "test_serve_init"),
    ("runner-init-handoff", "init does not pass the requested kickoff",
     '    if req.get("handoff"):\n        extra += ["--handoff", req["handoff"]]', "    if False:\n        pass",
     "test_serve_init_with_a_handoff_starts_a_seat_whose_kickoff_is_recorded"),
    ("shape-handoff-verb", "a handoff is accepted on a verb other than init",
     "        if req[\"verb\"] != \"init\":\n            return f\"malformed: a '{req['verb']}' request carries no handoff (only init does)\"",
     "        pass", "test_serve_refuses_a_handoff_on_a_verb_other_than_init"),
    ("runner-path", "a launched session inherits the queue's uv environment",
     "             if d and os.path.realpath(d) != own_bin]", "             if d]",
     "test_child_env_strips_its_own_environment_inside_a_virtual_environment"),
    # --- the park check's locks, reads and marks (round 4)
    ("park-mark-flock", "two writers of one park mark rewrite it without the lock, and one id is lost",
     "            if not lock_bounded(lock_fd):\n",
     "            if False:\n",
     "test_two_writers_of_one_mark_keep_both_ids"),
    ("park-mark-lock-open", "the mark's lock is opened with open(path, \"a\"): a link is followed",
     "        fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_NOFOLLOW | os.O_NONBLOCK | os.O_CLOEXEC, 0o600)\n        st = os.fstat(fd)\n        if not stat.S_ISREG(st.st_mode):\n            raise OSError(errno.EPERM, \"not a regular file\")\n        if st.st_nlink > 1:\n            raise OSError(errno.EPERM, f\"it has {st.st_nlink} links (a hard link to another file)\")\n        return fd\n",
     "        fd = os.dup(open(path, \"a\").fileno())\n        return fd\n",
     "test_a_symlinked_mark_lock_is_refused_and_its_target_never_made"),
    ("park-mark-lock-fifo", "the mark's lock is opened with open(path, \"a\"): a FIFO blocks it",
     "        fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_NOFOLLOW | os.O_NONBLOCK | os.O_CLOEXEC, 0o600)\n        st = os.fstat(fd)\n        if not stat.S_ISREG(st.st_mode):\n            raise OSError(errno.EPERM, \"not a regular file\")\n        if st.st_nlink > 1:\n            raise OSError(errno.EPERM, f\"it has {st.st_nlink} links (a hard link to another file)\")\n        return fd\n",
     "        fd = os.dup(open(path, \"a\").fileno())\n        return fd\n",
     "test_a_fifo_as_the_mark_lock_is_refused_without_blocking"),
    ("park-mark-lock-nlink", "a hard link to another file is locked as if it were the mark's own",
     "        if st.st_nlink > 1:\n            raise OSError(errno.EPERM, f\"it has {st.st_nlink} links (a hard link to another file)\")\n        return fd\n",
     "        return fd\n",
     "test_a_hard_linked_mark_lock_is_refused_and_the_other_file_never_locked"),
    ("park-mark-lock-unbounded", "a seat holding the park mark's lock stops follow and request refresh",
     "            fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)\n            return True",
     "            fcntl.flock(fd, fcntl.LOCK_EX)\n            return True",
     "test_a_held_mark_lock_delays_marking_a_park_two_seconds_at_most"),
    ("mark-lock-site-blocking", "only the park mark's lock blocks: the shared helper still bounds the other locks",
     "            if not lock_bounded(lock_fd):\n",
     "            fcntl.flock(lock_fd, fcntl.LOCK_EX)\n            if False:\n",
     "test_a_held_mark_lock_delays_marking_a_park_two_seconds_at_most"),
    ("mark-lock-site-silent", "only the park mark's lock is skipped, unwaited and unsaid",
     "            if not lock_bounded(lock_fd):\n",
     "            if False:\n",
     "test_a_held_mark_lock_delays_marking_a_park_two_seconds_at_most"),
    ("withdraw-lock-site-blocking-cancel", "only the withdraw lock blocks, and a cancel waits for ever",
     "        if not lock_bounded(fd):\n",
     "        fcntl.flock(fd, fcntl.LOCK_EX)\n        if False:\n",
     "test_a_held_withdraw_lock_delays_a_cancel_two_seconds_at_most"),
    ("withdraw-lock-site-silent", "only the withdraw lock is skipped, unwaited and unsaid, and the runner goes on",
     "        if not lock_bounded(fd):\n",
     "        if False:\n",
     "test_a_seat_holding_its_own_withdraw_lock_never_hangs_the_runner"),
    ("snapshot-cap-off", "the snapshot read has no size cap",
     "SNAPSHOT_READ_MAX = 16 * 1024 * 1024\n", "SNAPSHOT_READ_MAX = 1 << 30\n",
     "test_the_snapshot_read_stops_at_the_cap_and_never_reads_a_large_file_whole"),
    ("read-bounded-truncates", "a file over the cap is returned cut at the cap, not refused",
     "        return data if len(data) <= cap else None\n    except OSError:\n        return None\n    finally:\n        os.close(fd)\n\n\ndef read_json_bounded",
     "        return data\n    except OSError:\n        return None\n    finally:\n        os.close(fd)\n\n\ndef read_json_bounded",
     "test_the_snapshot_read_takes_a_file_of_16_mib_and_refuses_one_byte_more"),
    ("withdraw-lock-unbounded", "a seat holding its own withdraw lock stops the runner's pass",
     "        if not lock_bounded(fd):\n",
     "        fcntl.flock(fd, fcntl.LOCK_EX)\n        if False:\n",
     "test_a_seat_holding_its_own_withdraw_lock_never_hangs_the_runner"),
    ("snapshot-unbounded", "a FIFO at the snapshot stops the runner's snapshot check",
     "    d = read_json_bounded(SNAPSHOT, SNAPSHOT_READ_MAX)\n",
     "    d = json.loads(SNAPSHOT.read_text(encoding=\"utf-8\"))\n",
     "test_a_fifo_at_the_snapshot_never_hangs_the_runner"),
    ("safe-session-id", "a session id from the snapshot reaches a glob unchecked",
     "    if not SAFE_SESSION_ID.fullmatch(session_id or \"\"):\n        return []\n    return list(TRANSCRIPTS.glob(",
     "    if False:\n        return []\n    return list(TRANSCRIPTS.glob(",
     "test_park_a_session_id_that_is_no_safe_id_reaches_no_glob"),
    ("audit-field-uncut", "a field the audit copies from a request is kept whole",
     "    return v[:cap]\n", "    return v\n",
     "test_a_requesters_long_fields_never_make_a_long_audit_line"),
    ("audit-piece-carry", "a line the 64 KiB piece cuts in two is lost",
     "            buf = buf[start:]\n", "            buf = b\"\"\n",
     "test_a_4063_character_audit_line_is_read_whole_across_a_piece_boundary"),
    ("audit-line-cap", "an audit line over 64 KiB is read whole",
     "                if over or len(raw) > AUDIT_LINE_MAX:\n                    over, skipped = False, skipped + 1\n                    continue\n                if not raw.strip():",
     "                if False:\n                    continue\n                if not raw.strip():",
     "test_an_audit_line_over_64_kib_is_skipped_and_counted"),
    ("park-mark-terminal", "a terminal's --as marks the park for the hub's session",
     "        if calling_session_name() == requester:\n            mark_park_seen(requester, rid)  # the session",
     "        if True:\n            mark_park_seen(requester, rid)  # the session",
     "test_a_terminals_as_writes_no_park_mark"),
    ("park-mark-cap", "a mark over its cap is rewritten unsaid",
     "            if over:\n                print(f\"fleet-canonicals: the park mark",
     "            if False:\n                print(f\"fleet-canonicals: the park mark",
     "test_an_over_cap_mark_is_said_and_rewritten_with_only_the_new_id_and_no_offset"),
    ("park-gate-below", "a park placed below the context gate counts as one at it",
     "|\\b(?:before|below|under|short\\s+of)\\s+(?:(?!at\\b)[\\w%]+\\s+){0,3}$\", re.I)",
     "\", re.I)",
     "test_park_gate_text_of_the_read_is_not_a_park_at_the_gate[Parked early, below the context gate.]"),
    ("park-gate-bare-before", "a bare before or below anywhere between 'parked' and the gate silences it",
     "|\\b(?:before|below|under|short\\s+of)\\s+(?:(?!at\\b)[\\w%]+\\s+){0,3}$\", re.I)",
     "|\\b(?:before|below|under|short\\s+of)\\b\", re.I)",
     "test_a_bare_before_or_below_elsewhere_in_the_sentence_does_not_silence_a_park_at_the_gate[Parked, as planned before, at the context gate.]"),
    ("ident-mark", "an id over the cap is cut in its refusal's line with no mark",
     '    entry[key + "_cut"] = True\n', "    pass\n",
     "test_a_request_with_an_id_over_128_characters_is_refused_and_recorded_once_with_the_id_cut_and_marked"),
    ("ident-cancel-match", "a withdrawn file with a long id is matched by its cut id, not its hash",
     '        return any(a.get("outcome") == "cancelled" and a.get("id_sha256") == sha for a in audit)\n',
     '        return any(a.get("outcome") == "cancelled" and a.get("id") == rid[:IDENT_MAX] for a in audit)\n',
     "test_two_withdrawn_files_with_the_same_first_128_characters_are_each_recorded_once"),
    ("ident-shape", "intake accepts an id or a name over the cap",
     "        if len(req[k]) > IDENT_MAX:\n", "        if False:\n",
     "test_a_request_with_an_id_over_128_characters_is_refused_and_recorded_once_with_the_id_cut_and_marked"),
    ("id-whole-name", "a request tool puts the whole name in the id",
     "-{name[:ID_NAME_PART]}-", "-{name}-",
     "test_request_down_works_for_the_longest_adhoc_name_intake_accepts"),
    # --- request cancel and follow's withdrawal
    ("cancel-who", "any seat may cancel another's request",
     "        if who != owner and who not in hubs:", "        if False:", "test_cancel_who_may"),
    ("cancel-claim", "a cancel that lost the claim still reports the request cancelled",
     "        except FileNotFoundError:\n            return state_of(rid)\n        record_cancel(rid, folder,",
     "        except FileNotFoundError:\n            pass\n        record_cancel(rid, folder,",
     "test_a_cancel_that_loses_the_claim_race_refuses_and_the_request_runs"),
    ("unrecorded-cancel", "a withdraw killed after its rename is never recorded",
     "withdrawals = record_unrecorded_cancels()", "withdrawals = []",
     "test_a_withdraw_killed_partway_is_recorded_by_the_next_pass[before-its-audit-line]"),
    ("unrecorded-cancel-twice", "the runner writes a second audit line for a cancel already audited",
     "    if audit_records_cancelled(audit, rid):\n",
     "    if False:\n",
     "test_a_withdraw_killed_partway_is_recorded_by_the_next_pass[after-its-audit-line]"),
    ("hold-own-request", "a seat's request to stop itself is held for its human's prompt",
     '    if req.get("requester") == req.get("name"):\n        # A seat stopping itself', '    if False:\n        # A seat stopping itself',
     "test_hold_never_holds_a_seats_own_request[refresh]"),
    ("hold-age", "a request the hold keeps goes stale at request-max-age",
     "        limit += HUMAN_RECENT_SECONDS\n", "        pass\n",
     "test_a_request_held_for_a_human_prompt_lives_until_the_hold_can_end"),
    ('bad-check-ends-pass', 'an error in a check leaves its request queued, with no result',
     '                why = unjudged(f"the check failed',
     '                raise\n                why = unjudged(f"the check failed',
     'test-fleet-canonicals-one-bad-request.py::test_an_odd_request_first_and_a_good_one_behind_it'),
    ('bad-check-passes', 'a check that raises lets the request through',
     '                why = unjudged(f"the check failed: {error_text(exc)}", path)',
     '                why = None',
     'test-fleet-canonicals-one-bad-request.py::test_a_check_that_raises_refuses_its_request[down]'),
    ('bad-verb-unrecorded', 'a verb that raised has no result',
     '        except Exception as exc:    # noqa: BLE001 -- recorded below',
     '        except ZeroDivisionError as exc:    # noqa: BLE001 -- recorded below',
     'test-fleet-canonicals-one-bad-request.py::test_a_verb_that_raises_is_failed_and_never_run_again'),
    ('bad-verb-goes-on', 'the pass goes on where the machine cannot run a verb',
     '        pass_on_shared(stopped)\n',
     '        pass\n',
     'test-fleet-canonicals-one-bad-request.py::test_a_verb_that_ran_out_of_room_ends_the_pass'),
    ('bad-claim-ends-pass', 'a request that cannot be claimed ends the pass',
     '        ctx.unrecorded.append(f"{path} was left',
     '        raise\n        ctx.unrecorded.append(f"{path} was left',
     'test-fleet-canonicals-one-bad-request.py::test_a_request_that_cannot_be_moved_at_all_holds_no_other'),
    ('served-rename-ends-request', 'a verb that ran is not in the audit where its marker is gone',
     '            except OSError as exc:      # the verb ran',
     '            except ZeroDivisionError as exc:      # the verb ran',
     'test-fleet-canonicals-one-bad-request.py::test_a_verb_that_ran_is_always_in_the_audit[marker-gone]'),
    ('unwritten-result-lost', 'an outcome whose result cannot be written is not in the audit',
     '    except Exception as exc:    # noqa: BLE001 -- the audit line below',
     '    except ZeroDivisionError as exc:    # noqa: BLE001 -- the audit line below',
     'test-fleet-canonicals-one-bad-request.py::test_a_result_that_cannot_be_written_keeps_the_true_outcome[done]'),
    ('shared-error-refuses', 'an error in what every request shares refuses each request',
     '            raise PassFailed(f"{read.__name__}',
     '            raise ValueError(f"{read.__name__}',
     'test-fleet-canonicals-one-bad-request.py::test_a_shared_error_ends_the_pass_and_leaves_the_queue[a-list-entry]'),
    ('cannot-start-refuses', 'a program that cannot be started refuses each request',
     '    if isinstance(exc, PassFailed):\n        raise exc\n',
     '',
     'test-fleet-canonicals-one-bad-request.py::test_a_shared_error_ends_the_pass_and_leaves_the_queue[fleet-decl]'),
    ('audit-unasked', 'a verb runs where its audit line cannot be written',
     '            append_audit(None)',
     '            pass',
     'test-fleet-canonicals-one-bad-request.py::test_an_audit_that_cannot_be_written_runs_nothing'),
    ('quiet-pass', 'a pass that could not record a request ends as a good one',
     '        if ctx.unrecorded:',
     '        if False:',
     'test-fleet-canonicals-one-bad-request.py::test_a_result_that_cannot_be_written_keeps_the_true_outcome[done]'),
    ('unstarted-verb-marked', 'a verb that could not be started holds its seat',
     '        except CannotStart:     # nothing has begun',
     '        except ZeroDivisionError:     # nothing has begun',
     'test-fleet-canonicals-one-bad-request.py::test_a_verb_that_cannot_be_started_stays_queued_and_ends_the_pass'),
    ('refused-stays-queued', 'a refused request that cannot be moved aside blocks another seat',
     '            except IsADirectoryError:   # a folder',
     '            except ZeroDivisionError:   # a folder',
     'test-fleet-canonicals-one-bad-request.py::test_a_forged_request_that_cannot_be_moved_aside_blocks_no_other_seat'),
    ('audit-room-unasked', 'a verb runs on a full disk',
     '                room_for_a_line(lock.fileno())',
     '                pass',
     'test-fleet-canonicals-one-bad-request.py::test_no_verb_runs_where_the_audit_has_no_room'),
    ('early-end-forgets', 'a pass that ends early names no unwritten result',
     '            if not ctx.unrecorded:\n                raise',
     '            if True:\n                raise',
     'test-fleet-canonicals-one-bad-request.py::test_a_pass_that_ends_early_still_names_what_it_could_not_record'),
    ('bad-withdrawal-ends-pass', 'a withdrawal that cannot be recorded ends the pass',
     '                except Exception as exc:    # noqa: BLE001 -- one withdrawal',
     '                except ZeroDivisionError as exc:    # noqa: BLE001 -- one withdrawal',
     'test-fleet-canonicals-one-bad-request.py::test_a_withdrawal_that_cannot_be_recorded_holds_no_request'),
    ("follow-sigterm", "follow does not withdraw its request on SIGTERM",
     "        for sig in (signal.SIGINT, signal.SIGTERM):\n            saved[sig]",
     "        for sig in (signal.SIGINT,):\n            saved[sig]", "test_contract_follow_interrupted_while_waiting_withdraws_its_request"),
    ("runner-claim-lost", "the runner raises when a cancel took the request first",
     "    except FileNotFoundError:\n        print(f\"{'withdrawn':<8} {rid}", "    except FileNotFoundError:\n        raise\n        print(f\"{'withdrawn':<8} {rid}",
     "test_the_runner_never_claims_a_cancelled_request"),
    # --- request
    ("request-never-touch", "request queues a never-touch canonical",
     '    if name in as_list(cfg["never-touch"]):\n        die(f"{who}: \'{name}\' is on the never-touch list ({CONFIG}): ',
     '    if False:\n        die(f"{who}: \'{name}\' is on the never-touch list ({CONFIG}): ', "test_request_never_touch_default"),
    ("request-declared", "request queues a canonical this machine does not run",
     '    if not ok:\n        die(f"{who}: {why}; refusing to queue it", 1)', '    if False:\n        die(f"{who}: {why}; refusing to queue it", 1)',
     "test_request_refuses_a_canonical_declared_for_another_machine"),
    ("request-verb", "request queues a verb the queue does not accept",
     "    if verb not in VERBS:\n", "    if False:\n", "test_request_refuses_verb[dedupe]"),
    ("request-flag", "request accepts --force",
     '        if a in ("--force", "--stub"):\n            die(f"request: {a}', '        if False:\n            die(f"request: {a}',
     "test_request_refuses_flag[--force]"),
    ("request-reason", "request queues with no reason",
     "    if not reason:\n", "    if False:\n", "test_request_requires_a_reason"),
    ("request-as", "--as can contradict the calling session",
     "    if derived and claimed and claimed != derived:\n", "    if False:\n", "test_request_as_cannot_contradict_the_calling_session"),
    ("request-requester", "request queues with no requester",
     "    if not requester:\n", "    if False:\n", "test_request_without_a_requester_is_refused"),
    ("request-queued", "request queues a second request for one canonical",
     "    pend = pending_for(name)\n    if pend:\n        die(f\"{who}: a request for",
     "    pend = pending_for(name)\n    if False:\n        die(f\"{who}: a request for",
     "test_request_refuses_a_second_request_for_a_queued_canonical"),
    ("follow-queued", "follow runs place and queues for a canonical already queued",
     "    pend = pending_for(name)\n    if pend:\n        die(f\"follow:", "    pend = pending_for(name)\n    if False:\n        die(f\"follow:",
     "test_follow_refuses_a_canonical_with_a_request_already_queued"),
    # --- follow
    ("follow-hub-only", "a requester outside request-any may follow another seat's park",
     '    if requester not in hubs:\n        die(f"follow: ', '    if False:\n        die(f"follow: ',
     "test_follow_by_a_non_hub_requester_is_refused_before_any_side_effect"),
    ("follow-no-line", "a handoff with no 'What follows this park' line is not refused",
     'return "" if len(hits) == 1 else', 'return "" if len(hits) <= 1 else',
     "test_follow_a_handoff_with_no_line_is_refused_before_place"),
    ("follow-two-lines", "a handoff with two lines is not refused",
     'return "" if len(hits) == 1 else', 'return "" if len(hits) >= 1 else', "test_follow_two_lines_are_refused"),
    ("follow-bound-wide", "the line may sit on line 16",
     "FOLLOW_LINES = 15 ", "FOLLOW_LINES = 16 ", "test_follow_a_line_after_the_first_fifteen_is_refused"),
    ("follow-bound-narrow", "the line may not sit on line 15",
     "FOLLOW_LINES = 15 ", "FOLLOW_LINES = 14 ", "test_follow_a_line_on_the_fifteenth_line_is_read"),
    ("follow-staging", "a pointer still in staging after place is accepted",
     "os.path.realpath(now_at.splitlines()[-1])]) == staging:", "os.path.realpath(now_at.splitlines()[-1])]) == staging + 'x':",
     "test_follow_stops_when_place_leaves_the_pointer_in_staging"),
    # --- snapshot
    ("sibling-bash", "the queue runs fleet-canonicals through bash again",
     '            return [str(cand)]\n', '            return ["bash", str(cand)] if name == "fleet-canonicals" else [str(cand)]\n',
     "test_sibling_runs_the_tool_by_its_path_not_through_an_interpreter"),
    ("snapshot-sandbox", "snapshot writes from inside a sandbox",
     "    if in_sandbox():\n", "    if False:\n", "test_snapshot_refuses_inside_a_sandbox"),
    ("snapshot-unknown-state", "an unreadable source reads as dead",
     "        elif unread:\n", "        elif False:\n", "test_snapshot_unreadable_list_is_unknown_never_dead"),
    ("context-sidechain", "a subagent's reply counts as the seat's context",
     'if not isinstance(e, dict) or e.get("isSidechain") or e.get("type") != "assistant":',
     'if not isinstance(e, dict) or e.get("type") != "assistant":', "test_snapshot_context_is_the_last_main_thread_prompt"),
    ("context-1m", "a [1m] model is measured against 200k",
     'model.strip().lower().endswith("[1m]")', 'model.strip().lower().endswith("[2m]")',
     "test_snapshot_a_1m_model_is_measured_against_a_million_tokens"),
    ("context-recorded", "the window the status line recorded is ignored",
     "    if measured:\n", "    if False:\n",
     "test_snapshot_the_window_the_status_line_recorded_wins_over_the_model_and_the_key"),
    ("context-over-window", "a prompt larger than the window is reported as over 100%",
     "    if tokens > window:\n", "    if False:\n", "test_snapshot_a_prompt_larger_than_the_window_names_the_window_as_wrong"),
    ("work-since-boundary", "a session with exactly 40 tool calls since its park is refused",
     "    if calls > WORK_SINCE_PARK_MAX:", "    if calls >= WORK_SINCE_PARK_MAX:",
     "test_serve_a_session_with_exactly_40_tool_calls_after_its_park_is_served"),
    ("work-since-sidechain", "sidechain tool calls are counted",
     'or d.get("isSidechain") is True:', "or False:",
     "test_serve_sidechain_tool_calls_do_not_count"),
    ("work-since-before-date", "tool calls before the document's date are counted",
     "if when <= epoch or not isinstance(content, list):", "if not isinstance(content, list):",
     "test_serve_only_tool_calls_after_the_document_date_count"),
    ("work-since-lines", "tool calls are counted by line, not by distinct id",
     'seen.update(str(b.get("id")) for b in content', 'seen.update(str(b.get("id")) + str(len(seen)) for b in content',
     "test_serve_a_message_split_across_lines_counts_its_tool_call_once"),
    ("work-since-off", "the work-since-park refusal is removed",
     "    if calls > WORK_SINCE_PARK_MAX:", "    if False:",
     "test_serve_a_session_with_41_tool_calls_after_its_park_waits"),
    # --- the activity that the snapshot records, and the readers it shares with the stop
    ('display-dead-record', 'a bad record of a dead process leaves the activity unknown',
     '    if not pid_alive(int(path.stem), ""):\n        return False', '    if not pid_alive(int(path.stem), ""):\n        return True',
     'test-fleet-canonicals-activity.py::test_a_bad_record_of_a_dead_process_leaves_an_idle_seat_idle[truncated]'),
    ('display-reused-number', 'a bad record whose number was reused is held against the seat',
     '        return born <= path.stat().st_mtime + STARTED_SLACK\n', '        return True\n',
     'test-fleet-canonicals-activity.py::test_a_bad_record_whose_number_was_reused_is_passed_over[100-idle]'),
    ('display-local-mark', 'a line with rowSource local is passed over whatever else it carries',
     '    return (e.get("type") == "user" and e.get("rowSource") == "local" and not e.get("turnOrigin")\n            and not e.get("isMeta"))', '    return e.get("type") == "user" and e.get("rowSource") == "local"',
     'test-fleet-canonicals-activity.py::test_a_line_that_starts_a_turn_reads_working_while_the_record_lags[local-with-an-origin]'),
    ('display-companion', 'the display passes over a note that starts a turn',
     ' and not e.get("turnCompanion"))', ')',
     'test-fleet-canonicals-activity.py::test_status_does_not_pass_over_a_note_that_starts_a_turn[idle-note0-working]'),
    ('display-subagent-quiet', 'a long-quiet unfinished subagent transcript reads tasks for good',
     'quiet <= SUBAGENT_QUIET and ', '',
     'test-fleet-canonicals-activity.py::test_a_finished_or_long_quiet_subagent_reads_idle[long-quiet]'),
    ('display-handback-refused', 'a refused hand-back reads as a finished subagent',
     ' and not b.get("is_error")', '',
     'test-fleet-canonicals-activity.py::test_an_unfinished_subagent_transcript_reads_tasks[handback-refused]'),
    ('fifo-transcript', 'a transcript reader opens whatever is under the name',
     '    if not stat.S_ISREG(os.fstat(fd).st_mode):\n        os.close(fd)\n        return None\n', '',
     'test-fleet-canonicals-activity.py::test_a_stop_refuses_a_transcript_that_is_no_file[a-folder]'),
    ('fifo-pid-record', 'a FIFO pid record is opened, and the reader hangs',
     '            if skip_special and not stat.S_ISREG(os.stat(f).st_mode):    # a FIFO would hang the read\n',
     '            if False:\n',
     'test-fleet-canonicals-activity.py::test_a_fifo_pid_record_is_unread_and_hangs_nothing'),
    ('status-cause', 'the snapshot names no cause for an unread activity',
     '        if cause:\n            fields["activityWhy"]', '        if False:\n            fields["activityWhy"]',
     'test-fleet-canonicals-activity.py::test_status_names_why_an_activity_cannot_be_read'),
    # --- ad hoc sessions: each check whole, then its conditions one at a time
    _off("adhoc", "an ad hoc launch outside the fleet root is served", "test_adhoc_serve_refuses_a_planted_dir_outside_the_fleet_root[outside]"),
    _off("adhoc_cap", "the ad hoc cap is not applied", "test_adhoc_cap_refuses_the_next_one"),
    ("adhoc-resolved", "a stored dir holding a link that lands inside the root is served",
     "    if real != d:\n", "    if False:\n", "test_adhoc_serve_refuses_a_planted_dir_with_a_link_inside_the_root"),
    ("adhoc-root-itself", "the fleet root itself is accepted as an ad hoc folder",
     "if real == root or os.path.commonpath([root, real]) != root:", "if os.path.commonpath([root, real]) != root:",
     "test_adhoc_serve_refuses_a_planted_dir_outside_the_fleet_root[the root itself]"),
    ("adhoc-model", "any model is accepted for an ad hoc session",
     "    if model not in accepted:\n", "    if False:\n", "test_adhoc_serve_refuses_a_planted_unknown_model[gpt-5]"),
    ("adhoc-requester", "a seat outside request-any may start an ad hoc session",
     '        if req["requester"] in as_list(ctx.cfg["request-any"]):\n            return None\n        return (f"\'{req[\'requester\']}\' asked to {req[\'verb\']} \'{req[\'name\']}\': an ad hoc',
     '        if True:\n            return None\n        return (f"\'{req[\'requester\']}\' asked to {req[\'verb\']} \'{req[\'name\']}\': an ad hoc',
     "test_adhoc_serve_refuses_a_planted_request_from_outside_request_any"),
    ("adhoc-down-audit", "a down of an adhoc- name the audit does not record is served",
     '    if verb == "down" and not adhoc_launched(name, audit):', '    if False:',
     "test_adhoc_down_of_an_unrecorded_adhoc_name_is_refused"),
    ("adhoc-name-requester", "an ad hoc name naming another requester is served",
     " or not name.startswith(f\"{ADHOC_PREFIX}{req.get('requester')}-\"):", ":",
     "test_adhoc_name_is_reserved_and_names_its_requester"),
    ("adhoc-other-verbs", "an up of an ad hoc session is not refused by name",
     '    elif verb != "down":\n', '    elif False:\n', "test_adhoc_name_takes_no_verb_but_down[up]"),
    ("adhoc-cap-pass", "the cap does not count launches earlier in the same pass",
     '    names |= {str(a.get("name")) for a in ctx.audit', '    names |= set() or {str(a.get("name")) for a in []',
     "test_adhoc_cap_counts_launches_earlier_in_the_same_pass"),
    ("adhoc-kickoff", "the ad hoc kickoff counts as a typed prompt",
     " or ADHOC_LAUNCH_PROMPT.match(text)", "", "test_adhoc_kickoff_is_not_a_typed_prompt"),
    ("record-off", "a recorded launch text counts as a typed prompt",
     "\n            or recorded_launch(text)):", "):", "test_presence_a_recorded_launch_text_is_not_typed"),
    ("record-any-text", "any record hides any text that opens as a launch does",
     "if digest in held.split():", "if held.split():", "test_presence_text_a_human_added_still_counts[typed-after]"),
    ("record-any-opening", "a record hides a text that no launch opens",
     "if not text.startswith(LAUNCH_OPENINGS):", "if False:",
     "test_presence_a_recorded_text_that_no_launch_opens_still_counts"),
    ("record-followed", "the record is read through a link",
     "os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)\n            try:\n                st = os.fstat(fd)\n",
     "os.O_RDONLY | os.O_NONBLOCK)\n            try:\n                st = os.fstat(fd)\n",
     "test_presence_a_record_that_cannot_be_read_counts_the_text_as_typed[a-link]"),
    ("interrupted-off", "an interrupted turn counts as a typed prompt",
     "INTERRUPTED.fullmatch(text) or ", "",
     "test_hold_ignores_what_a_human_did_not_type[an interrupted turn]"),
    ("interrupted-typed-after", "text typed after the interruption line is skipped with it",
     "INTERRUPTED.fullmatch(text)", "INTERRUPTED.match(text)",
     "test_presence_text_a_human_added_still_counts[typed-after-an-interruption]"),
    ("adhoc-prompt-cap", "a planted prompt over the cap passes the shape check",
     '        if len(req["prompt"]) > ADHOC_PROMPT_MAX:\n', '        if False:\n',
     "test_adhoc_serve_refuses_a_planted_prompt_over_the_cap"),
    ("compact-summary", "a compaction's resume turn counts as a typed prompt",
     ' or e.get("isCompactSummary")', "",
     "test_presence_a_compactions_resume_entry_alone_sets_no_mark_and_no_hold[as-seen]"),
    ('display-splitlines', 'the display cuts a transcript line at a separator inside a string',
     'split("\\n")\n    except OSError:\n        return None\n    while lines', 'splitlines()\n    except OSError:\n        return None\n    while lines',
     'test-fleet-canonicals-activity.py::test_a_separator_inside_a_string_cuts_no_transcript_line[u2028]'),
    ('context-splitlines', 'the context figure cuts a transcript line at a separator',
     'TRANSCRIPT_TAIL))\n            tail = fh.read().decode("utf-8", errors="replace").split("\\n")', 'TRANSCRIPT_TAIL))\n            tail = fh.read().decode("utf-8", errors="replace").splitlines()',
     'test-fleet-canonicals-activity.py::test_a_separator_inside_a_reply_does_not_hide_its_context_figure'),
    ('context-overflow', 'a token count that is no number ends the snapshot',
     '(TypeError, ValueError, OverflowError)', '(TypeError, ValueError)',
     'test-fleet-canonicals-activity.py::test_a_token_count_that_is_no_number_ends_no_snapshot'),
    ('torn-newest-line', 'the line before an unparsed newest line reads as the last turn',
     'if i == 0:\n                raise NewestLineUnparsed', 'if False:\n                raise NewestLineUnparsed',
     'test-fleet-canonicals-activity.py::test_a_newest_line_that_cannot_be_parsed_reads_unknown[half-written]'),
    ('torn-cause', 'an unparsed newest line is not named',
     'if ev["torn"]:', 'if False:',
     'test-fleet-canonicals-activity.py::test_a_newest_line_that_cannot_be_parsed_reads_unknown[half-written]'),
    ('torn-subagent', 'a half-written subagent line leaves the earlier reply to finish it',
     'return False        # the newest line is being written', 'continue            # the newest line is being written',
     'test-fleet-canonicals-activity.py::test_a_subagent_whose_newest_line_is_half_written_is_not_finished'),
    ('odd-prompt-passed-over', 'a message that is no object counts as no prompt',
     'content = (e.get("message") or {}).get("content")', 'content = e["message"].get("content") if isinstance(e.get("message"), dict) else None',
     'test-fleet-canonicals-activity.py::test_a_line_that_may_be_a_prompt_refuses_the_stop[a-string-by-the-hub]'),
    ('deep-prompt-passed-over', 'a line too deep to parse counts as no prompt',
     'except ValueError:\n            continue\n        if not isinstance(e, dict) or not typed_prompt_text', 'except (ValueError, RecursionError):\n            continue\n        if not isinstance(e, dict) or not typed_prompt_text',
     'test-fleet-canonicals-activity.py::test_a_line_that_may_be_a_prompt_refuses_the_stop[too-deep-by-the-hub]'),
    ('presence-catches-all', 'a line that may be a prompt in another seat is passed over',
     'except OSError:     # nothing wider', 'except Exception:     # nothing wider',
     'test-fleet-canonicals-activity.py::test_an_odd_line_in_another_seats_transcript_stops_nothing[message-a-string]'),
    ('deep-turn-line', 'a line too deep to parse fails the turn check itself',
     'except RecursionError:\n            return None', 'except ZeroDivisionError:\n            return None',
     'test-fleet-canonicals-activity.py::test_a_reply_too_deep_to_parse_refuses_the_stop'),
    ('reply-shape', 'a reply whose message is no object fails the turn check itself',
     'if not isinstance(message, dict):\n                return None', 'if False:\n                return None',
     'test-fleet-canonicals-activity.py::test_an_odd_reply_in_the_seats_transcript_refuses_its_stop_and_ends_no_pass[a-string]'),
    ('deep-start-line', "a line too deep to parse ends the reading of a transcript's start",
     '(ValueError, AttributeError, RecursionError)', '(ValueError, AttributeError)',
     'test-fleet-canonicals-activity.py::test_a_line_too_deep_to_parse_ends_no_reading_of_the_handoff_check'),
    ('deep-calls-line', 'a line too deep to parse ends the count of tool calls',
     'except (ValueError, RecursionError):\n                    continue\n                if not isinstance(d, dict)', 'except ValueError:\n                    continue\n                if not isinstance(d, dict)',
     'test-fleet-canonicals-activity.py::test_a_line_too_deep_to_parse_ends_no_reading_of_the_handoff_check'),
    ('presence-per-seat', "one seat's unreadable transcript ends the pass",
     'unread.add(name)\n                continue', 'raise',
     'test-fleet-canonicals-activity.py::test_another_seats_unreadable_transcript_stops_no_request'),
    ('presence-unread-refuses', 'a seat whose transcript failed to read is stopped',
     'if req["name"] in P.unread:', 'if False:',
     'test-fleet-canonicals-activity.py::test_a_seats_own_unreadable_transcript_refuses_its_stop[by-the-hub]'),
    ('recent-unread', 'the human-recent check ends the pass on a read that fails',
     'except OSError:\n        return (f"', 'except ZeroDivisionError:\n        return (f"',
     'test-fleet-canonicals-activity.py::test_the_human_recent_check_refuses_a_transcript_it_cannot_read'),
    ('user-active-unread', 'status ends on a transcript that fails to read',
     'except OSError:\n        return "user-active ?"', 'except ZeroDivisionError:\n        return "user-active ?"',
     'test-fleet-canonicals-activity.py::test_status_reads_every_seat_beside_an_unreadable_transcript'),
    ('lost-beside-a-hit', 'another folder that cannot be read spoils a found transcript',
     'if hits:\n        lost = ""', 'if False:\n        lost = ""',
     'test-fleet-canonicals-activity.py::test_a_folder_that_cannot_be_read_changes_nothing_for_a_transcript_that_was_found'),
    ('lost-folder-named', 'the folder that cannot be read is not named',
     'return f": \'{where}\' under', 'return f": a place under',
     'test-fleet-canonicals-activity.py::test_a_folder_that_could_hold_the_transcript_is_named[idle]'),
    ('lost-subagent-folder-named', 'a subagent folder that cannot be read is not named',
     ' + folder_cause(ev["unread_at"])', '',
     'test-fleet-canonicals-activity.py::test_a_folder_that_could_hold_the_transcript_is_named[waiting]'),
    ('session-folder-unread', 'a session folder that cannot be read hides its subagents',
     'unread.append(str(root))\n', 'pass\n',
     'test-fleet-canonicals-activity.py::test_a_session_folder_that_cannot_be_read_never_reads_idle'),
    ('lost-beside-folder', 'a session folder with no transcript that cannot be read is passed over',
     'lost = lost or str(folder / session_id / "subagents")', 'pass',
     'test-fleet-canonicals-activity.py::test_a_session_folder_that_cannot_be_read_is_named_without_a_transcript'),
    ('lost-root', 'a transcripts root that cannot be read is not named',
     'return [], [], str(TRANSCRIPTS)', 'return [], [], ""',
     'test-fleet-canonicals-activity.py::test_a_transcripts_root_that_cannot_be_read_is_named'),
    ('subagents-alone', 'subagents with no main transcript are not seen',
     'beside.append(path)', 'pass',
     'test-fleet-canonicals-activity.py::test_subagent_transcripts_with_no_main_transcript_are_not_idle[unfinished]'),
    ('subagents-alone-cause', 'subagents with no main transcript are not named',
     'if ev["alone"]:', 'if False:',
     'test-fleet-canonicals-activity.py::test_subagent_transcripts_with_no_main_transcript_are_not_idle[unfinished]'),
    ('no-record-cause', 'a live seat with no process record names no cause',
     'if not records:\n        cause', 'if False:\n        cause',
     'test-fleet-canonicals-activity.py::test_a_live_seat_with_no_process_record_names_the_cause'),
    ('shell-ignores-the-turn', 'a shell record reads tasks whatever the turn says',
     '    # A `shell` record says', '    if status == "shell":\n        return "tasks", ""\n    # A `shell` record says',
     'test-fleet-canonicals-activity.py::test_a_shell_record_beside_a_turn_with_no_end_reads_as_the_turn_does[5-working]'),
    ('shell-ended-is-tasks', 'a shell record beside an ended turn reads idle',
     'rest = "tasks" if status == "shell" or ', 'rest = "tasks" if ',
     'test-fleet-canonicals-activity.py::test_shell_is_tasks'),
    ('shell-dates-work', "a shell record's time dates the start of work",
     'in ("idle", "shell"):', 'in ("idle",):',
     'test-fleet-canonicals-activity.py::test_a_shell_records_time_never_dates_the_start_of_work'),
    ('record-name', 'a record named with a superscript ends the pass',
     'if not re.fullmatch(r"[0-9]+", path.stem):', 'if not path.stem.isdigit():',
     'test-fleet-canonicals-activity.py::test_an_odd_record_name_ends_no_pass[superscript]'),
    ('one-pid-snapshot', 'of two record files with one pid the last shows',
     'activity_fields(seat_records(name, records, listed),', 'activity_fields([by_pid[p] for p, _s, _d in entries],',
     'test-fleet-canonicals-activity.py::test_two_record_files_with_one_pid_read_as_the_busier'),
    ('one-pid-notice', 'the notice takes the last of two record files with one pid',
     'live = seat_records(name, records, listed)\n', 'live = [{d["pid"]: d for _f, d in records}[p] for p, _s, _d in live_pid_entries(name, records, listed)]\n',
     'test-fleet-canonicals-activity.py::test_the_notice_takes_the_busier_of_two_record_files'),
    ('unread-shown', 'presence show names no unread seat',
     'for n in sorted(unread)]', 'for n in []]',
     'test-fleet-canonicals-activity.py::test_presence_show_names_a_seat_whose_transcript_cannot_be_read'),
    ('notice-shell', 'the notice follows the activity, not the record',
     'return any(r.get("status") == "shell" for r in live) or ', 'return ',
     'test-fleet-canonicals-activity.py::test_by_hand_the_verb_names_a_shell_record_whatever_the_transcript_says[down-open]'),
    ('shell-quiet-moves-work', 'quiet time in an open turn moves the start of work',
     'previous != "working" and not resumed', 'previous != "working"',
     'test-fleet-canonicals-activity.py::test_quiet_time_inside_an_open_turn_does_not_move_working_since[read-throughout]'),
    ('shell-open-forgotten', 'an unread pass forgets that the turn was open',
     '"statusTime", "openTurn")', '"statusTime")',
     'test-fleet-canonicals-activity.py::test_quiet_time_inside_an_open_turn_does_not_move_working_since[an-unread-pass-between]'),
    ('shell-ended-kept', 'a turn after an ended one is taken as the same',
     'any(r["openTurn"] and ', 'any(',
     'test-fleet-canonicals-activity.py::test_a_turn_after_an_ended_one_moves_working_since_under_a_shell_record'),
    ('record-number', 'a number no process can have keeps a seat unknown',
     'if len(path.stem.lstrip("0")) > 9:', 'if False:',
     'test-fleet-canonicals-activity.py::test_a_number_no_process_can_have_is_never_asked_of_the_system[ten-digits]'),
    ('deep-record-snapshot', 'a record nested too deep ends the snapshot',
     '            if not skip_special:\n                raise', '            if True:\n                raise',
     'test-fleet-canonicals-activity.py::test_a_record_nested_too_deep_to_parse_is_unreadable_and_ends_no_snapshot'),
    ('deep-record-runner', 'the runner leaves a record nested too deep out',
     '            if not skip_special:\n                raise', '            if False:\n                raise',
     'test-fleet-canonicals-activity.py::test_the_runner_reads_a_record_nested_too_deep_as_before'),
]


@pytest.fixture
def mutant_dir():
    """A directory under $TMPDIR as given, removed afterwards (pytest's own tmp_path would leave a
    pytest-of-<user> directory behind in $TMPDIR)."""
    d = Path(tempfile.mkdtemp(prefix="fcq-mutant-", dir=ORIGINAL_TMP))
    yield d
    shutil.rmtree(d, ignore_errors=True)


# The breaks in fleet-wait, whose wording for an unread source the queue's evidence feeds. The suite under
# the break reads the copy's path from FLEET_WAIT_BIN.
WAIT_MUTANTS = [
    ("wait-unread-source", "fleet-wait claims the idle watch while a source cannot be read",
     "                unread = self.idle.unread()\n", '                unread = ""\n',
     "test-fleet-canonicals-activity.py::test_fleet_wait_claims_no_idle_watch_while_a_source_cannot_be_read[a-bad-record-False]"),
]


# The same for `fleet-canonicals` itself.
TOOL_MUTANTS = [
    ("user-active-unread-many", "status ends on an unreadable transcript of a seat with several sessions",
     "            except OSError:\n                return \"  user-active ?\"",
     "            except ZeroDivisionError:\n                return \"  user-active ?\"",
     "test-fleet-canonicals-activity.py::test_status_reads_every_seat_beside_an_unreadable_transcript"),
]

# The programs beside the queue that have breaks: the list, the file, and the variable that names the copy.
BESIDE = ((WAIT_MUTANTS, "executable_fleet-wait", "FLEET_WAIT_BIN"),
          (TOOL_MUTANTS, "executable_fleet-canonicals", "FLEET_CANONICALS_UNDER_TEST"))


@pytest.mark.mutant
@pytest.mark.parametrize("name,description,find,replace,test", MUTANTS + WAIT_MUTANTS + TOOL_MUTANTS,
                         ids=[m[0] for m in MUTANTS + WAIT_MUTANTS + TOOL_MUTANTS])
def test_mutant_is_caught(mutant_dir, name, description, find, replace, test):
    beside = next(((BIN / file, var) for table, file, var in BESIDE if name in [m[0] for m in table]), None)
    mutant = make_mutant(mutant_dir, find, replace, beside[0] if beside else None)
    queue, extra = (QUEUE_SRC, {beside[1]: str(mutant)}) if beside else (mutant, None)
    status, output = run_one_test(test, queue, mutant_dir, extra)
    judge_mutant(status, output, name, description, test)


@pytest.mark.mutant
def test_mutant_harness_passes_an_unchanged_copy(mutant_dir):
    copy = mutant_dir / "fleet-canonicals-queue-copy"
    shutil.copy2(QUEUE_SRC, copy)
    place_siblings(mutant_dir)
    assert {"fleet-decl", "fleet-stop"} <= set(queue_siblings())
    status, output = run_one_test("test_serve_paused", copy, mutant_dir)
    assert status == 0 and re.search(r"\b1 passed\b", output), output[-3000:]


@pytest.mark.mutant
def test_mutant_fixture_refuses_a_replacement_that_changes_nothing(mutant_dir):
    with pytest.raises(pytest.fail.Exception, match="occurs 0 times"):
        make_mutant(mutant_dir, "text that is not in the queue", "x")
    with pytest.raises(pytest.fail.Exception, match="changed nothing"):
        make_mutant(mutant_dir, "VERB_TIMEOUT = 600", "VERB_TIMEOUT = 600")


if __name__ == "__main__":
    # pytest-xdist runs the cases on several workers. The landing lane is `-m "not mutant"` rather
    # than a plugin object, because each worker collects for itself and needs the same selection.
    # apply-suites.py's share of the CPUs when it runs this suite beside others; alone, up to 8.
    workers = os.environ.get("DOTFILES_SUITE_WORKERS") or str(min(8, os.cpu_count() or 2))
    lane = [] if os.environ.get("RUN_MUTANTS") == "1" else ["-m", "not mutant"]
    # pytest (and xdist) make a pytest-of-<user> directory under $TMPDIR for tmp_path; this file
    # does not use tmp_path, so its basetemp is one directory of its own, removed afterwards.
    base = tempfile.mkdtemp(prefix="fcq-basetemp-", dir=ORIGINAL_TMP)
    try:
        status = pytest.main([__file__, "-q", "-p", "no:cacheprovider", "--basetemp", base,
                              "-o", "markers=mutant: a mutant meta-test, run in the landing lane only",
                              "-n", workers, *lane, *sys.argv[1:]])
    finally:
        shutil.rmtree(base, ignore_errors=True)
    sys.exit(status)


# ================================================================= status's user-active reading
# `status` shows each live seat's time since a human typed to it, so the hub can see a seat a human is
# working with (director-canonical's proposal of 2026-12-06 12:32). The same reading the hold uses.

def test_user_active_reads_the_last_typed_prompts_age(fleet):
    _idle_alpha(fleet, [_typed(3600), _typed(180)])
    assert fleet.q.user_active("s-hu", time.time()) == "user-active 3m ago"


def test_user_active_reads_hours_past_two(fleet):
    _idle_alpha(fleet, [_typed(3 * 3600 + 60)])
    assert fleet.q.user_active("s-hu", time.time()) == "user-active 3h ago"


def test_user_active_does_not_count_a_seats_kickoff(fleet):
    kickoff = dict(NOT_TYPED[-1][1], timestamp=_iso(time.time() - 60))
    _idle_alpha(fleet, [kickoff])
    assert fleet.q.user_active("s-hu", time.time()) == "user-active none", \
        "a seat whose only prompt is its kickoff reads none"


def test_user_active_with_no_transcript_reads_unknown(fleet):
    assert fleet.q.user_active("s-nobody", time.time()) == "user-active ?"
    assert fleet.q.user_active("", time.time()) == "user-active ?"


def _tool_output(ago, kb):
    """A tool result of about `kb` kilobytes: what a seat reviewing pull requests writes between prompts."""
    return {"type": "user", "isSidechain": False, "timestamp": _iso(time.time() - ago),
            "message": {"role": "user", "content": [{"type": "tool_result", "content": "x" * (kb * 1024)}]}}


# 2026-12-06 18:27 to 19:06: `status` read a seat its human was working with as `user-active none`,
# because about 500 KB of pull-request output followed each prompt within two minutes and the reading
# looked only at the transcript's last 512 KB. The reading goes back as far as the last typed prompt.
def test_user_active_finds_a_prompt_behind_more_than_the_tail_of_tool_output(fleet):
    _idle_alpha(fleet, [_typed(180)] + [_tool_output(170 - i, 100) for i in range(8)])
    assert fleet.q.user_active("s-hu", time.time()) == "user-active 3m ago", \
        "a prompt with 800 KB of tool output after it is still found"


@pytest.mark.parametrize("verb", ["down", "refresh"])
def test_hold_holds_a_prompt_behind_more_than_the_tail_of_tool_output(fleet, verb):
    _idle_alpha(fleet, [_typed(180)] + [_tool_output(170 - i, 100) for i in range(8)])
    req = {"verb": verb, "name": "alpha-canonical", "requester": "director-canonical"}
    held = fleet.q.check_human_recent(req, fleet.q.Pass(fleet.q.config()), Path("x"))
    assert isinstance(held, fleet.q.Wait), "a recent prompt behind 800 KB of tool output holds the %s: %r" % (verb, held)


def test_transcript_lines_backward_rejoins_lines_cut_by_a_chunk(fleet):
    # Chunks of 7 bytes cut nearly every line; each must come back whole, newest first.
    _idle_alpha(fleet, [_typed(180), _tool_output(170, 1)])
    want = (fleet.transcripts / "s-hu.jsonl").read_bytes().split(b"\n")[::-1]
    assert list(fleet.q.transcript_lines_backward("s-hu", chunk=7)) == want


# ================================================================= the presence mark
# One mark names the seat the human is in. It is computed on each read and stored nowhere: from the human's
# typed prompts in each seat's transcript, and from `set` and `clear` records each writer appends to its own
# `<request root>/<writer>/presence.jsonl` (the writer is the folder, never the record). It is live for 15
# minutes from the seat's last clock start (a typed prompt, or an accepted `set`). While a seat holds it,
# `follow`, `request refresh` and `request down` for that seat are refused, and the runner refuses the same
# at take-up. Every case here dates its prompts and records in the past: nothing waits on the clock.

def _seat_prompted(fleet, name, session, ago, entries=()):
    """A live seat NAME whose session holds one typed prompt AGO seconds back, after a session that began
    two hours ago. `entries` are further transcript entries (oldest first) placed after the prompt."""
    t = time.time()
    fleet.live_row("pm-" + session, name, "idle", session)
    start = {"type": "assistant", "isSidechain": False, "timestamp": _iso(t - 7200),
             "message": {"role": "assistant", "stop_reason": "end_turn"}}
    _prompted(fleet, session, [start] + ([_typed(ago)] if ago is not None else []) + list(entries))


def _pm_record(fleet, writer, verb, name, ago, **extra):
    """A record appended to WRITER's own presence file as a hand would write it, dated AGO seconds back
    (negative: ahead of the clock)."""
    d = fleet.Q / writer
    d.mkdir(parents=True, exist_ok=True)
    with open(d / "presence.jsonl", "a") as fh:
        fh.write(json.dumps(dict({"verb": verb, "name": name, "time": int(time.time()) - ago}, **extra)) + "\n")


def _presence(fleet, *argv):
    return fleet.fc("presence", *argv)


def _status_of(fleet, name):
    r = fleet.fc("status")
    return next((l for l in r.out.splitlines() if l.startswith(name)), "")


def _present(fleet, name):
    """The `present Nm` that status shows on NAME's line, or None."""
    m = re.search(r"present (\d+)m", _status_of(fleet, name))
    return int(m.group(1)) if m else None


def _show_head(fleet):
    return _presence(fleet, "show").out.splitlines()[0]


# A compaction's resume turn is a `user` entry Claude Code writes. Its shape, with made-up text. The cases vary
# the text, the content's form and the display flag, so only `isCompactSummary` tells it from a typed prompt.
def _compacted(ago, text="Made-up summary of the earlier work.", blocks=False, display_flag=True):
    """The boundary line and the resume entry of one compaction, AGO seconds back."""
    at = _iso(time.time() - ago)
    return [{"type": "system", "subtype": "compact_boundary", "isSidechain": False, "timestamp": at,
             "compactMetadata": {"trigger": "auto"}},
            dict({"type": "user", "isSidechain": False, "isCompactSummary": True, "timestamp": at,
                  "message": {"role": "user", "content": [{"type": "text", "text": text}] if blocks else text}},
                 **({"isVisibleInTranscriptOnly": True} if display_flag else {}))]


def _held(fleet):
    """What the fallback hold says of a `down` of alpha, its handoff pointer recorded before every prompt."""
    _pointer_set_at(fleet, "alpha-canonical", int(time.time()) - 3700)
    req = {"verb": "down", "name": "alpha-canonical"}
    return fleet.q.check_human_recent(req, fleet.q.Pass(fleet.q.config()), Path("x"))


@pytest.mark.parametrize("shape", [{}, {"text": "Another made-up recap.", "blocks": True, "display_flag": False}],
                         ids=["as-seen", "text-blocks"])
def test_presence_a_compactions_resume_entry_alone_sets_no_mark_and_no_hold(fleet, shape):
    _seat_prompted(fleet, "alpha-canonical", "s-a", None, _compacted(60, **shape))
    assert _present(fleet, "alpha-canonical") is None and _show_head(fleet) == "presence: none", \
        "nobody typed a compaction's resume turn: %s" % fleet.fc("status").out
    assert "user-active none" in _status_of(fleet, "alpha-canonical"), _status_of(fleet, "alpha-canonical")
    assert _held(fleet) is None, "and it holds no down: %r" % _held(fleet)


def test_presence_a_compaction_leaves_the_clock_at_the_typed_prompt(fleet):
    _seat_prompted(fleet, "alpha-canonical", "s-a", 240, _compacted(10))
    line = _status_of(fleet, "alpha-canonical")
    assert "user-active 4m ago" in line and "present 4m" in line, "the clock stays at his prompt: %s" % line
    held = _held(fleet)
    assert isinstance(held, fleet.q.Wait) and "4m ago" in held, "and so does the hold: %r" % held


def test_presence_a_typed_prompt_after_a_compaction_starts_the_clock(fleet):
    _seat_prompted(fleet, "alpha-canonical", "s-a", None, _compacted(600))
    assert _present(fleet, "alpha-canonical") is None, \
        "no clock runs until he types: %s" % fleet.fc("status").out
    # His prompt carries the field as false: the field's value decides, not its presence.
    _seat_prompted(fleet, "alpha-canonical", "s-a", None, _compacted(600) + [_typed(180, isCompactSummary=False)])
    assert _present(fleet, "alpha-canonical") == 3, "his first prompt after it starts the clock: %s" % fleet.fc("status").out
    held = _held(fleet)
    assert isinstance(held, fleet.q.Wait) and "3m ago" in held, held


def test_presence_one_mark_names_at_most_one_seat(fleet):
    _seat_prompted(fleet, "alpha-canonical", "s-a", 600)
    _seat_prompted(fleet, "beta-canonical", "s-b", 120)
    assert (_present(fleet, "alpha-canonical"), _present(fleet, "beta-canonical")) == (None, 2), \
        "two seats were prompted: only the later holds the mark: %s" % fleet.fc("status").out
    # A prompt to the director moves the mark there, and off the seat he was in: the director is a seat.
    _seat_prompted(fleet, "director-canonical", "s-d", 30)
    assert (_present(fleet, "beta-canonical"), _present(fleet, "director-canonical")) == (None, 0), \
        "a prompt to the director moves the mark to the director: %s" % fleet.fc("status").out
    # Setting it for a second seat moves it there.
    r = _presence(fleet, "set", "alpha-canonical", "--as", HUB)
    assert r.status == 0, r
    assert (_present(fleet, "alpha-canonical"), _present(fleet, "director-canonical")) == (0, None), \
        "setting the mark for alpha moves it off the director: %s" % fleet.fc("status").out
    assert _show_head(fleet).startswith("presence: alpha-canonical"), _presence(fleet, "show").out


def test_presence_a_typed_prompt_sets_the_mark_and_nothing_else_does(fleet):
    _seat_prompted(fleet, "alpha-canonical", "s-a", 180)
    assert _present(fleet, "alpha-canonical") == 3, "a typed prompt to a listed seat sets its mark: %s" % fleet.fc("status").out
    # What the human did not type sets nothing: each kind the hold ignores, dated a minute ago, on beta.
    for label, entry in NOT_TYPED:
        _seat_prompted(fleet, "beta-canonical", "s-b", None, [dict(entry, timestamp=_iso(time.time() - 60))])
        assert _present(fleet, "beta-canonical") is None and _present(fleet, "alpha-canonical") == 3, \
            "%s does not set the mark: %s" % (label, fleet.fc("status").out)
    # A session that runs under no seat's name changes no mark, whatever was typed to it.
    (fleet.state / "stranger.handoff").write_text("a pointer\n# set-at 1\n")
    _seat_prompted(fleet, "stranger", "s-x", 10)
    assert _present(fleet, "alpha-canonical") == 3 and "stranger" not in _presence(fleet, "show").out, \
        "a prompt to a session with no seat's name changes no mark: %s" % _presence(fleet, "show").out
    # A seat the list omits (LIVE-UNLISTED) is read from the snapshot's session ids, as status reads its user-active.
    _seat_prompted(fleet, "gamma-canonical", "s-g", 60)
    fleet.edit_rows(lambda r: r.update(live=False) if r["name"] == "gamma-canonical" else None)
    fleet.write_snapshot(5, "gamma-canonical", "live", "pid 9999 (fixture)", sessionIds=["s-g"])
    line = _status_of(fleet, "gamma-canonical")
    assert "LIVE-UNLISTED" in line and "present 1m" in line and _present(fleet, "alpha-canonical") is None, \
        "a LIVE-UNLISTED seat holds the mark its prompt set: %s" % fleet.fc("status").out


def test_presence_set_and_clear_verbs(fleet):
    r = _presence(fleet, "set", "alpha-canonical", "--as", "alpha-canonical")
    assert r.status == 0 and _present(fleet, "alpha-canonical") == 0, "a seat sets its own mark: %s" % r
    recs = [json.loads(l) for l in (fleet.Q / "alpha-canonical" / "presence.jsonl").read_text().splitlines()]
    assert [(x["verb"], x["name"]) for x in recs] == [("set", "alpha-canonical")], recs
    # A seat that names another seat is refused, and writes nothing.
    for verb in ("set", "clear"):
        r = _presence(fleet, verb, "beta-canonical", "--as", "alpha-canonical")
        assert r.status != 0 and "request-any" in r.out, "a seat may %s only its own mark (rc=%s): %s" % (verb, r.status, r.out)
    assert len((fleet.Q / "alpha-canonical" / "presence.jsonl").read_text().splitlines()) == 1, "the refusals wrote nothing"
    assert not (fleet.Q / "beta-canonical" / "presence.jsonl").exists()
    # A requester in request-any sets and clears any seat's.
    assert _presence(fleet, "set", "beta-canonical", "--as", HUB).status == 0
    assert _present(fleet, "beta-canonical") == 0, "request-any sets another seat's mark: %s" % fleet.fc("status").out
    assert _presence(fleet, "clear", "beta-canonical", "--as", HUB).status == 0
    assert _present(fleet, "beta-canonical") is None, "request-any clears another seat's mark: %s" % fleet.fc("status").out
    # Its own mark, a seat clears at any time; the record is in its own folder.
    _presence(fleet, "set", "gamma-canonical", "--as", "gamma-canonical")
    assert _presence(fleet, "clear", "gamma-canonical", "--as", "gamma-canonical").status == 0
    assert _present(fleet, "gamma-canonical") is None
    r = _presence(fleet, "set", "nobody-canonical", "--as", HUB)
    assert r.status != 0, "a name the fleet record does not declare here is refused: %s" % r


def test_presence_the_clock_starts_at_the_set_and_again_at_each_prompt(fleet):
    _pm_record(fleet, HUB, "set", "alpha-canonical", 600)
    assert _present(fleet, "alpha-canonical") == 10, "the age is the time since the set: %s" % fleet.fc("status").out
    _seat_prompted(fleet, "alpha-canonical", "s-a", 120)
    assert _present(fleet, "alpha-canonical") == 2, "a prompt of his starts the clock again: %s" % fleet.fc("status").out
    _pm_record(fleet, HUB, "set", "beta-canonical", 420)
    assert _present(fleet, "beta-canonical") is None and _present(fleet, "alpha-canonical") == 2, \
        "an older set does not take the mark from a newer prompt: %s" % fleet.fc("status").out
    assert _presence(fleet, "set", "beta-canonical", "--as", HUB).status == 0
    assert _present(fleet, "beta-canonical") == 0, "a new set starts the clock again: %s" % fleet.fc("status").out


@pytest.mark.parametrize("ago,live", [(840, True), (960, False)])
def test_presence_a_mark_older_than_fifteen_minutes_is_ended(fleet, ago, live):
    _seat_prompted(fleet, "alpha-canonical", "s-a", ago)
    got = _present(fleet, "alpha-canonical")
    assert got == (ago // 60 if live else None), \
        "a prompt %ds old: the mark is %s (status shows %r): %s" % (ago, "live" if live else "ended", got, fleet.fc("status").out)
    head = _show_head(fleet)
    assert head.startswith("presence: alpha-canonical") if live else head == "presence: none", head


def test_presence_a_live_mark_refuses_follow_and_requests_to_stop_or_refresh(fleet, monkeypatch):
    _seat_prompted(fleet, "alpha-canonical", "s-a", 180)
    for verb in ("refresh", "down"):
        r = fleet.request(verb, "alpha-canonical", "--reason", "x", "--as", HUB)
        assert r.status == 1 and "alpha-canonical" in r.out and "3m" in r.out and "ask again" in r.out.lower(), \
            "request %s is refused, naming the seat and the age and telling the requester to ask again (rc=%s): %s" % (verb, r.status, r.out)
        assert not fleet.queued(), "request %s queued nothing" % verb
    # The seat's own request passes its mark (nothing was typed after it).
    r = fleet.request("down", "alpha-canonical", "--reason", "x", "--as", "alpha-canonical")
    assert r.status == 0 and len(fleet.queued()) == 1, "a seat's own request passes its mark: %s" % r
    for p in fleet.queued():
        p.unlink()
    # The mark moves to beta: alpha's request is no longer refused.
    _seat_prompted(fleet, "beta-canonical", "s-b", 5)
    r = fleet.request("down", "alpha-canonical", "--reason", "x", "--as", HUB)
    assert r.status == 0 and len(fleet.queued()) == 1, "a request for a seat with no mark is queued: %s" % r
    for p in fleet.queued():
        p.unlink()
    # follow: refused before anything is placed or queued.
    _follow_setup(fleet, monkeypatch, LINE1)
    _type_to_follow_seat(fleet, 1)
    r = _follow(fleet, "alpha-canonical", "--as", HUB, "--wait", "0.2")
    assert r.status == 1 and "presence mark" in r.out and "0m old" in r.out and "ask again" in r.out.lower(), \
        "follow is refused by the mark, naming the age (rc=%s): %s" % (r.status, r.out)
    assert not fleet.queued() and fleet.place_log.read_text() == "", "follow queued and placed nothing"


def _type_to_follow_seat(fleet, ago):
    """The human types to the seat `_follow_setup` made, AGO seconds back: one more line in its transcript, which
    still begins in 2026-11, before the handoff the follow gate reads."""
    with open(fleet.transcripts / "s-fw.jsonl", "a") as fh:
        fh.write(json.dumps(_typed(ago)) + "\n")


def _mark_alpha(fleet, ago):
    """alpha idle with one typed prompt AGO seconds back (the session `_idle_alpha` makes)."""
    _idle_alpha(fleet, [_typed(ago)])


def test_presence_the_runner_refuses_at_take_up_whenever_the_request_was_queued(fleet):
    fleet.set_config("request-limit-canonical = 10")
    _mark_alpha(fleet, 180)
    for rid, verb, age in (("r-pm1", "down", 0), ("r-pm2", "refresh", 500)):
        fleet.plant(rid, verb, "alpha-canonical", HUB, age=age)
        fleet.serve()
        fleet.expect(rid, "refused", "presence", "a live mark refuses the request at take-up, queued now or minutes ago")
    detail = fleet.result("r-pm1", "detail")
    assert "alpha-canonical" in detail and "3m" in detail and "ask again" in detail.lower(), detail
    assert not fleet.qp("r-pm1", "request").exists() and "rm hu000001" not in fleet.claude_calls(), \
        "a refused request is consumed (none is held to run when the mark ends) and nothing ran"
    # The same seat once the mark has ended: the request runs.
    _mark_alpha(fleet, 960)
    fleet.plant("r-pm3", "down", "alpha-canonical", HUB)
    fleet.serve()
    fleet.expect("r-pm3", "done", "", "a mark that has ended refuses nothing")


def test_presence_a_seats_own_request_passes_unless_he_typed_after_it_was_queued(fleet):
    _mark_alpha(fleet, 400)
    fleet.plant("r-pm4", "down", "alpha-canonical", "alpha-canonical", age=60)
    fleet.serve()
    fleet.expect("r-pm4", "done", "", "a seat's own request passes its mark when his last prompt came before the request")
    _mark_alpha(fleet, 120)
    fleet.plant("r-pm5", "down", "alpha-canonical", "alpha-canonical", age=400)
    fleet.serve()
    fleet.expect("r-pm5", "refused", "presence", "a seat's own request is refused when he typed to it after it was queued")
    assert "after" in fleet.result("r-pm5", "detail"), fleet.result("r-pm5", "detail")


def test_presence_human_ok_passes_the_mark_from_request_any_only(fleet):
    _mark_alpha(fleet, 480)          # the mark is live (8m) and the 5-minute hold is over
    r = fleet.request("down", "alpha-canonical", "--reason", "x", "--as", HUB, "--human-ok")
    assert r.status == 0 and "--human-ok passed the presence mark" in r.out and "alpha-canonical" in r.out and "8m" in r.out, \
        "request-any passes the mark, and the command says so before it acts (rc=%s): %s" % (r.status, r.out)
    assert r.out.index("--human-ok passed") < r.out.index("queued"), "the line comes before the action: %s" % r.out
    fleet.serve()
    rid = next(a["id"] for a in fleet.audit_lines())
    fleet.expect(rid, "done", "", "the runner accepts the flag from a requester in request-any")
    # The flag is accepted only from request-any: the same field in a seat's own request changes nothing.
    _mark_alpha(fleet, 120)
    fleet.plant("r-pm6", "down", "alpha-canonical", "alpha-canonical", age=400)
    doc = json.loads(fleet.qp("r-pm6", "request").read_text())
    fleet.qp("r-pm6", "request").write_text(json.dumps(dict(doc, human_ok=True)))
    fleet.serve()
    fleet.expect("r-pm6", "refused", "presence", "a request-any list that does not name the requester does not pass the flag")
    # A plain terminal's refresh and down are never refused, and print the line.
    _mark_alpha(fleet, 180)
    r = fleet.fc("down", "--dry-run", "alpha-canonical")
    assert "presence mark of 'alpha-canonical' (3m old) is live" in r.out and "Nothing was" not in r.out, \
        "a terminal's down prints the mark line and is not refused (rc=%s): %s" % (r.status, r.out)


def test_presence_status_shows_the_age_in_whole_minutes_on_the_seats_line(fleet):
    _seat_prompted(fleet, "alpha-canonical", "s-a", 200)
    _seat_prompted(fleet, "beta-canonical", "s-b", 3000)
    line = _status_of(fleet, "alpha-canonical")
    assert re.search(r"OK .*present 3m", line), "the live mark is on its seat's line, in whole minutes: %s" % line
    assert "present" not in _status_of(fleet, "beta-canonical") and "present" not in _status_of(fleet, "gamma-canonical"), \
        "a seat with no live mark shows nothing for it: %s" % fleet.fc("status").out


def test_presence_a_seat_may_set_itself_once_for_each_prompt_of_his(fleet):
    # Hand-written records count as the tool's: of two sets since his last prompt, only the first is read.
    _pm_record(fleet, "beta-canonical", "set", "beta-canonical", 600)
    _pm_record(fleet, "beta-canonical", "set", "beta-canonical", 60)
    assert _present(fleet, "beta-canonical") == 10, \
        "the second hand-written set since his last prompt is ignored: %s" % fleet.fc("status").out
    assert "ignored" in _presence(fleet, "show").out, _presence(fleet, "show").out
    # His next prompt allows one more.
    _seat_prompted(fleet, "beta-canonical", "s-b", 30)
    assert _presence(fleet, "set", "beta-canonical", "--as", "beta-canonical").status == 0
    # The tool: one set, then none until he types again.
    _seat_prompted(fleet, "alpha-canonical", "s-a", 1200)
    r = _presence(fleet, "set", "alpha-canonical", "--as", "alpha-canonical")
    assert r.status == 0, r
    r = _presence(fleet, "set", "alpha-canonical", "--as", "alpha-canonical")
    assert r.status == 1 and "prompt" in r.out, "a second set before his next prompt is refused, naming the prompt (rc=%s): %s" % (r.status, r.out)
    assert len((fleet.Q / "alpha-canonical" / "presence.jsonl").read_text().splitlines()) == 1, "the refused set wrote nothing"
    # A requester in request-any is not limited, for itself or another seat.
    for _ in range(2):
        assert _presence(fleet, "set", HUB, "--as", HUB).status == 0
    for _ in range(2):
        assert _presence(fleet, "set", "alpha-canonical", "--as", HUB).status == 0


LINE_LIVE_1 = LINE_LIVE


@pytest.mark.parametrize("held,marked,names", [
    (True, False, ("handoff line",)),
    (False, True, ("presence mark",)),
    (True, True, ("handoff line", "presence mark")),
    (False, False, ()),
])
def test_presence_the_human_ok_line_names_each_guard_it_passed(fleet, monkeypatch, held, marked, names):
    _follow_setup(fleet, monkeypatch, LINE_LIVE if held else LINE1)
    if marked:
        _type_to_follow_seat(fleet, 60)
    r = _follow(fleet, "alpha-canonical", "--as", HUB, "--human-ok", "--wait", "0")
    assert r.status == 0, r
    said = [l for l in r.out.splitlines() if "--human-ok passed" in l]
    if not names:
        assert said == [], "with no guard to pass the flag says nothing: %s" % r.out
        return
    assert len(said) == 1, "one line, before the action: %s" % r.out
    for guard in ("handoff line", "presence mark"):
        assert (guard in said[0]) == (guard in names), "the line names exactly the guards it passed %s: %s" % (names, said[0])
    assert r.out.index(said[0]) < r.out.index("queued"), r.out


def test_presence_a_record_dated_ahead_of_the_clock_is_ignored(fleet):
    _pm_record(fleet, "alpha-canonical", "set", "alpha-canonical", -600)
    assert _present(fleet, "alpha-canonical") is None and _show_head(fleet) == "presence: none", \
        "a set dated ten minutes ahead holds nothing: %s" % _presence(fleet, "show").out
    assert "ahead" in _presence(fleet, "show").out, _presence(fleet, "show").out
    _pm_record(fleet, HUB, "set", "beta-canonical", -600)
    assert _present(fleet, "beta-canonical") is None, "nor does a request-any writer's: %s" % fleet.fc("status").out
    _pm_record(fleet, "gamma-canonical", "set", "gamma-canonical", 60)      # the control: the same record, in the past
    assert _present(fleet, "gamma-canonical") == 1, fleet.fc("status").out


def test_presence_a_link_at_the_presence_file_reads_as_no_records_and_is_named(fleet):
    target = fleet.T / "elsewhere.jsonl"
    target.write_text(json.dumps({"verb": "set", "name": "alpha-canonical", "time": int(time.time()) - 60}) + "\n")
    (fleet.Q / "alpha-canonical").mkdir(parents=True)
    os.symlink(target, fleet.Q / "alpha-canonical" / "presence.jsonl")
    assert _present(fleet, "alpha-canonical") is None and _show_head(fleet) == "presence: none", \
        "a link reads as no records: %s" % _presence(fleet, "show").out
    shown = _presence(fleet, "show").out
    assert re.search(r"alpha-canonical/presence\.jsonl.*link", shown), "show names the link: %s" % shown
    # The writer does not follow it either.
    before = target.read_text()
    r = _presence(fleet, "set", "alpha-canonical", "--as", "alpha-canonical")
    assert r.status == 1 and target.read_text() == before, "set refuses to write through a link (rc=%s): %s" % (r.status, r.out)
    # The control: the same record in a regular file is read.
    (fleet.Q / "alpha-canonical" / "presence.jsonl").unlink()
    shutil.copy(target, fleet.Q / "alpha-canonical" / "presence.jsonl")
    assert _present(fleet, "alpha-canonical") == 1, fleet.fc("status").out


def test_presence_a_hard_link_at_the_presence_file_reads_as_no_records_and_is_named(fleet):
    # A second name for one file, made in the test's own folder: the reader takes a file with one link only,
    # so a seat cannot hand another folder's records to the reader under its own name, and the writer refuses it.
    target = fleet.T / "elsewhere.jsonl"
    target.write_text(json.dumps({"verb": "set", "name": "alpha-canonical", "time": int(time.time()) - 60}) + "\n")
    (fleet.Q / "alpha-canonical").mkdir(parents=True)
    os.link(target, fleet.Q / "alpha-canonical" / "presence.jsonl")
    assert _present(fleet, "alpha-canonical") is None and _show_head(fleet) == "presence: none", \
        "a hard link reads as no records: %s" % _presence(fleet, "show").out
    shown = _presence(fleet, "show").out
    assert re.search(r"alpha-canonical/presence\.jsonl.*2 names for one file", shown), "show names the link: %s" % shown
    before = target.read_text()
    r = _presence(fleet, "set", "alpha-canonical", "--as", "alpha-canonical")
    assert r.status == 1 and target.read_text() == before, "set refuses to write to a hard link (rc=%s): %s" % (r.status, r.out)
    # The control: the second name gone, the same file with one link is read.
    target.unlink()
    assert _present(fleet, "alpha-canonical") == 1, fleet.fc("status").out


def test_presence_a_terminals_refresh_is_not_refused_and_prints_the_mark_line(fleet):
    # The direct verb never checks the mark (a person at a terminal acts on their own word); it says the mark is live.
    _mark_alpha(fleet, 180)
    r = fleet.fc("refresh", "--dry-run", "--force", "fixture", "alpha-canonical")
    assert "presence mark of 'alpha-canonical' (3m old) is live" in r.out and "a refresh run from a terminal" in r.out \
        and "Nothing was queued" not in r.out, "a terminal's refresh prints the mark line (rc=%s): %s" % (r.status, r.out)
    # The runner's own run of the verb has already decided, so the line is left out there.
    r = fleet.fc("refresh", "--dry-run", "--force", "fixture", "alpha-canonical", env={"FLEET_VERB_FROM_RUNNER": "1"})
    assert "presence mark of 'alpha-canonical'" not in r.out, "the runner's refresh prints no mark line (rc=%s): %s" % (r.status, r.out)
