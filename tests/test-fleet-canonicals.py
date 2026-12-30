#!/usr/bin/env -S uv run --script
# /// script
# requires-python = ">=3.15"
# dependencies = ["pytest==8.4.2", "pytest-xdist==3.8.0"]
# ///
"""Tests for `fleet-canonicals` (home/private_dot_local/bin/executable_fleet-canonicals, a Python entry point): the roster
and status verbs, dedupe, the handoff pointer and the freshness gate, `up`, `down`, `refresh`,
`resume`, `clean`, `init`, the per-launch temp roots, the launch environment, and the autostart
setting. The request queue is tests/test-fleet-canonicals-requests.py's.

Run: python3 tests/apply-suites.py run suite-fleet-canonicals
 or: uv run --script tests/test-fleet-canonicals.py [-k <pattern>]

Every case drives the real tool as a process (`fleet-canonicals <verb> ...`, run by its path), the way a user or
a launcher does. Nothing here reaches a real session or real state: the fleet record, the state
directory, the sessions listing (`claude agents --json`, injected through $FLEET_AGENTS_JSON_CMD),
the transcripts, the per-process records, /proc, the snapshot, the launcher (`claude`) and the temp
root prefix are fixtures under one scratch directory per case.

HOW THIS RUNS FAST
==================
The cases are independent: each builds its own scratch world under its own `tmp_path` (the fleet
record, a state directory with a handoff pointer per seat, a sessions listing, transcripts), reads
nothing another case wrote and leaves nothing behind. pytest-xdist therefore runs them on several
workers in any order (-n, set in the entry point at the end of this file). The time is the tool's own
process starts (it calls `fleet-decl`, `jq` and `uv run ... fleet-canonicals-queue`), so the cases
are many and small rather than few and long; the tool is not changed to start fewer processes.

HERMETIC
========
* The `fleet-decl` under test is the one in this source tree, first on PATH, not a deployed copy.
* Every environment variable the tool reads is pointed at a fixture (config, launch fragment,
  `launchctl managername` hook, pid records, /proc, handoff trees, state, snapshot, transcripts,
  temp-root prefix, launcher), $SSH_CONNECTION is unset, and HOME and the XDG directories are
  empty directories of the case's own. No case reads the machine's live sessions or state, or writes
  under the real HOME.
* Git ignores the machine's global and system configuration (tests/git-isolated.gitconfig), so no
  commit hook or signing setting reaches a scratch repository.
* The fixture pids are above any pid_max, so a signal sent to one can never reach a real process,
  and none of them is an ancestor of this process (checked once per worker): the tool names the
  session it runs inside by walking its ancestry, and a fixture pid that was a real ancestor would
  read as "this session".
* A launch makes a temp root under $FLEET_TMPROOT_PREFIX (a fixture). When this file runs through
  its own entry point it also compares the real /tmp before and after the whole run, across every
  worker, and fails if a `c-<name>-XXXXXX` directory appeared that no running session owns.
* That comparison reads the fleet's own record of the live sessions' temp roots, so the suite asks
  the runner for that one folder, FLEET_SUITE_LIVE_STATE (`env` line in tests/coverage.map;
  tests/small_env.py sets it): without it the record would read as empty, and a session refreshed
  during the run as a leak. Only the end check reads it, and HOME is not asked for.
* No case waits on a clock: a real wait is only the tool's own `sleep 1` while a signaled test
  process is still exiting.

THE TOOL UNDER TEST is home/private_dot_local/bin/executable_fleet-canonicals. FLEET_CANONICALS_TOOL
points the suite at a modified COPY of it (a mutant: one defect planted on purpose, to see a case
fail); a copy must sit beside copies of the queue script it runs, which the tool finds by its own
path.

PARITY: tests/test-fleet-canonicals.parity.md maps each check of the shell suite this file replaced to
the test that makes it now. The label of each check is the message of its assertion here.
"""
import contextlib
import datetime
import json
import os
import re
import select
import shlex
import shutil
import signal
import subprocess
import sys
import tempfile
import threading
import time
from pathlib import Path

import pytest
from source_dir import source_path  # noqa: E402

HERE = Path(__file__).resolve().parent
BIN = HERE.parent / source_path("private_dot_local") / "bin"
TOOL = Path(os.environ.get("FLEET_CANONICALS_TOOL") or BIN / "executable_fleet-canonicals")
DECL = BIN / "executable_fleet-decl"
GIT_CONFIG = HERE / "git-isolated.gitconfig"
# $TMPDIR as the machine gives it, read before anything changes it.
ORIGINAL_TMP = tempfile.gettempdir()
HOST = subprocess.run(["hostname"], capture_output=True, text=True).stdout.strip()
REAL_SLEEP = shutil.which("sleep") or "/bin/sleep"
# Where a launch that was not redirected would leave its temp root, and the directory the end check
# watches. Only the check's own test of itself points the second elsewhere.
WATCH_TMP = os.environ.get("FLEET_SUITE_WATCH_TMP") or "/tmp"

# Fixture pids: above any pid_max (4194304 at most), so a signal to one reaches nothing.
P1, P2, P3, P4, P5, P6, P7 = 4999911, 4999922, 4999933, 4999944, 4999955, 4999966, 4999977
FIXTURE_PIDS = (P1, P2, P3, P4, P5, P6, P7)
FAKE_PID = 4999991


def _clean_path():
    """PATH without the directory of this interpreter: `uv run --script` puts its environment first."""
    own = os.path.realpath(os.path.dirname(sys.executable))
    parts = [d for d in os.environ.get("PATH", "").split(os.pathsep) if d and os.path.realpath(d) != own]
    return os.pathsep.join(parts)


CLEAN_PATH = _clean_path()


class R:
    """A tool run: its exit status and its stdout and stderr together (what `2>&1` gave), without the
    trailing newlines a command substitution drops."""

    def __init__(self, rc, out):
        self.rc, self.out = rc, out

    def __str__(self):
        return self.out

    def __contains__(self, s):
        return s in self.out

    def __repr__(self):
        return "rc %s\n%s" % (self.rc, self.out)


def seq(text, *parts):
    """True when each part occurs in `text`, in that order, without overlap: what the shell pattern
    *"a"*"b"* means."""
    pos = 0
    for p in parts:
        i = str(text).find(p, pos)
        if i < 0:
            return False
        pos = i + len(p)
    return True


def chk(cond, label, detail=""):
    """One check: its label is the assertion message, with what the tool printed after it."""
    assert cond, "%s: %s" % (label, detail) if detail != "" else label


def iso(epoch, frac=".000Z"):
    return time.strftime("%Y-%m-%dT%H:%M:%S", time.gmtime(epoch)) + frac


def gstamp(epoch):
    """The minute stamp of a standard handoff name (local time), YYYY-MM-DD-HHMM."""
    return time.strftime("%Y-%m-%d-%H%M", time.localtime(epoch))


def old_mtime(path):
    """What `touch -t 202601010000` did: the local time 2026-01-01 00:00."""
    t = time.mktime((2026, 1, 1, 0, 0, 0, 0, 0, -1))
    os.utime(path, (t, t), follow_symlinks=False)


def _ancestors():
    chain, p = [], os.getpid()
    while p and p > 1:
        chain.append(p)
        out = subprocess.run(["ps", "-o", "ppid=", "-p", str(p)], capture_output=True, text=True).stdout.strip()
        p = int(out) if out.isdigit() else 0
    return chain


@pytest.fixture(scope="session", autouse=True)
def world(tmp_path_factory):
    """What every case only reads, made once per worker: the source `fleet-decl` on a PATH directory,
    the launcher stub, the uv cache, and the checks that this worker may run at all."""
    for tool in ("jq", "yq", "uv", "git", "bash"):
        if not shutil.which(tool):
            pytest.fail("%s is required" % tool)
    assert TOOL.is_file(), "tool not found at %s" % TOOL
    assert DECL.is_file(), "fleet-decl source not found at %s" % DECL
    # A fixture pid that is a real ancestor of this process would make the tool call a FIXTURE
    # session "this session": an unrelated assertion would fail and point nowhere near the cause.
    # Fixture pids this high make it impossible; the check names the case if that ever changes.
    clash = set(FIXTURE_PIDS) & set(_ancestors())
    assert not clash, "fixture pid %s is a real ancestor of this test process; raise FIXTURE_PIDS" % sorted(clash)
    w = tmp_path_factory.mktemp("world")
    (w / "bin").mkdir()
    os.symlink(DECL, w / "bin" / "fleet-decl")
    # The tool runs its queue with the plain `python3` on PATH. On a machine whose PATH has mise's shim
    # first, that shim would run mise, which records the working directory's mise.toml under the case's
    # HOME; this interpreter, first, keeps the suite the same on every machine.
    os.symlink(os.path.realpath(sys.executable), w / "bin" / "python3")
    # A launcher stub: every launch appends its full argument list, so a case asserts the COMPOSED command.
    stub = w / "claude-stub"
    stub.write_text("#!/bin/sh\nprintf '%s\\n' \"$*\" >> \"$TMPROOT_LAUNCHLOG\"\n")
    stub.chmod(0o755)
    # Every launch first runs `fleet-repo update`; this one does nothing, so no case reaches a real
    # checkout or a deployed fleet-repo. The cases about that step name their own.
    repo = w / "fleet-repo-stub"
    repo.write_text("#!/bin/sh\nexit 0\n")
    repo.chmod(0o755)
    (w / "uv-cache").mkdir()
    return w


RECORD_HEAD = "projects:\n"
RECORD_SEATS = [
    # key, scope, canonical, launch dir, model, extra lines
    ("alpha", "alpha", "alpha-canonical", "alpha", "fable", ""),
    ("beta", "beta", "beta-canonical", "beta", "fable", ""),
    ("delta", "proj", "delta-canonical", "proj", "fable", ""),
    ("epsilon", "consulting/example.com/repo/branch", "epsilon-canonical", "consulting/example.com/repo/branch", "opus", ""),
    ("eta", "eta", "eta-canonical", "eta", "fable", ""),
    ("self", "self", "self-canonical", "self", "fable", ""),
    ("theta", "theta", "theta-canonical", "theta", "fable", "    leakPolicy: private\n"),
    ("three", "three", "three-canonical", "three", "fable", ""),
    ("two", "two", "two-canonical", "two", "fable", ""),
    ("zeta", "zeta", "zeta-canonical", "zeta", "fable", ""),
    ("self2", "self2", "self2-canonical", "self2", "fable", ""),
]


def seat_yaml(key, scope, canonical, launch_dir, model, extra="", identity=None, machines=None):
    return ('  %s:\n    scope: %s\n    canonical: %s\n    canonicalIdentity: "%s"\n    canonicalLaunchDir: %s\n'
            "    canonicalLaunchModel: %s\n%s    canonicalMachines: [%s]\n") % (
        key, scope, canonical, identity or "the canonical session for %s" % canonical[:-len("-canonical")],
        launch_dir, model, extra, machines or HOST)


def record_text(seats=RECORD_SEATS, elsewhere=True):
    """The fleet record: a canonical exists because it is declared here and runs on this machine
    because canonicalMachines names it. `elsewhere` is declared for ANOTHER machine."""
    text = RECORD_HEAD + "".join(seat_yaml(*s) for s in seats)
    if elsewhere:
        text += seat_yaml("elsewhere", "other", "elsewhere-canonical", "other", "opus", machines="some-other-host")
    return text


ALL_NAMES = [s[2] for s in RECORD_SEATS] + ["elsewhere-canonical"]
ALL_DIRS = [s[3] for s in RECORD_SEATS] + ["other"]

# A fixture fleet: one healthy, one duplicated (older + newer), one missing entirely.
def default_agents():
    return [{"pid": P1, "id": "aaa1", "cwd": "/x", "kind": "background", "startedAt": 1000, "sessionId": "s1",
             "name": "alpha-canonical", "status": "idle", "state": "done"},
            {"pid": P2, "id": "bbb2", "cwd": "/y", "kind": "background", "startedAt": 1000, "sessionId": "s2",
             "name": "beta-canonical", "status": "idle", "state": "done"},
            {"pid": P3, "id": "ccc3", "cwd": "/y", "kind": "background", "startedAt": 9000, "sessionId": "s3",
             "name": "beta-canonical", "status": "busy", "state": "running"}]


class Fx:
    """One case's world, all new: the shell suite's TMPROOT, with its exported environment."""

    def __init__(self, root, w):
        self.T, self.W = root, w
        T = self.T
        self.now = int(time.time())
        self.state = T / "fcstate"
        self.hrepo = T / "hrepo"
        self.ftd = T / "ftd"
        self.launchlog = T / "launches.log"
        self.pids, self.proc = T / "pids", T / "proc"
        for d in (self.state, self.hrepo, self.ftd / "proj", self.pids, self.proc, T / "tmproots", T / "home", T / "run", T / "tmp",
                  T / "requests"):
            d.mkdir(parents=True, exist_ok=True)
        self.launchlog.write_text("")
        self.env = {k: v for k, v in os.environ.items()
                    if not k.startswith(("FLEET_", "CLAUDE_", "XDG_")) and k not in ("SSH_CONNECTION", "CANONICAL_ROSTER", "SANDBOX_RUNTIME")}
        self.env.update({
            "PATH": str(w / "bin") + os.pathsep + CLEAN_PATH,
            "HOME": str(T / "home"), "XDG_STATE_HOME": str(T / "home" / ".local" / "state"),
            "XDG_CONFIG_HOME": str(T / "home" / ".config"), "XDG_RUNTIME_DIR": str(T / "run"),
            "TMPDIR": str(T / "tmp"), "UV_CACHE_DIR": str(w / "uv-cache"),
            "GIT_CONFIG_GLOBAL": str(GIT_CONFIG), "GIT_CONFIG_NOSYSTEM": "1", "TEST_GIT_ISOLATED": "1",
            # No config file, no launch fragment, no launchd-domain check: each case sets what it needs.
            "FLEET_CANONICALS_CONFIG": str(T / "no-config"), "FLEET_LAUNCH_ENV": str(T / "no-launch-env"),
            "FLEET_MANAGERNAME_CMD": "",
            "FLEET_PID_RECORD_DIR": str(self.pids), "FLEET_PROC_ROOT": str(self.proc),
            "FLEET_RECORD": str(T / "rec.yaml"), "FLEET_ROOT": str(T), "FLEET_STATE": str(self.state),
            "FLEET_HANDOFFS_SEARCH": str(T), "FLEET_TRANSCRIPT_DIR": str(self.ftd),
            "FLEET_SNAPSHOT_FILE": str(T / "sessions.json"), "FLEET_SNAPSHOT_MAX_AGE": "86400",
            "FLEET_TMPROOT_PREFIX": str(T / "tmproots"),
            # The request queue's root: outside HOME, which no case may write (the launch makes each seat's folder).
            "FLEET_REQUESTS": str(T / "requests"),
            "FLEET_CLAUDE_CMD": str(w / "claude-stub"), "TMPROOT_LAUNCHLOG": str(self.launchlog),
            "FLEET_REPO_CMD": str(w / "fleet-repo-stub"),
            "FLEET_HELP_TEXT": str(BIN.parent / "share" / "fleet-canonicals" / "help.txt"),
            "FLEET_AGENTS_JSON_CMD": "cat %s" % (T / "agents.json"),
            # No sandbox-lock tool: the machine's own is never asked (a case that wants one sets it).
            "SANDBOX_LOCK_CMD": str(T / "no-sandbox-lock"),
        })
        # A session snapshot holding no seats, which every case reads: status, up, clean and refresh
        # refuse without one (since 2026-11-17), and a seat a fresh snapshot does not list is read
        # directly, which is what these cases test. Its own file and a day's max age, so a case that
        # sets its own FLEET_STATE still finds it and a slow run does not age it out. What the
        # snapshot itself decides (missing, stale, unknown, live) is the queue suite's to test.
        (T / "sessions.json").write_text(json.dumps({"version": 1, "takenAt": self.now, "seats": {}}) + "\n")
        (T / "rec.yaml").write_text(record_text())
        self.agents("agents.json", default_agents())
        self.ftd_from(T / "agents.json")
        (T / "roster").write_text("alpha-canonical\nbeta-canonical\n# a comment\ngamma-canonical\n")
        # Every declared launch directory exists, and every seat has a recorded handoff pointer: a
        # launch refuses without either, correctly, so a case about something else needs both.
        for d in ALL_DIRS:
            (T / d).mkdir(parents=True, exist_ok=True)
        for n in ALL_NAMES:
            f = self.first_launch_handoff(self.state, n)
            self.pointer(self.state, n, f, self.now)

    # ---- fixtures
    @staticmethod
    def first_launch_handoff(state, name):
        """The handoff `init` writes for a seat that never ran, in the shape the gate recognizes it by.
        A seat with no listing row and no transcript passes the gate on nothing else, and the default
        fixture seats are exactly that: declared, never run."""
        f = Path(state) / "stub-handoffs" / ("2026-01-01-000000-%s-first-launch.md" % name)
        f.parent.mkdir(parents=True, exist_ok=True)
        f.write_text("fixture first-launch handoff for %s\n" % name)
        return f

    def agents(self, name, rows):
        """Write a sessions listing under the case's directory; returns its path."""
        p = self.T / name
        p.write_text(json.dumps(rows))
        return p

    def cat(self, path):
        return "cat %s" % path

    def ftd_from(self, listing, ftd=None):
        """A transcript for each listed row that has a sessionId and a startedAt, whose first entry is
        at that start (so the true start equals the listed one). The gate refuses a listed session
        whose transcript it cannot read."""
        d = (ftd or self.ftd) / "proj"
        d.mkdir(parents=True, exist_ok=True)
        for r in json.loads(Path(listing).read_text()):
            sid, st = r.get("sessionId"), r.get("startedAt")
            if sid is None or st is None:
                continue
            if st > 100000000000:
                st //= 1000
            (d / (sid + ".jsonl")).write_text(json.dumps({"type": "user", "isSidechain": False, "timestamp": iso(st)}) + "\n")

    def pointer(self, state, name, target, set_at):
        """Record a handoff pointer the way `handoff --set` does: the path, then `# set-at <epoch>`."""
        Path(state).mkdir(parents=True, exist_ok=True)
        (Path(state) / (name + ".handoff")).write_text("%s\n# set-at %s\n" % (target, set_at))

    def hcommit(self, d, file, epoch=None):
        """Commit <file> in the repository at <d> (made if absent) at <epoch> (default now). The handoff
        gate dates a document whose name carries no stamp by the commit that added it."""
        d = Path(d)
        d.mkdir(parents=True, exist_ok=True)
        e = epoch if epoch is not None else int(time.time())
        env = dict(self.env, GIT_AUTHOR_DATE="@%s +0000" % e, GIT_COMMITTER_DATE="@%s +0000" % e)
        if not (d / ".git").is_dir():
            subprocess.run(["git", "-C", str(d), "init", "-q"], check=True, env=env, capture_output=True)
        subprocess.run(["git", "-C", str(d), "add", "--", str(file)], check=True, env=env, capture_output=True)
        subprocess.run(["git", "-C", str(d), "commit", "-q", "-m", "add %s" % file], check=True, env=env, capture_output=True)
        # The handoffs' checkout for the runs that follow: the gate asks git about this one only.
        self.env["FLEET_HANDOFFS_REPO"] = str(d)

    def hmessage(self, d, message, epoch):
        """Reword the latest commit in <d>, keeping <epoch>."""
        env = dict(self.env, GIT_AUTHOR_DATE="@%s +0000" % epoch, GIT_COMMITTER_DATE="@%s +0000" % epoch)
        subprocess.run(["git", "-C", str(d), "commit", "-q", "--amend", "-m", message], check=True, env=env,
                       capture_output=True)

    def hdoc(self, name, epoch=None, text="orientation\n"):
        """A committed handoff in the fixture repository."""
        (self.hrepo / name).write_text(text)
        self.hcommit(self.hrepo, name, epoch)
        return self.hrepo / name

    # ---- running the tool
    def run(self, *args, env=None, timeout=300, tool=None):
        """The real tool as a process; `env` overrides the case's environment (a None value unsets)."""
        e = dict(self.env)
        for k, v in (env or {}).items():
            if v is None:
                e.pop(k, None)
            else:
                e[k] = str(v)
        p = subprocess.run([str(tool or TOOL), *map(str, args)], stdin=subprocess.DEVNULL, stdout=subprocess.PIPE,
                           stderr=subprocess.STDOUT, text=True, timeout=timeout, env=e)
        return R(p.returncode, p.stdout.rstrip("\n"))

    def launches(self):
        return self.launchlog.read_text()

    # ---- fixture processes
    @contextlib.contextmanager
    def sleeper(self, n=1):
        """Real, harmless test-owned `sleep` processes standing in for sessions to stop. A thread reaps
        each as soon as it exits, so a signaled one stops answering `kill -0` at once instead of
        lingering as a zombie."""
        procs = [subprocess.Popen([REAL_SLEEP, "300"]) for _ in range(n)]
        for p in procs:
            threading.Thread(target=p.wait, daemon=True).start()
        try:
            yield procs
        finally:
            for p in procs:
                with contextlib.suppress(OSError):
                    p.kill()

    def live_holder(self, pid, name, sid, start="777"):
        """A per-process record and a /proc entry for a live process holding a seat's name."""
        (self.pids / ("%s.json" % pid)).write_text(json.dumps(
            {"pid": pid, "sessionId": sid, "kind": "bg", "name": name, "procStart": start, "status": "idle"}))
        (self.proc / str(pid)).mkdir(parents=True, exist_ok=True)
        (self.proc / str(pid) / "stat").write_text("%s (claude) S 1 1 1 0 -1 0 0 0 0 0 0 0 0 0 20 0 1 0 %s 1 1\n" % (pid, start))

    def drop_holder(self, pid):
        (self.pids / ("%s.json" % pid)).unlink(missing_ok=True)
        shutil.rmtree(self.proc / str(pid), ignore_errors=True)


REPO_READ_STATE = [".local", ".local/state", ".local/state/repo-read"]


@pytest.fixture
def fx(tmp_path, world):
    f = Fx(tmp_path, world)
    yield f
    # The case's HOME and XDG directories stand where the real ones would, so a tool that wrote under
    # HOME (a cache, a state file) would leave something here: nothing may. One thing is expected:
    # where the system has no /run/user (macOS), repo-read makes its own state folder and leaves it
    # empty. A file or folder left in it is refused like any other.
    left = sorted(str(p.relative_to(f.T / "home")) for p in (f.T / "home").rglob("*"))
    if left == REPO_READ_STATE:
        left = []
    assert not left, "a case wrote under its HOME: %s" % left


@pytest.mark.parametrize("args", [("list",), ("status",), ("refresh", "--dry-run", "alpha-canonical")])
def test_the_verbs_work_without_the_help_text(fx, args):
    there = fx.run(*args)
    r = fx.run(*args, env={"FLEET_HELP_TEXT": fx.T / "no-help.txt"})
    chk((r.rc, r.out) == (there.rc, there.out), "%s is the same without the file" % args[0],
        "with: rc=%s %s / without: rc=%s %s" % (there.rc, there.out, r.rc, r.out))


# ============================================================================== the roster and dedupe

def rost(fx):
    return {"CANONICAL_ROSTER": fx.T / "roster"}


def test_status_reports_each_session_state(fx):
    r = fx.run("status", env=rost(fx))
    chk(seq(r.out, "alpha-canonical", "OK"), "single live session reports OK", "alpha: %s" % r.out)
    alpha = next((l for l in r.out.splitlines() if l.startswith("alpha-canonical")), "")
    chk("user-active " in alpha, "a live seat's line shows when a human last prompted it", "alpha: %s" % alpha)
    chk(seq(r.out, "beta-canonical", "DUPLICATE"), "two sessions with one name report DUPLICATE", "beta: %s" % r.out)
    chk(seq(r.out, "gamma-canonical", "MISSING"), "rostered but absent reports MISSING", "gamma: %s" % r.out)
    chk(r.rc == 1, "status exits non-zero when the fleet is not healthy", "status exit %s" % r.rc)


def lock_stub(fx, answer):
    """A `sandbox-lock` that answers `status --porcelain` with ANSWER, and records every call."""
    stub = fx.T / "sandbox-lock-stub"
    stub.write_text("#!/bin/sh\necho \"$@\" >> %s\necho '%s'\n" % (fx.T / "lock-calls", answer))
    stub.chmod(0o755)
    return {"SANDBOX_LOCK_CMD": stub, "CANONICAL_ROSTER": fx.T / "roster-alpha"}


def test_status_says_when_the_sandbox_lock_is_out_and_marks_the_fleet_unhealthy(fx):
    (fx.T / "roster-alpha").write_text("alpha-canonical\n")
    quiet = fx.run("status", env=lock_stub(fx, "in"))
    chk(quiet.rc == 0 and "sandbox lock" not in quiet.out, "with the lock in, status prints no lock line and the fleet is healthy",
        "lock in (rc=%s): %s" % (quiet.rc, quiet.out))
    r = fx.run("status", env=lock_stub(fx, "out 2026-12-19T20:00:00+00:00"))
    chk("sandbox lock: OUT since 2026-12-19T20:00:00+00:00" in r.out and "sandbox-lock on" in r.out,
        "status prints 'sandbox lock: OUT since <date>' and the command that puts it back", "lock out: %s" % r.out)
    chk(r.rc == 1, "a lock that is out marks status unhealthy", "lock out (rc=%s): %s" % (r.rc, r.out))
    chk(seq(r.out, "alpha-canonical", "OK"), "and the seat lines are unchanged", r.out)


def test_status_without_the_lock_tool_or_with_garbage_prints_no_lock_line(fx):
    (fx.T / "roster-alpha").write_text("alpha-canonical\n")
    for answer in ("garbage", "", "out"):
        r = fx.run("status", env=lock_stub(fx, answer))
        chk(r.rc == 0 and "sandbox lock" not in r.out, "an answer that is not 'in' or 'out <date>' is no lock line (%r)" % answer, r.out)
    r = fx.run("status", env={"SANDBOX_LOCK_CMD": fx.T / "no-such-tool", "CANONICAL_ROSTER": fx.T / "roster-alpha"})
    chk(r.rc == 0 and "sandbox lock" not in r.out, "a missing tool is no lock line", r.out)


def test_status_says_when_the_sandbox_lock_is_not_whole_and_marks_the_fleet_unhealthy(fx):
    (fx.T / "roster-alpha").write_text("alpha-canonical\n")
    r = fx.run("status", env=lock_stub(fx, "partial 2/4"))
    chk("sandbox lock: NOT WHOLE" in r.out and "2 of 4" in r.out and "sandbox-lock on" in r.out,
        "a lock the settings do not hold in full gets a line with the way to put it back", "partial: %s" % r.out)
    chk(r.rc == 1, "a lock that is not whole marks status unhealthy", "partial (rc=%s): %s" % (r.rc, r.out))
    r = fx.run("status", env=lock_stub(fx, "unchecked"))
    chk("sandbox lock: NOT CHECKED" in r.out and "sandbox-lock status" in r.out, "a lock that cannot be checked says so", r.out)
    chk(r.rc == 1, "and is not healthy", "unchecked (rc=%s): %s" % (r.rc, r.out))


def lock_list(fx, text):
    """The deployed list of the lock's places in the fixture HOME, as an apply leaves it."""
    d = fx.T / "home" / ".local" / "share" / "dotfiles"
    d.mkdir(parents=True, exist_ok=True)
    (d / "sandbox-lock.json").write_text(text)


def test_status_says_not_checked_when_the_lock_tool_gives_no_answer_where_places_are_listed(fx):
    (fx.T / "roster-alpha").write_text("alpha-canonical\n")
    lock_list(fx, '{"entries": ["/run/dbus"]}')
    crash = fx.T / "sandbox-lock-crash"
    crash.write_text("#!/bin/sh\necho in\nexit 3\n")
    crash.chmod(0o755)
    base = {"CANONICAL_ROSTER": fx.T / "roster-alpha"}
    cases = {"missing": dict(base, SANDBOX_LOCK_CMD=fx.T / "no-such-tool"), "crashing": dict(base, SANDBOX_LOCK_CMD=crash)}
    cases.update((repr(a), lock_stub(fx, a)) for a in ("", "garbage", "out"))
    for label, env in cases.items():
        r = fx.run("status", env=env)
        chk(r.rc == 1 and "sandbox lock: NOT CHECKED" in r.out and "sandbox-lock status" in r.out,
            "no answer on a machine that lists a place is 'not checked' (%s)" % label, "%s: %s" % (r.rc, r.out))
    for answer in ("in", "none"):
        r = fx.run("status", env=lock_stub(fx, answer))
        chk(r.rc == 0 and "sandbox lock" not in r.out, "an answer of %r stays quiet" % answer, r.out)
    lock_list(fx, '{"entries": []}')
    r = fx.run("status", env=cases["missing"])
    chk(r.rc == 0 and "sandbox lock" not in r.out, "a list that names no place stays quiet", r.out)
    shutil.rmtree(fx.T / "home" / ".local")  # the fixture refuses a case that leaves a file under HOME


def test_status_says_when_something_cancels_the_lock(fx):
    (fx.T / "roster-alpha").write_text("alpha-canonical\n")
    r = fx.run("status", env=lock_stub(fx, "cancelled sandbox.enabled is false"))
    chk("sandbox lock: NOT IN EFFECT" in r.out and "sandbox.enabled is false" in r.out, "it names the cause", r.out)
    chk(r.rc == 1, "and is not healthy", "%s: %s" % (r.rc, r.out))


def test_the_lock_line_blocks_no_other_verb():
    src = TOOL.read_text()
    chk(src.count("sandbox_lock_line(") == 2, "the lock's state is read in `status` alone: no launch, refresh or queue run asks",
        "sandbox_lock_line( appears %d times" % src.count("sandbox_lock_line("))
    chk("sandbox-lock" not in (TOOL.parent / "executable_fleet-canonicals-queue").read_text(),
        "the request queue does not read the lock", "the queue names sandbox-lock")


def test_status_shows_what_follows_a_stopped_seat_s_park(fx):
    # `stage` records the "What follows this park" line; `status` shows it beside a seat that is stopped, in
    # one of three forms, and nothing for a seat that runs or a park that was a refresh.
    def gamma():
        r = fx.run("status", env=rost(fx))
        return next((l for l in r.out.splitlines() if l.startswith("gamma-canonical")), ""), r.out

    rec = fx.state / "gamma-canonical.follows"
    chk("[follows:" not in gamma()[0], "a stopped seat with no record shows nothing", "gamma: %s" % gamma()[0])
    for line, want in (("**What follows this park: (2) stop, back at 06:00.**", "[follows: back at 06:00]"),
                       ("**What follows this park: (2) stop, brought back at 7:30 tomorrow.**", "[follows: back at 07:30]"),
                       ("**What follows this park: (3) stop, no return planned.**", "[follows: on Jeremy]"),
                       ("**What follows this park: (2) stop until Jeremy answers the question.**", "[follows: on Jeremy]"),
                       ("**What follows this park: (2) stop, back when the CI run ends.**", "[follows: on the CI run ends]")):
        rec.write_text(line + "\n")
        got = gamma()[0]
        chk(got.startswith("gamma-canonical") and "MISSING" in got and got.endswith(want),
            "a stopped seat's line ends %s for: %s" % (want, line), "gamma: %s" % got)
    rec.write_text("**What follows this park: (1) refresh now.**\n")
    chk("[follows:" not in gamma()[0], "a refresh leaves nothing stopped, so nothing is shown", "gamma: %s" % gamma()[0])
    rec.write_text("**What follows this park: (2) stop, back at 06:00.**\n")
    (fx.state / "alpha-canonical.follows").write_text("**What follows this park: (2) stop, back at 06:00.**\n")
    out = gamma()[1]
    alpha = next((l for l in out.splitlines() if l.startswith("alpha-canonical")), "")
    chk("[follows:" not in alpha, "a seat that is running shows no follows text, whatever the record says", "alpha: %s" % alpha)


def test_dedupe_dry_run_targets_only_the_older_duplicate(fx):
    # dedupe must target the OLDER duplicate only, and must never touch a name with one session.
    out = fx.run("dedupe", "--dry-run", env=rost(fx)).out
    chk(str(P2) in out, "dedupe targets the older duplicate's pid", "dedupe target: %s" % out)
    chk(str(P3) not in out, "dedupe spares the newest session", "dedupe would kill the newest: %s" % out)
    chk(str(P1) not in out, "dedupe spares an unduplicated session", "dedupe would kill a lone session: %s" % out)
    # Stopping the process is not enough: a TERMed session stays in the `--all` listing as a `done`
    # row, so the agents view still has something to click. Reap must name the session ID it deletes.
    chk("id bbb2" in out, "dedupe names the row id it will delete, not just the pid",
        "dedupe would stop the process but leave the row: %s" % out)
    # `dedupe <name>` scopes to ONE canonical. The load-bearing assertion is the second: asking for a
    # name with no duplicate must leave the duplicated name ALONE; a scoping bug that ignored the
    # argument would still pass the first, because beta is what unscoped dedupe targets too.
    out = fx.run("dedupe", "--dry-run", "beta-canonical", env=rost(fx)).out
    chk(str(P2) in out, "dedupe <name> targets that canonical's older duplicate", "scoped dedupe missed its target: %s" % out)
    out = fx.run("dedupe", "--dry-run", "alpha-canonical", env=rost(fx)).out
    chk(str(P2) not in out, "dedupe <name> leaves every OTHER canonical alone",
        "scoped dedupe touched a name it was not given: %s" % out)
    chk("0 target(s)" in out, "dedupe on an already-clean name reports 0 targets", "clean name did not report 0: %s" % out)
    # Unscoped dedupe still walks the whole roster: the argument is optional, not required.
    out = fx.run("dedupe", "--dry-run", env=rost(fx)).out
    chk(str(P2) in out, "dedupe with no name still sweeps the fleet", "regression: %s" % out)


def test_dedupe_never_closes_the_session_it_runs_inside(fx):
    # The pid dedupe would close is this very process, an ancestor of the tool: the real shape, a listed
    # session that is an ancestor and no env var. --dry-run is mandatory: if the guard regressed, the
    # tool would TERM this process. The newer row keeps `beta` a duplicated name (the survivor).
    rows = [{"pid": os.getpid(), "id": "me1", "name": "beta-canonical", "sessionId": "sx", "startedAt": 1},
            {"pid": P3, "id": "ccc3", "name": "beta-canonical", "sessionId": "s3", "startedAt": 9000}]
    env = dict(rost(fx), FLEET_AGENTS_JSON_CMD=fx.cat(fx.agents("self-dd.json", rows)))
    r = fx.run("dedupe", "--dry-run", "beta-canonical", env=env)
    chk(seq(r.out, "skip", "is this session") and "would close" not in r.out and "0 target(s)" in r.out,
        "dedupe skips the session it runs inside, found by process ancestry", "dedupe did not protect its own session: %s" % r.out)
    # By the harness's session id: a listed session that is NOT an ancestor, named by CLAUDE_SESSION_ID.
    rows[0] = {"pid": P1, "id": "me1", "name": "beta-canonical", "sessionId": "sx", "startedAt": 1}
    env = dict(rost(fx), FLEET_AGENTS_JSON_CMD=fx.cat(fx.agents("self-dd2.json", rows)), CLAUDE_SESSION_ID="sx")
    r = fx.run("dedupe", "--dry-run", "beta-canonical", env=env)
    chk(seq(r.out, "skip", "is this session") and "would close" not in r.out and "0 target(s)" in r.out,
        "dedupe skips the session CLAUDE_SESSION_ID names", "dedupe ignored CLAUDE_SESSION_ID: %s" % r.out)
    # Control: with neither, the same older row is a target.
    env.pop("CLAUDE_SESSION_ID")
    r = fx.run("dedupe", "--dry-run", "beta-canonical", env=env)
    chk(seq(r.out, "would close", "beta-canonical", str(P1)) and "1 target(s)" in r.out,
        "...and without either it is closed (control)", "the control did not target the older row: %s" % r.out)


@pytest.mark.parametrize("dry", [True, False])
def test_dedupe_of_an_older_row_with_no_pid_exits_zero(fx, dry):
    # A work machine reported dedupe exiting non-zero when a target has no pid. It does not
    # reproduce here (an exited session keeps a row, an id, and has no pid; there is nothing to
    # signal, which is success for that row), so this pins the behavior: the row is named or
    # deleted and the run exits 0.
    rows = [{"id": "old1", "name": "beta-canonical", "sessionId": "s-old", "startedAt": 1, "state": "done"},
            {"pid": P3, "id": "new3", "name": "beta-canonical", "sessionId": "s-new", "startedAt": 9000}]
    env = dict(rost(fx), FLEET_AGENTS_JSON_CMD=fx.cat(fx.agents("nopid.json", rows)))
    # The newest row is live and listed by pid P3, a fixture pid no process holds.
    r = fx.run("dedupe", *(["--dry-run"] if dry else []), "beta-canonical", env=env)
    chk(r.rc == 0, "dedupe exits 0 when the older row has no pid (dry=%s)" % dry, "rc=%s: %s" % (r.rc, r.out))
    chk("old1" in r.out and "1 target(s)" in r.out, "the exited row is the target", r.out)
    if not dry:
        chk("rm old1" in fx.launches(), "the row is deleted with `claude rm`", fx.launches())


def test_dedupe_exits_nonzero_when_a_duplicate_stays(fx):
    # Exit 0 with a duplicate still listed reads as a completed dedupe. A duplicate found and not closed
    # (its row could not be deleted, or it is the session dedupe runs inside) is exit 1.
    rows = [{"id": "old1", "name": "beta-canonical", "sessionId": "s-old", "startedAt": 1, "state": "done"},
            {"pid": P3, "id": "new3", "name": "beta-canonical", "sessionId": "s-new", "startedAt": 9000}]
    agents = fx.cat(fx.agents("stays.json", rows))
    failing = fx.T / "claude-rm-fails"
    failing.write_text("#!/bin/sh\nexit 1\n")
    failing.chmod(0o755)
    r = fx.run("dedupe", "beta-canonical", env=dict(rost(fx), FLEET_AGENTS_JSON_CMD=agents, FLEET_CLAUDE_CMD=str(failing)))
    chk(r.rc == 1 and "could not delete row old1" in r.out,
        "a row that cannot be deleted leaves exit 1", "dedupe exited %s with the row still listed: %s" % (r.rc, r.out))
    # Controls: the same duplicate closed is exit 0, a dry run closes nothing by design and is exit 0, and
    # a fleet with no duplicate is exit 0.
    r = fx.run("dedupe", "beta-canonical", env=dict(rost(fx), FLEET_AGENTS_JSON_CMD=agents))
    chk(r.rc == 0 and "rm old1" in fx.launches(), "control: the row deleted is exit 0", "rc=%s: %s" % (r.rc, r.out))
    r = fx.run("dedupe", "--dry-run", "beta-canonical", env=dict(rost(fx), FLEET_AGENTS_JSON_CMD=agents))
    chk(r.rc == 0, "control: a dry run is exit 0", "rc=%s: %s" % (r.rc, r.out))
    r = fx.run("dedupe", "alpha-canonical", env=rost(fx))
    chk(r.rc == 0 and "0 target(s)" in r.out, "control: no duplicate is exit 0", "rc=%s: %s" % (r.rc, r.out))
    # The session dedupe runs inside is never closed, so its duplicate stays.
    rows[0] = {"pid": P1, "id": "me1", "name": "beta-canonical", "sessionId": "sx", "startedAt": 1}
    env = dict(rost(fx), FLEET_AGENTS_JSON_CMD=fx.cat(fx.agents("stays-self.json", rows)), CLAUDE_SESSION_ID="sx")
    r = fx.run("dedupe", "beta-canonical", env=env)
    chk(r.rc == 1 and "is this session" in r.out,
        "a duplicate skipped as this session leaves exit 1", "rc=%s: %s" % (r.rc, r.out))


def test_dedupe_refuses_what_it_cannot_scope(fx):
    # An unknown name must be REFUSED. Reported as "0 target(s)" it is indistinguishable from a clean
    # fleet, so a typo would read as a completed dedupe.
    r = fx.run("dedupe", "--dry-run", "beta-canonicl", env=rost(fx))
    chk(r.rc != 0, "dedupe refuses a name that is not on the roster", "typo'd name exited 0: %s" % r.out)
    chk("target(s)" not in r.out, "a refused name does not report a target count", "refusal looked like a clean run: %s" % r.out)
    chk("beta-canonical" in r.out, "the refusal lists the valid names", "refusal unhelpful: %s" % r.out)
    r = fx.run("dedupe", "--dry-run", "alpha-canonical", "beta-canonical", env=rost(fx))
    chk(r.rc != 0, "dedupe refuses two names at once", "two names accepted: %s" % r.out)


def test_discovery_reads_the_fleet_record(fx):
    # Discovery with no roster variable: the FLEET RECORD is the manifest.
    out = fx.run("status").out
    chk(seq(out, "delta-canonical", "MISSING"), "discovers canonicals from the fleet record", "record discovery: %s" % out)
    # `list`: who exists and what each owns, from the record, FLEET-WIDE (not filtered by machine).
    r = fx.run("list")
    chk(r.rc == 0 and seq(r.out, "alpha-canonical", "the canonical session for alpha") and "elsewhere-canonical" in r.out,
        "list prints every declared canonical with its identity, fleet-wide", "list (rc=%s): %s" % (r.rc, r.out))
    r = fx.run("list", env={"FLEET_RECORD": fx.T / "does-not-exist.yaml"})
    chk(r.rc == 2 and "unreadable" in r.out, "list fails closed on an unreadable record (exit 2)",
        "list on a missing record should exit 2 and say unreadable (rc=%s): %s" % (r.rc, r.out))
    r = fx.run("list", "extra")
    chk(r.rc == 2, "list refuses arguments", "list with an argument should exit 2 (rc=%s): %s" % (r.rc, r.out))
    # A deeply nested launch directory: discovery is by declaration, so depth cannot affect it; this
    # is what would notice it regaining a depth limit.
    chk(seq(out, "epsilon-canonical", "MISSING"), "a deeply nested launch directory is still discovered",
        "nested canonical not discovered: %s" % out)
    # A canonical declared for a DIFFERENT machine is not this machine's to run: globbing had no way
    # to say that, so every host expected every canonical.
    chk("elsewhere-canonical" not in out, "a canonical declared for another machine is not expected here",
        "another machine's canonical leaked into this roster: %s" % out)


def test_up_dry_run_names_the_missing_and_spares_the_running(fx):
    # up starts real, long-lived sessions, so it is exercised through --dry-run. Both directions
    # matter: it must name what it WOULD start, and leave a running session alone.
    out = fx.run("up", "--dry-run").out
    chk(seq(out, "would start", "delta-canonical"), "up --dry-run names the missing session it would start", "up dry-run: %s" % out)
    # A rostered name that is not declared is a real gap, reported and not papered over.
    out = fx.run("up", "--dry-run", env=rost(fx)).out
    chk(seq(out, "REFUSED", "gamma-canonical"), "up refuses loudly for a rostered name that is not declared", "up refusal: %s" % out)
    # Asserted against the ROSTER invocation, where alpha and beta are expected AND already running:
    # against the discovery invocation it cannot fail, because alpha is not in that expected set.
    chk("alpha-canonical" not in out, "up leaves an already-running session alone", "up would relaunch a live session: %s" % out)
    chk("beta-canonical" not in out, "up leaves a duplicated-but-present name alone",
        "up touched a name that already has sessions: %s" % out)


# claude_bin, loaded out of the tool's file: the one binary every launch, row deletion, wake and fork runs.
# REGRESSION GUARD. It was once CALLED by cmd_dedupe and DEFINED NOWHERE, so dedupe stopped a session's
# process and then died before deleting its row. Every dedupe case runs --dry-run, which returns before that
# call, so the helper is asserted to RESOLVE without invoking the path that signals anything.
CLAUDE_BIN_PY = """
import importlib.machinery, importlib.util, sys
loader = importlib.machinery.SourceFileLoader("fleet_canonicals_entry", sys.argv[1])
mod = importlib.util.module_from_spec(importlib.util.spec_from_loader(loader.name, loader))
loader.exec_module(mod)
print(mod.claude_bin())
"""


def test_the_entry_points_claude_bin_resolves(fx):
    for given, want, label in ((None, "claude", "claude_bin resolves to claude by default (entry point)"),
                               ("", "claude", "an empty FLEET_CLAUDE_CMD is the default, as in the bash original"),
                               ("/usr/bin/true", "/usr/bin/true", "claude_bin honors FLEET_CLAUDE_CMD (entry point)")):
        e = {k: v for k, v in fx.env.items() if k != "FLEET_CLAUDE_CMD"}
        if given is not None:
            e["FLEET_CLAUDE_CMD"] = given
        p = subprocess.run([sys.executable, "-c", CLAUDE_BIN_PY, str(TOOL)], stdin=subprocess.DEVNULL,
                           stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True, env=e)
        chk(p.stdout.rstrip("\n") == want, label, "claude_bin gave %r (rc=%s)" % (p.stdout, p.returncode))


def test_resume_at_argument_handling(fx):
    # Only the argument handling is asserted: the verb's whole job is to sleep and then launch.
    r = fx.run("resume-at", "--at", "1970-01-01 00:00:00", "--dry-run")
    chk("dry run" in r.out, "resume-at --dry-run does not sleep or launch", "resume-at dry run: %s" % r.out)
    r = fx.run("resume-at", "--at", "not-a-time", "--dry-run")
    chk(r.rc != 0 and "could not parse time" in r.out, "resume-at refuses an unparseable time",
        "resume-at accepted a bad time (rc=%s): %s" % (r.rc, r.out))
    r = fx.run("resume-at", "--bogus")
    chk(r.rc != 0 and "unknown argument" in r.out, "resume-at refuses an unknown argument",
        "resume-at accepted an unknown argument (rc=%s): %s" % (r.rc, r.out))


def at_wall_clock(epoch: int) -> str:
    """An epoch second as the local wall-clock time `--at` takes on every machine. `@N` is GNU `date -d`'s
    form only: macOS's `date -j -f` forms do not take it, so a test passing `@N` fails there alone."""
    return time.strftime("%Y-%m-%d %H:%M:%S", time.localtime(epoch))


def test_resume_at_launches_what_is_missing_once_the_reset_has_passed(fx, leak):
    # A reset in the past is "go now": the delay is the grace (60s) less the time since, never negative. The
    # wait over, it runs `up` bare: every missing seat that autostarts is launched, and the exit status is up's.
    r = leak.up("resume-at", "--at", at_wall_clock(fx.now - 3600))
    started = [l for l in leak.args_log().split("\n") if l]
    chk(r.rc == 0 and seq(r.out, "resume-at: window resets ", "waking 60s after that, in 0m", "resume-at: reset passed at ", "; launching", "started 3")
        and len(started) == 3,
        "resume-at launches every missing seat once the reset has passed", "resume-at did not run up (rc=%s): %s / %s" % (r.rc, started, r.out))
    (leak.dir / "args.log").write_text("")
    r = leak.up("resume-at", "--at", at_wall_clock(fx.now - 3600), "--dry-run")
    chk(r.rc == 0 and "resume-at: dry run -- not sleeping, not launching" in r.out and leak.args_log() == "",
        "resume-at --dry-run neither sleeps nor launches", "the dry run launched (rc=%s): %s" % (r.rc, r.out))


def test_resume_at_does_not_launch_before_the_reset(fx, leak):
    # A reset an hour and 45 seconds away: the process waits (a sleep, nothing scheduled) and has launched
    # nothing yet. With the 60 seconds' grace it says 61 minutes for as long as the start takes under 45
    # seconds, and 60 without it.
    e = dict(fx.env, FLEET_ROOT=str(leak.dir), FLEET_RECORD=str(leak.rec), FLEET_STATE=str(leak.st),
             FLEET_CLAUDE_CMD=str(leak.dir / "argstub"), LEAKDIR=str(leak.dir), FLEET_AGENTS_JSON_CMD=fx.cat(leak.agents))
    p = subprocess.Popen([str(TOOL), "resume-at", "--at", at_wall_clock(fx.now + 3645)], stdin=subprocess.DEVNULL,
                         stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True, env=e, start_new_session=True)
    first = ""
    try:
        # Its first line says when it will wake; a loaded machine may take a while to get that far.
        if select.select([p.stdout], [], [], 60)[0]:
            first = p.stdout.readline()
        time.sleep(3)
        # Looked at without reaping: an ended `p` keeps its pid until `communicate`, so the group
        # signaled below is its own.
        waiting = os.waitid(os.P_PID, p.pid, os.WEXITED | os.WNOHANG | os.WNOWAIT) is None
        launched = leak.args_log()
    finally:
        with contextlib.suppress(OSError):
            os.killpg(p.pid, signal.SIGKILL)
        said = first + p.communicate()[0]
    chk(waiting and launched == "" and "in 61m" in said and "launching" not in said,
        "resume-at waits for the reset before it launches anything",
        "resume-at did not wait (still running=%s, launched=%r): %s" % (waiting, launched, said))


def test_resume_at_wait_check_signals_only_an_unreaped_tool(fx, leak, monkeypatch, tmp_path):
    # The case above ends with a signal to the group `p` leads. A tool that has ended must still be
    # unreaped then, or its pid could be a stranger's. A stand-in that ends at once shows it.
    stub = tmp_path / "ends-at-once"
    stub.write_text("#!/bin/sh\n")
    stub.chmod(0o755)
    monkeypatch.setitem(globals(), "TOOL", stub)
    real_killpg, unreaped = os.killpg, []

    def killpg(pid, sig):
        try:
            os.waitid(os.P_PID, pid, os.WEXITED | os.WNOHANG | os.WNOWAIT)
        except ChildProcessError:
            unreaped.append(False)  # reaped: send nothing
            return
        unreaped.append(True)
        real_killpg(pid, sig)

    monkeypatch.setattr(os, "killpg", killpg)
    with pytest.raises(AssertionError, match="resume-at did not wait"):
        test_resume_at_does_not_launch_before_the_reset(fx, leak)
    chk(unreaped == [True], "the wait check signals the group only while the tool is unreaped", unreaped)


# ============================================================================== the handoff pointer

def test_handoff_pointer_never_guesses(fx):
    # The property under test is that this NEVER guesses. Every way of not having a usable handoff
    # must fail loudly, because the failure it replaces was silent: a stale path baked in still launches.
    hstate = fx.T / "hstate"
    real = fx.T / "real-handoff.md"
    real.write_text("hello\n")

    def hoff(*a):
        return fx.run("handoff", *a, env={"FLEET_STATE": hstate})

    r = hoff("alpha-canonical")
    chk(r.rc != 0 and "no handoff recorded" in r.out, "handoff fails loudly when no pointer exists",
        "handoff with no pointer (rc=%s): %s" % (r.rc, r.out))
    r = hoff("alpha-canonical", "--set", fx.T / "absent.md")
    chk(r.rc != 0 and "no such file" in r.out, "handoff --set refuses a pointer to a missing file",
        "handoff --set missing target (rc=%s): %s" % (r.rc, r.out))
    r = hoff("alpha-canonical", "--set", real)
    chk(r.rc == 0 and r.out == str(real), "handoff --set records an absolute path and echoes it",
        "handoff --set (rc=%s): %s" % (r.rc, r.out))
    r = hoff("alpha-canonical")
    chk(r.rc == 0 and r.out == str(real), "handoff resolves a recorded pointer", "handoff resolve (rc=%s): %s" % (r.rc, r.out))
    # The staleness case the design exists for: the pointer survives, its target does not.
    real.unlink()
    r = hoff("alpha-canonical")
    chk(r.rc != 0 and "points at a missing file" in r.out, "handoff fails when the pointer names a file that is gone",
        "handoff dangling pointer (rc=%s): %s" % (r.rc, r.out))
    (hstate / "beta-canonical.handoff").write_text("\n")
    r = hoff("beta-canonical")
    chk(r.rc != 0 and "is empty" in r.out, "handoff fails on an empty pointer file", "handoff empty pointer (rc=%s): %s" % (r.rc, r.out))
    r = hoff()
    chk(r.rc != 0 and "need a canonical name" in r.out, "handoff refuses a missing name", "handoff no name (rc=%s): %s" % (r.rc, r.out))


def test_up_refuses_an_unrecognized_word(fx):
    # Regression: the old parser checked only $1, so a stray argument silently disabled --dry-run and
    # launched a real canonical (observed live: `up foo --dry-run` started one). An unrecognized
    # word is refused as an unrecognized NAME; it must never be read as "no filter".
    r = fx.run("up", "foo", "--dry-run")
    chk(r.rc != 0 and "'foo' is not a canonical declared for this machine" in r.out,
        "up refuses an unrecognized name instead of launching", "up with a stray argument (rc=%s): %s" % (r.rc, r.out))
    chk("starting" not in r.out, "up launches nothing when it refuses", "up launched despite a bad argument: %s" % r.out)


def test_up_and_start_name_a_canonical(fx):
    # delta is declared and NOT running, beta is running: that asymmetry is what makes the name
    # filter falsifiable.
    out = fx.run("up", "delta-canonical", "--dry-run").out
    chk(seq(out, "would start", "delta-canonical"), "up <name> starts that canonical", "up <name>: %s" % out)
    out = fx.run("start", "delta-canonical", "--dry-run").out
    chk(seq(out, "would start", "delta-canonical"), "start is an alias for up", "start alias: %s" % out)


def test_a_live_process_the_listing_omits_holds_the_name(fx):
    # A live process that holds a name the sessions list omits: `up` refuses it and `status` says so,
    # rather than reading it MISSING (measured: a resumed canonical, idle, listed `done`).
    (fx.pids / "4242.json").write_text(json.dumps(
        {"pid": 4242, "sessionId": "s", "kind": "bg", "name": "delta-canonical", "procStart": "777", "status": "idle"}))
    out = fx.run("up", "delta-canonical", "--dry-run").out    # no /proc/4242: the record's process is gone
    chk(seq(out, "would start", "delta-canonical"), "up: a record whose pid is not running does not refuse (control)",
        "up with a dead record: %s" % out)
    (fx.proc / "4242").mkdir()
    (fx.proc / "4242" / "stat").write_text("4242 (claude) S 1 1 1 0 -1 0 0 0 0 0 0 0 0 0 20 0 1 0 777 1 1\n")
    out = fx.run("up", "delta-canonical", "--dry-run").out
    chk(seq(out, "REFUSED", "delta-canonical", "live process", "pid 4242") and "would start" not in out,
        "up refuses a name a live process holds though the sessions list omits it", "up with a live holder: %s" % out)
    # Not asserted: status's non-zero exit for LIVE-UNLISTED. Other names in this fixture read MISSING,
    # so the exit is non-zero with or without it.
    out = fx.run("status").out
    chk(seq(out, "delta-canonical", "LIVE-UNLISTED", "pid 4242"), "status names a live, unlisted holder instead of MISSING",
        "status with a live holder: %s" % out)
    line = "\n".join(l for l in out.split("\n") if l.startswith("delta-canonical"))
    chk("MISSING" not in line, "the live holder's line does not say MISSING", "status still says MISSING: %s" % out)


# A listing command that counts its calls and, from call RACE_AT on, makes a live process hold the seat's
# name (a per-process record and a /proc entry, as `Fx.live_holder` writes them). `up` reads the full
# listing once, after its first holder check and before its last-moment re-check, so the holder appears
# between the two, as a resume from the agents view would make it. The stand-in this replaces answered
# `live-holders` from a queue script run once per call, which assumed the queue was a program the tool
# started each time; the holder is now found in process, so the race is made where both implementations
# read: the sessions listing.
RACE_LISTING = '''import json, os, sys
c = os.environ["RACE_COUNT"]
n = (int(open(c).read() or 0) if os.path.exists(c) else 0) + 1
open(c, "w").write(str(n))
if n >= int(os.environ["RACE_AT"]):
    pid = 4343
    open(os.path.join(os.environ["FLEET_PID_RECORD_DIR"], "%d.json" % pid), "w").write(json.dumps(
        {"pid": pid, "sessionId": "abcdef0123456789", "kind": "bg", "name": "delta-canonical",
         "procStart": "777", "status": "idle"}))
    os.makedirs(os.path.join(os.environ["FLEET_PROC_ROOT"], str(pid)), exist_ok=True)
    open(os.path.join(os.environ["FLEET_PROC_ROOT"], str(pid), "stat"), "w").write(
        "%d (claude) S 1 1 1 0 -1 0 0 0 0 0 0 0 0 0 20 0 1 0 777 1 1\\n" % pid)
sys.stdout.write(open(os.environ["RACE_LISTING_FILE"]).read())
'''


def race_up(fx, at):
    """A holder that appears AFTER up's first check (a resume from the agents view meanwhile): up
    re-reads the holder just before launching. The full listing, which `up` reads once between its two
    checks, makes it appear on its call number `at` (1 is that read); 99 is the control, never a holder."""
    rq = fx.T / "race"
    rq.mkdir()
    (rq / "listing.py").write_text(RACE_LISTING)
    return fx.run("up", "delta-canonical", env={"RACE_COUNT": rq / "count", "RACE_AT": at,
                                                "RACE_LISTING_FILE": fx.T / "agents.json",
                                                "FLEET_AGENTS_JSON_ALL_CMD": "python3 %s" % (rq / "listing.py")})


def test_up_launches_when_no_holder_appears(fx):
    out = race_up(fx, 99).out
    chk(seq(out, "starting", "delta-canonical") and "delta-canonical" in fx.launches(),
        "up launches when no holder appears (race control)", "race control did not launch: %s" % out)


def test_up_reports_each_seats_check_checkout_and_launch_times(fx):
    # Jeremy, 2026-12-04, at work: `up` with several seats seemed slower for each seat it had already
    # started. Its own checks were measured flat (about 24 ms a seat over eight, as live sessions
    # accumulated), so each start says where its time went, and an ordinary `up` at work reads it.
    slow = fx.T / "slow-claude"
    slow.write_text("#!/bin/sh\ncase \" $* \" in *' --help '*) exit 0 ;; esac\nsleep 0.4\n")
    slow.chmod(0o755)
    rq = fx.T / "race"
    rq.mkdir()
    (rq / "listing.py").write_text(RACE_LISTING)
    out = fx.run("up", "delta-canonical", env={"RACE_COUNT": rq / "count", "RACE_AT": 99,
                                               "RACE_LISTING_FILE": fx.T / "agents.json",
                                               "FLEET_AGENTS_JSON_ALL_CMD": "python3 %s" % (rq / "listing.py"),
                                               "FLEET_CLAUDE_CMD": slow}).out
    m = re.search(r"^launched delta-canonical +checks ([0-9.]+)s, checkout ([0-9.]+)s, claude ([0-9.]+)s$", out, re.M)
    chk(m is not None and float(m.group(3)) >= 0.4 and float(m.group(1)) < 5,
        "up says how long each seat's checks, checkout update and claude launch took",
        "no timing line, or the launch's 0.4 s not in its claude figure: %s" % out)


def test_up_rechecks_the_holder_just_before_launching(fx):
    out = race_up(fx, 1).out
    chk(seq(out, "REFUSED", "delta-canonical", "took the name while up was checking", "pid 4343")
        and "delta-canonical" not in fx.launches(),
        "up re-checks the holder just before launching, and refuses one that appeared",
        "up launched over a holder that appeared after its first check: %s" % out)


def queue_request(fx, verb, state="request", name="delta-canonical"):
    """A request in the queue's directory, as `fleet-canonicals request` writes one (and the runner
    renames it to .running.json when it claims it)."""
    rq = fx.T / "requests" / "director-canonical"
    rq.mkdir(parents=True, exist_ok=True)
    rid = "20261204T000000Z-%s-abc123" % name
    (rq / ("%s.%s.json" % (rid, state))).write_text(json.dumps(
        {"id": rid, "time": 1, "verb": verb, "name": name, "reason": "test", "requester": "director-canonical"}))
    return rid


@pytest.mark.parametrize("verb,state", [("up", "request"), ("refresh", "request"), ("resume", "running")])
def test_up_refuses_a_seat_the_request_queue_is_about_to_start(fx, verb, state):
    # A person's `up` beside a queued or running start of the same seat would start it twice: the
    # queue's runner launches it too, and neither sees the other's session until both run.
    rid = queue_request(fx, verb, state)
    out = race_up(fx, 99).out
    chk(seq(out, "REFUSED", "delta-canonical", rid, "request cancel") and "delta-canonical" not in fx.launches(),
        "up refuses a seat a queued %s (%s) is about to start, naming the request" % (verb, state),
        "up started a seat the queue was starting (%s, %s): %s" % (verb, state, out))


def test_up_starts_a_seat_whose_only_queued_request_is_a_down(fx):
    queue_request(fx, "down")
    out = race_up(fx, 99).out
    chk(seq(out, "starting", "delta-canonical") and "delta-canonical" in fx.launches(),
        "a queued down does not stop up starting the seat", "up refused over a queued down: %s" % out)


def test_up_run_by_the_runner_is_not_refused_by_its_own_request(fx):
    queue_request(fx, "up", "running")
    rq = fx.T / "race"
    rq.mkdir()
    (rq / "listing.py").write_text(RACE_LISTING)
    out = fx.run("up", "delta-canonical", env={"RACE_COUNT": rq / "count", "RACE_AT": 99,
                                               "RACE_LISTING_FILE": fx.T / "agents.json",
                                               "FLEET_AGENTS_JSON_ALL_CMD": "python3 %s" % (rq / "listing.py"),
                                               "FLEET_VERB_FROM_RUNNER": "1"}).out
    chk(seq(out, "starting", "delta-canonical") and "delta-canonical" in fx.launches(),
        "the runner's own up is not refused by the request it is serving",
        "the runner's up refused its own request: %s" % out)


DPID = FAKE_PID


class Done:
    """A seat whose job went `done` while its process lives: the live listing leaves it out, the full
    one keeps it. refresh and down treat the process as the session; up still refuses it."""

    def __init__(self, fx):
        self.fx = fx
        fx.agents("dn-live.json", [])
        fx.agents("dn-all.json", [{"id": "dn000001", "name": "delta-canonical", "state": "done", "sessionId": "dn000001-sess",
                                   "cwd": "/x", "kind": "background", "startedAt": 1000}])
        fx.ftd_from(fx.T / "dn-all.json")
        doc = fx.hdoc("dn-handoff.md")
        fx.pointer(fx.state, "delta-canonical", doc, fx.now)

    def fc(self, *args):
        fx = self.fx
        return fx.run(*args, env={"FLEET_AGENTS_JSON_CMD": fx.cat(fx.T / "dn-live.json"),
                                  "FLEET_AGENTS_JSON_ALL_CMD": fx.cat(fx.T / "dn-all.json")})

    def holder(self, pid):
        self.fx.live_holder(pid, "delta-canonical", "dn000001-sess")


def test_a_done_seat_whose_process_lives_is_stopped_and_refreshed(fx):
    d = Done(fx)
    d.holder(DPID)
    r = d.fc("refresh", "delta-canonical", "--dry-run")
    chk(r.rc == 0 and "its job reads done or failed" in r.out
        and seq(r.out, "would refresh", "delta-canonical", "pid %s" % DPID, "dn000001") and "would start" in r.out,
        "refresh acts on a done seat whose process lives: stops that process and job, then starts",
        "refresh of a done seat with a live holder (rc=%s): %s" % (r.rc, r.out))
    r = d.fc("down", "delta-canonical", "--dry-run")
    chk(r.rc == 0 and "its job reads done or failed" in r.out
        and seq(r.out, "would stop", "delta-canonical", "pid %s" % DPID, "dn000001") and "1 target(s)" in r.out,
        "down acts on a done seat whose process lives", "down of a done seat with a live holder (rc=%s): %s" % (r.rc, r.out))
    r = d.fc("up", "delta-canonical", "--dry-run")
    chk(seq(r.out, "REFUSED", "delta-canonical", "live process") and "would start" not in r.out,
        "up still refuses a done seat whose process lives", "up of a done seat with a live holder: %s" % r.out)


def test_a_done_seats_guards_still_hold(fx):
    # The guards stay: a holder that is this session's ancestor is never stopped, and with no handoff
    # recorded refresh still refuses before it stops anything.
    d = Done(fx)
    d.holder(os.getpid())
    r = d.fc("refresh", "delta-canonical", "--dry-run")
    chk(r.rc != 0 and "running inside" in r.out and "would refresh" not in r.out,
        "refresh refuses a done seat whose process is the session running it", "self refresh of a done seat (rc=%s): %s" % (r.rc, r.out))
    r = d.fc("down", "delta-canonical", "--dry-run")
    chk(seq(r.out, "skip", "is this session") and "0 target(s)" in r.out,
        "down skips a done seat whose process is the session running it", "self down of a done seat: %s" % r.out)
    fx.drop_holder(os.getpid())
    d.holder(DPID)
    (fx.state / "delta-canonical.handoff").rename(fx.state / "delta-canonical.handoff.off")
    r = d.fc("refresh", "delta-canonical", "--dry-run")
    chk(r.rc != 0 and "no handoff is recorded" in r.out and "would refresh" not in r.out,
        "refresh of a done seat still runs the handoff gate before stopping", "gate skipped for a done seat (rc=%s): %s" % (r.rc, r.out))


def test_up_refuses_a_misspelled_name(fx):
    # The safety property: an unrecognized name must be REFUSED, never fall through to "no filter".
    r = fx.run("up", "delta-canonicl", "--dry-run")
    chk(r.rc != 0 and "not a canonical declared for this machine" in r.out,
        "up refuses a misspelled name instead of starting everything", "up with a typo (rc=%s): %s" % (r.rc, r.out))
    chk("would start" not in r.out, "up starts nothing when a name is refused",
        "up would have started something despite a bad name: %s" % r.out)


def test_down_needs_a_name_and_refuses_all_with_names(fx):
    r = fx.run("down")
    chk(r.rc != 0 and "need a canonical name" in r.out, "down refuses with no name (never closes the fleet by accident)",
        "bare down (rc=%s): %s" % (r.rc, r.out))
    r = fx.run("down", "alpha-canonical", "--all", "--dry-run")
    chk(r.rc != 0, "down refuses names and --all together", "down names+--all (rc=%s): %s" % (r.rc, r.out))


def alpha_handoff(fx):
    """alpha's handoff, committed, and its pointer recorded now (the gate `down` runs needs both)."""
    doc = fx.hdoc("real-handoff-alpha.md")
    fx.pointer(fx.state, "alpha-canonical", doc, fx.now)


def test_down_names_the_session_it_closes(fx):
    alpha_handoff(fx)
    out = fx.run("down", "alpha-canonical", "--dry-run").out
    chk(seq(out, "would stop", "alpha-canonical"), "down <name> targets that session", "down <name>: %s" % out)
    out = fx.run("down", "nosuch-canonical", "--dry-run").out
    chk("not running" in out, "down reports a name that is not running rather than passing silently", "down of an absent name: %s" % out)
    out = fx.run("stop", "alpha-canonical", "--dry-run").out
    chk(seq(out, "would stop", "alpha-canonical"), "stop is an alias for down", "stop alias: %s" % out)


def test_down_identifies_its_own_session_by_process_ancestry(fx):
    # Must never signal the session it runs in: a self-kill mid-run is indistinguishable from a crash.
    # With no session variable set (the fixture strips CLAUDE_*; a seat's shell carries
    # CLAUDE_CODE_SESSION_ID, tested below), the guard resolves the session by walking process
    # ancestry, the path a shell outside Claude Code takes. This process is an
    # ancestor of the tool spawned below, so a fixture naming it is exactly the real shape: a listed
    # session that is an ancestor, and no env var. --dry-run is mandatory: the check runs before the
    # close either way, but a regression without it would TERM this very process.
    p = fx.agents("self.json", [{"pid": os.getpid(), "id": "self", "name": "self-canonical", "sessionId": "sx", "startedAt": 1}])
    r = fx.run("down", "self-canonical", "--dry-run", env={"FLEET_AGENTS_JSON_CMD": fx.cat(p)})
    chk("is this session" in r.out, "down identifies its own session by process ancestry, with no CLAUDE_SESSION_ID",
        "ancestry-based self-protection did not fire: %s" % r.out)


def test_down_skips_the_session_it_runs_inside(fx):
    alpha_handoff(fx)
    out = fx.run("down", "alpha-canonical", env={"CLAUDE_SESSION_ID": "s1"}).out
    chk("is this session" in out and "0 target" in out, "down skips the session it is running inside",
        "down did not protect itself: %s" % out)
    # --all resolves through expected_names, so alpha must be rostered for this to reach it.
    out = fx.run("down", "--all", env=dict(rost(fx), CLAUDE_SESSION_ID="s1")).out
    chk("is this session" in out, "down --all also skips the running session", "down --all did not protect itself: %s" % out)



# ============================================================================== the freshness gate and refresh
# The gate's property is a COMPARISON, not an age: a handoff recorded BEFORE the session it would
# replace cannot describe that session's work, however recent it is in absolute terms. So every case
# fixes both clocks explicitly rather than relying on wall time.

NS_NAME = "2026-09-19-fleet-park-context-architecture.md"   # the real shape of an unstamped name: no HHMM, no seat
GS_NAME = "zeta-canonical-park.md"


class Gate:
    """zeta: running, declared, and the seat the gate cases run against."""

    def __init__(self, fx):
        self.fx = fx
        self.now = fx.now
        self.gstate = fx.T / "gstate"
        self.gs2 = fx.T / "gstate2"
        self.gh2 = fx.T / "ghandoffs"
        self.start = self.now - 3600
        # startedAt in MILLISECONDS, an hour ago: the units matter (see the to_secs case).
        self.zeta = fx.agents("zeta.json", [{"pid": P4, "id": "ddd4", "name": "zeta-canonical", "sessionId": "sz",
                                             "startedAt": (self.now - 3600) * 1000}])
        fx.ftd_from(self.zeta)
        self.empty = fx.agents("empty.json", [])
        self.zdoc = fx.hdoc("zeta-handoff.md")

    def zfc(self, *args, state=None, listing=None, env=None):
        e = {"FLEET_STATE": state or self.gstate, "FLEET_AGENTS_JSON_CMD": self.fx.cat(listing or self.zeta)}
        e.update(env or {})
        return self.fx.run(*args, env=e)

    def set_ptr(self, epoch, state=None, name="zeta-canonical", target=None):
        """Record a pointer stamped at an arbitrary time."""
        self.fx.pointer(state or self.gstate, name, target or self.zdoc, epoch)

    # the document-gate fixtures (gzfc/gfresh/gdoc)
    def gzfc(self, *args, listing=None, env=None):
        e = {"FLEET_STATE": self.gs2, "FLEET_HANDOFFS_DIR": self.gh2, "FLEET_AGENTS_JSON_CMD": self.fx.cat(listing or self.zeta)}
        e.update(env or {})
        return self.fx.run(*args, env=e)

    def gfresh(self, target, set_at):
        """A clean state and handoffs tree, and a pointer at <target> ('-' for the plain committed file)."""
        shutil.rmtree(self.gs2, ignore_errors=True)
        shutil.rmtree(self.gh2, ignore_errors=True)
        (self.gs2 / "handoff-staging").mkdir(parents=True)
        self.gh2.mkdir(parents=True)
        self.fx.pointer(self.gs2, "zeta-canonical", self.zdoc if target == "-" else target, set_at)

    def staged(self, epoch, name=GS_NAME):
        return self.gs2 / "handoff-staging" / ("%s-%s" % (gstamp(epoch), name))

    @staticmethod
    def gdoc(path):
        Path(path).parent.mkdir(parents=True, exist_ok=True)
        Path(path).write_text("x\n")


@pytest.fixture
def gate(fx):
    return Gate(fx)


def test_refresh_preflights_the_declaration(fx, gate):
    # Asserted on a name that IS running but is not declared. On a name merely absent the not-running
    # check would fire first, and this would pass without the pre-flight existing.
    orphan = fx.agents("orphan.json", [{"pid": P5, "id": "eee5", "name": "orphan-canonical", "sessionId": "so",
                                        "startedAt": fx.now * 1000}])
    r = gate.zfc("refresh", "orphan-canonical", "--dry-run", listing=orphan)
    chk(r.rc != 0 and "not a canonical declared for this machine" in r.out and "no way to start again" in r.out,
        "refresh pre-flights the declaration and refuses to stop what it cannot restart", "refresh pre-flight (rc=%s): %s" % (r.rc, r.out))
    chk("would refresh" not in r.out, "refresh stops nothing when the pre-flight refuses",
        "refresh would have stopped a session it cannot restart: %s" % r.out)


def test_refresh_of_a_name_that_is_not_running_launches_and_still_gates(fx, gate):
    # A name that is NOT running is LAUNCHED, not refused, but the gate still runs. The old refusal
    # sent the operator to `up`, which had no handoff gate, so it made the path WEAKER; the two
    # assertions are read together: the first alone would pass on an implementation that deleted the
    # branch and called `up`.
    r = gate.zfc("refresh", "delta-canonical", "--dry-run")
    chk(r.rc != 0 and "no handoff is recorded" in r.out, "refresh of a NOT-RUNNING name still runs the handoff gate (no handoff -> refused)",
        "not-running refresh skipped the gate (rc=%s): %s" % (r.rc, r.out))
    # theta is not running, is declared, and HAS a handoff recorded. It must launch.
    gate.set_ptr(gate.now, name="theta-canonical", target=fx.first_launch_handoff(gate.gstate, "theta-canonical"))
    r = gate.zfc("refresh", "theta-canonical", "--dry-run", listing=gate.empty)
    chk(r.rc == 0 and "not running" in r.out and seq(r.out, "would start", "theta-canonical"),
        "refresh launches a not-running name instead of making the operator retype it as 'up'",
        "not-running refresh did not launch (rc=%s): %s" % (r.rc, r.out))
    chk("would refresh" not in r.out, "refresh of a not-running name stops nothing (there is nothing to stop)",
        "refresh claimed to stop a session that was not running: %s" % r.out)


def test_a_pointer_whose_handoff_file_is_gone_is_refused(fx, gate):
    # The pointer read used to return its target unchecked, so a launch composed "Read <missing file>
    # first" and the successor started with no orientation and no error. Refused at the gate, which
    # runs before refresh's stop half, and in `up`, which has no gate, on a dry run as well.
    gate.set_ptr(gate.now, name="theta-canonical", target=fx.T / "theta-gone.md")
    r = gate.zfc("refresh", "theta-canonical", "--dry-run", listing=gate.empty)
    chk(r.rc != 0 and seq(r.out, "missing file", "theta-gone.md") and "would start" not in r.out,
        "refresh refuses a pointer whose handoff file is missing", "refresh accepted a missing handoff (rc=%s): %s" % (r.rc, r.out))
    r = gate.zfc("refresh", "theta-canonical", "--force", "why", "--dry-run", listing=gate.empty)
    chk(r.rc != 0 and "missing file" in r.out and "would start" not in r.out, "--force does not carry a missing handoff through",
        "--force launched with a missing handoff (rc=%s): %s" % (r.rc, r.out))
    r = gate.zfc("up", "theta-canonical", "--dry-run", listing=gate.empty)
    chk(r.rc != 0 and seq(r.out, "REFUSED", "theta-canonical", "missing file") and "would start" not in r.out,
        "up --dry-run refuses a missing handoff rather than rehearsing a blind launch",
        "up rehearsed a launch with a missing handoff (rc=%s): %s" % (r.rc, r.out))
    (gate.gstate / "theta-canonical.handoff").unlink()
    r = gate.zfc("up", "theta-canonical", "--dry-run", listing=gate.empty)
    chk(r.rc != 0 and seq(r.out, "REFUSED", "theta-canonical", "no handoff recorded"), "up --dry-run refuses a name with no pointer at all",
        "up rehearsed a launch with no pointer (rc=%s): %s" % (r.rc, r.out))


def test_up_names_the_next_step_when_no_pointer_exists(fx, gate):
    # The refusal names the next step, as down and refresh do. A candidate file is named only when
    # exactly one handoff for the seat exists; with none or several the operator picks, and `up`
    # never records a pointer itself.
    nsdir = fx.T / "ns-handoffs"
    nsdir.mkdir()

    def nsup():
        return gate.zfc("up", "theta-canonical", "--dry-run", listing=gate.empty, env={"FLEET_HANDOFFS_DIR": nsdir})

    r = nsup()
    chk(r.rc != 0 and "fleet-canonicals handoff theta-canonical --set <path-to-handoff>" in r.out and "none carries" in r.out,
        "up's missing-pointer refusal prints the handoff --set next step", "no next step on a missing pointer (rc=%s): %s" % (r.rc, r.out))
    (nsdir / "2026-01-01-0900-theta-canonical-park.md").write_text("# park\n")
    r = nsup()
    chk(r.rc != 0 and "fleet-canonicals handoff theta-canonical --set %s/2026-01-01-0900-theta-canonical-park.md" % nsdir in r.out,
        "with exactly one candidate, the next step names it", "one candidate not named (rc=%s): %s" % (r.rc, r.out))
    (nsdir / "2026-01-02-0900-theta-canonical-park.md").write_text("# park\n")
    r = nsup()
    chk(r.rc != 0 and "--set <path-to-handoff>" in r.out and "2 handoff files" in r.out and "--set %s/" % nsdir not in r.out,
        "with several candidates, none is named", "a candidate named among several (rc=%s): %s" % (r.rc, r.out))
    chk(not (gate.gstate / "theta-canonical.handoff").exists(), "up never records a pointer itself", "up recorded a pointer")


def test_init_writes_a_first_launch_handoff_for_a_never_launched_seat(fx, gate):
    # init: a NEVER-LAUNCHED seat gets a first-launch handoff from the record, and only such a seat.
    # theta has no pointer here; its transcripts are looked for under its launch directory's key.
    itd = fx.T / "init-transcripts"
    itd.mkdir()
    ptr = gate.gstate / "theta-canonical.handoff"

    def initfc(*args, env=None):
        return gate.zfc(*args, listing=gate.empty, env=dict({"FLEET_TRANSCRIPT_DIR": itd}, **(env or {})))

    r = initfc("init", "nosuch-canonical")
    chk(r.rc != 0 and "not a canonical declared for this machine" in r.out, "init refuses an undeclared name",
        "init of an undeclared name (rc=%s): %s" % (r.rc, r.out))
    ikey = re.sub(r"[^A-Za-z0-9]", "-", str(fx.T / "theta"))
    (itd / ikey).mkdir()
    (itd / ikey / "s1.jsonl").write_text('{"type":"agent-name","agentName":"theta-canonical","sessionId":"s1"}\n')
    r = initfc("init", "theta-canonical")
    chk(r.rc != 0 and "has a session transcript" in r.out and not ptr.exists(),
        "init refuses a seat with a transcript under its launch directory", "init over a seat that has run (rc=%s): %s" % (r.rc, r.out))
    shutil.rmtree(itd / ikey)
    # Only a finding on the seat's OWN project refuses: this record's other projects lack a leakPolicy
    # too, and the cases below pass despite them; with theta's removed, init names theta's.
    nopolicy = fx.T / "rec-nopolicy.yaml"
    nopolicy.write_text("".join(l + "\n" for l in (fx.T / "rec.yaml").read_text().split("\n") if l != "    leakPolicy: private").rstrip("\n") + "\n")
    r = initfc("init", "--dry-run", "theta-canonical", env={"FLEET_RECORD": nopolicy})
    chk(r.rc != 0 and seq(r.out, "not completely declared", "[policy-missing] theta:"),
        "init refuses a seat whose own project has a fleet-decl --check finding", "init over an incomplete declaration (rc=%s): %s" % (r.rc, r.out))
    r = initfc("init", "--dry-run", "theta-canonical")
    chk(r.rc == 0 and seq(r.out, "would init", "theta-canonical") and not ptr.exists(), "init --dry-run checks and writes nothing",
        "init --dry-run (rc=%s): %s" % (r.rc, r.out))
    r = initfc("init", "theta-canonical")
    ih = gate.zfc("handoff", "theta-canonical").out
    body = Path(ih).read_text() if Path(ih).is_file() else ""
    chk(r.rc == 0 and ih.endswith("theta-canonical-first-launch.md") and Path(ih).is_file()
        and "nothing to" in body and "canonicalLaunchDir: theta" in body,
        "init writes a first-launch handoff from the record and records the pointer", "init (rc=%s): %s / pointer: %s" % (r.rc, r.out, ih))
    r = initfc("up", "theta-canonical", "--dry-run")
    chk(r.rc == 0 and seq(r.out, "would start", "theta-canonical"), "after init, up accepts the seat", "up after init (rc=%s): %s" % (r.rc, r.out))
    r = initfc("init", "theta-canonical")
    chk(r.rc != 0 and "already has a handoff pointer" in r.out, "init refuses a seat that has a pointer", "a second init (rc=%s): %s" % (r.rc, r.out))
    ptr.unlink()
    fx.launchlog.write_text("")
    r = initfc("init", "--up", "theta-canonical")
    chk(r.rc == 0 and seq(r.out, "starting", "theta-canonical") and "theta-canonical" in fx.launches(),
        "init --up launches the seat", "init --up (rc=%s): %s" % (r.rc, r.out))


def test_init_handoff_starts_a_seat_whose_committed_kickoff_is_already_recorded(fx, gate):
    # A seat set up from a written kickoff, recorded with `handoff --set` and never launched: `init`
    # refuses it (it has a pointer) and the launch gate passes a seat with no transcript only on init's
    # first-launch file, so before `init --handoff` it started only by `up --force` from a terminal.
    itd = fx.T / "inith-transcripts"
    itd.mkdir()
    ptr = gate.gstate / "theta-canonical.handoff"
    stage = gate.gstate / "handoff-staging"
    stage.mkdir(parents=True, exist_ok=True)
    kick = stage / "theta-kickoff.md"
    kick.write_text("# theta kickoff\n\nread the project's register first\n")
    other = stage / "theta-other.md"
    other.write_text("# another handoff\n")
    stray = fx.T / "stray-kickoff.md"
    stray.write_text("# not in any handoff tree\n")

    def initfc(*args, env=None):
        return gate.zfc(*args, listing=gate.empty, env=dict({"FLEET_TRANSCRIPT_DIR": itd}, **(env or {})))

    r = initfc("handoff", "theta-canonical", "--set", kick)
    chk(r.rc == 0, "the kickoff is recorded", "handoff --set (rc=%s): %s" % (r.rc, r.out))
    r = initfc("up", "theta-canonical", "--dry-run")
    chk(r.rc != 0 and "works only from a terminal" in r.out and "init --handoff" in r.out,
        "the launch gate's refusal says --force is a terminal's and names init --handoff",
        "up over a recorded kickoff (rc=%s): %s" % (r.rc, r.out))
    r = initfc("init", "theta-canonical")
    chk(r.rc != 0 and "already has a handoff pointer" in r.out and "init --handoff" in r.out,
        "plain init still refuses a seat with a pointer, and names --handoff", "plain init (rc=%s): %s" % (r.rc, r.out))
    r = initfc("init", "--handoff", other, "theta-canonical")
    chk(r.rc != 0 and "names a different handoff" in r.out and initfc("handoff", "theta-canonical").out.strip() == str(kick),
        "init --handoff refuses when the recorded pointer names another file, and leaves it",
        "init --handoff over another pointer (rc=%s): %s" % (r.rc, r.out))
    ptr.unlink()
    # The fixture searches the whole temp root for placed handoffs; narrowed, the stray file is outside.
    r = initfc("init", "--handoff", stray, "theta-canonical", env={"FLEET_HANDOFFS_SEARCH": fx.T / "no-tree", "FLEET_HANDOFFS_DIR": ""})
    chk(r.rc != 0 and "outside the handoff directories" in r.out and not ptr.exists(),
        "init --handoff refuses a kickoff a launch could not name", "init --handoff, stray file (rc=%s): %s" % (r.rc, r.out))
    r = initfc("init", "--handoff", fx.T / "missing.md", "theta-canonical")
    chk(r.rc != 0 and "no such file" in r.out and not ptr.exists(),
        "init --handoff refuses a missing file", "init --handoff, missing file (rc=%s): %s" % (r.rc, r.out))
    initfc("handoff", "theta-canonical", "--set", kick)
    ikey = re.sub(r"[^A-Za-z0-9]", "-", str(fx.T / "theta"))
    (itd / ikey).mkdir()
    (itd / ikey / "s1.jsonl").write_text('{"type":"agent-name","agentName":"theta-canonical","sessionId":"s1"}\n')
    r = initfc("init", "--handoff", kick, "theta-canonical")
    chk(r.rc != 0 and "has a session transcript" in r.out, "init --handoff still refuses a seat that has run",
        "init --handoff over a seat that has run (rc=%s): %s" % (r.rc, r.out))
    shutil.rmtree(itd / ikey)
    r = initfc("init", "--dry-run", "--handoff", kick, "theta-canonical")
    chk(r.rc == 0 and "would init" in r.out and initfc("handoff", "theta-canonical").out.strip() == str(kick),
        "init --handoff --dry-run checks and writes nothing", "dry run (rc=%s): %s" % (r.rc, r.out))
    r = initfc("init", "--handoff", kick, "theta-canonical")
    ih = initfc("handoff", "theta-canonical").out.strip()
    body = Path(ih).read_text() if Path(ih).is_file() else ""
    chk(r.rc == 0 and ih.endswith("theta-canonical-first-launch.md") and str(kick) in body and "read it first" in body,
        "init --handoff writes a first-launch handoff naming the kickoff and records it",
        "init --handoff (rc=%s): %s / pointer %s / body %s" % (r.rc, r.out, ih, body))
    r = initfc("up", "theta-canonical", "--dry-run")
    chk(r.rc == 0 and seq(r.out, "would start", "theta-canonical"), "after init --handoff, up accepts the seat",
        "up after init --handoff (rc=%s): %s" % (r.rc, r.out))
    # With no pointer at all, --handoff works the same way.
    ptr.unlink()
    r = initfc("init", "--handoff", kick, "theta-canonical")
    chk(r.rc == 0 and str(kick) in Path(initfc("handoff", "theta-canonical").out.strip()).read_text(),
        "init --handoff works on a seat with no pointer", "init --handoff, no pointer (rc=%s): %s" % (r.rc, r.out))


def test_the_transcript_directory_follows_a_launch_directory_with_dot_dot_and_links(fx, gate):
    # Claude Code files a seat's transcripts under the directory the OS puts its process in: `..` collapsed,
    # symbolic links followed. init's "has run" check looks there, so it must name that directory.
    itd = fx.T / "dd-transcripts"
    itd.mkdir()

    def dd(launch, tag):
        rec = fx.T / ("rec-dd-%s.yaml" % tag)
        rec.write_text((fx.T / "rec.yaml").read_text().replace("canonicalLaunchDir: theta\n", "canonicalLaunchDir: %s\n" % launch))
        return gate.zfc("init", "--dry-run", "theta-canonical", listing=gate.empty, env={"FLEET_TRANSCRIPT_DIR": itd, "FLEET_RECORD": rec})

    def run_at(launch, tag, real):
        k = itd / re.sub(r"[^A-Za-z0-9]", "-", str(real))
        k.mkdir()
        (k / "s1.jsonl").write_text('{"type":"agent-name","agentName":"theta-canonical","sessionId":"s1"}\n')
        r = dd(launch, tag)
        shutil.rmtree(k)
        return r

    # `../<root's own name>/theta` is the directory theta, reached through a `..`
    r = run_at("../%s/theta" % fx.T.name, "dotdot", fx.T.resolve() / "theta")
    chk(r.rc != 0 and "has a session transcript" in r.out,
        "a launch directory with `..` is looked up under the directory it names", "dot-dot launch directory not resolved (rc=%s): %s" % (r.rc, r.out))
    # a symbolic link followed by `..`: the OS goes to the link target's parent, not the link's
    (fx.T / "ddreal" / "inner").mkdir(parents=True)
    (fx.T / "ddlink").symlink_to(fx.T / "ddreal" / "inner")
    r = run_at("ddlink/..", "link", fx.T.resolve() / "ddreal")
    chk(r.rc != 0 and "has a session transcript" in r.out,
        "a launch directory through a symbolic link is looked up under its real path", "link launch directory not resolved (rc=%s): %s" % (r.rc, r.out))
    r = dd("ddlink/..", "link-none")
    chk(r.rc == 0 and "would init" in r.out, "with no transcript there, the same seat is still initialised",
        "control: init --dry-run refused (rc=%s): %s" % (r.rc, r.out))


def test_refresh_refuses_a_missing_or_second_name_and_the_force_self_flag_is_gone(fx, gate):
    r = gate.zfc("refresh")
    chk(r.rc != 0 and "need a canonical name" in r.out, "refresh refuses with no name", "bare refresh (rc=%s): %s" % (r.rc, r.out))
    r = gate.zfc("refresh", "zeta-canonical", "eta-canonical", "--dry-run")
    chk(r.rc != 0 and "one name at a time" in r.out, "refresh refuses two names rather than half-refreshing a fleet",
        "refresh with two names (rc=%s): %s" % (r.rc, r.out))
    # A temporary --force-self flag existed once purely to measure whether the refusal protected
    # against anything. It did: the verb dies at the stop (it is a descendant of what it kills), the
    # relaunch never runs, and the harness respawns the killed worker with --resume, so the same
    # session returns reporting OK, having refreshed nothing. The flag was removed once measured;
    # this asserts it did not creep back.
    r = gate.zfc("refresh", "zeta-canonical", "--dry-run", "--force-self")
    chk(r.rc != 0 and "unknown option" in r.out, "--force-self is gone: the self-refusal has no escape hatch",
        "--force-self is accepted again (rc=%s): %s" % (r.rc, r.out))


def test_the_self_refusal_cites_what_was_measured(fx, gate):
    me = fx.agents("self.json", [{"pid": os.getpid(), "id": "self1", "name": "zeta-canonical", "sessionId": "ss",
                                  "startedAt": (gate.now - 3600) * 1000}])
    gate.set_ptr(gate.now)
    r = gate.zfc("refresh", "zeta-canonical", "--dry-run", listing=me)
    chk(r.rc != 0 and "MEASURED" in r.out and "reports OK" in r.out, "the self-refusal cites what was measured, not just a refusal",
        "self-refusal lost its evidence (rc=%s): %s" % (r.rc, r.out))


def test_the_gate_refuses_a_stale_handoff_and_passes_a_fresh_one(fx, gate):
    r = gate.zfc("refresh", "zeta-canonical", "--dry-run")
    chk(r.rc != 0 and "no handoff is recorded" in r.out, "gate refuses when no handoff is recorded at all", "gate no-handoff (rc=%s): %s" % (r.rc, r.out))
    chk("--stub" in r.out, "gate names the stub escape hatch in its refusal", "gate refusal does not say how to satisfy it: %s" % r.out)
    chk("would refresh" not in r.out, "gate refusal stops nothing", "gate refused but still stopped: %s" % r.out)
    # The case the gate exists for: a pointer that resolves PERFECTLY, to a handoff describing an
    # earlier sitting. Nothing else in the tool can see this: `handoff` itself reports it as healthy.
    gate.set_ptr(gate.now - 7200)
    r = gate.zfc("handoff", "zeta-canonical")
    chk(r.rc == 0, "a stale pointer still RESOLVES -- which is why the gate is needed", "fixture wrong, pointer does not resolve: %s" % r.out)
    r = gate.zfc("refresh", "zeta-canonical", "--dry-run")
    chk(r.rc != 0 and "PREDATES" in r.out, "gate refuses a handoff recorded before the session it would replace",
        "gate staleness (rc=%s): %s" % (r.rc, r.out))
    # ...and the other direction, or the gate is just "always refuse".
    gate.set_ptr(gate.now - 60)
    r = gate.zfc("refresh", "zeta-canonical", "--dry-run")
    chk(r.rc == 0 and seq(r.out, "would refresh", "zeta-canonical"), "gate passes a handoff recorded after the session started",
        "gate pass (rc=%s): %s" % (r.rc, r.out))
    chk(seq(r.out, "would start", "zeta-canonical"), "refresh --dry-run names both halves: what it would stop and what it would start",
        "refresh dry-run does not name the start half: %s" % r.out)
    chk(seq(r.out, "recorded", "ago)"), "refresh prints the handoff age it will resume from", "refresh does not report the handoff age: %s" % r.out)
    # UNITS. startedAt is milliseconds, set-at is seconds. Comparing them unconverted makes every
    # handoff look ~1000x older than its session, so the gate refuses unconditionally, which reads as
    # "the gate works" on every refusal case and is caught only by this pass case.
    chk("PREDATES" not in r.out, "gate converts startedAt ms to seconds before comparing",
        "gate compared ms against s and refused a fresh handoff: %s" % r.out)


# --- the gate reads the DOCUMENT the pointer names, by its standard name only ---
# A pointer recorded after the start can still name a superseded document, or miss a newer one.
# Standard name: YYYY-MM-DD-HHMM-<seat>-(park|checkpoint).md, exactly; anything else is not read.
# Each refusal is paired with a control that must pass, so a gate that always refuses fails.

def test_the_gate_refuses_a_document_stamped_before_the_session(fx, gate):
    g, start = gate, gate.start
    f = g.staged(start - 7200)
    g.gfresh(f, g.now - 60)
    g.gdoc(f)
    r = g.gzfc("refresh", "zeta-canonical", "--dry-run")
    chk(r.rc != 0 and "BEFORE the session started" in r.out,
        "gate refuses a pointer, recorded after the start, naming a document stamped before it",
        "document predating the session passed (rc=%s): %s" % (r.rc, r.out))
    r = g.gzfc("refresh", "zeta-canonical", "--force", "test", "--dry-run")
    chk(r.rc == 0 and "FORCED" in r.out, "--force skips the document-stamp refusal", "--force (rc=%s): %s" % (r.rc, r.out))
    r = g.gzfc("refresh", "zeta-canonical", "--stub", "test", "--dry-run")
    # (dry run: --stub writes nothing, so this asserts the gate PASSED; the written stub over the same
    # refusal is asserted for real in the up-gate cases, "refresh --stub of a stale stopped seat")
    chk(r.rc == 0 and "would write a stub handoff" in r.out and "BEFORE the session started" not in r.out,
        "--stub passes over the document-stamp refusal (dry run)", "--stub (rc=%s): %s" % (r.rc, r.out))
    # control: stamped in the same minute as the session's start
    f = g.staged(start)
    g.gfresh(f, g.now - 60)
    g.gdoc(f)
    r = g.gzfc("refresh", "zeta-canonical", "--dry-run")
    chk(r.rc == 0 and "would refresh" in r.out, "gate passes a standard target stamped in the same minute as the start",
        "same-minute target refused (rc=%s): %s" % (r.rc, r.out))


def test_the_gate_refuses_a_target_while_a_newer_handoff_exists(fx, gate):
    g, start = gate, gate.start
    f = g.staged(start + 600)
    g.gfresh(f, g.now - 60)
    g.gdoc(f)
    newer = g.gh2 / ("%s-%s" % (gstamp(start + 1800), GS_NAME))
    g.gdoc(newer)
    r = g.gzfc("refresh", "zeta-canonical", "--dry-run")
    chk(r.rc != 0 and "NEWER handoff" in r.out and "handoff zeta-canonical --set %s" % newer in r.out,
        "gate refuses a standard target while a newer one is placed, naming it and the command",
        "newer placed handoff not caught (rc=%s): %s" % (r.rc, r.out))
    r = g.gzfc("refresh", "zeta-canonical", "--force", "test", "--dry-run")
    chk(r.rc == 0 and "FORCED" in r.out, "--force skips the newer-handoff refusal", "--force newer (rc=%s): %s" % (r.rc, r.out))
    # a non-standard target is compared by the pointer's set-at minute
    g.gfresh("-", g.now - 60)
    newer = g.staged(g.now)
    g.gdoc(newer)
    r = g.gzfc("refresh", "zeta-canonical", "--dry-run")
    chk(r.rc != 0 and "NEWER handoff" in r.out and "--set %s" % newer in r.out,
        "gate refuses a non-standard target when a standard file is stamped after the pointer was set",
        "newer staged file vs non-standard target (rc=%s): %s" % (r.rc, r.out))


def test_the_gate_dates_a_non_standard_target_by_its_first_commit(fx, gate):
    # A non-standard target is dated by the commit that ADDED it, never by the pointer's own time: a
    # pointer recorded after the start can name an old document whose name carries no stamp.
    g, start, now = gate, gate.start, gate.now
    nsr = fx.T / "nsrepo"

    def fresh_repo():
        shutil.rmtree(nsr, ignore_errors=True)
        nsr.mkdir()

    # a. committed BEFORE the start: refused, though the pointer was recorded after it
    fresh_repo()
    g.gdoc(nsr / NS_NAME)
    fx.hcommit(nsr, NS_NAME, start - 7200)
    g.gfresh(nsr / NS_NAME, now - 60)
    r = g.gzfc("refresh", "zeta-canonical", "--dry-run")
    chk(r.rc != 0 and "BEFORE the session started" in r.out and "committed" in r.out,
        "gate refuses a non-standard target committed before the session started",
        "non-standard target committed before the start passed (rc=%s): %s" % (r.rc, r.out))
    r = g.gzfc("refresh", "zeta-canonical", "--force", "test", "--dry-run")
    chk(r.rc == 0 and "FORCED" in r.out, "--force skips the committed-before-start refusal", "--force old non-standard (rc=%s): %s" % (r.rc, r.out))
    # b. committed AFTER the start: passes (the control for a)
    fresh_repo()
    g.gdoc(nsr / NS_NAME)
    fx.hcommit(nsr, NS_NAME, start + 600)
    g.gfresh(nsr / NS_NAME, now - 60)
    r = g.gzfc("refresh", "zeta-canonical", "--dry-run")
    chk(r.rc == 0 and "would refresh" in r.out, "gate passes a non-standard target committed after the session started",
        "non-standard target committed after the start refused (rc=%s): %s" % (r.rc, r.out))
    # b2. committed BEFORE the start, then MOVED (git mv, committed) AFTER it: the document is still
    # as old as its first commit, so it is refused; a path-limited log without --follow reads the
    # move as an add
    fresh_repo()
    g.gdoc(nsr / NS_NAME)
    fx.hcommit(nsr, NS_NAME, start - 7200)
    (nsr / "moved").mkdir()
    e = dict(fx.env, GIT_AUTHOR_DATE="@%s +0000" % (start + 600), GIT_COMMITTER_DATE="@%s +0000" % (start + 600))
    subprocess.run(["git", "-C", str(nsr), "mv", NS_NAME, "moved/" + NS_NAME], check=True, env=e, capture_output=True)
    subprocess.run(["git", "-C", str(nsr), "commit", "-q", "-m", "move " + NS_NAME], check=True, env=e, capture_output=True)
    g.gfresh(nsr / "moved" / NS_NAME, now - 60)
    r = g.gzfc("refresh", "zeta-canonical", "--dry-run")
    chk(r.rc != 0 and "BEFORE the session started" in r.out,
        "gate dates a moved non-standard target by the commit that first added it, not the move",
        "moved non-standard target committed before the start passed (rc=%s): %s" % (r.rc, r.out))
    # c. in a repository but never committed: the pointer check that runs before the gate (and which
    # --force does not lift) already refuses it, so the gate never has to date such a file
    fresh_repo()
    subprocess.run(["git", "-C", str(nsr), "init", "-q"], check=True, env=fx.env, capture_output=True)
    g.gdoc(nsr / NS_NAME)
    g.gfresh(nsr / NS_NAME, now - 60)
    r = g.gzfc("refresh", "zeta-canonical", "--dry-run")
    chk(r.rc != 0 and "not committed" in r.out, "an uncommitted non-standard target in a repository is refused before the gate",
        "uncommitted non-standard target in a repository passed (rc=%s): %s" % (r.rc, r.out))
    # d. not in a repository at all
    del fx.env["FLEET_HANDOFFS_REPO"]     # so no checkout is named
    g.gfresh("-", now - 60)
    g.gdoc(fx.T / "nogit" / NS_NAME)
    fx.pointer(g.gs2, "zeta-canonical", fx.T / "nogit" / NS_NAME, now - 60)
    r = g.gzfc("refresh", "zeta-canonical", "--dry-run")
    chk(r.rc != 0 and "cannot be dated" in r.out and "--force" in r.out,
        "gate refuses a non-standard target outside any repository, saying it cannot be dated and naming --force",
        "non-standard target outside a repository passed (rc=%s): %s" % (r.rc, r.out))
    r = g.gzfc("refresh", "zeta-canonical", "--force", "test", "--dry-run")
    chk(r.rc == 0 and "FORCED" in r.out, "--force passes an undatable non-standard target", "--force undatable (rc=%s): %s" % (r.rc, r.out))


def test_the_gate_controls_that_must_pass(fx, gate):
    g, start, now = gate, gate.start, gate.now
    # a datable target with no newer standard file
    nsr = fx.T / "nsrepo"
    nsr.mkdir()
    g.gdoc(nsr / NS_NAME)
    fx.hcommit(nsr, NS_NAME, start + 600)
    g.gfresh(nsr / NS_NAME, now - 60)
    g.gdoc(g.staged(now - 1800))
    r = g.gzfc("refresh", "zeta-canonical", "--dry-run")
    chk(r.rc == 0 and "would refresh" in r.out, "gate passes a non-standard target committed after the start with no newer standard file",
        "no-newer control refused (rc=%s): %s" % (r.rc, r.out))
    f = g.staged(start + 600)
    g.gfresh(f, now - 60)
    g.gdoc(f)
    g.gdoc(g.gh2 / f.name)
    r = g.gzfc("refresh", "zeta-canonical", "--dry-run")
    chk(r.rc == 0 and "would refresh" in r.out, "a placed and a staged copy sharing the target's basename do not trigger the newer check",
        "same-basename copies refused (rc=%s): %s" % (r.rc, r.out))
    fx.env["FLEET_HANDOFFS_REPO"] = str(fx.hrepo)     # the plain committed file's checkout again
    g.gfresh("-", now - 60)
    g.gdoc(g.staged(now, "eta-canonical-park.md"))
    g.gdoc(g.gh2 / ("%s-x-zeta-canonical-park.md" % gstamp(now)))
    g.gdoc(g.gh2 / ("%s-zeta-canonical-checkpoint.md.bak" % gstamp(now)))
    r = g.gzfc("refresh", "zeta-canonical", "--dry-run")
    chk(r.rc == 0 and "would refresh" in r.out, "another seat's newer file, including one whose name ends with this seat's, is ignored",
        "other seat's newer file refused (rc=%s): %s" % (r.rc, r.out))
    g.gfresh("-", now - 60)
    g.gdoc(g.gh2 / ("%s-zeta-canonical-park-notes.md" % gstamp(now)))
    r = g.gzfc("refresh", "zeta-canonical", "--dry-run")
    chk(r.rc == 0 and "would refresh" in r.out, "a name that is not exactly standard (...-park-notes.md) is not read",
        "non-standard name refused (rc=%s): %s" % (r.rc, r.out))


def test_the_gate_refuses_when_no_session_start_is_known(fx, gate):
    # No known session start: neither a listing startedAt nor a transcript.
    nostart = fx.agents("zeta-nostart.json", [{"pid": P4, "id": "ddd4", "name": "zeta-canonical", "sessionId": "sz"}])
    gate.gfresh("-", gate.now - 60)
    env = {"FLEET_TRANSCRIPT_DIR": fx.T / "nope"}
    r = gate.gzfc("refresh", "zeta-canonical", "--dry-run", listing=nostart, env=env)
    chk(r.rc != 0 and "start of 'zeta-canonical''s session is not known" in r.out, "gate refuses rather than skips when no session start is known",
        "no-start gate passed (rc=%s): %s" % (r.rc, r.out))
    r = gate.gzfc("refresh", "zeta-canonical", "--force", "test", "--dry-run", listing=nostart, env=env)
    chk(r.rc == 0 and "FORCED" in r.out, "--force passes a session with no known start", "--force no-start (rc=%s): %s" % (r.rc, r.out))


# --- WORK SINCE THE PARK: a seat that parked and then kept working in the same session. The
# threshold is 40 main-thread tool calls after the document's date (twice the largest tail measured
# after a real park); a refusal needs MORE than 40, so 40 itself is the boundary control.

class Wsp:
    def __init__(self, fx, g):
        self.fx, self.g = fx, g
        self.dir = fx.T / "wsp-transcripts"
        self.listing = fx.agents("zeta-wsp.json", [{"pid": P5, "id": "eee5", "name": "zeta-canonical", "sessionId": "swp",
                                                    "startedAt": (g.now - 3600) * 1000}])
        d = g.now - 3000
        self.doc = d - d % 60          # the park's stamp (minute precision, so the minute below it)

    @staticmethod
    def giso(e):
        return iso(e, ".250Z")

    def build(self, after, before, side, dups=0):
        """A transcript for session swp. It opens two hours ago (before the document), has <before> tool
        calls dated before the document, <after> after it of which <side> are isSidechain:true, and
        <dups> EXTRA lines repeating the last after-call's id (one assistant message split across lines)."""
        shutil.rmtree(self.dir, ignore_errors=True)
        (self.dir / "proj").mkdir(parents=True)
        now, doc, lines = self.g.now, self.doc, []
        lines.append({"type": "user", "isSidechain": False, "timestamp": self.giso(now - 7200)})
        for i in range(1, before + 1):
            lines.append({"type": "assistant", "isSidechain": False, "timestamp": self.giso(doc - 600 - i),
                          "message": {"id": "mb%d" % i, "content": [{"type": "text", "text": "x"}, {"type": "tool_use", "id": "tb%d" % i}]}})
        for i in range(1, after + 1):
            lines.append({"type": "assistant", "isSidechain": i <= side, "timestamp": self.giso(doc + 60 + i),
                          "message": {"id": "ma%d" % i, "content": [{"type": "tool_use", "id": "ta%d" % i}]}})
        for i in range(1, dups + 1):
            lines.append({"type": "assistant", "isSidechain": False, "timestamp": self.giso(doc + 200 + i),
                          "message": {"id": "ma1", "content": [{"type": "tool_use", "id": "ta1"}]}})
        (self.dir / "proj" / "swp.jsonl").write_text("".join(json.dumps(l) + "\n" for l in lines))

    def fresh(self):
        f = self.g.staged(self.doc)
        self.g.gfresh(f, self.g.now - 60)
        self.g.gdoc(f)

    def fc(self, *args):
        return self.g.gzfc(*args, listing=self.listing, env={"FLEET_TRANSCRIPT_DIR": self.dir})


def test_the_gate_refuses_a_session_that_kept_working_after_its_park(fx, gate):
    w = Wsp(fx, gate)
    w.build(41, 0, 0)
    w.fresh()
    r = w.fc("refresh", "zeta-canonical", "--dry-run")
    chk(r.rc != 0 and "kept working" in r.out and "41" in r.out and "limit is 40" in r.out
        and seq(r.out, "owes a", "park") and "--force" in r.out and "--stub" in r.out and "handoff zeta-canonical --set" in r.out,
        "gate refuses a session with 41 main-thread tool calls after the document date",
        "41 tool calls after the park passed or lacked the text (rc=%s): %s" % (r.rc, r.out))
    r = w.fc("refresh", "zeta-canonical", "--force", "test", "--dry-run")
    chk(r.rc == 0 and "FORCED" in r.out, "--force skips the work-since-park refusal", "--force work-since-park (rc=%s): %s" % (r.rc, r.out))


def test_the_gate_counts_only_main_thread_calls_after_the_document(fx, gate):
    w = Wsp(fx, gate)
    w.build(40, 0, 0)
    w.fresh()
    r = w.fc("refresh", "zeta-canonical", "--dry-run")
    chk(r.rc == 0 and "would refresh" in r.out and "kept working" not in r.out,
        "gate passes exactly 40 tool calls after the document date (the boundary)", "40 tool calls refused (rc=%s): %s" % (r.rc, r.out))
    w.build(40, 5, 0)       # 45 calls in all, 5 of them before the document
    w.fresh()
    r = w.fc("refresh", "zeta-canonical", "--dry-run")
    chk(r.rc == 0 and "would refresh" in r.out, "gate counts only tool calls AFTER the document date (41+ in all, 40 after)",
        "calls before the document date were counted (rc=%s): %s" % (r.rc, r.out))
    w.build(41, 0, 1)       # 41 after, 1 of them a sidechain
    w.fresh()
    r = w.fc("refresh", "zeta-canonical", "--dry-run")
    chk(r.rc == 0 and "would refresh" in r.out, "gate does not count isSidechain tool calls", "sidechain tool calls were counted (rc=%s): %s" % (r.rc, r.out))
    w.build(40, 0, 0, 5)    # 45 lines, 40 distinct tool_use ids
    w.fresh()
    r = w.fc("refresh", "zeta-canonical", "--dry-run")
    chk(r.rc == 0 and "would refresh" in r.out, "gate counts distinct tool_use ids, not lines (one message split across lines)",
        "split message lines were counted more than once (rc=%s): %s" % (r.rc, r.out))


def test_the_work_check_fails_closed_without_a_transcript(fx, gate):
    # no transcript for the listed session: REFUSED (it used to be skipped with a note and pass)
    w = Wsp(fx, gate)
    w.fresh()
    r = gate.gzfc("refresh", "zeta-canonical", "--dry-run", listing=w.listing, env={"FLEET_TRANSCRIPT_DIR": fx.T / "nope"})
    chk(r.rc != 0 and "no readable transcript" in r.out and "--force" in r.out and "would refresh" not in r.out,
        "with no transcript the work-since-park check refuses (fails closed), naming --force",
        "missing transcript passed or lacked the text (rc=%s): %s" % (r.rc, r.out))


def test_stub_satisfies_the_gate_and_repoints_the_pointer(fx, gate):
    # These run the REAL verb: a stopped seat with no pointer, so `refresh` goes gate -> `up`, and the
    # launcher is `false`, so nothing starts and no real state is touched.
    sstate = fx.T / "sstate"
    sstate.mkdir()
    empty = fx.agents("s-empty.json", [])
    env = {"FLEET_STATE": sstate, "FLEET_CLAUDE_CMD": "false", "FLEET_AGENTS_JSON_CMD": fx.cat(empty),
           "FLEET_AGENTS_JSON_ALL_CMD": fx.cat(empty)}
    r = fx.run("refresh", "zeta-canonical", "--stub", "nothing in flight", env=env)
    # (rc is the launcher's: `false` exits 1, so only the gate's output is asserted)
    chk("stub written and recorded" in r.out and "REFUSED" not in r.out, "--stub satisfies the gate with no prior handoff", "--stub (rc=%s): %s" % (r.rc, r.out))
    stubs = sorted((sstate / "stub-handoffs").glob("*-zeta-canonical-stub.md")) if (sstate / "stub-handoffs").is_dir() else []
    stub = stubs[0] if stubs else None
    chk(stub is not None and stub.stat().st_size > 0, "--stub writes a real, non-empty handoff file", "--stub wrote no file")
    body = stub.read_text() if stub else ""
    chk("nothing in flight" in body, "--stub records the reason it was given", "--stub dropped the reason: %s" % body)
    chk("no orientation to inherit" in body, "--stub tells the successor outright that there is nothing to inherit",
        "--stub body does not say there is nothing to inherit")
    # The point of stub-over-bypass: the pointer now names the stub, so the NEXT run is satisfied by a
    # real artifact rather than by a flag having been passed once.
    chk(fx.run("handoff", "zeta-canonical", env=env).out == str(stub), "--stub repoints the handoff pointer at the stub it wrote",
        "--stub did not record the pointer")


def test_handoff_set_stamps_when_it_was_recorded(fx, gate):
    gate.zfc("handoff", "zeta-canonical", "--set", gate.zdoc)
    text = (gate.gstate / "zeta-canonical.handoff").read_text()
    chk("# set-at " in text, "handoff --set stamps when it was recorded", "no set-at stamp written")
    got = gate.zfc("handoff", "zeta-canonical").out
    chk(got == str(gate.zdoc), "the stamp does not break pointer resolution (reader strips #-comments)", "stamp broke resolution: %s" % got)


def test_a_pointer_written_before_stamping_falls_back_to_the_file_mtime(fx, gate):
    # A pointer written before stamping existed must still work: there are live ones on this fleet.
    gate.gstate.mkdir()
    ptr = gate.gstate / "zeta-canonical.handoff"
    ptr.write_text("%s\n" % gate.zdoc)
    os.utime(ptr, (gate.now - 60, gate.now - 60))
    r = gate.zfc("refresh", "zeta-canonical", "--dry-run")
    chk(r.rc == 0, "an unstamped legacy pointer falls back to file mtime rather than failing", "legacy pointer rejected (rc=%s): %s" % (r.rc, r.out))


def test_down_gates_the_holder_but_not_all_or_dedupe(fx, gate):
    env = dict(rost(fx), FLEET_STATE=gate.gstate)
    r = fx.run("down", "alpha-canonical", "--dry-run", env=env)
    chk(r.rc != 0 and "no handoff is recorded" in r.out, "down <name> gates the session that holds the name", "down gate (rc=%s): %s" % (r.rc, r.out))
    chk("would stop" not in r.out, "down closes nothing when the gate refuses", "down closed despite the gate: %s" % r.out)
    # --all is the ramp-down path: no successor is coming, so there is nothing to hand over to. If this
    # ever starts gating, the fleet's ramp-down wedges.
    r = fx.run("down", "--all", "--dry-run", env=env)
    chk(r.rc == 0 and "no handoff is recorded" not in r.out, "down --all is exempt from the gate (ramp-down, not a handover)",
        "down --all was gated (rc=%s): %s" % (r.rc, r.out))
    # beta has two rows; the OLDER one is a superseded duplicate that was already replaced. Demanding
    # a handoff from it would wedge the takeover path. Only the holder is gated.
    r = fx.run("dedupe", "--dry-run", env=env)
    chk(r.rc == 0 and str(P2) in r.out, "dedupe is exempt from the gate (it closes rows that were already superseded)",
        "dedupe was gated (rc=%s): %s" % (r.rc, r.out))


def test_down_refuses_a_session_that_kept_working_after_its_park(fx, gate):
    # The work-since-park count, through `down` (the Python gate): more than 40 main-thread tool calls
    # after the document's date refuse; 40 is the boundary; sidechain calls and repeated lines do not count.
    w = Wsp(fx, gate)
    w.build(41, 0, 0)
    w.fresh()
    r = w.fc("down", "zeta-canonical", "--dry-run")
    chk(r.rc != 0 and "kept working" in r.out and "41" in r.out and "limit is 40" in r.out and "would stop" not in r.out
        and "--force" in r.out and "--stub" in r.out,
        "down refuses a session with 41 main-thread tool calls after the document date",
        "41 tool calls after the park passed or lacked the text (rc=%s): %s" % (r.rc, r.out))
    r = w.fc("down", "zeta-canonical", "--force", "test", "--dry-run")
    chk(r.rc == 0 and "FORCED" in r.out and "would stop" in r.out, "down --force skips the work-since-park refusal",
        "--force work-since-park (rc=%s): %s" % (r.rc, r.out))
    for args, label in (((40, 0, 0), "exactly 40 calls"), ((40, 5, 0), "calls before the document"),
                        ((41, 0, 1), "a sidechain call"), ((40, 0, 0, 5), "one message split across lines")):
        w.build(*args)
        w.fresh()
        r = w.fc("down", "zeta-canonical", "--dry-run")
        chk(r.rc == 0 and "would stop" in r.out and "kept working" not in r.out, "down passes %s" % label,
            "%s refused (rc=%s): %s" % (label, r.rc, r.out))


def test_down_stub_replaces_the_pointer_and_never_the_real_handoff(fx, gate):
    # --stub writes a NEW stub file and records the pointer to it; the recorded handoff stays as it was.
    # --force leaves the pointer exactly where it is and writes no stub.
    w = Wsp(fx, gate)
    w.build(0, 0, 0)
    w.fresh()
    real = gate.staged(w.doc)
    before = real.read_text()
    r = w.fc("down", "zeta-canonical", "--force", "kept")
    stubs = gate.gs2 / "stub-handoffs"
    chk(r.rc == 0 and "FORCED" in r.out and not stubs.exists() and w.fc("handoff", "zeta-canonical").out == str(real),
        "down --force writes no stub and leaves the pointer on the real handoff", "--force (rc=%s): %s" % (r.rc, r.out))
    r = w.fc("down", "zeta-canonical", "--stub", "nothing in flight")
    made = sorted(stubs.glob("*-zeta-canonical-stub.md")) if stubs.is_dir() else []
    chk(r.rc == 0 and "stub written and recorded" in r.out and len(made) == 1 and "nothing in flight" in made[0].read_text()
        and w.fc("handoff", "zeta-canonical").out == str(made[0]),
        "down --stub writes a stub and records the pointer to it", "--stub (rc=%s, stubs %s): %s" % (r.rc, made, r.out))
    chk(real.exists() and real.read_text() == before, "down --stub leaves the real handoff file untouched",
        "the real handoff was changed or removed: %r" % (real.read_text() if real.exists() else None))


def test_down_gate_compares_the_handoff_with_the_holders_true_start(fx, gate):
    # The freshness comparisons, through `down` (the Python gate): the equal-second boundary, the true start
    # read from the transcript after a resume, and the holder (newest row) of a name with a superseded one.
    g, start, now = gate, gate.start, gate.now
    g.gfresh("-", start)
    r = g.gzfc("down", "zeta-canonical", "--dry-run")
    chk(r.rc != 0 and "PREDATES" in r.out and "would stop" not in r.out, "down refuses a pointer recorded in the very second the session started",
        "equal-second pointer passed (rc=%s): %s" % (r.rc, r.out))
    g.gfresh("-", start + 1)
    r = g.gzfc("down", "zeta-canonical", "--dry-run")
    chk(r.rc == 0 and "would stop" in r.out and "PREDATES" not in r.out, "down passes a pointer one second after the start (control)",
        "one second after the start refused (rc=%s): %s" % (r.rc, r.out))
    # a resume rewrote the listing's start to 10 minutes ago; the transcript still begins an hour ago
    resumed = fx.agents("zeta-resumed.json", [{"pid": P4, "id": "ddd4", "name": "zeta-canonical", "sessionId": "sz", "startedAt": (now - 600) * 1000}])
    g.gfresh("-", now - 1800)
    r = g.gzfc("down", "zeta-canonical", "--dry-run", listing=resumed)
    chk(r.rc == 0 and "would stop" in r.out and seq(r.out, "resumed:", "using the transcript"),
        "down reads the session's true start from its transcript, and says it did", "resumed session refused or silent (rc=%s): %s" % (r.rc, r.out))
    g.gfresh("-", now - 5000)
    r = g.gzfc("down", "zeta-canonical", "--dry-run", listing=resumed)
    chk(r.rc != 0 and "PREDATES" in r.out, "down still refuses a handoff older than the transcript's start", "stale pointer passed (rc=%s): %s" % (r.rc, r.out))
    # two rows under the name: the NEWER one holds it, so a pointer recorded between their starts predates it
    two = fx.agents("zeta-two.json", [{"pid": P5, "id": "eee5", "name": "zeta-canonical", "sessionId": "sold", "startedAt": (now - 7200) * 1000},
                                      {"pid": P4, "id": "ddd4", "name": "zeta-canonical", "sessionId": "sz", "startedAt": start * 1000}])
    fx.ftd_from(two)
    g.gfresh("-", now - 5000)
    r = g.gzfc("down", "zeta-canonical", "--dry-run", listing=two)
    chk(r.rc != 0 and "PREDATES" in r.out, "down gates against the holder of the name, not a superseded row", "superseded row used (rc=%s): %s" % (r.rc, r.out))


def test_down_refuses_a_newer_handoff_and_gates_every_named_seat_first(fx, gate):
    g, start, now = gate, gate.start, gate.now
    f = g.staged(start + 600)
    g.gfresh(f, now - 60)
    g.gdoc(f)
    newer = g.gh2 / ("%s-%s" % (gstamp(start + 1800), GS_NAME))
    g.gdoc(newer)
    r = g.gzfc("down", "zeta-canonical", "--dry-run")
    chk(r.rc != 0 and "NEWER handoff" in r.out and "handoff zeta-canonical --set %s" % newer in r.out and "would stop" not in r.out,
        "down refuses a standard target while a newer one is placed, naming it and the command", "newer handoff not caught (rc=%s): %s" % (r.rc, r.out))
    # two names: the gate runs over every one BEFORE anything is stopped, so a refused second name stops the first too
    g.gfresh("-", start - 100)
    alpha = fx.agents("two-seats.json", [{"pid": P1, "id": "aaa1", "name": "alpha-canonical", "sessionId": "sa", "startedAt": start * 1000},
                                         {"pid": P4, "id": "ddd4", "name": "zeta-canonical", "sessionId": "sz", "startedAt": start * 1000}])
    fx.ftd_from(alpha)
    fx.pointer(g.gs2, "alpha-canonical", fx.hdoc("alpha-doc.md"), now - 60)
    r = g.gzfc("down", "alpha-canonical", "zeta-canonical", "--dry-run", listing=alpha)
    chk(r.rc != 0 and "PREDATES" in r.out and "would stop" not in r.out,
        "a refused second name stops nothing, the first included", "the first name was stopped despite the second's refusal (rc=%s): %s" % (r.rc, r.out))
    g.gfresh("-", start + 1)
    fx.pointer(g.gs2, "alpha-canonical", fx.hrepo / "alpha-doc.md", now - 60)
    r = g.gzfc("down", "alpha-canonical", "zeta-canonical", "--dry-run", listing=alpha)
    chk(r.rc == 0 and "2 target(s)" in r.out, "both names pass when both are parked (control)", "two parked seats (rc=%s): %s" % (r.rc, r.out))


def test_down_warns_when_the_canonical_sits_in_a_linked_worktree(fx, gate):
    wtrepo, linked = fx.T / "wtrepo", fx.T / "wtlinked"
    subprocess.run(["git", "init", "-q", str(wtrepo)], env=fx.env, capture_output=True)
    subprocess.run(["git", "-C", str(wtrepo), "-c", "user.email=t@t", "-c", "user.name=t", "-c", "commit.gpgsign=false",
                    "-c", "gpg.format=openpgp", "commit", "-q", "--allow-empty", "-m", "init"], env=fx.env, capture_output=True)
    subprocess.run(["git", "-C", str(wtrepo), "worktree", "add", "-q", "-b", "side", str(linked)], env=fx.env, capture_output=True)
    chk(linked.is_dir(), "fixture: a linked worktree", "fixture: could not create a linked worktree")
    g = gate
    g.gfresh("-", g.now - 60)

    def listing(cwd):
        return fx.agents("wt-down.json", [{"pid": P4, "id": "ddd4", "name": "zeta-canonical", "sessionId": "sz",
                                           "startedAt": g.start * 1000, "cwd": str(cwd)}])
    r = g.gzfc("down", "zeta-canonical", "--dry-run", listing=listing(linked))
    chk("linked worktree" in r.out and "would stop" in r.out, "down warns, and still proceeds, for a canonical in a linked worktree",
        "no worktree warning, or it refused (rc=%s): %s" % (r.rc, r.out))
    r = g.gzfc("down", "zeta-canonical", "--dry-run", listing=listing(wtrepo))
    chk("linked worktree" not in r.out and "would stop" in r.out, "down does not warn for a primary checkout", "warned on a primary checkout (rc=%s): %s" % (r.rc, r.out))


def test_down_refuses_a_pointer_it_may_not_hand_over(fx, gate):
    # What the recorded pointer names must be a file the fleet's own tooling put in place, and --force
    # vouches for the comparison, never for the file's existence or for there being a pointer at all.
    g, now = gate, gate.now
    f = g.staged(g.start + 600)
    g.gfresh(f, now - 60)
    g.gdoc(f)
    # a file that is gone
    f.unlink()
    for extra in ([], ["--force", "x"]):
        r = g.gzfc("down", "zeta-canonical", "--dry-run", *extra)
        chk(r.rc != 0 and "points at a missing file" in r.out and "FORCED" not in r.out and "would stop" not in r.out,
            "down refuses a pointer whose file is gone, with or without --force", "missing file %s (rc=%s): %s" % (extra, r.rc, r.out))
    # a symbolic link
    g.gfresh("-", now - 60)
    real = g.staged(g.start + 700)
    g.gdoc(real)
    link = g.staged(g.start + 800)
    os.symlink(real, link)
    fx.pointer(g.gs2, "zeta-canonical", link, now - 60)
    r = g.gzfc("down", "zeta-canonical", "--dry-run")
    chk(r.rc != 0 and "is a symbolic link" in r.out, "down refuses a pointer that names a symbolic link", "link (rc=%s): %s" % (r.rc, r.out))
    # a file outside every handoff tree
    outside = fx.T.parent / ("outside-%s" % fx.T.name)
    outside.mkdir()
    o = outside / ("%s-zeta-canonical-park.md" % gstamp(g.start + 600))
    o.write_text("x\n")
    g.gfresh(o, now - 60)
    r = g.gzfc("down", "zeta-canonical", "--dry-run")
    chk(r.rc != 0 and "outside the handoff directories" in r.out, "down refuses a pointer outside the handoff trees", "outside (rc=%s): %s" % (r.rc, r.out))
    # no pointer at all: --force is not the hatch
    g.gfresh("-", now - 60)
    (g.gs2 / "zeta-canonical.handoff").unlink()
    r = g.gzfc("down", "zeta-canonical", "--dry-run", "--force", "x")
    chk(r.rc != 0 and "no handoff is recorded" in r.out and "FORCED" not in r.out and "would stop" not in r.out,
        "down --force with no pointer is refused (it would hand the successor nothing)", "--force, no pointer (rc=%s): %s" % (r.rc, r.out))
    r = g.gzfc("down", "zeta-canonical", "--dry-run", "--stub", "x")
    chk(r.rc == 0 and "would write a stub handoff" in r.out and not (g.gs2 / "stub-handoffs").exists(),
        "down --stub with no pointer is the hatch (a dry run writes nothing)", "--stub, no pointer (rc=%s): %s" % (r.rc, r.out))


def test_down_of_a_seat_with_no_row_runs_the_gate_on_its_transcripts(fx, gate):
    # A done seat whose process lives has no row in the live listing. Its last session is recovered from its
    # transcripts; with none, only the first-launch handoff `init` writes passes.
    g, now = gate, gate.now
    fx.live_holder(P6, "zeta-canonical", "zzzzzzzz-sess")
    empty = fx.agents("none.json", [])
    env = {"FLEET_AGENTS_JSON_ALL_CMD": fx.cat(empty)}
    f = g.staged(g.start + 600)
    g.gfresh(f, now - 60)
    g.gdoc(f)
    r = g.gzfc("down", "zeta-canonical", "--dry-run", listing=empty, env=env)
    chk(r.rc != 0 and "has no row" in r.out and "would stop" not in r.out,
        "down refuses a no-row seat with no transcript and a pointer that is not the first-launch handoff", "no row, no transcript (rc=%s): %s" % (r.rc, r.out))
    first = fx.first_launch_handoff(g.gs2, "zeta-canonical")
    fx.pointer(g.gs2, "zeta-canonical", first, now - 60)
    r = g.gzfc("down", "zeta-canonical", "--dry-run", listing=empty, env=env)
    chk(r.rc == 0 and "would stop" in r.out, "down passes a no-row seat whose pointer is its first-launch handoff", "first launch (rc=%s): %s" % (r.rc, r.out))
    # a transcript names the seat: the session is recovered from it, and its start is what the pointer is compared with
    lines = [{"type": "user", "isSidechain": False, "timestamp": iso(g.start)}, {"type": "agent-name", "agentName": "zeta-canonical", "sessionId": "tz"}]
    key = re.sub(r"[^A-Za-z0-9]", "-", "%s/zeta" % fx.T)
    (fx.ftd / key).mkdir(parents=True, exist_ok=True)
    (fx.ftd / key / "tz.jsonl").write_text("".join(json.dumps(l, separators=(",", ":")) + "\n" for l in lines))
    g.gfresh("-", g.start - 100)
    r = g.gzfc("down", "zeta-canonical", "--dry-run", listing=empty, env=env)
    chk(r.rc != 0 and "PREDATES" in r.out and "session start taken from the transcript" in r.out,
        "down recovers a no-row seat's session from its transcript and compares the pointer with it", "recovered session (rc=%s): %s" % (r.rc, r.out))
    # two transcripts name the seat: the one active LAST is the session the park must describe
    old = [{"type": "user", "isSidechain": False, "timestamp": iso(now - 9000)}, {"type": "agent-name", "agentName": "zeta-canonical", "sessionId": "ta"},
           {"type": "user", "isSidechain": False, "timestamp": iso(now - 8000)}]
    (fx.ftd / key / "ta.jsonl").write_text("".join(json.dumps(l, separators=(",", ":")) + "\n" for l in old))
    g.gfresh("-", now - 5000)
    r = g.gzfc("down", "zeta-canonical", "--dry-run", listing=empty, env=env)
    chk(r.rc != 0 and "PREDATES" in r.out and "transcript of session tz" in r.out,
        "down takes the transcript active last as the seat's session, not the earliest", "last session (rc=%s): %s" % (r.rc, r.out))


def test_down_refuses_a_document_stamped_after_its_pointer(fx, gate):
    # `stage` records the pointer right after it stamps, so a genuine park is never stamped later than its
    # pointer; a later stamp would switch off the newer-handoff and work-since-park checks.
    g, now = gate, gate.now
    f = g.staged(now - 30)
    g.gfresh(f, now - 120)
    g.gdoc(f)
    r = g.gzfc("down", "zeta-canonical", "--dry-run")
    chk(r.rc != 0 and "STAMPED AFTER the pointer" in r.out and "would stop" not in r.out and "--force" in r.out,
        "down refuses a document stamped after the pointer that records it", "stamp after pointer passed (rc=%s): %s" % (r.rc, r.out))
    r = g.gzfc("down", "zeta-canonical", "--force", "x", "--dry-run")
    chk(r.rc == 0 and "FORCED" in r.out, "--force lifts it", "--force stamp after pointer (rc=%s): %s" % (r.rc, r.out))


def test_down_of_an_unlisted_seat_the_snapshot_reads_dead_refuses_when_a_newer_record_names_it(fx):
    # A seat started after the snapshot reads dead in it and a sandbox cannot see its process; a pid record
    # that names it and started after the snapshot says it may be running.
    taken = int(time.time()) - 30
    (fx.T / "sessions.json").write_text(json.dumps({"version": 1, "takenAt": taken, "seats": {"zeta-canonical": {"state": "dead", "why": "no process"}}}))
    env = {"FLEET_AGENTS_JSON_CMD": fx.cat(fx.agents("none.json", []))}
    r = fx.run("down", "zeta-canonical", "--dry-run", env=env)
    chk(r.rc == 0 and "nothing to stop" in r.out, "down of an unlisted seat the snapshot reads dead says there is nothing to stop",
        "dead seat (rc=%s): %s" % (r.rc, r.out))
    (fx.pids / "9.json").write_text(json.dumps({"pid": P1, "name": "zeta-canonical", "startedAt": (taken + 10) * 1000}))
    r = fx.run("down", "zeta-canonical", "--dry-run", env=env)
    chk(r.rc != 0 and "reads dead in the session snapshot" in r.out and "after the next snapshot" in r.out
        and "request down" not in r.out and "nothing to stop" not in r.out,
        "down refuses a seat the snapshot reads dead when a newer pid record names it", "newer record ignored (rc=%s): %s" % (r.rc, r.out))


def test_refresh_refuses_the_session_it_runs_inside(fx, gate):
    # $$ analogue: this process is an ancestor of the tool and no CLAUDE_SESSION_ID is set, so this
    # exercises the ancestry path that actually runs. --dry-run is mandatory: if the refusal regressed
    # the tool would TERM this process.
    me = fx.agents("self2.json", [{"pid": os.getpid(), "id": "self2", "name": "self2-canonical", "sessionId": "sy",
                                   "startedAt": fx.now * 1000}])
    r = gate.zfc("refresh", "self2-canonical", "--dry-run", listing=me)
    chk(r.rc != 0 and "is the session this is running inside" in r.out, "refresh refuses to refresh the session it runs inside",
        "refresh self-refusal did not fire (rc=%s): %s" % (r.rc, r.out))
    chk("would refresh" not in r.out, "refresh stops nothing when it refuses itself", "refresh would have killed its own session: %s" % r.out)
    # It must refuse BEFORE the gate, or the message names the wrong problem entirely.
    chk("no handoff is recorded" not in r.out, "self-refusal precedes the handoff gate, so the error names the real problem",
        "self-refresh reported a handoff problem instead of the self problem: %s" % r.out)


# ============================================================================== portability helpers
# REGRESSION GUARD for a class a Linux-only run structurally cannot see. `stat -c` and `date -d` are
# GNU spellings that ERROR on BSD/darwin rather than degrading: they print nothing and the caller
# silently loses a value. So these RUN the helpers on whatever platform the suite is on, rather
# than asserting a spelling.

# The helpers are the entry point's own functions (`file_mtime`, `fmt_epoch`, `parse_time`), loaded as a
# module and called, with the case's environment: `parse_time` runs the `date` first on PATH.
HELPER_PY = """
import importlib.machinery, importlib.util, sys
loader = importlib.machinery.SourceFileLoader("fleet_canonicals_entry", sys.argv[1])
mod = importlib.util.module_from_spec(importlib.util.spec_from_loader(loader.name, loader))
loader.exec_module(mod)
got = getattr(mod, sys.argv[2])(*sys.argv[3:])
if got is None:
    sys.exit(1)
print(got)
"""


def run_helper(fx, func, *args, path=None):
    e = dict(fx.env)
    if path:
        e["PATH"] = str(path) + os.pathsep + e["PATH"]
    p = subprocess.run([sys.executable, "-c", HELPER_PY, str(TOOL), func, *map(str, args)], stdin=subprocess.DEVNULL,
                       stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True, env=e)
    return R(p.returncode, p.stdout.rstrip("\n"))


def run_helper_bounded(fx, func, *args, timeout=20):
    """run_helper in its own process group with a bound: a call that blocks is killed and fails the
    case, so a red run ends. Returns the helper's stdout, or None when it did not end in time."""
    p = subprocess.Popen([sys.executable, "-c", HELPER_PY, str(TOOL), func, *map(str, args)], stdin=subprocess.DEVNULL,
                         stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True, env=dict(fx.env),
                         start_new_session=True)
    try:
        out, _ = p.communicate(timeout=timeout)
    except subprocess.TimeoutExpired:
        os.killpg(p.pid, signal.SIGKILL)
        p.communicate(timeout=10)
        return None
    return out.rstrip("\n")


@pytest.mark.parametrize("func,args", [("snapshot_taken_fresh", []), ("snapshot_state_fresh", ["alpha-canonical"])])
def test_the_refresh_snapshot_reads_never_hang_on_a_fifo_and_read_it_as_not_fresh(fx, func, args):
    # cmd_refresh reads the snapshot again after the old session stops. open(SNAPSHOT_FILE, "rb") blocks
    # on a FIFO with no writer, so a seat that planted one left the seat stopped and `refresh` hung.
    snap = Path(fx.env["FLEET_SNAPSHOT_FILE"])
    good = run_helper_bounded(fx, func, *args)
    chk(good not in (None, ""), "(control) a regular snapshot is read by %s" % func, "read %r" % good)
    snap.unlink()
    os.mkfifo(snap)
    try:
        out = run_helper_bounded(fx, func, *args)
    finally:
        with contextlib.suppress(OSError):
            os.close(os.open(snap, os.O_WRONLY | os.O_NONBLOCK))
        snap.unlink()
    chk(out is not None, "%s ends on a FIFO at the snapshot" % func, "it did not end within 20 s")
    chk(out == "", "%s reads a FIFO as not fresh" % func, "read %r" % out)


@pytest.mark.parametrize("func,args", [("snapshot_taken_fresh", []), ("snapshot_state_fresh", ["alpha-canonical"])])
def test_the_refresh_snapshot_reads_refuse_a_file_over_the_cap(fx, func, args):
    # The runner reads the snapshot as a regular file of at most 16 MiB; so do these. The file is the
    # real snapshot padded with one field, so it is valid JSON that parse_docs accepts: only the cap
    # refuses it (a NUL-padded file is refused by the parser, and shows nothing about the cap).
    snap = Path(fx.env["FLEET_SNAPSHOT_FILE"])
    doc = json.loads(snap.read_text())

    def padded(size):
        doc["pad"] = ""
        doc["pad"] = "x" * (size - len(json.dumps(doc).encode()))
        snap.write_text(json.dumps(doc))
        assert snap.stat().st_size == size

    cap = 16 * 1024 * 1024
    padded(cap)
    at_cap = run_helper_bounded(fx, func, *args)
    chk(at_cap not in (None, ""), "(control) %s reads a snapshot of exactly 16 MiB" % func, "read %r" % at_cap)
    padded(cap + 1)
    out = run_helper_bounded(fx, func, *args)
    chk(out == "", "%s reads a snapshot over 16 MiB as not fresh" % func, "read %r" % out)


def test_file_mtime_returns_an_epoch(fx):
    r = run_helper(fx, "file_mtime", TOOL)
    chk(r.out.isdigit(), "file_mtime returns an epoch on this platform (GNU or BSD stat)", "file_mtime did not resolve an mtime here: %s" % r.out)


def test_fmt_epoch_formats_an_epoch(fx):
    r = run_helper(fx, "fmt_epoch", "1756000000", "%Y-%m-%d")
    chk(re.fullmatch(r"[0-9]{4}-[0-9]{2}-[0-9]{2}", r.out) is not None, "fmt_epoch formats an epoch on this platform (GNU or BSD date)",
        "fmt_epoch did not format here: %s" % r.out)


def test_parse_time_parses_a_real_time_and_refuses_junk(fx):
    # parse_time is the one helper whose two branches are NOT equivalent: GNU takes free-form input,
    # BSD needs an explicit format. Both directions are asserted: a real time must parse, and junk
    # must still be refused, because a greedy BSD format tried too early would accept junk.
    r = run_helper(fx, "parse_time", "2026-08-28 14:30")
    chk(r.out.isdigit(), "parse_time parses a date-time on this platform (GNU or BSD date)", "parse_time did not parse a real time here: %s" % r.out)
    r = run_helper(fx, "parse_time", "not-a-time")
    chk(r.rc != 0 and r.out == "", "parse_time still refuses junk on this platform", "parse_time accepted junk (rc=%s): %s" % (r.rc, r.out))
    # A minute-precision time is the START of its minute on every platform. On darwin it once was not
    # (see the BSD test below), which is how the pre-apply run refused a same-minute park.
    r = run_helper(fx, "parse_time", "2026-08-28 14:30")
    chk(r.out.isdigit() and int(r.out) % 60 == 0, "parse_time gives a minute-precision time zero seconds on this platform",
        "parse_time gave a minute-precision time nonzero seconds here: %s" % r.out)


# BSD `date -j -f FMT` fills every field FMT leaves out from the CURRENT clock, the seconds included,
# and a date-only format gets the current time of day. Measured on a Mac 2026-11-23: '%Y-%m-%d %H:%M'
# on '2026-11-23 16:44' printed seconds 25, then 28 three seconds later, and '%Y-%m-%d' on
# '2026-11-23' printed 16:52:28. So a park stamped 16:44 parsed as 16:44:25 and could land after a
# pointer recorded at 16:44:10, and the stamp gate refused a genuine park. This stand-in has those
# semantics with a fixed "now" of 13:14:37, so a Linux run sees what darwin does. It does not model
# BSD's acceptance of a prefix, which the ordering of parse_time's formats guards.
BSD_DATE_EMULATOR = r'''
import datetime, sys
fmt, s, out = sys.argv[1:4]
if out != "+%s":
    sys.exit(2)
now = datetime.datetime(2026, 1, 2, 13, 14, 37)
try:
    d = datetime.datetime.strptime(s, fmt)
except ValueError:
    sys.exit(1)
codes = {"%Y": "year", "%m": "month", "%d": "day", "%H": "hour", "%M": "minute", "%S": "second"}
d = d.replace(**{a: getattr(now, a) for c, a in codes.items() if c not in fmt})
print(int(d.timestamp()))
'''


def run_helper_bsd(fx, func, *args):
    """The helper with a BSD-semantics `date` first on PATH: `-d` is refused, `-j -f FMT STRING +%s` is the stand-in."""
    emu = fx.T / "bsd-date.py"
    emu.write_text(BSD_DATE_EMULATOR)
    bindir = fx.T / "bsd-bin"
    bindir.mkdir(exist_ok=True)
    date = bindir / "date"
    date.write_text('#!/bin/sh\n[ "$1" = -d ] && exit 1\n[ "$1" = -j ] && [ "$2" = -f ] || exit 2\nexec "%s" -I "%s" "$3" "$4" "$5"\n' % (sys.executable, emu))
    date.chmod(0o755)
    return run_helper(fx, func, *args, path=bindir)


def local_epoch(*parts):
    return int(datetime.datetime(*parts).timestamp())


def test_parse_time_bsd_branch_fills_no_field_from_the_clock(fx):
    cases = [
        ("2026-08-28 14:30", local_epoch(2026, 8, 28, 14, 30, 0), "a minute-precision time is the start of its minute"),
        ("2026-08-28", local_epoch(2026, 8, 28, 0, 0, 0), "a date alone is that day's midnight"),
        ("2026-08-28 14:30:15", local_epoch(2026, 8, 28, 14, 30, 15), "a time with seconds keeps them"),
        ("2026-08-28T14:30:15", local_epoch(2026, 8, 28, 14, 30, 15), "the T-separated form keeps its seconds"),
        ("14:30", local_epoch(2026, 1, 2, 14, 30, 0), "a time alone is today at that minute, zero seconds"),
    ]
    for at, want, what in cases:
        r = run_helper_bsd(fx, "parse_time", at)
        chk(r.out == str(want), "BSD branch: %s (%s)" % (what, at), "BSD branch: %s: got %r, want %s" % (at, r.out, want))
    r = run_helper_bsd(fx, "parse_time", "not-a-time")
    chk(r.rc != 0 and r.out == "", "BSD branch: junk is still refused", "BSD branch accepted junk (rc=%s): %s" % (r.rc, r.out))



# ============================================================================== launching: up, its stdin, its command line

STUB_STDIN = """#!/bin/sh
name=""
while [ $# -gt 0 ]; do case "$1" in -n) name=$2; shift 2 ;; *) shift ;; esac; done
cat > "$LEAKDIR/$name.stdin"
: > "$LEAKDIR/$name.started"
"""
STUB_ARGS = """#!/bin/sh
printf '%s\\n' "$*" >> "$LEAKDIR/args.log"
"""
STUB_ENV = """#!/bin/sh
name=""; prev=""
for a in "$@"; do [ "$prev" = "-n" ] && name=$a; prev=$a; done
env > "$LEAKDIR/$name.env"
"""


class Leak:
    """A small fleet of three seats (one, two, three), none running, each with a recorded handoff, and
    launcher stand-ins that record what they were started with. `up` is the verb whose real effect
    cannot be exercised, so every launch lands in a stub: the cases assert the COMPOSED command (the
    working directory, the model tier, the identity sentence) and the environment it starts with."""

    def __init__(self, fx):
        self.fx = fx
        self.dir = fx.T / "leak"
        self.st = self.dir / "st"
        self.st.mkdir(parents=True)
        self.rec = self.dir / "rec.yaml"
        self.rec.write_text(RECORD_HEAD + "".join(seat_yaml(n, n, n + "-canonical", n, "fable") for n in ("one", "two", "three")))
        for n in ("one", "two", "three"):
            (self.dir / n).mkdir()
            fx.pointer(self.st, n + "-canonical", fx.first_launch_handoff(self.st, n + "-canonical"), fx.now)
        self.agents = fx.agents("leak/agents.json", [])
        for name, text in (("stub", STUB_STDIN), ("argstub", STUB_ARGS), ("envstub", STUB_ENV)):
            p = self.dir / name
            p.write_text(text)
            p.chmod(0o755)
        (self.dir / "args.log").write_text("")

    def up(self, *args, stub="argstub", env=None, rec=None, state=None):
        e = {"FLEET_ROOT": self.dir, "FLEET_RECORD": rec or self.rec, "FLEET_STATE": state or self.st,
             "FLEET_CLAUDE_CMD": self.dir / stub, "LEAKDIR": self.dir, "FLEET_AGENTS_JSON_CMD": self.fx.cat(self.agents)}
        e.update(env or {})
        return self.fx.run(*(args or ("up",)), env=e)

    def args_log(self):
        return (self.dir / "args.log").read_text()


@pytest.fixture
def leak(fx):
    return Leak(fx)


def test_up_hands_a_launched_session_no_stdin_to_swallow(fx, leak):
    # `up` loops over a names STREAM, so a launched session that inherits stdin gets the REMAINING
    # names: Claude Code appends piped stdin to its prompt argument, so a canonical starts with
    # leftover roster names glued onto its first message, AND the read drains the stream so every
    # canonical after it is silently never started while `up` still reports success. The stand-in
    # reads stdin exactly as `claude` does, reproducing both effects without a real session.
    out = leak.up(stub="stub").out
    leaked = "".join(p.read_text() for p in sorted(leak.dir.glob("*.stdin"))).rstrip("\n")
    chk(leaked == "", "up hands a launched session no stdin to swallow into its prompt",
        "up leaked roster names into a launched session's stdin: %s" % leaked.replace("\n", " "))
    missing = "".join(" " + n for n in ("one", "two", "three") if not (leak.dir / (n + "-canonical.started")).exists())
    chk(missing == "", "up starts every missing canonical, not just the first",
        "up never started:%s (stream drained by an earlier launch?) -- %s" % (missing, out))
    chk("started 3" in out, "up's reported count matches what it actually started", "up count disagrees with the launches it performed: %s" % out)


def test_the_launch_carries_the_declared_tier_and_a_prompt_that_describes(fx, leak):
    # The stub sees the whole command line, so the DECLARED model tier and the composed identity
    # sentence are assertable. While each repo carried its own script neither was visible to any
    # test, which is how a declared tier and a running one diverged with nothing surfacing it.
    leak.up()
    args = leak.args_log()
    chk("--model fable" in args, "the launch carries the DECLARED model tier", "declared tier absent from the composed launch: %s" % args)
    chk("This session is one-canonical, the canonical session for one. " in args, "the identity sentence is composed from the declared role",
        "composed identity sentence wrong: %s" % args)
    # The prompt DESCRIBES the session and treats the handoff as a record of work, never as a source
    # of commands: a persona line ("You are ...") followed by "read <file> and follow it" is the
    # shape a cautious safety filter refuses as an injection, and a work machine's did.
    chk(seq(args, "The previous session's handoff is at %s/" % leak.dir,
            ": read it first and resume the work it describes. Reply with one line confirming you have resumed, then begin."),
        "the launch prompt names the handoff as the previous session's record of work", "launch prompt wording wrong: %s" % args)
    chk("You are " not in args and "follow it" not in args, "the launch prompt carries no persona line and no follow-the-file instruction",
        "launch prompt still carries the old persona or follow-it wording: %s" % args)


def rcup(fx, leak, vars, rec=None):
    """Run `up` against the leak fleet with a fresh launch log; the first launch line for one-canonical."""
    (leak.dir / "args.log").write_text("")
    r = leak.up(env=dict(vars, FLEET_RECORD=rec or leak.rec))
    (leak.dir / "rc.out").write_text(r.out)
    for line in leak.args_log().split("\n"):
        if "-n one-canonical " in line:
            return line
    return ""


def test_remote_control_follows_the_machine_key_and_the_seats_override(fx, leak):
    # `--remote-control` takes an OPTIONAL name, so the launch always gives one: a bare flag before
    # the prompt would take the prompt as the name. Asserted on the composed argument list.
    a = rcup(fx, leak, {"FLEET_REMOTE_CONTROL": ""})
    chk(a != "" and "--remote-control" not in a, "with remote-control unset, a launch carries no --remote-control", "remote-control unset: %s" % a)
    a = rcup(fx, leak, {"FLEET_REMOTE_CONTROL": "true"})
    chk("--bg -n one-canonical --remote-control one-canonical --model " in a,
        "remote-control = true: the launch carries --remote-control <its own name>, before the prompt", "remote-control true: %s" % a)
    a = rcup(fx, leak, {"FLEET_REMOTE_CONTROL": "yes"})
    said = (leak.dir / "rc.out").read_text()
    chk(a != "" and "--remote-control" not in a and re.search(r"remote-control in .* is yes, not true or false", said) is not None,
        "a value other than true or false launches without Remote Control, and says so", "remote-control yes: %s / %s" % (a, said))
    off = fx.T / "rec-rc-off.yaml"
    on = fx.T / "rec-rc-on.yaml"
    seats = lambda extra: RECORD_HEAD + "".join(seat_yaml(n, n, n + "-canonical", n, "fable", extra if n == "one" else "") for n in ("one", "two", "three"))
    off.write_text(seats("    canonicalRemoteControl: false\n"))
    on.write_text(seats("    canonicalRemoteControl: true\n"))
    a = rcup(fx, leak, {"FLEET_REMOTE_CONTROL": "true"}, rec=off)
    chk(a != "" and "--remote-control" not in a, "a canonical's canonicalRemoteControl: false overrides the machine's true",
        "manifest false over config true: %s" % a)
    a = rcup(fx, leak, {"FLEET_REMOTE_CONTROL": ""}, rec=on)
    chk("--remote-control one-canonical" in a, "a canonical's canonicalRemoteControl: true turns it on where the machine has it off",
        "manifest true over config unset: %s" % a)


# `resume` wakes or forks a session, so these cases run it against a stand-in `claude` that records each call
# (a wake: exactly `--bg --resume <uuid> <prompt>`; a fork: `--resume` with any other argument; `rm`), the
# environment and working directory it was started in, and, when told to, swaps in the sessions listing the
# real one would show afterwards. Every launch is asserted on what reached the stand-in, which is the
# interface; none reads the tool's text. The stand-in tells the two apart by shape alone, as Claude Code does:
# a resume that passes any flag besides the transcript starts a copy.
STUB_RESUME = """#!/bin/sh
# A claude that offers the context flag, for the seat that declares a record (asked with --help, not logged).
[ "$1" = --help ] && { echo "  --append-system-prompt-file <file>"; exit 0; }
verb=rm
for a in "$@"; do [ "$a" = --resume ] && verb=fork; done
[ "$verb" = fork ] && [ "$#" -eq 4 ] && [ "$1" = --bg ] && [ "$2" = --resume ] && verb=wake
printf '%s: %s\\n' "$verb" "$*" >> "$LEAKDIR/calls.log"
if [ "$verb" != rm ]; then { pwd; env; } > "$LEAKDIR/$verb.env"; fi
# What a started process leaves: Claude Code's pid record (the sessions list's rows carry no pid). The
# template's @NOW@ is this moment in ms (second precision plus 999, so it is never before the launch).
if [ -f "$LEAKDIR/after-$verb.rec" ]; then
  sed "s/@NOW@/$(( $(date +%s) * 1000 + 999 ))/" "$LEAKDIR/after-$verb.rec" > "$PIDDIR/stub-$verb.json"
fi
if [ -f "$LEAKDIR/after-$verb.live" ]; then
  cp "$LEAKDIR/after-$verb.live" "$LEAKDIR/live.json"; cp "$LEAKDIR/after-$verb.all" "$LEAKDIR/all.json"
fi
"""
RESUME_UUID = "a1a1a1a1-0000-4000-8000-000000000001"


class ResumeWorld:
    """One seat (one-canonical) with a stopped session `a1a1a1a1` and a stand-in claude. `live.json` is the
    default sessions listing, `all.json` the one with the stopped rows; the stand-in swaps them for the
    `after-<verb>.*` files when it is called, as the real claude's listing changes once a session is woken
    or forked."""

    def __init__(self, fx, leak):
        self.fx, self.leak, self.d = fx, leak, leak.dir
        self.src = self.d / "srccwd"
        self.src.mkdir()
        stub = self.d / "resume-stub"
        stub.write_text(STUB_RESUME)
        stub.chmod(0o755)
        (self.d / "calls.log").write_text("")
        tr = fx.ftd / "proj" / (RESUME_UUID + ".jsonl")
        tr.write_text('{"type":"user","timestamp":"2026-01-01T00:00:00.000Z"}\n')
        self.frag = self.d / "resume.frag"
        self.frag.write_text("FLEET_T13_PROBE=from the fragment\n")
        self.stopped()

    def row(self, ident, pid, started, cwd=None, name="one-canonical", running=None, sid=None):
        """A listing row in the real shape: no `pid` field (Claude Code 2.1.334 rows carry cwd, id, kind,
        name, sessionId, startedAt, state). A PID, where a case gives one, is a field the real rows lack, put
        there for the cases that probe how the tool treats a row that carries one. The full session UUID is
        the sessionId of a1a1a1a1, as the transcript's file name is."""
        r = {"id": ident, "name": name, "sessionId": sid or (RESUME_UUID if ident == "a1a1a1a1" else ident), "startedAt": started,
             "cwd": str(cwd if cwd is not None else self.src),
             "state": "running" if (pid is not None or running) else "done"}
        if pid is not None:
            r["pid"] = pid
        return r

    def pidrec(self, verb, sid, pid=4999955, name="one-canonical"):
        """What the stand-in leaves in the pid-record directory when it is called as VERB: a record for SID,
        started at the moment of the call (a pid above pid_max, so only its start time can show it live)."""
        (self.d / ("after-%s.rec" % verb)).write_text(json.dumps(
            {"pid": pid, "sessionId": sid, "name": name, "kind": "bg", "status": "idle", "startedAt": "@NOW@"}).replace('"@NOW@"', "@NOW@"))

    def listing(self, live, all_=None, after=None):
        """The listings now; AFTER is (verb, live rows, all rows) the stand-in swaps in at that verb."""
        (self.d / "live.json").write_text(json.dumps(live))
        (self.d / "all.json").write_text(json.dumps(live if all_ is None else all_))
        if after:
            verb, alive, alla = after
            (self.d / ("after-%s.live" % verb)).write_text(json.dumps(alive))
            (self.d / ("after-%s.all" % verb)).write_text(json.dumps(alla))

    def stopped(self, cwd=None):
        """The seat's last session stopped (no pid), what a fork or a wake starts from. The default listing
        carries a second, older row too: the fork's own check finds a row that is not the one forked from."""
        old = self.row("a1a1a1a1", None, 2000, cwd)
        extra = self.row("b2b2b2b2", None, 1000, cwd)
        self.listing([old, extra], [old, extra])

    def arm(self, after):
        """Keep the listings as they are and have the stand-in swap in AFTER when called."""
        self.listing(json.loads((self.d / "live.json").read_text()), json.loads((self.d / "all.json").read_text()), after)

    def run(self, *args, env=None):
        e = {"FLEET_CLAUDE_CMD": self.d / "resume-stub", "LEAKDIR": self.d,
             "FLEET_AGENTS_JSON_CMD": "cat %s" % (self.d / "live.json"),
             "FLEET_AGENTS_JSON_ALL_CMD": "cat %s" % (self.d / "all.json"),
             "FLEET_TRANSCRIPT_DIR": self.fx.ftd, "SSH_CONNECTION": None, "FLEET_LAUNCH_ENV": None,
             "FLEET_REMOTE_CONTROL": "", "FLEET_RESUME_WAIT": "0", "PIDDIR": self.fx.pids}
        e.update(env or {})
        (self.d / "calls.log").write_text("")
        for f in self.d.glob("*.env"):
            f.unlink()
        return self.leak.up("resume", "one-canonical", *args, env=e)

    def calls(self):
        return [l for l in (self.d / "calls.log").read_text().split("\n") if l]

    def env_of(self, verb):
        f = self.d / (verb + ".env")
        return f.read_text().split("\n") if f.exists() else None

    def after_fork(self, cwd=None):
        """What the listing shows once the fork has started: a new row, newest, running."""
        new = self.row("c3c3c3c3", None, 9000, cwd, running=True)
        old = self.row("a1a1a1a1", None, 2000, cwd)
        return ("fork", [new], [new, old])

    def after_wake(self):
        """The same id, listed with a process: what a wake in place leaves."""
        woken = self.row("a1a1a1a1", None, 2000, running=True)
        self.pidrec("wake", RESUME_UUID)
        return ("wake", [woken], [woken])

    def after_copy(self):
        """A NEW id with a process, the old one still stopped: what a resume that started a copy leaves."""
        new = self.row("c3c3c3c3", None, 9000, running=True)
        old = self.row("a1a1a1a1", None, 2000)
        self.pidrec("wake", "c3c3c3c3")
        return ("wake", [new], [new, old])


@pytest.fixture
def rs(fx, leak):
    return ResumeWorld(fx, leak)


def test_resume_forks_carry_the_remote_control_arguments(fx, rs):
    # BOTH fork launches (from the source session's directory, and the fallback when that directory is
    # gone) carry the Remote Control arguments, before the --resume; with it off neither does.
    for label, cwd in (("the source directory", None), ("the fallback launch, source directory gone", rs.d / "gone")):
        for rc_env, wanted in (("true", True), ("", False)):
            rs.stopped(cwd)
            rs.arm(rs.after_fork(cwd))
            r = rs.run("--fork", env={"FLEET_REMOTE_CONTROL": rc_env})
            forks = [c for c in rs.calls() if c.startswith("fork:")]
            if wanted:
                chk(r.rc == 0 and len(forks) == 1 and "-n one-canonical --remote-control one-canonical --model fable --resume %s" % RESUME_UUID in forks[0],
                    "BOTH resume --fork invocations carry the Remote Control arguments",
                    "the fork from %s lacked the Remote Control arguments (rc=%s): %s / %s" % (label, r.rc, forks, r.out))
            else:
                chk(r.rc == 0 and len(forks) == 1 and "--remote-control" not in forks[0],
                    "a resume --fork with Remote Control off carries no Remote Control arguments (control)",
                    "the fork from %s carried them with it off (rc=%s): %s" % (label, r.rc, forks))


# ---- the launch environment: macOS refuses a launch over SSH; the launch fragment -------------------
# On macOS a session started over SSH lands in the background login session, which cannot read the
# login Keychain, and a Claude Code daemon it starts keeps that environment for every session after
# it. So on macOS a launch is refused while SSH_CONNECTION is set; on Linux it is not. A domain may
# supply a launch fragment: KEY=VALUE lines the launch exports into the environment it starts
# `claude` in, read only when SSH_CONNECTION is unset. FLEET_OS stands in for `uname -s`, and the stub
# writes the environment it was started with, per launched name.

SSHC = "192.0.2.1 50000 192.0.2.2 22"
PROBE = "FLEET_T13_PROBE=from the fragment, spaces kept"


class LaunchEnv:
    def __init__(self, fx, leak):
        self.fx, self.leak = fx, leak
        self.frag = leak.dir / "launch.frag"
        self.frag.write_text('# a comment, then a blank line\n\nFLEET_T13_PROBE=from the fragment, spaces kept\n'
                             'FLEET_T13_QUOTED="kept literally"\n')
        self.envfile = leak.dir / "one-canonical.env"

    def up(self, vars=None, args=("up", "one-canonical"), agents=None):
        """`up one-canonical` by default, with a fresh env capture; SSH_CONNECTION unset unless given."""
        for p in self.leak.dir.glob("*-canonical.env"):
            p.unlink()
        e = {"SSH_CONNECTION": None, "FLEET_LAUNCH_ENV": self.frag}
        if agents:
            e["FLEET_AGENTS_JSON_CMD"] = self.fx.cat(agents)
        e.update(vars or {})
        return self.leak.up(*args, stub="envstub", env=e)

    def lines(self):
        return self.envfile.read_text().split("\n") if self.envfile.exists() else []

    def started(self):
        return self.envfile.exists()


@pytest.fixture
def le(fx, leak):
    return LaunchEnv(fx, leak)


def test_macos_over_ssh_a_launch_is_refused_and_nothing_starts(fx, le):
    r = le.up({"FLEET_OS": "Darwin", "SSH_CONNECTION": SSHC})
    chk(r.rc != 0 and seq(r.out, "REFUSED", "one-canonical", "SSH") and not le.started(),
        "macOS: a launch with SSH_CONNECTION set is refused, and nothing is started",
        "macOS over SSH: a launch proceeded or was not refused (rc=%s, started=%s): %s" % (r.rc, "yes" if le.started() else "no", r.out))
    r = le.up({"FLEET_OS": "Darwin", "SSH_CONNECTION": SSHC}, args=("up", "--dry-run", "one-canonical"))
    chk(r.rc != 0 and seq(r.out, "REFUSED", "SSH") and "would start" not in r.out, "macOS: the dry run refuses over SSH, as the real launch would",
        "macOS over SSH: the dry run did not refuse (rc=%s): %s" % (r.rc, r.out))


def test_the_launch_fragment_reaches_the_launched_environment(fx, le):
    r = le.up({"FLEET_OS": "Darwin"})
    chk(PROBE in le.lines(), "macOS, not over SSH: a launch fragment variable reaches the launched claude's environment",
        "the fragment's variable never reached the launched claude (rc=%s): %s" % (r.rc, r.out))
    chk('FLEET_T13_QUOTED="kept literally"' in le.lines(), "a fragment value is taken literally: no quote removal, no expansion",
        "a fragment value was not kept literally: %s" % [l for l in le.lines() if "FLEET_T13_QUOTED" in l])
    r = le.up({"FLEET_OS": "Linux"})
    chk(PROBE in le.lines(), "Linux, not over SSH: the fragment is read too (the base reads it wherever a domain puts it)",
        "Linux, not over SSH: the fragment was not read (rc=%s): %s" % (r.rc, r.out))
    r = le.up({"FLEET_OS": "Darwin", "FLEET_LAUNCH_ENV": le.leak.dir / "no-such-launch.frag"})
    chk(r.rc == 0 and le.started() and not any(l.startswith("FLEET_T13_PROBE=") for l in le.lines()),
        "with no fragment a launch proceeds unchanged", "a missing fragment changed the launch (rc=%s): %s" % (r.rc, r.out))


def test_linux_over_ssh_launches_without_reading_the_fragment(fx, le):
    r = le.up({"FLEET_OS": "Linux", "SSH_CONNECTION": SSHC})
    chk(r.rc == 0 and le.started(), "Linux: SSH_CONNECTION set does not refuse a launch (the refusal is macOS-only)",
        "Linux over SSH: the launch was refused or did not start (rc=%s): %s" % (r.rc, r.out))
    chk(le.started() and not any(l.startswith("FLEET_T13_PROBE=") for l in le.lines()), "over SSH the launch fragment is not read",
        "the fragment was read over SSH, or nothing launched: %s" % [l for l in le.lines() if "FLEET_T13" in l])


def test_a_malformed_fragment_refuses_the_launch(fx, le):
    bad = le.leak.dir / "bad.frag"
    bad.write_text("FLEET_T13_PROBE=fine\nexport NOT_A_LINE=x\n")
    r = le.up({"FLEET_OS": "Darwin", "FLEET_LAUNCH_ENV": bad})
    chk(r.rc != 0 and seq(r.out, "REFUSED", str(bad), "line 2") and not le.started(),
        "a fragment line that is not KEY=VALUE refuses the launch, naming the file and line",
        "a malformed fragment was not refused (rc=%s): %s" % (r.rc, r.out))
    bad2 = le.leak.dir / "bad2.frag"
    bad2.write_text("NO_EQUALS_SIGN\n")
    r = le.up({"FLEET_OS": "Linux", "FLEET_LAUNCH_ENV": bad2})
    chk(r.rc != 0 and seq(r.out, "REFUSED", "line 1") and not le.started(), "a fragment line with no = refuses the launch",
        "a fragment line with no = was not refused (rc=%s): %s" % (r.rc, r.out))


def test_refresh_and_resume_refuse_over_ssh_before_acting(fx, le):
    # refresh stops a session before it launches the successor, so the refusal must come first: a
    # refresh refused only at its launch would leave the seat down.
    live = fx.agents("agents-le.json", [{"pid": P4, "id": "le1", "cwd": "/x", "kind": "background", "startedAt": 1000,
                                         "sessionId": "sle1", "name": "one-canonical", "status": "idle", "state": "done"}])
    r = le.up({"FLEET_OS": "Darwin", "SSH_CONNECTION": SSHC}, args=("refresh", "--dry-run", "one-canonical"), agents=live)
    chk(r.rc != 0 and "SSH" in r.out and "stopping" not in r.out and "would start" not in r.out,
        "macOS: refresh over SSH refuses before it stops anything", "macOS over SSH: refresh did not refuse up front (rc=%s): %s" % (r.rc, r.out))
    # resume wakes or forks a session, a launch either way.
    stopped = fx.agents("agents-le2.json", [{"pid": None, "id": "le2", "cwd": "/x", "kind": "background", "startedAt": 1000,
                                             "sessionId": "sle2", "name": "one-canonical", "status": "idle", "state": "done"}])
    r = le.up({"FLEET_OS": "Darwin", "SSH_CONNECTION": SSHC}, args=("resume", "one-canonical", "--dry-run"), agents=stopped)
    chk(r.rc != 0 and "SSH" in r.out and "would wake" not in r.out, "macOS: resume over SSH is refused before it wakes or forks",
        "macOS over SSH: resume was not refused (rc=%s): %s" % (r.rc, r.out))


def test_resume_applies_the_launch_fragment_to_every_launch(fx, rs):
    # The wake (which can start the daemon) and BOTH fork launches get the fragment's variables in the
    # environment they start claude in.
    probe = "FLEET_T13_PROBE=from the fragment"
    env = {"FLEET_LAUNCH_ENV": rs.frag}
    rs.arm(rs.after_wake())
    r = rs.run(env=env)
    chk(r.rc == 0 and any(c.startswith("wake: --bg --resume %s" % RESUME_UUID) for c in rs.calls()) and probe in (rs.env_of("wake") or []),
        "resume applies the launch fragment to the wake and to BOTH fork invocations",
        "the wake did not carry the fragment (rc=%s): %s / %s" % (r.rc, rs.calls(), r.out))
    for label, cwd in (("the source directory", None), ("the fallback, source directory gone", rs.d / "gone")):
        rs.stopped(cwd)
        rs.arm(rs.after_fork(cwd))
        r = rs.run("--fork", env=env)
        chk(r.rc == 0 and probe in (rs.env_of("fork") or []),
            "resume applies the launch fragment to the wake and to BOTH fork invocations",
            "the fork from %s did not carry the fragment (rc=%s): %s" % (label, r.rc, r.out))
    # Over SSH on Linux the fragment is not read, so no launch carries it (control).
    rs.stopped()
    rs.arm(rs.after_fork())
    r = rs.run("--fork", env=dict(env, SSH_CONNECTION=SSHC, FLEET_OS="Linux"))
    chk(r.rc == 0 and rs.env_of("fork") is not None and probe not in rs.env_of("fork"),
        "resume over SSH on Linux does not read the launch fragment (control)", "the fragment reached a launch over SSH: %s" % r.out)


# Every launch, wake and fork of a seat brings the seat's project up to date first, `up` before its
# handoff check (tests/test-fleet-canonicals-update-order.py): `fleet-repo update --batch --project
# <project>`, run from the seat's launch directory. It never stops the start: a hold, a failure or a
# missing tool is said on the tool's own lines and the start goes on, since a stale tree beats no seat.
STUB_REPO = """#!/bin/sh
# The folder that --from names: the tool itself starts in "/".
args=$*; from=
while [ $# -gt 0 ]; do [ "$1" = --from ] && from=$2; shift; done
printf 'fleet-repo %s (in %s)\\n' "${args% --from *}" "$from" >> "$LEAKDIR/$REPOLOG"
echo "stub: held: uncommitted changes to tracked files, 1 behind"
exit ${REPO_STUB_RC:-0}
"""


def repo_stub(d):
    p = d / "repostub"
    p.write_text(STUB_REPO)
    p.chmod(0o755)
    return p


def test_a_seat_start_updates_its_checkout_first_and_is_never_stopped_by_it(fx, leak):
    stub = repo_stub(leak.dir)
    r = leak.up(env={"FLEET_REPO_CMD": stub, "REPOLOG": "args.log"})
    lines = leak.args_log().split("\n")
    for n in ("one", "two", "three"):
        want = "fleet-repo update --batch --project %s --skip-no-url (in %s)" % (n, leak.dir / n)
        i = next((k for k, l in enumerate(lines) if l == want), None)
        j = next((k for k, l in enumerate(lines) if not l.startswith("fleet-repo ") and ("-n %s-canonical " % n) in l), None)
        chk(i is not None and j is not None and i < j,
            "a seat's start updates its project's checkout, in batch mode from its launch directory, before the launch",
            "for %s the update (%s) did not come before the launch (%s): %s" % (n, i, j, lines))
    chk("stub: held: uncommitted changes" in r.out, "a seat's start shows what the update said",
        "the update's own line was not shown: %s" % r.out)
    for label, env in (("an update that fails", {"FLEET_REPO_CMD": stub, "REPOLOG": "args.log", "REPO_STUB_RC": "1"}),
                       ("no fleet-repo to run", {"FLEET_REPO_CMD": leak.dir / "absent"})):
        (leak.dir / "args.log").write_text("")
        r = leak.up(env=env)
        launched = [l for l in leak.args_log().split("\n") if l and not l.startswith("fleet-repo ")]
        chk(r.rc == 0 and len(launched) == 3 and "the start goes on" in r.out,
            "a seat starts even when the update of its checkout fails or cannot run, and says so",
            "with %s the seats did not all start (rc=%s, %d launched): %s" % (label, r.rc, len(launched), r.out))


def test_resume_updates_the_checkout_before_the_wake_and_the_fork(fx, rs):
    stub = repo_stub(rs.d)
    env = {"FLEET_REPO_CMD": stub, "REPOLOG": "calls.log"}
    rs.arm(rs.after_wake())
    r = rs.run(env=env)
    calls = rs.calls()
    i = next((k for k, c in enumerate(calls) if c.startswith("fleet-repo update --batch --project one ")), None)
    j = next((k for k, c in enumerate(calls) if c.startswith("wake: ")), None)
    chk(r.rc == 0 and i is not None and j is not None and i < j, "resume updates the seat's checkout before it wakes the seat",
        "no update before the wake (rc=%s): %s / %s" % (r.rc, calls, r.out))
    rs.stopped()
    rs.arm(rs.after_fork())
    r = rs.run("--fork", env=env)
    calls = rs.calls()
    i = next((k for k, c in enumerate(calls) if c.startswith("fleet-repo update --batch --project one ")), None)
    j = next((k for k, c in enumerate(calls) if c.startswith("fork: ")), None)
    chk(r.rc == 0 and i is not None and j is not None and i < j, "resume updates the seat's checkout before it forks the seat",
        "no update before the fork (rc=%s): %s / %s" % (r.rc, calls, r.out))


def test_the_launchd_domain_hook_decides_where_a_macos_launch_may_run(fx, le):
    # FLEET_MANAGERNAME_CMD names the command (the base sets it empty, off). When it names one, on
    # macOS a launch proceeds only where it prints Aqua.
    bg, aqua = le.leak.dir / "mn-bg", le.leak.dir / "mn-aqua"
    bg.write_text("#!/bin/sh\necho Background\n")
    aqua.write_text("#!/bin/sh\necho Aqua\n")
    bg.chmod(0o755)
    aqua.chmod(0o755)
    r = le.up({"FLEET_OS": "Darwin", "FLEET_MANAGERNAME_CMD": bg})
    chk(r.rc != 0 and seq(r.out, "REFUSED", "Background") and not le.started(),
        "macOS: with the launchd-domain hook set, a launch outside Aqua is refused",
        "the launchd-domain hook did not refuse a Background launch (rc=%s): %s" % (r.rc, r.out))
    r = le.up({"FLEET_OS": "Darwin", "FLEET_MANAGERNAME_CMD": aqua})
    chk(r.rc == 0 and le.started(), "macOS: with the launchd-domain hook set, a launch in Aqua proceeds",
        "the launchd-domain hook refused an Aqua launch (rc=%s): %s" % (r.rc, r.out))
    r = le.up({"FLEET_OS": "Linux", "FLEET_MANAGERNAME_CMD": bg})
    chk(r.rc == 0 and le.started(), "Linux: the launchd-domain hook is not consulted",
        "the launchd-domain hook was consulted on Linux (rc=%s): %s" % (r.rc, r.out))


def test_the_default_launchd_domain_hook_runs_launchctl(fx, le):
    # Unset, the hook defaults to `launchctl managername` on macOS. A stub `launchctl` first on PATH
    # stands in for the real one; set empty, the check is off.
    d = le.leak.dir
    for name, word in (("lc-bg", "Background"), ("lc-aqua", "Aqua")):
        (d / name).mkdir()
        (d / name / "launchctl").write_text('#!/bin/sh\n[ "$1" = managername ] && echo %s\n' % word)
        (d / name / "launchctl").chmod(0o755)

    def unset_mn(lcdir, vars):
        return le.up(dict({"FLEET_MANAGERNAME_CMD": None, "PATH": "%s%s%s" % (lcdir, os.pathsep, fx.env["PATH"])}, **vars))

    r = unset_mn(d / "lc-bg", {"FLEET_OS": "Darwin"})
    chk(r.rc != 0 and seq(r.out, "REFUSED", "Background") and not le.started(),
        "macOS: unset, the hook runs launchctl managername and refuses a launch outside Aqua",
        "macOS: the default hook did not refuse a Background launch (rc=%s): %s" % (r.rc, r.out))
    r = unset_mn(d / "lc-aqua", {"FLEET_OS": "Darwin"})
    chk(r.rc == 0 and le.started(), "macOS: unset, the hook lets a launch in Aqua proceed",
        "macOS: the default hook refused an Aqua launch (rc=%s): %s" % (r.rc, r.out))
    r = unset_mn(d / "lc-bg", {"FLEET_OS": "Darwin", "FLEET_MANAGERNAME_CMD": ""})
    chk(r.rc == 0 and le.started(), "macOS: FLEET_MANAGERNAME_CMD set empty turns the check off",
        "macOS: an empty FLEET_MANAGERNAME_CMD still ran the check (rc=%s): %s" % (r.rc, r.out))
    r = unset_mn(d / "lc-bg", {"FLEET_OS": "Linux"})
    chk(r.rc == 0 and le.started(), "Linux: unset, the hook still runs nothing", "Linux: the default hook was consulted (rc=%s): %s" % (r.rc, r.out))


# ---- the handoff a launch may name: inside the handoffs trees, and committed where it is in git -------
# A launch hands its successor one file as the work to resume, so that file must be a handoff the
# fleet's own tooling put there: in the staging directory or a configured handoffs tree, reached
# without a symlink or a `..` out of it, and, where it sits in a git repository, committed with no
# change since, so what is read is what passed that repository's commit gates. A staged copy, which
# nothing has committed yet, gets the location check alone: requiring a commit would stall every
# relaunch on the hub placing it first.

class Provenance:
    def __init__(self, fx, leak):
        self.fx, self.leak = fx, leak
        hp = self.hp = leak.dir / "prov"
        for d in ("st/handoff-staging", "one", "tree/handoffs", "elsewhere", "tmproots"):
            (hp / d).mkdir(parents=True)
        self.rec = hp / "rec.yaml"
        self.rec.write_text(RECORD_HEAD + seat_yaml("one", "one", "one-canonical", "one", "fable"))
        (hp / "st" / "handoff-staging" / "one-staged.md").write_text("staged\n")
        (hp / "elsewhere" / "notes.md").write_text("stray\n")
        os.symlink(hp / "elsewhere" / "notes.md", hp / "st" / "handoff-staging" / "one-link.md")

    def plaunch(self, path, noconf=False, by_hand=False):
        """Record <path> as one-canonical's handoff, run `up`, and return "launched" or what it said
        instead. With noconf, no handoffs directory is configured, as on a machine without one."""
        hp = self.hp
        d, search = ("", "") if noconf else (hp / "tree" / "handoffs", hp / "tree")
        if by_hand:
            (hp / "st" / "one-canonical.handoff").write_text("%s\n# set-at %d\n" % (path, int(time.time())))
        else:
            self.fx.run("handoff", "one-canonical", "--set", path, env={"FLEET_STATE": hp / "st"})
        (hp / "args.log").write_text("")
        # --force: where the handoff sits is the subject here, not its freshness, and the seat has no row
        # and no transcript (the gate would otherwise accept only init's first-launch handoff).
        r = self.fx.run("up", "--force", "freshness is not under test", env={"FLEET_ROOT": hp, "FLEET_RECORD": self.rec, "FLEET_STATE": hp / "st", "FLEET_HANDOFFS_DIR": d,
                                   "FLEET_HANDOFFS_SEARCH": search, "FLEET_TMPROOT_PREFIX": hp / "tmproots",
                                   "FLEET_CLAUDE_CMD": self.leak.dir / "argstub", "LEAKDIR": hp,
                                   "FLEET_AGENTS_JSON_CMD": self.fx.cat(self.leak.agents)})
        return "launched" if (hp / "args.log").stat().st_size else r.out

    def pgit(self, *args):
        """The fixture repository must not run this machine's hooks or sign with its key."""
        subprocess.run(["git", "-C", str(self.hp / "tree"), "-c", "user.name=t", "-c", "user.email=t@example.invalid",
                        "-c", "commit.gpgsign=false", "-c", "core.hooksPath=/dev/null", *args],
                       env=dict(self.fx.env, GIT_CONFIG_GLOBAL="/dev/null", GIT_CONFIG_NOSYSTEM="1"), capture_output=True)


@pytest.fixture
def prov(fx, leak):
    return Provenance(fx, leak)


def test_a_launch_names_only_a_handoff_inside_the_handoff_trees(fx, prov):
    hp = prov.hp
    r = prov.plaunch(hp / "st" / "handoff-staging" / "one-staged.md")
    chk(r == "launched", "a staged handoff launches (location check only)", "staged handoff refused: %s" % r)
    (hp / "st" / "stub-handoffs").mkdir()
    (hp / "st" / "stub-handoffs" / "one-stub.md").write_text("stub\n")
    r = prov.plaunch(hp / "st" / "stub-handoffs" / "one-stub.md")
    chk(r == "launched", "a stub handoff written by --stub launches", "stub handoff refused: %s" % r)
    r = prov.plaunch(hp / "st" / "handoff-staging" / "one-staged.md", noconf=True)
    chk(r == "launched", "a staged handoff launches where no handoffs directory is configured",
        "staged handoff refused with no handoffs directory configured: %s" % r)
    r = prov.plaunch(hp / "elsewhere" / "notes.md")
    chk(r != "launched" and "outside the handoff directories" in r, "a handoff outside the staging and handoffs trees is refused",
        "outside handoff: %s" % r)
    r = prov.plaunch("%s/st/handoff-staging/../../elsewhere/notes.md" % hp)
    chk(r != "launched" and "outside the handoff directories" in r, "a path that climbs out of staging with .. is refused", ".. escape: %s" % r)
    # `handoff --set` refuses to record a link, so this pointer is written by hand, as a planted one would be.
    r = prov.plaunch(hp / "st" / "handoff-staging" / "one-link.md", by_hand=True)
    chk(r != "launched" and "symbolic link" in r, "a symlink in staging is refused, wherever it points", "symlinked handoff: %s" % r)
    (hp / "tree" / "handoffs" / "one-placed.md").write_text("placed\n")
    r = prov.plaunch(hp / "tree" / "handoffs" / "one-placed.md", noconf=True)
    chk(r != "launched" and "outside the handoff directories" in r,
        "with no handoffs directory configured, a file in an unconfigured tree is refused", "unconfigured tree accepted: %s" % r)
    r = prov.plaunch(hp / "tree" / "handoffs" / "one-placed.md")
    chk(r == "launched", "a placed handoff outside any git repository launches", "placed, no git: %s" % r)


def test_a_placed_handoff_in_git_must_be_committed_and_unchanged(fx, prov):
    placed = prov.hp / "tree" / "handoffs" / "one-placed.md"
    placed.write_text("placed\n")
    prov.pgit("init", "-q")
    r = prov.plaunch(placed)
    chk(r != "launched" and "not committed" in r, "a placed handoff in a git repository but never committed is refused", "untracked handoff: %s" % r)
    prov.pgit("add", "handoffs/one-placed.md")
    r = prov.plaunch(placed)
    chk(r != "launched" and "not committed" in r, "a placed handoff staged in git but not committed is refused", "added, uncommitted handoff: %s" % r)
    prov.pgit("commit", "-q", "-m", "placed")
    r = prov.plaunch(placed)
    chk(r == "launched", "a committed handoff launches", "committed handoff refused: %s" % r)
    with open(placed, "a") as fh:
        fh.write("edited after the commit\n")
    r = prov.plaunch(placed)
    chk(r != "launched" and "changed since its last commit" in r, "a committed handoff edited since its commit is refused", "edited handoff: %s" % r)


# ---- every launch gets its own temp root, recorded AND passed to the launch via --settings -----------

def test_every_launch_gets_a_temp_root_that_is_recorded_and_passed(fx, leak):
    # FLEET_TMPROOT_PREFIX is redirected under the scratch directory rather than the real /tmp: this
    # is what lets the assertions check the REAL mkdir and record-write side effects (not just the
    # composed argument string) without a production launch's /tmp ever being touched by this suite.
    roots = leak.dir / "tmproots"
    roots.mkdir()
    leak.up(env={"FLEET_TMPROOT_PREFIX": roots})
    args = leak.args_log()
    chk(seq(args, "--settings", "CLAUDE_CODE_TMPDIR"), "up's launch carries --settings with a CLAUDE_CODE_TMPDIR env override",
        "no --settings/CLAUDE_CODE_TMPDIR in the composed launch: %s" % args)
    rec = leak.st / "one-canonical.tmproot"
    chk(rec.is_file(), "up records the launched session's temp root under FLEET_STATE", "no .tmproot record written for one-canonical")
    recorded = rec.read_text().rstrip("\n") if rec.is_file() else ""
    chk(re.fullmatch(re.escape(str(roots)) + r"/c-one-[A-Za-z0-9]{6}", recorded) is not None,
        "the recorded root matches the /tmp/c-<short>-XXXXXX shape (under the test prefix)", "recorded root has the wrong shape: %s" % recorded)
    chk(recorded != "" and '"CLAUDE_CODE_TMPDIR":"%s"' % recorded in args, "the root named in --settings is the SAME root that got recorded",
        "the launched --settings root and the recorded root disagree: recorded=%s args=%s" % (recorded, args))
    chk(recorded != "" and os.path.isdir(recorded) and not os.path.islink(recorded),
        "the launch actually created its temp root as a real directory (not a symlink)", "temp root directory was not created on disk: %s" % recorded)


# ---------- resume: wake in place, fork only on request ----------
# A flagless `claude --bg --resume <uuid> "<prompt>"` from the session's recorded directory continues the SAME
# session id of a STOPPED background session, with the options it was launched with. Passing ANY flag with it
# (and resuming a LIVE session) starts a COPY under a new id carrying only those flags (measured, Claude Code
# 2.1.325). So the default wake passes none, and `--fork` is the deliberate copy, carrying every option `up`
# passes. Source assertions rather than live-session runs: spawning real sessions in a suite is not worth the
# cost, and these are the properties that regressed or nearly did while authoring.

DEFAULT_RESUME_PROMPT = ("Resumed by fleet-canonicals. Your handoff may be stale -- rely on your own context. Confirm in "
                         "one line what you were working on before this resume.")


def test_resume_wakes_a_stopped_session_in_place_with_a_flagless_resume(fx, rs):
    # The launch is EXACTLY `--bg --resume <full uuid> <prompt>`: no -n, no --model, no --settings, no
    # --remote-control, no context flag (Remote Control is on here, so a leak of any option would show).
    rs.arm(rs.after_wake())
    r = rs.run(env={"FLEET_REMOTE_CONTROL": "true"})
    chk(r.rc == 0 and rs.calls() == ["wake: --bg --resume %s %s" % (RESUME_UUID, DEFAULT_RESUME_PROMPT)]
        and "woken in place, same id" in r.out,
        "the default wake is exactly `claude --bg --resume <uuid> <prompt>`, nothing else",
        "the wake carried more or less than the flagless resume (rc=%s): %s / %s" % (r.rc, rs.calls(), r.out))
    # It starts from the ROW's recorded directory, not the caller's, and sets up nothing a launch sets up.
    env = rs.env_of("wake")
    chk(env is not None and os.path.realpath(env[0]) == os.path.realpath(str(rs.src)),
        "the wake starts from the row's recorded directory", "the wake started in %s: %s" % (env[0] if env else None, r.out))
    chk(not (rs.leak.st / "one-canonical.tmproot").exists() and not any(c.startswith("rm:") for c in rs.calls()),
        "a wake makes no scratch root and closes no row", "the wake recorded a temp root or closed a row: %s" % rs.calls())
    # --prompt replaces the default prompt, which stays the last argument.
    rs.stopped()
    rs.arm(rs.after_wake())
    r = rs.run("--prompt", "my own words")
    chk(r.rc == 0 and rs.calls() == ["wake: --bg --resume %s my own words" % RESUME_UUID],
        "--prompt is the prompt of the wake", "the wake did not carry the given prompt (rc=%s): %s" % (r.rc, rs.calls()))
    # A message the request runner carries reaches the prompt, but only from the runner (a person's shell
    # variable must not reach a session's prompt).
    rs.stopped()
    rs.arm(rs.after_wake())
    r = rs.run(env={"FLEET_VERB_FROM_RUNNER": "1", "FLEET_VERB_MESSAGE": "mind the gate", "FLEET_VERB_MESSAGE_FROM": "director-canonical"})
    log = (rs.d / "calls.log").read_text()
    chk(r.rc == 0 and DEFAULT_RESUME_PROMPT + "\n\nMessage from director-canonical:\nmind the gate" in log,
        "a message from the request runner ends the wake's prompt", "the runner's message did not reach the prompt (rc=%s): %s" % (r.rc, log))
    rs.stopped()
    rs.arm(rs.after_wake())
    r = rs.run(env={"FLEET_VERB_MESSAGE": "mind the gate"})
    chk(r.rc == 0 and "Message from" not in (rs.d / "calls.log").read_text(),
        "a message in a hand-typed verb's environment is ignored (control)", "a shell variable reached the prompt: %s" % (rs.d / "calls.log").read_text())
    # The dry run says what it would do, and does nothing.
    rs.stopped()
    r = rs.run("--dry-run")
    chk(r.rc == 0 and rs.calls() == [] and seq(r.out, "would wake one-canonical id a1a1a1a1 in place: claude --bg --resume", RESUME_UUID, "from %s" % rs.src),
        "a dry run of a wake starts nothing and names the command and directory",
        "the dry run started something or did not name the wake (rc=%s): %s / %s" % (r.rc, rs.calls(), r.out))


def test_resume_refuses_to_wake_from_a_directory_it_does_not_know(fx, rs):
    # A wake from the caller's directory would load another project's context under this seat's name, so
    # with no recorded directory (or one that is gone) nothing is run, dry run included.
    for label, cwd in (("a directory that is gone", rs.d / "gone"), ("no directory recorded", "")):
        for extra in ((), ("--dry-run",)):
            rs.stopped(cwd)
            rs.arm(rs.after_wake())
            r = rs.run(*extra)
            chk(r.rc != 0 and rs.calls() == [] and "REFUSED" in r.out and "recorded directory" in r.out and "would wake" not in r.out,
                "a wake with no usable recorded directory is refused and starts nothing",
                "%s %s: the wake ran or was not refused (rc=%s): %s / %s" % (label, extra, r.rc, rs.calls(), r.out))


def test_a_wake_that_starts_a_copy_is_reported_and_closes_nothing(fx, rs):
    # Claude Code started a copy (a new id) instead of continuing the session: the seat is NOT counted
    # woken, both ids are named, and nothing is closed (which of the two to keep is the operator's call).
    rs.arm(rs.after_copy())
    r = rs.run()
    chk(r.rc != 0 and "up       " not in r.out and seq(r.out, "copy     one-canonical", "COPY as id c3c3c3c3", "id a1a1a1a1 did not come back", "Nothing was closed")
        and not any(c.startswith(("rm:", "fork:")) for c in rs.calls()) and len(rs.calls()) == 1,
        "a wake that starts a copy is reported as one, exits non-zero and closes nothing",
        "the copy was counted woken, or something was closed (rc=%s): %s / %s" % (r.rc, rs.calls(), r.out))


def test_a_wake_that_brings_nothing_back_closes_nothing_and_does_not_fork(fx, rs):
    # The wake ran but no session came back: said plainly, non-zero, nothing closed, and (the old fallback
    # being gone) nothing forked.
    r = rs.run()
    chk(r.rc != 0 and seq(r.out, "failed   one-canonical", "id a1a1a1a1 did not come back", "no copy appeared; nothing was closed")
        and len(rs.calls()) == 1 and rs.calls()[0].startswith("wake:"),
        "a wake that brings nothing back fails, closes nothing and does not fall back to a fork",
        "no plain failure (rc=%s): %s / %s" % (r.rc, rs.calls(), r.out))


def test_a_wake_is_seen_in_the_pid_records_not_in_a_row_pid(fx, rs):
    # The sessions list's rows carry no pid (Claude Code 2.1.334), so a wake is counted only from a pid
    # record for the woken session id that is alive or began at or after the launch.
    # (1) A listed row WITH a stale pid field but no matching record is not a woken session.
    stale = rs.row("a1a1a1a1", 4999977, 2000)
    rs.listing([stale], [stale], ("wake", [stale], [stale]))
    r = rs.run()
    chk(r.rc != 0 and "up       " not in r.out and "did not come back" in r.out,
        "a pid field on the listed row is not evidence of a wake", "a row's pid was taken for a wake (rc=%s): %s" % (r.rc, r.out))
    # (2) A record for the right session id that began BEFORE the wake and is not alive is not a woken session.
    old = rs.row("a1a1a1a1", None, 2000)
    rs.listing([old], [old], ("wake", [old], [old]))
    (fx.pids / "old.json").write_text(json.dumps({"pid": 4999966, "sessionId": RESUME_UUID, "name": "one-canonical",
                                                    "startedAt": 1000}))
    r = rs.run()
    chk(r.rc != 0 and "up       " not in r.out and "did not come back" in r.out,
        "a stale pid record for the session is not a woken session", "a stale record was taken for a wake (rc=%s): %s" % (r.rc, r.out))
    # (3) A record for ANOTHER session id under the name is not this session coming back.
    rs.stopped()
    (fx.pids / "old.json").unlink()
    rs.pidrec("wake", "someone-else")
    rs.arm(("wake", json.loads((rs.d / "live.json").read_text()), json.loads((rs.d / "all.json").read_text())))
    r = rs.run()
    chk(r.rc != 0 and "up       " not in r.out and "a pid record names it under session id someone-else" in r.out,
        "a pid record for another session id is a copy, not the woken session", "another session's record was taken for the wake (rc=%s): %s" % (r.rc, r.out))
    # (4) Control: the fresh record for the right id is a wake, with no pid field on any row.
    rs.stopped()
    rs.arm(rs.after_wake())
    r = rs.run()
    chk(r.rc == 0 and "woken in place, same id" in r.out and "pid 4999955" in r.out,
        "a fresh pid record for the same session id is a wake (control)", "the wake was not seen (rc=%s): %s" % (r.rc, r.out))
    # (5) A live process by an OLD record counts (a sandboxed reader cannot see this arm; the other covers it).
    rs.stopped()
    with fx.sleeper() as procs:
        (fx.pids / "old.json").write_text(json.dumps({"pid": procs[0].pid, "sessionId": RESUME_UUID, "name": "one-canonical", "startedAt": 1000}))
        r = rs.run()
        chk(r.rc == 0 and "woken in place, same id" in r.out, "a record whose process is alive is a wake even if it began earlier",
            "an alive record was not counted (rc=%s): %s" % (r.rc, r.out))


def test_resume_fork_is_opt_in_and_carries_the_fork_behaviors(fx, rs):
    # Forking is opt-in: --fork on a stopped session forks, never wakes, and the launch is `--bg ... --resume`.
    rs.arm(rs.after_fork())
    r = rs.run("--fork")
    calls = rs.calls()
    forks = [c for c in calls if c.startswith("fork:")]
    chk(r.rc == 0 and len(forks) == 1 and not any(c.startswith("wake:") for c in calls),
        "forking is opt-in (--fork), not the default", "--fork did not fork, or woke as well (rc=%s): %s / %s" % (r.rc, calls, r.out))
    # The dry run of a fork names EVERY row the real run would close, newest first, the one forked from included.
    rows = [rs.row("a1a1a1a1", None, 2000), rs.row("b2b2b2b2", 4999966, 1000), rs.row("d4d4d4d4", None, 500)]
    rs.listing(rows, rows)
    r = rs.run("--dry-run", "--fork")
    chk(r.rc == 0 and rs.calls() == [] and seq(r.out, "would resume one-canonical", RESUME_UUID, "would close id a1a1a1a1 pid none",
                                              "would close id b2b2b2b2 pid 4999966", "would close id d4d4d4d4 pid none", "every row above is then closed"),
        "a dry run of a fork lists every row it would close", "the dry run understated what it would close (rc=%s): %s" % (r.rc, r.out))
    # --prompt replaces the default prompt, which is the last argument of the launch.
    rs.stopped()
    rs.arm(rs.after_fork())
    r = rs.run("--fork", "--prompt", "my own words")
    fork = [c for c in rs.calls() if c.startswith("fork:")]
    chk(r.rc == 0 and len(fork) == 1 and fork[0].endswith(" my own words") and "Resumed by fleet-canonicals" not in fork[0],
        "--prompt is the prompt of the fork", "the fork did not carry the given prompt (rc=%s): %s" % (r.rc, fork))
    rs.stopped()
    rs.arm(rs.after_fork())
    r = rs.run("--fork")
    fork = [c for c in rs.calls() if c.startswith("fork:")]
    chk(r.rc == 0 and len(fork) == 1 and fork[0].endswith("Confirm in one line what you were working on before this resume."),
        "without --prompt the fork carries the default prompt", "the default prompt is not the fork's last argument (rc=%s): %s" % (r.rc, fork))
    # The fork path reads the --all listing: the live one drops a stopped session, which is exactly what
    # --fork branches from.
    rs.stopped()
    old = rs.row("a1a1a1a1", None, 2000)
    rs.listing([], [old], ("fork", [rs.row("c3c3c3c3", 4999955, 9000)], [rs.row("c3c3c3c3", 4999955, 9000), old]))
    r = rs.run("--fork")
    chk(r.rc == 0 and any(c.startswith("fork:") for c in rs.calls()) and seq(r.out, "forking", "up       one-canonical", "closing"),
        "the fork path reads the --all listing, so a stopped session is visible",
        "--fork cannot see a stopped session the live listing drops (rc=%s): %s" % (r.rc, r.out))
    # The fork launches from the SOURCE session's cwd, not the caller's: cwd selects the project.
    env = rs.env_of("fork")
    chk(env is not None and os.path.realpath(env[0]) == os.path.realpath(str(rs.src)),
        "the fork launches from the SOURCE session's cwd, not the caller's",
        "the fork started in %s, not the source directory: %s" % (env[0] if env else None, r.out))
    # A fork is a real launch too: it records its OWN temp root, and the --settings it passes names it.
    fork = [c for c in rs.calls() if c.startswith("fork:")][0]
    rec = (rs.leak.st / "one-canonical.tmproot").read_text().strip()
    chk(rec.startswith(str(fx.T / "tmproots") + "/c-one-") and os.path.isdir(rec) and ('"CLAUDE_CODE_TMPDIR":"%s"' % rec) in fork,
        "the fork path records its own temp root, same as launch_canonical",
        "the fork's temp root was not recorded or not passed (record %r): %s" % (rec, fork))
    chk(("--resume %s " % RESUME_UUID) in fork and "--settings " in fork,
        "BOTH fork invocations (cd-into-src-cwd and the fallback) carry --settings", "the fork lacks --settings: %s" % fork)
    rs.stopped(rs.d / "gone")
    rs.arm(rs.after_fork(rs.d / "gone"))
    r = rs.run("--fork")
    fork = [c for c in rs.calls() if c.startswith("fork:")]
    chk(r.rc == 0 and len(fork) == 1 and ("--resume %s " % RESUME_UUID) in fork[0] and "--settings " in fork[0] and "source cwd unknown or gone" in r.out,
        "BOTH fork invocations (cd-into-src-cwd and the fallback) carry --settings",
        "the fallback fork lacks --settings or did not say where it started (rc=%s): %s / %s" % (r.rc, fork, r.out))


def _launch_head(line):
    """A launch's arguments up to and including the --settings value, with the per-launch scratch root
    and the fork's `--resume <uuid>` taken out: what two launches of one seat must agree on."""
    toks = line.split(" ")
    head = toks[:toks.index("--settings") + 2]
    out = []
    i = 0
    while i < len(head):
        if head[i] == "--resume":
            i += 2
            continue
        out.append(re.sub(r'"CLAUDE_CODE_TMPDIR":"[^"]*"', '"CLAUDE_CODE_TMPDIR":"ROOT"', head[i]))
        i += 1
    return out


def test_resume_fork_carries_the_context_flags_up_passes(fx, rs):
    # The seat's duties file (canonicalDuties) reaches a launch as --append-system-prompt-file; a fork is a
    # launch of the seat, so it carries it too, and a flagless wake (which keeps the session's saved
    # options) does not. Every seat has the independent role, so the duties are the whole file.
    kb = fx.T / "seatroot"
    (kb / "duties").mkdir(parents=True)
    (kb / "duties" / "seat.md").write_text("the seat duties\n")
    seats = lambda extra: RECORD_HEAD + "".join(
        seat_yaml(n, n, n + "-canonical", n, "fable", "    canonicalRole: independent\n" + (extra if n == "one" else ""))
        for n in ("one", "two", "three"))
    rec = fx.T / "rec-ctx.yaml"
    rec.write_text(seats("    canonicalDuties: duties/seat.md\n"))
    ctxstub = rs.leak.dir / "ctxstub"
    ctxstub.write_text('#!/bin/sh\n[ "$1" = --help ] && { echo "  --append-system-prompt-file <file>"; exit 0; }\nprintf \'%s\\n\' "$*" >> "$LEAKDIR/args.log"\n')
    ctxstub.chmod(0o755)
    empty = fx.agents("leak/agents-empty2.json", [])
    rs.leak.up("up", "one-canonical", stub="ctxstub", rec=rec, env={"FLEET_AGENTS_JSON_CMD": fx.cat(empty),
                                                                    "FLEET_AGENTS_JSON_ALL_CMD": fx.cat(empty),
                                                                    "FLEET_SEAT_SETTINGS_ROOT": kb})
    ups = [l for l in rs.leak.args_log().split("\n") if "-n one-canonical " in l]
    rs.arm(rs.after_fork())
    r = rs.run("--fork", env={"FLEET_RECORD": rec, "FLEET_SEAT_SETTINGS_ROOT": kb})
    forks = [c[len("fork: "):] for c in rs.calls() if c.startswith("fork:")]
    flag = "--append-system-prompt-file %s/seat-lines/one-canonical.md" % rs.leak.st
    chk(r.rc == 0 and len(ups) == 1 and len(forks) == 1 and flag in ups[0] and flag in forks[0] and _launch_head(forks[0]) == _launch_head(ups[0]),
        "the fork carries the context flag up carries", "up: %s / fork: %s (rc=%s): %s" % (ups, forks, r.rc, r.out))
    rs.stopped()
    rs.arm(rs.after_wake())
    r = rs.run(env={"FLEET_RECORD": rec, "FLEET_SEAT_SETTINGS_ROOT": kb})
    chk(r.rc == 0 and len(rs.calls()) == 1 and "--append-system-prompt-file" not in rs.calls()[0],
        "a wake carries no context flag (control)", "the wake carried a context flag (rc=%s): %s" % (r.rc, rs.calls()))


def test_resume_fork_carries_every_option_up_passes(fx, rs):
    # `--fork` is the deliberate copy of a seat, so it launches the seat as `up` does: the name, Remote
    # Control, the DECLARED MODEL (which the old fork left out, so a copy ran without the seat's tier), the
    # context flags and --settings with its own scratch root. Compared against what `up` actually passes.
    (rs.leak.dir / "args.log").write_text("")
    empty = fx.agents("leak/agents-empty.json", [])
    u = rs.leak.up("up", "one-canonical", env={"FLEET_REMOTE_CONTROL": "true", "FLEET_AGENTS_JSON_CMD": fx.cat(empty),
                                               "FLEET_AGENTS_JSON_ALL_CMD": fx.cat(empty)})
    ups = [l for l in rs.leak.args_log().split("\n") if "-n one-canonical " in l]
    rs.arm(rs.after_fork())
    r = rs.run("--fork", env={"FLEET_REMOTE_CONTROL": "true"})
    forks = [c[len("fork: "):] for c in rs.calls() if c.startswith("fork:")]
    chk(len(ups) == 1 and len(forks) == 1 and r.rc == 0, "both launches ran",
        "up or the fork did not launch (up rc=%s, fork rc=%s): %s / %s / %s" % (u.rc, r.rc, ups, forks, r.out))
    chk("--model fable" in forks[0] and "--remote-control one-canonical" in forks[0] and "-n one-canonical" in forks[0],
        "the fork names the seat, carries Remote Control and the declared model", "the fork lacks an option: %s" % forks[0])
    chk(_launch_head(forks[0]) == _launch_head(ups[0]),
        "the fork passes every option up passes, in the same order",
        "the fork and up disagree (up: %s; fork: %s)" % (_launch_head(ups[0]), _launch_head(forks[0])))


def test_a_fork_that_produces_no_session_closes_nothing(fx, rs):
    # Nothing is closed before the new session is seen: a launch that produced no new row closes nothing.
    rs.stopped()
    (rs.d / "after-fork.live").unlink(missing_ok=True)
    (rs.d / "after-fork.all").unlink(missing_ok=True)
    only = [rs.row("a1a1a1a1", None, 2000)]
    rs.listing(only, only)
    r = rs.run("--fork", env={"FLEET_AGENTS_JSON_CMD": "cat %s" % (rs.d / "live.json")})
    chk(r.rc != 0 and "NOT closing the old row" in r.out and not any(c.startswith("rm:") for c in rs.calls()),
        "a fork that produces no new session closes nothing", "the old row was closed or the failure unreported (rc=%s): %s / %s" % (r.rc, rs.calls(), r.out))


def test_resume_never_touches_a_live_session(fx, rs):
    # The plan's plant: a LIVE session is neither woken nor forked, with or without --fork. A real sleeper
    # stands for its process.
    with rs.fx.sleeper() as procs:
        live = rs.row("a1a1a1a1", procs[0].pid, 2000)
        rs.listing([live], [live], rs.after_fork())
        r = rs.run()
        chk(r.rc == 0 and rs.calls() == [] and seq(r.out, "live     one-canonical", "is already running (pid %d)" % procs[0].pid, "claude attach a1a1a1a1"),
            "resume of a live session starts nothing and says to attach",
            "a live session was woken or forked (rc=%s): %s / %s" % (r.rc, rs.calls(), r.out))
        r = rs.run("--fork")
        chk(r.rc == 1 and rs.calls() == [] and "--fork is REFUSED on a live session" in r.out and "`fleet-canonicals down one-canonical` first" in r.out,
            "--fork on a LIVE session is refused, with stop-then-fork named as the way through",
            "--fork branched a live session (rc=%s): %s / %s" % (r.rc, rs.calls(), r.out))
        r = rs.run("--dry-run", "--fork")
        chk(r.rc == 1 and rs.calls() == [] and "would resume" not in r.out, "the refusal holds under --dry-run too",
            "the dry run did not refuse (rc=%s): %s" % (r.rc, r.out))
    # The session this command runs inside is named as such, and left alone the same way.
    me = rs.row("a1a1a1a1", os.getpid(), 2000)
    rs.listing([me], [me], rs.after_fork())
    r = rs.run()
    chk(r.rc == 0 and rs.calls() == [] and "refuse   one-canonical" in r.out and "that is THIS session (pid %d)" % os.getpid() in r.out,
        "resume names the session it is running inside, and does not touch it",
        "the caller's own session was not recognized (rc=%s): %s / %s" % (r.rc, rs.calls(), r.out))


def test_resume_refuses_what_it_cannot_resume(fx, rs):
    r = rs.run("--bogus")
    chk(r.rc == 2 and "resume: unknown option '--bogus' (usage: resume <name> [--dry-run] [--fork] [--prompt TEXT])" in r.out,
        "resume refuses an unknown option", "resume took an unknown option (rc=%s): %s" % (r.rc, r.out))
    r = rs.leak.up("resume")
    chk(r.rc == 2 and "resume: a canonical name is required (usage: resume <name> [--dry-run])" in r.out,
        "resume wants a name", "resume without a name (rc=%s): %s" % (r.rc, r.out))
    r = rs.run("two-canonical")
    chk(r.rc == 2 and "resume: one name at a time (got 'one-canonical' and 'two-canonical')" in r.out, "resume takes one name",
        "resume took two names (rc=%s): %s" % (r.rc, r.out))
    rs.listing([], [])
    r = rs.run()
    chk(r.rc == 2 and "resume: no session listed for 'one-canonical' -- nothing to resume. Use `up`" in r.out and rs.calls() == [],
        "a seat with no session is refused, naming up", "a seat with no session (rc=%s): %s / %s" % (r.rc, rs.calls(), r.out))
    rs.stopped()
    (fx.ftd / "proj" / (RESUME_UUID + ".jsonl")).unlink()
    r = rs.run("--fork")
    chk(r.rc == 2 and "resume: no transcript found for 'one-canonical' (id a1a1a1a1) -- cannot resume without one." in r.out and rs.calls() == [],
        "a session with no transcript is refused", "resume without a transcript (rc=%s): %s / %s" % (r.rc, rs.calls(), r.out))


# ---- resume-proof freshness gate, and the --force hatch ----------------------------------------------
# THE BUG THIS CLOSES. Opening a parked canonical from the agents view RESUMES it, which rewrites
# `startedAt` to the moment of the click. The freshness gate compared the handoff against that value,
# so a canonical parked correctly the previous evening was refused on the next morning's `refresh`:
# the gate reporting staleness that did not exist. The transcript is the fixed point: a resume
# APPENDS to the same <sessionId>.jsonl, so its first timestamped entry still marks when the session
# really began.

class Eta:
    def __init__(self, fx):
        self.fx = fx
        n = fx.now
        self.estate = fx.T / "estate"
        # The fixture IS the incident: startedAt is NOW (the resume), the handoff was recorded an hour
        # ago, and the transcript says the session really began two hours ago. Under the old
        # comparison this is a refusal; under the transcript comparison it is a pass.
        self.listing = fx.agents("eta.json", [{"pid": P6, "id": "fff6", "name": "eta-canonical", "sessionId": "eta-sess-uuid",
                                               "startedAt": n * 1000}])
        self.transcripts = fx.T / "transcripts"
        (self.transcripts / "proj").mkdir(parents=True)
        # Epoch -> ISO is computed here, so the fixture cannot build an EMPTY timestamp on a platform
        # whose `date` spells it differently and then measure the fallback path while claiming to
        # measure the transcript path.
        lines = ['{"type":"summary","summary":"no timestamp on this line, deliberately"}',
                 json.dumps({"type": "user", "timestamp": iso(n - 7200)}),
                 json.dumps({"type": "assistant", "timestamp": iso(n - 3900)})]
        self.transcript = self.transcripts / "proj" / "eta-sess-uuid.jsonl"
        self.transcript.write_text("\n".join(lines) + "\n")
        self.doc = fx.hdoc("eta-handoff.md")

    def efc(self, *args, listing=None, env=None):
        e = {"FLEET_STATE": self.estate, "FLEET_TRANSCRIPT_DIR": self.transcripts, "FLEET_AGENTS_JSON_CMD": self.fx.cat(listing or self.listing)}
        e.update(env or {})
        return self.fx.run(*args, env=e)

    def set_ptr(self, epoch):
        self.fx.pointer(self.estate, "eta-canonical", self.doc, epoch)


@pytest.fixture
def eta(fx):
    return Eta(fx)


def test_the_gate_reads_a_sessions_true_start_from_its_transcript(fx, eta):
    t = eta.transcript.read_text()
    chk(eta.transcript.stat().st_size > 0 and re.search(r"20[0-9][0-9]-", t) is not None, "transcript fixture carries a real timestamp on this platform",
        "transcript fixture has no timestamp -- the cases below would measure the fallback path")
    eta.set_ptr(fx.now - 3600)
    r = eta.efc("refresh", "eta-canonical", "--dry-run")
    chk(r.rc == 0 and "would refresh" in r.out, "gate reads the session's TRUE start from its transcript, so a resume does not fake staleness",
        "resumed session still refused (rc=%s): %s" % (r.rc, r.out))
    chk(seq(r.out, "resumed:", "using the transcript"), "the gate SAYS it substituted the transcript start, naming both times",
        "gate substituted the start time silently: %s" % r.out)
    # ...and the substitution must not blind the gate. A handoff older than the TRUE start is still
    # stale, or this change traded a false refusal for a false pass: the worse of the two.
    eta.set_ptr(fx.now - 10800)
    r = eta.efc("refresh", "eta-canonical", "--dry-run")
    chk(r.rc != 0 and "PREDATES" in r.out, "a handoff older than the transcript start is still refused",
        "transcript start made the gate unfalsifiable (rc=%s): %s" % (r.rc, r.out))
    # With no transcript at all the gate must fall back to startedAt, not break. Same stale pointer,
    # transcript dir pointed somewhere empty: the refusal must survive.
    r = eta.efc("refresh", "eta-canonical", "--dry-run", env={"FLEET_TRANSCRIPT_DIR": fx.T / "nope"})
    chk(r.rc != 0 and "PREDATES" in r.out, "an unreadable transcript falls back to startedAt rather than disabling the gate",
        "missing transcript broke the gate (rc=%s): %s" % (r.rc, r.out))


def test_force_carries_a_refusal_through_and_keeps_the_pointer(fx, eta):
    eta.set_ptr(fx.now - 10800)
    r = eta.efc("refresh", "eta-canonical", "--force", "clicked in from the agents view", "--dry-run")
    chk(r.rc == 0 and "FORCED" in r.out and "would refresh" in r.out, "--force carries a refusal through", "--force did not pass the gate (rc=%s): %s" % (r.rc, r.out))
    chk("clicked in from the agents view" in r.out, "--force records the operator's reason in the output", "--force dropped the reason: %s" % r.out)
    chk("pointer LEFT AS-IS" in r.out, "--force leaves the recorded handoff pointer untouched", "--force did not say the pointer survived: %s" % r.out)
    # The property that separates it from --stub, asserted on the STATE rather than the message.
    ptr = (eta.estate / "eta-canonical.handoff").read_text()
    chk("eta-handoff.md" in ptr, "--force did not rewrite the pointer to a generated stub", "--force replaced the real handoff: %s" % ptr)
    # Giving both is a contradiction about WHICH thing is wrong, so it is refused rather than ordered.
    r = eta.efc("refresh", "eta-canonical", "--force", "x", "--stub", "y", "--dry-run")
    chk(r.rc != 0 and "opposites" in r.out, "--stub and --force together are refused", "both hatches accepted (rc=%s): %s" % (r.rc, r.out))
    # A refusal has to TEACH the difference, or the operator reaches for --stub (which destroys a good
    # handoff) because it is the only hatch the message names.
    shutil.rmtree(eta.estate)
    r = eta.efc("refresh", "eta-canonical", "--dry-run")
    chk("--force" in r.out and "--stub" in r.out, "the gate's refusal names BOTH hatches and what each one does",
        "refusal still names only one way out: %s" % r.out)


def test_one_canonical_name_declared_by_two_projects_is_reported(fx):
    # The record's version of the abandoned-worktree hazard: two trees claiming one name used to be
    # resolved by locale collation and the loser was often the live checkout. A record cannot have two
    # scripts, but it CAN have two projects declaring the same canonical, and each entry is
    # individually well formed, so nothing but an explicit check sees the collision.
    dupe = fx.T / "dupe.yaml"
    dupe.write_text(RECORD_HEAD + seat_yaml("eta", "eta", "eta-canonical", "eta", "fable")
                    + seat_yaml("eta_old", "eta.pre-worktree", "eta-canonical", "eta.pre-worktree", "fable", identity="the canonical session for eta"))
    env = dict(fx.env, FLEET_RECORD=str(dupe))
    p = subprocess.run(["fleet-decl", "--check"], env=env, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True, stdin=subprocess.DEVNULL)
    out = p.stdout.rstrip("\n")
    chk(p.returncode != 0 and "canonical-duplicate" in out and "eta-canonical" in out,
        "one name declared by two projects is reported, not silently tie-broken", "duplicate canonical not caught (rc=%s): %s" % (p.returncode, out))
    p = subprocess.run(["fleet-decl", "--canonical", "eta-canonical", "canonicalLaunchDir"], env=env, stdout=subprocess.PIPE,
                       stderr=subprocess.STDOUT, text=True, stdin=subprocess.DEVNULL)
    out = p.stdout.rstrip("\n")
    chk(p.returncode == 2 and "not tie-broken" in out and "eta eta_old" in out,
        "a reader asked about an ambiguous name refuses and names both projects",
        "ambiguous read did not refuse with both names (rc=%s): %s" % (p.returncode, out))


# ---- a canonical sitting in a linked worktree ---------------------------------------------------
# MEASURED: a canonical session that never left its worktree could not be closed: the exit path tries
# to remove a worktree that is locked while a session holds it, and treats the removal it cannot
# perform as a failure of the whole stop. The refresh had already started a successor, so the name was
# left with two live rows. This warns; the prevention is in the parking skill. Both directions are
# asserted, because a warning that always fires teaches nothing.

def test_refresh_warns_when_the_canonical_sits_in_a_linked_worktree(fx, eta):
    wtrepo, linked = fx.T / "wtrepo", fx.T / "wtlinked"
    subprocess.run(["git", "init", "-q", str(wtrepo)], env=fx.env, capture_output=True)
    # -c commit.gpgsign=false is LOAD-BEARING: a machine that signs through an agent that prompts for
    # an unlock would block a throwaway fixture commit on a prompt that never comes.
    subprocess.run(["git", "-C", str(wtrepo), "-c", "user.email=t@t", "-c", "user.name=t", "-c", "commit.gpgsign=false",
                    "-c", "gpg.format=openpgp", "commit", "-q", "--allow-empty", "-m", "init"], env=fx.env, capture_output=True)
    subprocess.run(["git", "-C", str(wtrepo), "worktree", "add", "-q", "-b", "side", str(linked)], env=fx.env, capture_output=True)
    chk(linked.is_dir(), "fixture: could not create a linked worktree, so the warning was never exercised",
        "fixture: could not create a linked worktree, so the warning was never exercised")

    def wt_json(cwd):
        return fx.agents("wt.json", [{"pid": P7, "id": "ggg7", "name": "eta-canonical", "sessionId": "eta-sess-uuid",
                                      "startedAt": fx.now * 1000, "cwd": str(cwd)}])

    eta.set_ptr(fx.now - 3600)
    r = eta.efc("refresh", "eta-canonical", "--dry-run", listing=wt_json(linked))
    chk("linked worktree" in r.out, "refresh warns when the canonical is sitting in a linked worktree", "no worktree warning (rc=%s): %s" % (r.rc, r.out))
    chk("would refresh" in r.out, "the worktree warning does not block the refresh -- it is a warning, not a gate", "worktree warning refused the verb: %s" % r.out)
    r = eta.efc("refresh", "eta-canonical", "--dry-run", listing=wt_json(wtrepo))
    chk("linked worktree" not in r.out, "no warning for a canonical in its primary checkout", "worktree warning fires on a primary checkout too: %s" % r.out)


# ---- UNPLACED STAGED HANDOFFS -------------------------------------------------------------------
# A canonical that cannot write the handoffs repository stages its handoff and points at it.
# Continuity is fine, the pointer resolves, but DURABILITY lags, and until this check existed nothing
# said so. The third case decides whether the check survives contact: one staged file is legitimately
# placed under research/ rather than handoffs/, so a handoffs-only comparison reports a false orphan,
# and a check that cries wolf gets ignored, which is worse than none.

def test_status_reports_staged_handoffs_nobody_placed(fx):
    up = fx.T / "fc-unplaced"
    staging = up / "state" / "handoff-staging"
    for d in (staging, up / "prog" / "handoffs", up / "prog" / "research"):
        d.mkdir(parents=True)

    def ufc():
        return fx.run("status", env={"FLEET_STATE": up / "state", "FLEET_HANDOFFS_DIR": up / "prog" / "handoffs",
                                     "FLEET_HANDOFFS_SEARCH": up / "prog"}).out

    (staging / "orphan.md").write_text("")
    out = ufc()
    chk("UNPLACED  orphan.md" in out, "an unplaced staged handoff is reported", "unplaced handoff not reported: %s" % out)
    (up / "prog" / "handoffs" / "placed.md").write_text("")
    (staging / "placed.md").write_text("")
    out = ufc()
    chk("UNPLACED  placed.md" not in out, "one placed in handoffs/ is not reported", "placed handoff reported as unplaced: %s" % out)
    # THE ARM THAT MATTERS: placed ELSEWHERE in the tree must not read as an orphan.
    (up / "prog" / "research" / "elsewhere.md").write_text("")
    (staging / "elsewhere.md").write_text("")
    out = ufc()
    chk("UNPLACED  elsewhere.md" not in out, "one placed outside handoffs/ is not a false orphan",
        "file placed under research/ reported as unplaced: %s" % out)
    # THE ARM THIS CHECK FAILED IN PRODUCTION: placed under a DIFFERENT NAME. Placement is a judgment,
    # so the hub may rename a staged draft or fold it into a differently-named standing document, and
    # no widening of the search can find it, because there is nothing to match. The staged copy
    # instead declares its own disposition in a header, and that declaration is read. Both spellings
    # are exercised because both are in real use.
    (staging / "renamed.md").write_text("# d\n\n> **PLACED AND COMMITTED** elsewhere under another name.\n")
    out = ufc()
    chk("UNPLACED  renamed.md" not in out, "a staged file DECLARING it was placed is not an orphan", "declared-placed file reported as unplaced: %s" % out)
    (staging / "superseded.md").write_text("# d\n\n> **SUPERSEDED -- PLACED 2026-09-06**, see the runbook.\n")
    out = ufc()
    chk("UNPLACED  superseded.md" not in out, "a staged file DECLARING it is superseded is not an orphan",
        "declared-superseded file reported as unplaced: %s" % out)
    # THE COUNTER-ARM, without which the two above prove only that the check went quiet. A marker
    # BELOW the header must NOT excuse a file: otherwise any handoff that merely discusses placing
    # some other document silences its own orphan warning.
    (staging / "late-marker.md").write_text("# d\n\n" + "".join("filler line %d\n" % i for i in range(1, 26))
                                            + "> **PLACED** -- but this is line 28, far below the header.\n")
    out = ufc()
    chk("UNPLACED  late-marker.md" in out, "a marker below the header does NOT excuse a file",
        "late marker wrongly treated as a placement declaration: %s" % out)
    # And the count must match the real orphans, not every staged file.
    out = ufc()
    chk("2 staged handoff(s)" in out, "the count reflects real orphans only", "orphan count wrong: %s" % out)


# A seat that stages twice in a few minutes leaves two staged handoffs, the newer naming the older on its
# Supersedes line. `place` places both, older first. `status` marks the older SUPERSEDED, naming the newer, so
# the hub does not read it as a second handoff that still counts (2026-12-19: it asked the seat).
def test_status_marks_a_staged_handoff_a_newer_staged_one_supersedes(fx):
    up = fx.T / "fc-superseded"
    staging = up / "state" / "handoff-staging"
    for d in (staging, up / "prog" / "handoffs"):
        d.mkdir(parents=True)

    def ufc():
        r = fx.run("status", env={"FLEET_STATE": up / "state", "FLEET_HANDOFFS_DIR": up / "prog" / "handoffs",
                                  "FLEET_HANDOFFS_SEARCH": up / "prog"})
        return r, [l for l in r.out.splitlines() if l.startswith("handoff")]

    old, mid, new = ("2026-12-19-23%02d-alpha-canonical-park.md" % m for m in (10, 20, 30))
    (staging / old).write_text("# Park\n\nSupersedes `2026-12-18-0900-alpha-canonical-park.md`\n")
    (staging / mid).write_text("# Park\n\nSupersedes `%s`.\n" % old)
    r, lines = ufc()
    chk("handoff SUPERSEDED  %s  (by %s, also staged; place places both, oldest first)" % (old, mid) in lines,
        "the older of two staged handoffs is marked superseded and names the newer", "\n".join(lines))
    chk("handoff UNPLACED  %s" % mid in lines and not any(l.startswith("handoff UNPLACED  %s" % old) for l in lines),
        "the newer is UNPLACED and the older is not", "\n".join(lines))
    chk("handoff UNPLACED  1 staged handoff(s) are machine-local only -- place them in %s; 1 superseded one(s) "
        "go with them" % (up / "prog" / "handoffs") in lines, "the count holds the one that counts, and names the "
        "superseded apart", "\n".join(lines))
    chk(r.rc != 0, "a superseded staged handoff is still machine-local, so status stays unhealthy", r.rc)
    # A chain of three: each older one is superseded by the next.
    (staging / new).write_text("# Park\n\nSupersedes `%s`.\n" % mid)
    r, lines = ufc()
    chk("handoff SUPERSEDED  %s  (by %s, also staged; place places both, oldest first)" % (mid, new) in lines
        and "handoff SUPERSEDED  %s  (by %s, also staged; place places both, oldest first)" % (old, mid) in lines
        and "handoff UNPLACED  %s" % new in lines, "a chain of three marks the two older", "\n".join(lines))
    # The counter-arm: a predecessor already placed in the tree is not a staged one, so nothing is marked; and
    # an unrelated staged handoff that names nothing staged stays UNPLACED.
    for f in (old, mid, new):
        (staging / f).unlink()
    (up / "prog" / "handoffs" / old).write_text("")
    (staging / mid).write_text("# Park\n\nSupersedes `%s`.\n" % old)
    (staging / "2026-12-19-2340-beta-canonical-park.md").write_text("# Park\n\nSupersedes `x.md`\n")
    r, lines = ufc()
    chk(not any("SUPERSEDED" in l for l in lines) and "handoff UNPLACED  %s" % mid in lines
        and "handoff UNPLACED  2026-12-19-2340-beta-canonical-park.md" in lines
        and "handoff UNPLACED  2 staged handoff(s) are machine-local only -- place them in %s"
        % (up / "prog" / "handoffs") in lines, "no staged predecessor, no SUPERSEDED line", "\n".join(lines))


# ================================================================ per-launch temp roots
# Every real filesystem path below is redirected under the case's scratch directory (via
# FLEET_TMPROOT_PREFIX or a scratch FLEET_STATE), never the real /tmp a production launch uses.

# The tool's own file loaded as a module, then rm_tmproot called: the function in isolation, with the
# environment the case sets (FLEET_STATE and FLEET_TMPROOT_PREFIX are read when the file loads).
RM_TMPROOT = """
import importlib.machinery, importlib.util, sys
loader = importlib.machinery.SourceFileLoader("fleet_canonicals_entry", sys.argv[1])
mod = importlib.util.module_from_spec(importlib.util.spec_from_loader(loader.name, loader))
loader.exec_module(mod)
mod.rm_tmproot(sys.argv[2])
"""


class RmRoot:
    """The REAL rm_tmproot in isolation: the tool's file is loaded as a module and just that function
    (and the tmproot_path it calls) is run, rather than reimplemented here where a second copy could drift."""

    def __init__(self, fx):
        self.fx = fx
        self.state, self.prefix = fx.T / "rm-state", fx.T / "rm-prefix"
        self.state.mkdir()
        self.prefix.mkdir()

    def rm(self, name):
        e = dict(self.fx.env, FLEET_STATE=str(self.state), FLEET_TMPROOT_PREFIX=str(self.prefix))
        p = subprocess.run([sys.executable, "-c", RM_TMPROOT, str(TOOL), name], stdin=subprocess.DEVNULL,
                           stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True, env=e)
        return R(p.returncode, p.stdout.rstrip("\n"))


@pytest.fixture
def rmroot(fx):
    return RmRoot(fx)


def test_rm_tmproot_removes_a_recorded_root_of_the_exact_shape(rmroot):
    # a recorded root that matches the exact shape, is a real directory, not a symlink: MUST be
    # removed, and its record cleared with it.
    (rmroot.prefix / "c-alpha-aB3xYz").mkdir()
    (rmroot.state / "alpha.tmproot").write_text("%s\n" % (rmroot.prefix / "c-alpha-aB3xYz"))
    rmroot.rm("alpha")
    chk(not (rmroot.prefix / "c-alpha-aB3xYz").is_dir(), "rm_tmproot removes a recorded root that matches the exact shape",
        "rm_tmproot left a matching, well-formed root in place")
    chk(not (rmroot.state / "alpha.tmproot").is_file(), "rm_tmproot clears the record once its root is gone",
        "rm_tmproot left a stale record behind after removing the root")


def test_rm_tmproot_leaves_a_sibling_it_was_not_told_about(rmroot):
    # a sibling directory that is NOT the recorded path must survive: rm_tmproot acts on the exact
    # recorded string, never a glob over every /tmp/c-<name>-* directory.
    (rmroot.prefix / "c-beta-aB3xYz").mkdir()
    (rmroot.prefix / "c-beta-other").mkdir()
    (rmroot.state / "beta.tmproot").write_text("%s\n" % (rmroot.prefix / "c-beta-aB3xYz"))
    rmroot.rm("beta")
    chk(not (rmroot.prefix / "c-beta-aB3xYz").is_dir(), "rm_tmproot removes the exact recorded root", "the recorded root survived deletion")
    chk((rmroot.prefix / "c-beta-other").is_dir(), "a sibling directory NOT named in the record survives untouched",
        "rm_tmproot deleted a sibling it was never told about -- looks like a glob sweep, not an exact match")


def test_rm_tmproot_refuses_a_path_outside_the_expected_shape(rmroot):
    # a recorded path that does not match the c-<short>-XXXXXX shape at all must be refused outright:
    # neither the target nor the record itself is touched, so a mismatch stays visible.
    (rmroot.prefix / "decoy-dir").mkdir()
    (rmroot.state / "gamma.tmproot").write_text("%s\n" % (rmroot.prefix / "decoy-dir"))
    rmroot.rm("gamma")
    chk((rmroot.prefix / "decoy-dir").is_dir(), "a recorded path outside the expected shape is left untouched",
        "rm_tmproot deleted something outside the /tmp/c-<short>-XXXXXX shape")
    chk((rmroot.state / "gamma.tmproot").is_file(), "a mismatched record is left in place too, rather than silently cleared",
        "rm_tmproot cleared a record it refused to act on")


def test_rm_tmproot_never_follows_a_symlink(rmroot):
    (rmroot.prefix / "real-target").mkdir()
    link = rmroot.prefix / "c-delta-aB3xYz"
    os.symlink(rmroot.prefix / "real-target", link)
    (rmroot.state / "delta.tmproot").write_text("%s\n" % link)
    rmroot.rm("delta")
    chk(link.is_symlink() and (rmroot.prefix / "real-target").is_dir(), "rm_tmproot refuses a recorded path that is a symlink, even to a real directory",
        "rm_tmproot followed a symlink -- its real target may have been deleted")


def test_rm_tmproot_accepts_a_root_that_is_already_gone(rmroot):
    # the usual case: the session-end scratch hook deletes it when the stop ends the session. No
    # error, the record is cleared, and the note says it was already gone rather than reading as a fault.
    (rmroot.state / "epsilon.tmproot").write_text("%s\n" % (rmroot.prefix / "c-epsilon-aB3xYz"))
    r = rmroot.rm("epsilon")
    chk(r.rc == 0, "a recorded root that never existed on disk does not error", "rm_tmproot errored on an already-absent root (rc=%s): %s" % (r.rc, r.out))
    chk(not (rmroot.state / "epsilon.tmproot").is_file(), "an already-gone root's record is cleared",
        "rm_tmproot left the record of an already-gone root behind")
    chk("already gone" in r.out and "leaving it alone" not in r.out, "...and its note says already gone, not a refusal", "already-gone note: %s" % r.out)


def alive(pid):
    try:
        os.kill(pid, 0)
        return True
    except ProcessLookupError:
        return False


def test_down_deletes_the_recorded_root_and_only_that(fx):
    e2e = fx.T / "stop-e2e"
    state, prefix = e2e / "state", e2e / "tmproots"
    for d in (state, prefix):
        d.mkdir(parents=True)
    # `down` gates on a recorded handoff for the name it is closing; without one it refuses before
    # ever reaching close_one.
    (e2e / "handoff.md").write_text("orientation\n")
    fx.hcommit(e2e, "handoff.md")
    fx.pointer(state, "stop-canonical", e2e / "handoff.md", fx.now)
    with fx.sleeper() as (proc,):
        # A DYNAMIC agents listing: reports the row only while the process is actually alive, so
        # `down`'s live-rows check observes a REAL disappearance after close_one signals it, exactly
        # as the live tool would against a real `claude agents --json`.
        agents = e2e / "agents.sh"
        agents.write_text("#!/bin/sh\nif kill -0 %d 2>/dev/null; then\n"
                          "  printf '[{\"pid\":%d,\"id\":\"stopid1\",\"name\":\"stop-canonical\",\"sessionId\":\"stop-sess\",\"startedAt\":1}]'\n"
                          "else\n  printf '[]'\nfi\n" % (proc.pid, proc.pid))
        agents.chmod(0o755)
        root, sibling = prefix / "c-stop-aB3xYz", prefix / "c-stop-canonical-other"
        root.mkdir()
        sibling.mkdir()
        (state / "stop-canonical.tmproot").write_text("%s\n" % root)
        # the gate counts work since the park, which needs this session's transcript
        fx.ftd_from(fx.agents("stop-row.json", [{"sessionId": "stop-sess", "startedAt": 1}]))
        r = fx.run("down", "stop-canonical", env={"FLEET_STATE": state, "FLEET_TMPROOT_PREFIX": prefix,
                                                  "FLEET_CLAUDE_CMD": "/usr/bin/true", "FLEET_AGENTS_JSON_CMD": agents})
        chk(not alive(proc.pid), "down actually signals the session's process", "down did not terminate the dummy session process (rc=%s): %s" % (r.rc, r.out))
        chk(not root.is_dir(), "down removes the recorded temp root once the session is gone", "down left the recorded temp root in place: %s" % r.out)
        chk(not (state / "stop-canonical.tmproot").is_file(), "down clears the .tmproot record along with the root", "down removed the root but left a stale record")
        chk(sibling.is_dir(), "down leaves an unrelated sibling directory alone", "down deleted a sibling it was never told about")


DEDUPE_AGENTS = r'''#!/bin/sh
rows=""
if kill -0 OLDPID 2>/dev/null; then
  rows="${rows}{\"pid\":OLDPID,\"id\":\"ddold\",\"name\":\"dd-canonical\",\"sessionId\":\"dd-old-sess\",\"startedAt\":1000},"
fi
if kill -0 NEWPID 2>/dev/null; then
  rows="${rows}{\"pid\":NEWPID,\"id\":\"ddnew\",\"name\":\"dd-canonical\",\"sessionId\":\"dd-new-sess\",\"startedAt\":9000},"
fi
printf '[%s]' "${rows%,}"
'''


def test_dedupe_never_deletes_the_survivors_root(fx):
    e2e = fx.T / "dedupe-e2e"
    state, prefix = e2e / "state", e2e / "tmproots"
    for d in (state, prefix):
        d.mkdir(parents=True)
    (e2e / "roster").write_text("dd-canonical\n")
    with fx.sleeper(2) as (old, new):
        # The record reflects the SURVIVOR's (newer) root, as a real launch through this tool would
        # leave it: there is only ever one record per name, and it is always the most recent launch's.
        root = prefix / "c-dd-zZ9qQ9"
        root.mkdir()
        (state / "dd-canonical.tmproot").write_text("%s\n" % root)
        agents = e2e / "agents.sh"
        agents.write_text(DEDUPE_AGENTS.replace("OLDPID", str(old.pid)).replace("NEWPID", str(new.pid)))
        agents.chmod(0o755)
        r = fx.run("dedupe", "dd-canonical", env={"CANONICAL_ROSTER": e2e / "roster", "FLEET_STATE": state, "FLEET_TMPROOT_PREFIX": prefix,
                                                  "FLEET_CLAUDE_CMD": "/usr/bin/true", "FLEET_AGENTS_JSON_CMD": agents})
        chk(not alive(old.pid), "dedupe signals the OLDER duplicate's process", "dedupe did not terminate the older duplicate (rc=%s): %s" % (r.rc, r.out))
        chk(alive(new.pid), "dedupe leaves the NEWER survivor's process running", "dedupe touched the survivor's process -- it should never be a dedupe target")
        chk(root.is_dir(), "dedupe never deletes the survivor's recorded temp root",
            "dedupe deleted the SURVIVING session's live temp root -- this would rm -rf a running session's TMPDIR")
        rec = state / "dd-canonical.tmproot"
        chk(rec.is_file() and str(root) in rec.read_text().split("\n"), "the record still points at the survivor's root, untouched",
            "dedupe altered the surviving session's tmproot record")


def test_dedupe_stops_the_process_and_deletes_the_row(fx):
    # BOTH halves are required: a TERMed session still holds a `done` row under --all, which is the
    # clutter closing exists to remove. `claude rm <id>` deletes the row and keeps the transcript.
    with fx.sleeper(2) as (old, new):
        rows = [{"pid": old.pid, "id": "old1", "name": "beta-canonical", "startedAt": 1000},
                {"pid": new.pid, "id": "new1", "name": "beta-canonical", "startedAt": 9000}]
        env = dict(rost(fx), FLEET_AGENTS_JSON_CMD=fx.cat(fx.agents("dd-rm.json", rows)))
        r = fx.run("dedupe", "beta-canonical", env=env)
        chk(not alive(old.pid) and alive(new.pid), "dedupe stops the older duplicate's process and only that one", "dedupe (rc=%s): %s" % (r.rc, r.out))
        chk(fx.launches().split("\n")[:-1] == ["rm old1"], "dedupe deletes the older duplicate's row, with `claude rm <id>`, and no other",
            "dedupe's claude calls: %r (%s)" % (fx.launches(), r.out))
    with fx.sleeper(2) as (old, new):
        rows[0]["pid"], rows[1]["pid"] = old.pid, new.pid
        env["FLEET_CLAUDE_CMD"] = "/usr/bin/false"
        r = fx.run("dedupe", "beta-canonical", env=env)
        chk("could not delete row old1; it will still be listed under --all" in r.out and "1 target(s)" in r.out,
            "a row `claude rm` cannot delete is reported, not hidden", "dedupe with a failing claude rm (rc=%s): %s" % (r.rc, r.out))


def test_refresh_deletes_the_old_root_only_never_the_new_one(fx):
    e2e = fx.T / "refresh-e2e"
    state, prefix = e2e / "state", e2e / "tmproots"
    for d in (e2e / "dir", state, prefix):
        d.mkdir(parents=True)
    rec = e2e / "rec.yaml"
    rec.write_text(RECORD_HEAD + seat_yaml("rfp", "rfp", "rf-canonical", "dir", "fable"))
    (e2e / "handoff.md").write_text("orientation\n")
    fx.hcommit(e2e, "handoff.md")
    fx.pointer(state, "rf-canonical", e2e / "handoff.md", fx.now)
    with fx.sleeper() as (old,):
        old_root = prefix / "c-rf-aB3xYz"
        old_root.mkdir()
        (state / "rf-canonical.tmproot").write_text("%s\n" % old_root)
        # Dynamic listing, same technique as the stop case: reports the row only while the process is
        # alive, so refresh's own "wait for the row to actually go" loop observes a real disappearance.
        agents = e2e / "agents.sh"
        agents.write_text("#!/bin/sh\nif kill -0 %d 2>/dev/null; then\n"
                          "  printf '[{\"pid\":%d,\"id\":\"rfold1\",\"name\":\"rf-canonical\",\"sessionId\":\"rf-old-sess\",\"startedAt\":1}]'\n"
                          "else\n  printf '[]'\nfi\n" % (old.pid, old.pid))
        agents.chmod(0o755)
        # the gate counts work since the park, which needs this session's transcript
        fx.ftd_from(fx.agents("rf-row.json", [{"sessionId": "rf-old-sess", "startedAt": 1}]))
        argstub = e2e / "argstub"
        argstub.write_text("#!/bin/sh\nprintf '%s\\n' \"$*\" >> \"$REFRESH_ARGSLOG\"\n")
        argstub.chmod(0o755)
        (e2e / "args.log").write_text("")
        r = fx.run("refresh", "rf-canonical", env={"FLEET_ROOT": e2e, "FLEET_RECORD": rec, "FLEET_STATE": state, "FLEET_TMPROOT_PREFIX": prefix,
                                                   "FLEET_CLAUDE_CMD": argstub, "REFRESH_ARGSLOG": e2e / "args.log",
                                                   "FLEET_AGENTS_JSON_CMD": agents})
        chk(r.rc == 0, "refresh completes successfully end to end", "refresh failed (rc=%s): %s" % (r.rc, r.out))
        chk(not old_root.is_dir(), "refresh removes the OLD session's recorded temp root", "refresh left the old temp root in place: %s" % r.out)
        newp = state / "rf-canonical.tmproot"
        new_root = newp.read_text().rstrip("\n") if newp.exists() else ""
        chk(new_root != "" and new_root != str(old_root), "refresh records a NEW root, distinct from the old one",
            "refresh did not record a fresh root (or reused the old one): %s" % new_root)
        chk(new_root != "" and os.path.isdir(new_root) and not os.path.islink(new_root), "the new root is a real directory on disk",
            "the newly recorded root was not actually created: %s" % new_root)
        args = (e2e / "args.log").read_text()
        chk(new_root != "" and '"CLAUDE_CODE_TMPDIR":"%s"' % new_root in args, "the relaunch's --settings carries the SAME new root that got recorded",
            "the relaunch's --settings root and the recorded root disagree: root=%s args=%s" % (new_root, args))
        chk(not alive(old.pid), "the old session's process was actually terminated by the refresh", "refresh did not terminate the old session's process")


def test_refresh_stops_the_old_session_before_the_new_one_starts(fx):
    # Added with the port of the launch path: a refresh that launched first would leave two sessions under
    # one name. The launcher stub records, for each call, whether the OLD process was still alive, so the
    # order is read from what the launcher saw and not from the order of lines alone.
    e2e = fx.T / "refresh-order"
    state, prefix = e2e / "state", e2e / "tmproots"
    for d in (e2e / "dir", state, prefix):
        d.mkdir(parents=True)
    rec = e2e / "rec.yaml"
    rec.write_text(RECORD_HEAD + seat_yaml("rfp", "rfp", "rf-canonical", "dir", "fable"))
    (e2e / "handoff.md").write_text("orientation\n")
    fx.hcommit(e2e, "handoff.md")
    fx.pointer(state, "rf-canonical", e2e / "handoff.md", fx.now)
    with fx.sleeper() as (old,):
        agents = e2e / "agents.sh"
        agents.write_text("#!/bin/sh\nif kill -0 %d 2>/dev/null; then\n"
                          "  printf '[{\"pid\":%d,\"id\":\"rfold1\",\"name\":\"rf-canonical\",\"sessionId\":\"rf-old-sess\",\"startedAt\":1}]'\n"
                          "else\n  printf '[]'\nfi\n" % (old.pid, old.pid))
        agents.chmod(0o755)
        fx.ftd_from(fx.agents("rf-row.json", [{"sessionId": "rf-old-sess", "startedAt": 1}]))
        argstub = e2e / "argstub"
        argstub.write_text("#!/bin/sh\nif kill -0 %d 2>/dev/null; then st=old-alive; else st=old-gone; fi\n"
                           "printf '%%s %%s\\n' \"$st\" \"$*\" >> \"$REFRESH_ARGSLOG\"\n" % old.pid)
        argstub.chmod(0o755)
        (e2e / "args.log").write_text("")
        r = fx.run("refresh", "rf-canonical", env={"FLEET_ROOT": e2e, "FLEET_RECORD": rec, "FLEET_STATE": state, "FLEET_TMPROOT_PREFIX": prefix,
                                                   "FLEET_CLAUDE_CMD": argstub, "REFRESH_ARGSLOG": e2e / "args.log",
                                                   "FLEET_AGENTS_JSON_CMD": agents})
        lines = [l for l in (e2e / "args.log").read_text().split("\n") if l and "--help" not in l]
        chk(r.rc == 0 and len(lines) == 2, "refresh deletes the old row, then launches once", "refresh (rc=%s) made calls %s: %s" % (r.rc, lines, r.out))
        chk(lines[0].startswith("old-gone rm rfold1") if lines else False,
            "the old row is deleted once the old process has stopped", "first launcher call: %s" % lines[:1])
        chk(len(lines) == 2 and lines[1].startswith("old-gone --bg -n rf-canonical"),
            "the new session is launched only after the old one has stopped", "second launcher call: %s" % lines[1:])


def test_refresh_refuses_before_its_stop_when_the_queue_is_about_to_start_the_seat(fx):
    # The relaunch would refuse a seat the queue is starting, so a refresh that stopped first would leave
    # it stopped. It refuses before the stop: the old session lives and the launcher is never called.
    # The setup is the stop-order case's above, which is this one's control (an empty queue).
    e2e = fx.T / "refresh-queued"
    state, prefix = e2e / "state", e2e / "tmproots"
    rq = e2e / "requests" / "director-canonical"
    for d in (e2e / "dir", rq, prefix):
        d.mkdir(parents=True)
    rec = e2e / "rec.yaml"
    rec.write_text(RECORD_HEAD + seat_yaml("rfp", "rfp", "rf-canonical", "dir", "fable"))
    (e2e / "handoff.md").write_text("orientation\n")
    fx.hcommit(e2e, "handoff.md")
    fx.pointer(state, "rf-canonical", e2e / "handoff.md", fx.now)
    rid = "20261204T000000Z-rf-canonical-abc123"
    (rq / (rid + ".request.json")).write_text(json.dumps(
        {"id": rid, "time": 1, "verb": "up", "name": "rf-canonical", "reason": "test", "requester": "director-canonical"}))
    with fx.sleeper() as (old,):
        agents = e2e / "agents.sh"
        agents.write_text("#!/bin/sh\nprintf '[{\"pid\":%d,\"id\":\"rfold1\",\"name\":\"rf-canonical\",\"sessionId\":\"rf-old-sess\",\"startedAt\":1}]'\n" % old.pid)
        agents.chmod(0o755)
        fx.ftd_from(fx.agents("rf-row.json", [{"sessionId": "rf-old-sess", "startedAt": 1}]))
        argstub = e2e / "argstub"
        argstub.write_text("#!/bin/sh\nprintf '%s\\n' \"$*\" >> \"$REFRESH_ARGSLOG\"\n")
        argstub.chmod(0o755)
        (e2e / "args.log").write_text("")
        (e2e / "requests").mkdir(exist_ok=True)
        r = fx.run("refresh", "rf-canonical", env={"FLEET_ROOT": e2e, "FLEET_RECORD": rec, "FLEET_STATE": state, "FLEET_TMPROOT_PREFIX": prefix, "FLEET_REQUESTS": e2e / "requests",
                                                   "FLEET_CLAUDE_CMD": argstub, "REFRESH_ARGSLOG": e2e / "args.log",
                                                   "FLEET_AGENTS_JSON_CMD": agents})
        calls = [l for l in (e2e / "args.log").read_text().split("\n") if l and "--help" not in l]
        chk(r.rc != 0 and seq(r.out, rid, "request cancel") and not calls and old.poll() is None,
            "refresh refuses before its stop when the queue is about to start the seat",
            "refresh (rc=%s) with a queued up made calls %s, old alive=%s: %s" % (r.rc, calls, old.poll() is None, r.out))


def test_refresh_waits_for_a_lagging_row_to_go_before_it_launches(fx):
    # `claude rm` can lag the process exit: the row is still listed for a moment after the stop. A refresh
    # that launched at once would find the row, decline, and leave the seat down; it must wait for the row
    # to go. The stub's `rm` removes the row two seconds later, and each launcher call records whether the
    # row was gone when the call came.
    e2e = fx.T / "refresh-lag"
    state, prefix = e2e / "state", e2e / "tmproots"
    for d in (e2e / "dir", state, prefix):
        d.mkdir(parents=True)
    rec = e2e / "rec.yaml"
    rec.write_text(RECORD_HEAD + seat_yaml("rfp", "rfp", "rf-canonical", "dir", "fable"))
    (e2e / "handoff.md").write_text("orientation\n")
    fx.hcommit(e2e, "handoff.md")
    fx.pointer(state, "rf-canonical", e2e / "handoff.md", fx.now)
    gone = e2e / "row-gone"
    with fx.sleeper() as (old,):
        agents = e2e / "agents.sh"
        agents.write_text("#!/bin/sh\nif [ -e %s ]; then printf '[]'; else\n"
                          "  printf '[{\"pid\":%d,\"id\":\"rfold1\",\"name\":\"rf-canonical\",\"sessionId\":\"rf-old-sess\",\"startedAt\":1}]'\nfi\n"
                          % (gone, old.pid))
        agents.chmod(0o755)
        fx.ftd_from(fx.agents("rf-row.json", [{"sessionId": "rf-old-sess", "startedAt": 1}]))
        argstub = e2e / "argstub"
        argstub.write_text("#!/bin/sh\nif [ -e %s ]; then st=row-gone; else st=row-listed; fi\n"
                           "printf '%%s %%s\\n' \"$st\" \"$*\" >> \"$REFRESH_ARGSLOG\"\n"
                           "if [ \"$1\" = rm ]; then (sleep 2; : > %s) >/dev/null 2>&1 & fi\n" % (gone, gone))
        argstub.chmod(0o755)
        (e2e / "args.log").write_text("")
        r = fx.run("refresh", "rf-canonical", env={"FLEET_ROOT": e2e, "FLEET_RECORD": rec, "FLEET_STATE": state, "FLEET_TMPROOT_PREFIX": prefix,
                                                   "FLEET_CLAUDE_CMD": argstub, "REFRESH_ARGSLOG": e2e / "args.log",
                                                   "FLEET_AGENTS_JSON_CMD": agents})
        lines = [l for l in (e2e / "args.log").read_text().split("\n") if l and "--help" not in l]
        chk(r.rc == 0 and len(lines) == 2 and lines[1].startswith("row-gone --bg -n rf-canonical"),
            "refresh waits for the old row to go, and launches only then",
            "refresh (rc=%s) made calls %s: %s" % (r.rc, lines, r.out))


def test_up_reports_a_launch_that_failed_and_exits_nonzero(fx):
    # The launch's exit status is the only evidence a session started: a failed one must not read "started 1".
    bad = fx.T / "claude-fails"
    bad.write_text("#!/bin/sh\nexit 3\n")
    bad.chmod(0o755)
    r = fx.run("up", "delta-canonical", env={"FLEET_CLAUDE_CMD": bad})
    chk(r.rc == 1 and seq(r.out, "FAILED", "delta-canonical", "launch exited 3") and "started 0" in r.out,
        "up reports a failed launch, counts none started and exits 1", "up with a failing launcher (rc=%s): %s" % (r.rc, r.out))


def test_up_hands_claude_the_seats_settings_merged_in_order(fx):
    # The settings the launch reads, byte for byte: the seat's file keeps its own key order, and the
    # launcher's CLAUDE_CODE_TMPDIR comes last inside env, after the file's own keys.
    ss = fx.T / "ss"
    (ss / "seats").mkdir(parents=True)
    (ss / "seats" / "d.json").write_text('{"permissions": {"allow": ["Bash(ls)"]}, "env": {"A": "b"}, "n": [1, 2], "z": "é"}')
    (fx.T / "rec.yaml").write_text(record_text([(s[0], s[1], s[2], s[3], s[4], "    canonicalLaunchSettings: seats/d.json\n" if s[0] == "delta" else s[5])
                                                for s in RECORD_SEATS]))
    r = fx.run("up", "delta-canonical", env={"FLEET_SEAT_SETTINGS_ROOT": ss})
    root = fx.state / "delta-canonical.tmproot"
    root = root.read_text().rstrip("\n") if root.exists() else "?"
    q = fx.T / "requests"
    others = sorted((set(ALL_NAMES) | {"jeremy", "director-canonical"}) - {"delta-canonical"})
    deny = ["Edit(/%s/%s/**)" % (q, n) for n in others] + ["Edit(/%s/%s)" % (q, f) for f in ("audit.jsonl", "PAUSED", ".serve.lock")]
    want = ('{"permissions":{"allow":["Bash(ls)"],"deny":%s},"env":{"A":"b","CLAUDE_CODE_TMPDIR":"%s"},"n":[1,2],"z":"é",'
            '"sandbox":{"filesystem":{"allowWrite":["%s/delta-canonical"]}}}') % (json.dumps(deny, separators=(",", ":")), root, q)
    chk(r.rc == 0 and want in fx.launches(), "the launch's --settings is the seat's file with the launcher's root and the "
        "request grants merged in, byte for byte", "wanted %s in %s (rc=%s: %s)" % (want, fx.launches(), r.rc, r.out))


def test_up_grants_a_seat_its_own_request_folder_and_denies_the_others(fx):
    # The queue guard: a seat may write its own request folder from the shell, and Claude Code's file
    # tools (which the sandbox does not bind) are denied every other requester's folder, so it can request
    # only as itself. A seat with no settings file of its own gets the same; the folder exists before launch.
    r = fx.run("up", "delta-canonical")
    q = fx.T / "requests"
    args = fx.launches()
    chk(r.rc == 0 and '"allowWrite":["%s/delta-canonical"]' % q in args, "the seat's sandbox may write its own request folder",
        "no own-folder grant (rc=%s): %s / %s" % (r.rc, args, r.out))
    chk('"Edit(/%s/director-canonical/**)"' % q in args and '"Edit(/%s/jeremy/**)"' % q in args
        and '"Edit(/%s/alpha-canonical/**)"' % q in args, "the file tools are denied the hub's, the operator's and a peer's folders",
        "a folder is missing from the denies: %s" % args)
    chk('"Edit(/%s/delta-canonical/**)"' % q not in args and '"Edit(/%s/**)"' % q not in args,
        "nothing denies the seat its own folder: no rule names it, and none names the root with a wildcard",
        "the seat's own folder is denied: %s" % args)
    chk((q / "delta-canonical").is_dir(), "the launch creates the seat's folder, so the grant has a path to bind",
        "no folder %s" % (q / "delta-canonical"))


# ---- resume: the "handoff is NEWER than the transcript" advisory ------------------------------------
# The advisory tells an operator that a session they are about to fork from its transcript had in fact
# parked, so `refresh` would read the handoff it wrote. It read the pointer file whole, and a pointer
# written by `handoff --set` carries a second `# set-at N` line, so the path it tested was two lines
# long, never a file, and the note could not fire. The fixture records the pointer the way every real
# one is recorded, through `handoff --set`.

def test_resume_fork_advisory_fires_only_for_a_newer_handoff(fx):
    rs = fx.T / "resume-adv"
    for d in ("state", "transcripts/proj", "cwd"):
        (rs / d).mkdir(parents=True)
    uuid = "r5e5a1e0-0000-4000-8000-000000000001"
    # A STOPPED row (no pid): with --fork that takes the fork path without trying to wake anything.
    listing = fx.agents("resume-adv/agents.json", [{"pid": None, "id": "r5e5a1e0", "name": "alpha-canonical", "sessionId": uuid,
                                                    "startedAt": 1000, "cwd": str(rs / "cwd")}])
    tr = rs / "transcripts" / "proj" / (uuid + ".jsonl")
    tr.write_text('{"type":"user","timestamp":"2026-01-01T00:00:00.000Z"}\n')
    old_mtime(tr)
    (rs / "handoff.md").write_text("parked\n")
    env = {"FLEET_STATE": rs / "state", "FLEET_TRANSCRIPT_DIR": rs / "transcripts", "FLEET_AGENTS_JSON_CMD": fx.cat(listing)}
    fx.run("handoff", "alpha-canonical", "--set", rs / "handoff.md", env=env)
    r = fx.run("resume", "alpha-canonical", "--fork", "--dry-run", env=env)
    chk(r.rc == 0 and seq(r.out, "would resume", uuid), "resume finds the transcript under FLEET_TRANSCRIPT_DIR",
        "resume did not find the transcript in the configured directory (rc=%s): %s" % (r.rc, r.out))
    chk("handoff is NEWER than the transcript" in r.out, "the advisory fires for a stamped pointer naming a handoff newer than the transcript",
        "no advisory for a handoff newer than the transcript: %s" % r.out)
    # The counter-arm: a note that always fires teaches nothing.
    t = time.mktime((2025, 1, 1, 0, 0, 0, 0, 0, -1))
    os.utime(rs / "handoff.md", (t, t))
    r = fx.run("resume", "alpha-canonical", "--fork", "--dry-run", env=env)
    chk("NEWER than the transcript" not in r.out, "the advisory stays quiet when the handoff is older than the transcript",
        "advisory fired for an older handoff: %s" % r.out)



# ---- wait-for-reset: which reset it waits for ----------------------------------------------------------------

def test_wait_for_reset_waits_for_the_newest_reset(fx):
    # Newest wins, because a fresher payload reflects the current window: the status line's cache holds a
    # payload per session, and an older session's stamp is a window that has already passed.
    cache = fx.T / "run" / "claude-usage"
    cache.mkdir()
    stamps = (1793466000, 1793476800, 1793469600)
    for i, t in enumerate(stamps):
        (cache / ("s%d.json" % i)).write_text(json.dumps({"five_hour_resets_at": t, "seven_day_resets_at": 1794042000}))
    r = fx.run("wait-for-reset", "--dry-run", env={"TZ": "UTC"})
    want = time.strftime("window resets %H:%M UTC", time.gmtime(max(stamps)))
    chk(r.rc == 0 and want in r.out, "wait-for-reset takes the newest of several cached resets",
        "wait-for-reset did not read the newest reset (rc=%s, wanted '%s'): %s" % (r.rc, want, r.out))
    chk(time.strftime("window resets %H:%M UTC", time.gmtime(min(stamps))) not in r.out,
        "...and not the oldest", "wait-for-reset read the oldest reset: %s" % r.out)


# ---- clean: scratch roots whose session is gone -------------------------------------------------------
# Every launch makes a root under the prefix, and `down`/`refresh` remove the recorded one. Roots whose
# record was overwritten (a fork) or whose session ended without either verb are left, and a machine
# with no session-end hook keeps them forever. `clean` removes those and nothing else: it must never
# delete a root a running session may own, and must never act on a path of any other shape. Every root
# is aged past the young-root guard except the one that tests that guard.

class Clean:
    def __init__(self, fx, roster):
        self.fx = fx
        self.dir = fx.T / "clean"
        self.prefix, self.state = self.dir / "tmp", self.dir / "state"
        for d in (self.prefix, self.state, self.dir / "target"):
            d.mkdir(parents=True)
        (self.dir / "roster").write_text("".join(n + "\n" for n in roster))
        self.agents = fx.agents("clean/agents.json", [])

    def mkroot(self, name):
        d = self.prefix / name
        (d / "claude-1000").mkdir(parents=True)
        (d / "claude-1000" / "f").write_text("x\n")
        old_mtime(d)

    def record(self, seat, root):
        (self.state / (seat + ".tmproot")).write_text("%s\n" % (self.prefix / root))

    def fc(self, *args, env=None):
        e = {"CANONICAL_ROSTER": self.dir / "roster", "FLEET_STATE": self.state, "FLEET_TMPROOT_PREFIX": self.prefix,
             "FLEET_AGENTS_JSON_CMD": self.fx.cat(self.agents)}
        e.update(env or {})
        return self.fx.run("clean", *args, env=e)

    def exists(self, name):
        return os.path.lexists(self.prefix / name)


def test_clean_removes_the_roots_of_gone_sessions_and_only_those(fx):
    now = fx.now
    c = Clean(fx, ["gone-canonical", "quiet-canonical", "solo-canonical", "solo2-canonical", "twin-canonical"])
    for n in ("c-gone-AAAAAA", "c-gone-BBBBBB", "c-quiet-CCCCCC", "c-solo-DDDDDD", "c-solo-EEEEEE", "c-solo2-PPPPPP", "c-solo2-QQQQQQ",
              "c-twin-FFFFFF", "c-twin-GGGGGG", "c-gone-toolong7", "c-gone-abc", "c-stranger-IIIIII"):
        c.mkroot(n)
    c.record("quiet-canonical", "c-quiet-CCCCCC")
    c.record("solo-canonical", "c-solo-DDDDDD")
    old_mtime(c.state / "solo-canonical.tmproot")
    c.record("solo2-canonical", "c-solo2-PPPPPP")
    (c.prefix / "c-gone-HHHHHH").mkdir()                       # young: just made, as a launch in flight
    os.symlink(c.dir / "target", c.prefix / "c-gone-JJJJJJ")
    (c.dir / "target" / "f").write_text("keep\n")
    (c.prefix / "c-gone-KKKKKK").write_text("file\n")
    old_mtime(c.prefix / "c-gone-KKKKKK")
    # solo: one running session that started AFTER its root was recorded, so the recorded root is its.
    # solo2: one running session that started long BEFORE its record was written, so the record may be
    # another launch's and the running session's own root cannot be told apart: keep every one.
    # twin: two running sessions under one name, each with a root of its own: keep both.
    fx.agents("clean/agents.json", [
        {"pid": P1, "id": "cl1", "name": "solo-canonical", "startedAt": now * 1000},
        {"pid": P2, "id": "cl2", "name": "solo2-canonical", "startedAt": (now - 86400) * 1000},
        {"pid": P3, "id": "cl3", "name": "twin-canonical", "startedAt": now * 1000},
        {"pid": P4, "id": "cl4", "name": "twin-canonical", "startedAt": now * 1000}])
    every = ["c-gone-AAAAAA", "c-gone-BBBBBB", "c-quiet-CCCCCC", "c-solo-DDDDDD", "c-solo-EEEEEE", "c-solo2-PPPPPP", "c-solo2-QQQQQQ",
             "c-twin-FFFFFF", "c-twin-GGGGGG", "c-gone-HHHHHH", "c-gone-toolong7", "c-gone-abc", "c-stranger-IIIIII", "c-gone-JJJJJJ", "c-gone-KKKKKK"]
    r = c.fc("--dry-run")
    missing = [n for n in every if not c.exists(n)]
    chk(r.rc == 0 and not missing and seq(r.out, "would remove", "c-gone-AAAAAA"), "clean --dry-run names what it would remove and removes nothing",
        "clean --dry-run (rc=%s, gone:%s): %s" % (r.rc, " " + " ".join(missing) if missing else "", r.out))
    r = c.fc()
    gone = ["c-gone-AAAAAA", "c-gone-BBBBBB", "c-quiet-CCCCCC", "c-solo-EEEEEE"]
    kept = ["c-solo-DDDDDD", "c-solo2-PPPPPP", "c-solo2-QQQQQQ", "c-twin-FFFFFF", "c-twin-GGGGGG", "c-gone-HHHHHH", "c-gone-toolong7",
            "c-gone-abc", "c-stranger-IIIIII", "c-gone-JJJJJJ", "c-gone-KKKKKK"]
    left = [n for n in gone if (c.prefix / n).exists()]
    chk(r.rc == 0 and not left, "clean removes the roots of names with no running session", "clean left roots of gone sessions (rc=%s, left:%s): %s" % (r.rc, " " + " ".join(left), r.out))
    chk(not (c.state / "quiet-canonical.tmproot").is_file(), "clean clears the record of a root it removed", "clean removed a recorded root but left its record")
    lost = [n for n in kept if not c.exists(n)]
    chk(not lost, "clean keeps every root a running session may own, and every path of another shape",
        "clean deleted roots it must keep: %s -- %s" % (" ".join(lost), r.out))
    chk((c.prefix / "c-solo-DDDDDD" / "claude-1000" / "f").is_file() and (c.prefix / "c-twin-FFFFFF" / "claude-1000" / "f").is_file(),
        "a kept root's contents are untouched", "clean emptied a live session's root")
    chk((c.dir / "target" / "f").is_file(), "clean never follows a symlink of the root's shape", "clean deleted through a symlink")
    chk((c.state / "solo-canonical.tmproot").is_file() and (c.state / "solo2-canonical.tmproot").is_file(),
        "clean leaves the records of running sessions alone", "clean removed a running session's record")


def test_clean_removes_the_recorded_context_windows_of_gone_sessions_only(fx):
    # The status line records each session's window under $XDG_STATE_HOME/claude-context-window/<id>.
    # clean removes the files of sessions that are gone (no live pid record, no listed row), keeps a
    # live session's, keeps a young file, and leaves anything that is not a plain file.
    c = Clean(fx, ["gone-canonical", "ghost-canonical"])
    xdg = c.dir / "xdg"
    wd = xdg / "claude-context-window"
    wd.mkdir(parents=True)
    for sid in ("gone-sess-1", "live-sess-1", "listed-sess-1", "young-sess-1"):
        (wd / sid).write_text("1000000\n")
    (wd / ".gone-sess-2.4242").write_text("1000000\n")                      # a leftover temp file
    for sid in ("gone-sess-1", "live-sess-1", "listed-sess-1", ".gone-sess-2.4242"):
        old_mtime(wd / sid)
    fx.live_holder(93222, "ghost-canonical", "live-sess-1")
    fx.agents("clean/agents.json", [{"pid": P1, "id": "cl1", "name": "gone-canonical", "sessionId": "listed-sess-1",
                                     "startedAt": fx.now * 1000}])
    env = {"XDG_STATE_HOME": xdg}
    r = c.fc("--dry-run", env=env)
    chk(r.rc == 0 and (wd / "gone-sess-1").exists() and seq(r.out, "would remove", "gone-sess-1"),
        "clean --dry-run names a gone session's context-window file and removes nothing",
        "dry-run (rc=%s): %s" % (r.rc, r.out))
    r = c.fc(env=env)
    left = sorted(p.name for p in wd.iterdir())
    chk(r.rc == 0 and left == ["listed-sess-1", "live-sess-1", "young-sess-1"],
        "clean removes the context-window files of gone sessions (and a leftover temp file) and keeps live, listed and young ones",
        "context-window files after clean (rc=%s): %s -- %s" % (r.rc, left, r.out))
    # the live session's process gone: its file goes too
    fx.drop_holder(93222)
    r = c.fc(env=env)
    left = sorted(p.name for p in wd.iterdir())
    chk(r.rc == 0 and left == ["listed-sess-1", "young-sess-1"],
        "with its process gone, a session's context-window file is removed", "after the holder left: %s -- %s" % (left, r.out))


def test_clean_fails_closed_and_refuses_unknown_arguments(fx):
    c = Clean(fx, ["gone-canonical"])
    c.mkroot("c-gone-LLLLLL")
    # Fail closed: a listing that cannot be read is not an empty fleet.
    r = c.fc(env={"FLEET_AGENTS_JSON_CMD": "false"})
    chk(r.rc == 2 and (c.prefix / "c-gone-LLLLLL").is_dir(), "clean refuses, removing nothing, when the sessions list cannot be read",
        "clean on an unreadable listing (rc=%s): %s" % (r.rc, r.out))
    r = c.fc("--bogus")
    chk(r.rc != 0 and (c.prefix / "c-gone-LLLLLL").is_dir(), "clean refuses an unknown argument", "clean accepted an unknown argument (rc=%s): %s" % (r.rc, r.out))


def test_clean_keeps_the_roots_of_a_seat_the_listing_omits_while_its_process_lives(fx):
    # A seat the live listing omits (its job reads `done` or `failed`) while its process still runs is
    # a running session: its roots are kept. Measured on a work machine: every running seat there was
    # listed `failed`, and clean removed all ten of their roots once they were ten minutes old.
    c = Clean(fx, ["ghost-canonical"])
    c.mkroot("c-ghost-MMMMMM")
    c.mkroot("c-ghost-NNNNNN")
    fx.live_holder(93111, "ghost-canonical", "gh000001-sess")
    r = c.fc()
    chk(r.rc == 0 and (c.prefix / "c-ghost-MMMMMM").is_dir() and (c.prefix / "c-ghost-NNNNNN").is_dir()
        and (c.prefix / "c-ghost-MMMMMM" / "claude-1000" / "f").is_file(),
        "clean keeps the roots of a seat the listing omits while its process lives", "clean removed a live, unlisted seat's roots (rc=%s): %s" % (r.rc, r.out))
    chk(seq(r.out, "c-ghost-MMMMMM", "live process"), "...and says a live process holds the name", "ghost keep reason: %s" % r.out)
    # Its process gone, the same roots are a gone session's and are removed.
    fx.drop_holder(93111)
    r = c.fc()
    chk(r.rc == 0 and not (c.prefix / "c-ghost-MMMMMM").exists() and not (c.prefix / "c-ghost-NNNNNN").exists(),
        "with no live process behind it, an unlisted seat's roots are removed", "clean kept a gone seat's roots (rc=%s): %s" % (r.rc, r.out))


def test_clean_keeps_the_roots_of_a_seat_the_fresh_snapshot_does_not_read_dead(fx):
    # A fresh snapshot adds every seat it shows live or cannot read: either may own a root, though the
    # sessions list omits it and no pid record names it.
    c = Clean(fx, ["ghost-canonical"])
    c.mkroot("c-ghost-SSSSSS")
    r = c.fc()
    chk(r.rc == 0 and not (c.prefix / "c-ghost-SSSSSS").exists(), "with the snapshot listing no seat, a gone seat's root is removed (control)",
        "control: clean kept the root (rc=%s): %s" % (r.rc, r.out))
    for state in ("unknown", "live"):
        if not c.exists("c-ghost-SSSSSS"):
            c.mkroot("c-ghost-SSSSSS")
        (fx.T / "sessions.json").write_text(json.dumps({"version": 1, "takenAt": fx.now, "seats": {"ghost-canonical": {"state": state, "why": "x"}}}))
        r = c.fc()
        chk(r.rc == 0 and (c.prefix / "c-ghost-SSSSSS").is_dir() and seq(r.out, "c-ghost-SSSSSS", "live process"),
            "clean keeps the root of a seat the snapshot reads %s" % state, "clean removed the root of a seat read %s (rc=%s): %s" % (state, r.rc, r.out))
    (fx.T / "sessions.json").write_text(json.dumps({"version": 1, "takenAt": fx.now, "seats": {"ghost-canonical": {"state": "dead", "why": "x"}}}))
    r = c.fc()
    chk(r.rc == 0 and not (c.prefix / "c-ghost-SSSSSS").exists(), "...and removes it once the snapshot reads the seat dead",
        "clean kept the root of a seat read dead (rc=%s): %s" % (r.rc, r.out))


def test_clean_refuses_where_it_cannot_see_live_processes(fx):
    # Fail closed where the live-process check cannot see: inside the Linux sandbox other sessions'
    # processes are hidden, and without the queue script or uv the check cannot run at all. Either
    # way every unlisted seat would read as gone, so clean refuses and removes nothing.
    c = Clean(fx, ["gone-canonical"])
    c.mkroot("c-gone-RRRRRR")
    (fx.proc / "1").mkdir()
    (fx.proc / "1" / "comm").write_text("bwrap\n")
    r = c.fc()
    shutil.rmtree(fx.proc / "1")
    chk(r.rc == 2 and (c.prefix / "c-gone-RRRRRR").is_dir() and "sandbox" in r.out, "clean refuses inside a sandbox, removing nothing",
        "clean in a sandbox (rc=%s): %s" % (r.rc, r.out))
    r = c.fc(env={"FLEET_CANONICALS_QUEUE": c.dir / "no-such-queue"})
    chk(r.rc == 2 and (c.prefix / "c-gone-RRRRRR").is_dir(), "clean refuses, removing nothing, when the live-process check cannot run",
        "clean without the queue script (rc=%s): %s" % (r.rc, r.out))


# ---- on-demand seats: canonicalAutostart and the autostart-default config key ----------------------------
# Not every seat should start on a bare `up`: some are always on, others case by case. A seat's
# `canonicalAutostart` (else the machine's `autostart-default`, else true) decides whether a bare `up`
# starts it, and nothing that acts on seats WITHOUT a name may start one that is off. Every case runs
# against its own fixture record.

AU_SEATS = [("opt", "auto-opt-canonical", "the optional seat", "    canonicalAutostart: false\n"),
            ("plain", "auto-plain-canonical", "the seat that sets no key", ""),
            ("crit", "auto-crit-canonical", "the critical seat", "    canonicalAutostart: true\n")]


class Auto:
    def __init__(self, fx):
        self.fx = fx
        self.dir = fx.T / "autostart"
        self.st = self.dir / "st"
        self.st.mkdir(parents=True)

        def rec(opt_extra=None, keys=True):
            return RECORD_HEAD + "".join(
                seat_yaml(k, k, n, k, "fable", (opt_extra if (k == "opt" and opt_extra is not None) else extra) if keys else "", identity=ident)
                for k, n, ident, extra in AU_SEATS)

        (self.dir / "rec.yaml").write_text(rec())
        # The same fleet with no seat setting the key: what every machine runs today.
        (self.dir / "rec-nokeys.yaml").write_text(rec(keys=False))
        (self.dir / "rec-bad.yaml").write_text(rec(opt_extra="    canonicalAutostart: maybe\n"))
        for k, n, _i, _e in AU_SEATS:
            (self.dir / k).mkdir()
            fx.pointer(self.st, n, fx.first_launch_handoff(self.st, n), fx.now)
        fx.agents("autostart/none.json", [])
        # Only the always-on pair is running: the optional seat is down.
        fx.agents("autostart/pair.json", [
            {"pid": P1, "id": "pl1", "cwd": "/x", "kind": "background", "startedAt": 1000, "sessionId": "s1", "name": "auto-plain-canonical", "status": "idle", "state": "done"},
            {"pid": P2, "id": "cr2", "cwd": "/y", "kind": "background", "startedAt": 1000, "sessionId": "s2", "name": "auto-crit-canonical", "status": "idle", "state": "done"}])
        fx.agents("autostart/all3.json", [
            {"pid": P1, "id": "op0", "cwd": "/x", "kind": "background", "startedAt": 1000, "sessionId": "s0", "name": "auto-opt-canonical", "status": "idle", "state": "done"}])

    def run(self, rec, js, *args, env=None):
        e = {"FLEET_ROOT": self.dir, "FLEET_RECORD": self.dir / rec, "FLEET_STATE": self.st, "FLEET_AGENTS_JSON_CMD": self.fx.cat(self.dir / js)}
        e.update(env or {})
        return self.fx.run(*args, env=e)


@pytest.fixture
def au(fx):
    return Auto(fx)


def starts(out, name):
    return re.search(r"^would start +%s( |$)" % re.escape(name), str(out), re.M) is not None


def verdict(out, name, rest):
    return re.search(r"^%s +%s" % (re.escape(name), rest), str(out), re.M) is not None


def test_autostart_a_bare_up_skips_a_seat_set_false(au):
    out = au.run("rec.yaml", "none.json", "up", "--dry-run").out
    chk(not starts(out, "auto-opt-canonical"), "a: bare up skips a seat with canonicalAutostart: false",
        "a: bare up --dry-run would start a seat with canonicalAutostart: false: %s" % out)
    chk(starts(out, "auto-plain-canonical") and starts(out, "auto-crit-canonical"), "a: bare up still starts the seat with no key and the one set true",
        "a: bare up lost an autostart seat: %s" % out)


def test_autostart_default_comes_from_the_env_or_the_config_and_a_seats_key_wins(au):
    out = au.run("rec.yaml", "none.json", "up", "--dry-run", env={"FLEET_AUTOSTART_DEFAULT": "false"}).out
    chk(not starts(out, "auto-plain-canonical"), "b: autostart-default = false skips a seat that sets no key",
        "b: autostart-default false did not skip a seat with no key: %s" % out)
    chk(starts(out, "auto-crit-canonical"), "b: a seat set true still starts under autostart-default = false", "b: canonicalAutostart: true lost to the default: %s" % out)
    chk(not starts(out, "auto-opt-canonical"), "b: the false seat stays off under default false", "b: the false seat started under default false: %s" % out)
    # The default can come from the config file, read like the other keys.
    cfg = au.dir / "config"
    cfg.write_text("autostart-default = false\n")
    out = au.run("rec.yaml", "none.json", "up", "--dry-run", env={"FLEET_CANONICALS_CONFIG": cfg}).out
    chk(not starts(out, "auto-plain-canonical") and starts(out, "auto-crit-canonical"), "b: autostart-default is read from the config file",
        "b: config file key ignored: %s" % out)
    # A seat's own key wins over a default of true as well.
    cfg.write_text("autostart-default = true\n")
    out = au.run("rec.yaml", "none.json", "up", "--dry-run", env={"FLEET_CANONICALS_CONFIG": cfg}).out
    chk(not starts(out, "auto-opt-canonical") and starts(out, "auto-plain-canonical"), "b: a seat's false beats a default of true",
        "b: seat key lost to default true: %s" % out)


def test_autostart_naming_a_seat_starts_it_wherever_the_default_points(au):
    out = au.run("rec.yaml", "none.json", "up", "--dry-run", "auto-opt-canonical").out
    chk(starts(out, "auto-opt-canonical"), "c: up --dry-run <name> starts an optional seat", "c: naming an optional seat did not start it: %s" % out)
    chk(not starts(out, "auto-plain-canonical"), "c: naming one seat starts only that seat", "c: a named up started another seat: %s" % out)
    out = au.run("rec.yaml", "none.json", "up", "--dry-run", "auto-plain-canonical", env={"FLEET_AUTOSTART_DEFAULT": "false"}).out
    chk(starts(out, "auto-plain-canonical"), "c: a named seat starts even where the default is false", "c: named seat refused by the default: %s" % out)


def test_autostart_up_all_starts_every_declared_seat(au):
    out = au.run("rec.yaml", "none.json", "up", "--all", "--dry-run", env={"FLEET_AUTOSTART_DEFAULT": "false"}).out
    chk(starts(out, "auto-opt-canonical") and starts(out, "auto-plain-canonical") and starts(out, "auto-crit-canonical"),
        "d: up --all --dry-run starts every declared seat", "d: up --all missed a seat: %s" % out)
    r = au.run("rec.yaml", "none.json", "up", "--all", "auto-opt-canonical", "--dry-run")
    chk(r.rc != 0, "d: up --all with names is refused", "d: up --all plus a name was accepted: %s" % r.out)


def test_autostart_status_reads_a_down_optional_seat_as_off_not_missing(au):
    r = au.run("rec.yaml", "pair.json", "status")
    chk(verdict(r.out, "auto-opt-canonical", r"off \(on demand\)"), "e: a down optional seat reads 'off (on demand)'", "e: optional seat verdict: %s" % r.out)
    chk("MISSING" not in r.out and r.rc == 0, "e: an off seat is not missing: status exits 0", "e: an off seat counted as unhealthy (rc=%s): %s" % (r.rc, r.out))
    r = au.run("rec.yaml", "none.json", "status")
    chk(verdict(r.out, "auto-crit-canonical", "MISSING") and verdict(r.out, "auto-plain-canonical", "MISSING") and r.rc == 1,
        "e: a down autostart seat is still MISSING, and status exits 1", "e: autostart seat verdict (rc=%s): %s" % (r.rc, r.out))
    out = au.run("rec.yaml", "all3.json", "status").out
    chk(verdict(out, "auto-opt-canonical", "OK "), "e: a live optional seat still reads OK", "e: live optional seat: %s" % out)
    out = au.run("rec.yaml", "pair.json", "status", env={"FLEET_AUTOSTART_DEFAULT": "false"}).out
    chk(verdict(out, "auto-opt-canonical", r"off \(on demand\)"), "e: the default applies to status too (no key, default false)", "e: status ignored the default: %s" % out)


def test_autostart_with_no_config_and_no_key_every_seat_starts(au):
    # today's behavior: no config and no key means every seat autostarts.
    out = au.run("rec-nokeys.yaml", "none.json", "up", "--dry-run").out
    chk(starts(out, "auto-opt-canonical") and starts(out, "auto-plain-canonical") and starts(out, "auto-crit-canonical"),
        "g: with no config and no key, bare up starts every seat", "g: default is not today's behavior: %s" % out)
    out = au.run("rec-nokeys.yaml", "none.json", "status").out
    chk("off (on demand)" not in out, "g: with no config and no key, nothing reads off", "g: status shows an off seat: %s" % out)
    # A value other than true or false fails toward starting, and says so.
    out = au.run("rec-nokeys.yaml", "none.json", "up", "--dry-run", env={"FLEET_AUTOSTART_DEFAULT": "maybe"}).out
    chk(starts(out, "auto-opt-canonical") and starts(out, "auto-plain-canonical") and seq(out, "autostart-default", "maybe", "not true or false"),
        "g: a bad autostart-default is reported and treated as true", "g: bad default: %s" % out)
    out = au.run("rec-bad.yaml", "none.json", "up", "--dry-run").out
    chk(starts(out, "auto-opt-canonical") and seq(out, "canonicalAutostart", "maybe", "not true or false"),
        "g: a bad canonicalAutostart is reported and treated as true", "g: bad seat key: %s" % out)


# ---- up runs the handoff freshness gate ---------------------------------------------------------------
# `up` used to check only that the pointer's file exists, so a seat that died unparked, or whose last
# park predates its last session, launched on a stale document while `refresh` of the same seat
# refused. The gate is fed the FULL listing, so a stopped row still supplies the session to compare.

class UpGate:
    def __init__(self, fx, g):
        self.fx, self.g = fx, g
        self.dir = fx.T / "ua"
        (self.dir / "transcripts" / "proj").mkdir(parents=True)
        self.start = fx.now - 3600
        self.live = fx.agents("ua/live.json", [])
        self.all = fx.agents("ua/all.json", [{"pid": None, "id": "ddd4", "name": "zeta-canonical", "sessionId": "sz", "state": "done",
                                              "startedAt": self.start * 1000}])
        self.stale = g.staged(self.start - 7200)     # the park is stamped two hours before the session it would hand over from
        self.good = g.staged(self.start + 600)

    def transcript(self, doc, calls):
        """A transcript for session sz: it begins at its start and has <calls> tool calls after <doc>."""
        lines = [{"type": "user", "isSidechain": False, "timestamp": iso(self.start, ".250Z")}]
        for i in range(1, calls + 1):
            lines.append({"type": "assistant", "isSidechain": False, "timestamp": iso(doc + 60 + i, ".250Z"),
                          "message": {"id": "ua%d" % i, "content": [{"type": "tool_use", "id": "uat%d" % i}]}})
        (self.dir / "transcripts" / "proj" / "sz.jsonl").write_text("".join(json.dumps(l) + "\n" for l in lines))

    def fc(self, *args, env=None):
        e = {"FLEET_STATE": self.g.gs2, "FLEET_HANDOFFS_DIR": self.g.gh2, "FLEET_TRANSCRIPT_DIR": self.dir / "transcripts",
             "FLEET_AGENTS_JSON_CMD": self.fx.cat(self.live), "FLEET_AGENTS_JSON_ALL_CMD": self.fx.cat(self.all)}
        e.update(env or {})
        return self.fx.run(*args, env=e)

    def fresh(self, doc):
        self.g.gfresh(doc, self.fx.now - 60)
        self.g.gdoc(doc)

    def live_row(self):
        self.live = self.fx.agents("ua/live.json", [{"pid": P4, "id": "ddd4", "name": "zeta-canonical", "sessionId": "sz", "startedAt": self.start * 1000}])


@pytest.fixture
def ua(fx, gate):
    return UpGate(fx, gate)


def test_up_refuses_a_dead_seat_whose_park_predates_its_last_session(fx, ua):
    ua.fresh(ua.stale)
    ua.transcript(ua.start - 7200, 3)
    r = ua.fc("up", "zeta-canonical", "--dry-run")
    chk(r.rc != 0 and seq(r.out, "REFUSED", "zeta-canonical", "BEFORE the session started") and "would start" not in r.out,
        "up refuses a dead seat whose last session started after its park's stamp", "up passed a stale park (rc=%s): %s" % (r.rc, r.out))
    # controls: a correctly parked seat starts; --force on the stale case proceeds, loudly
    ua.fresh(ua.good)
    ua.transcript(ua.start + 600, 3)
    r = ua.fc("up", "zeta-canonical", "--dry-run")
    chk(r.rc == 0 and seq(r.out, "would start", "zeta-canonical") and "REFUSED" not in r.out,
        "up starts a dead seat whose park follows its last session (control)", "up refused a correctly parked seat (rc=%s): %s" % (r.rc, r.out))
    ua.fresh(ua.stale)
    r = ua.fc("up", "zeta-canonical", "--force", "x", "--dry-run")
    chk(r.rc == 0 and "FORCED" in r.out and seq(r.out, "would start", "zeta-canonical"), "up --force proceeds on the stale case, saying FORCED",
        "up --force (rc=%s): %s" % (r.rc, r.out))
    r = ua.fc("up", "zeta-canonical", "--stub", "x", "--dry-run")
    chk(r.rc == 0 and "would write a stub handoff" in r.out and seq(r.out, "would start", "zeta-canonical"),
        "up --stub --dry-run passes the stale pointer and would proceed (writes nothing)", "up --stub (rc=%s): %s" % (r.rc, r.out))
    r = ua.fc("up", "zeta-canonical", "--force", "x", "--stub", "y", "--dry-run")
    chk(r.rc != 0 and "opposites" in r.out, "up refuses --force with --stub", "up --force --stub (rc=%s): %s" % (r.rc, r.out))
    r = ua.fc("up", "zeta-canonical", "--bogus", "--dry-run")
    chk(r.rc != 0 and "unknown option '--bogus'" in r.out, "up still refuses an unknown option", "up --bogus (rc=%s): %s" % (r.rc, r.out))


def _placements(fx, ua, *stamped):
    """zeta's one file in the handoffs directory, one placement commit for each (committed_at, stamped_at)."""
    f = ua.g.gh2 / "zeta-canonical.md"
    for n, (at, stamp) in enumerate(stamped):
        f.write_text("park %d\n" % n)
        fx.hcommit(ua.g.gh2, f.name, at)
        fx.hmessage(ua.g.gh2, "docs(handoffs): place from staging\n\nplaced: %s\n" % ua.g.staged(stamp).name, at)
    return f


def test_up_dates_a_seats_one_file_by_its_latest_placement_not_its_first(fx, ua):
    ua.fresh(ua.g.gh2 / "zeta-canonical.md")
    f = _placements(fx, ua, (ua.start - 7200, ua.start - 7200), (ua.start + 700, ua.start + 600))
    ua.g.set_ptr(fx.now - 60, state=ua.g.gs2, target=f)
    ua.transcript(ua.start + 600, 3)
    r = ua.fc("up", "zeta-canonical", "--dry-run")
    chk(r.rc == 0 and seq(r.out, "would start", "zeta-canonical") and "REFUSED" not in r.out,
        "a replaced file is dated by the park it holds", "rc=%s: %s" % (r.rc, r.out))


@pytest.mark.parametrize("how", ["committed by hand", "never committed"])
def test_up_dates_a_replaced_file_that_no_placement_commit_describes(fx, ua, how):
    ua.fresh(ua.g.gh2 / "zeta-canonical.md")
    f = ua.g.gh2 / "zeta-canonical.md"
    if how == "committed by hand":
        _placements(fx, ua, (ua.start - 7200, ua.start - 7200))
    f.write_text("the park of this sitting\n")
    if how == "committed by hand":
        fx.hcommit(ua.g.gh2, f.name, ua.start + 700)
    else:
        del fx.env["FLEET_HANDOFFS_REPO"]     # the file is in no repository
        ua.g.staged(ua.start + 600).write_text("the park of this sitting\n")
    ua.g.set_ptr(fx.now - 60, state=ua.g.gs2, target=f)
    ua.transcript(ua.start + 600, 3)
    r = ua.fc("up", "zeta-canonical", "--dry-run")
    chk(r.rc == 0 and seq(r.out, "would start", "zeta-canonical") and "REFUSED" not in r.out,
        "a replaced file %s is dated by what it holds" % how, "rc=%s: %s" % (r.rc, r.out))


def test_up_sees_a_newer_park_that_was_placed_as_the_seats_one_file(fx, ua):
    ua.fresh(ua.good)
    _placements(fx, ua, (ua.start + 1000, ua.start + 900))
    ua.transcript(ua.start + 900, 3)
    r = ua.fc("up", "zeta-canonical", "--dry-run")
    chk(r.rc != 0 and "a NEWER handoff exists" in r.out, "the placed newer park refuses the older pointer",
        "rc=%s: %s" % (r.rc, r.out))


@pytest.mark.parametrize("plant", ["fifo", "link"])
def test_status_neither_waits_on_nor_follows_a_planted_follows_record(fx, plant):
    rec = fx.state / "gamma-canonical.follows"
    if plant == "fifo":
        os.mkfifo(rec)
    else:
        (fx.T / "victim").write_text("**What follows this park: (2) stop, back at 06:00.**\n")
        os.symlink(fx.T / "victim", rec)
    r = fx.run("status", env=rost(fx))
    line = next((l for l in r.out.splitlines() if l.startswith("gamma-canonical")), "")
    chk("MISSING" in line and "[follows:" not in line, "status reads nothing from a planted %s" % plant, r.out)


def test_up_with_several_seats_refuses_the_stale_one_and_starts_the_other(fx, ua):
    ua.fresh(ua.stale)
    ua.transcript(ua.start + 600, 3)
    # theta never ran: no row, no transcript, and the first-launch handoff init writes.
    theta = fx.first_launch_handoff(ua.g.gs2, "theta-canonical")
    fx.pointer(ua.g.gs2, "theta-canonical", theta, fx.now - 60)
    r = ua.fc("up", "zeta-canonical", "theta-canonical", "--dry-run")
    chk(r.rc != 0 and seq(r.out, "REFUSED", "zeta-canonical", "BEFORE the session started") and seq(r.out, "would start", "theta-canonical")
        and not any(l.startswith("would start zeta") for l in r.out.split("\n")),
        "up with two seats: the stale one is refused, the other would start, the status is nonzero", "up with two seats (rc=%s): %s" % (r.rc, r.out))


def test_refresh_runs_the_gate_once_and_up_does_not_undo_it(fx, ua):
    # refresh must not be gated twice, nor undone by up: a refresh --force of a stopped, stale seat runs up once
    ua.transcript(ua.start + 600, 3)
    ua.fresh(ua.stale)
    r = ua.fc("refresh", "zeta-canonical", "--force", "x", env={"FLEET_CLAUDE_CMD": "false"})
    chk("FORCED" in r.out and "REFUSED" not in r.out and "BEFORE the session started" not in r.out,
        "refresh --force of a stale stopped seat is not undone by up's gate", "refresh --force was refused or gated twice (rc=%s): %s" % (r.rc, r.out))
    n = sum(1 for l in r.out.split("\n") if "FORCED" in l)
    chk(n == 1, "refresh runs the gate once, not once more through up", "gate ran %s times through refresh: %s" % (n, r.out))
    # refresh --stub of the same seat likewise (the stub is not standard-named; up must not gate it again)
    ua.fresh(ua.stale)
    r = ua.fc("refresh", "zeta-canonical", "--stub", "x", env={"FLEET_CLAUDE_CMD": "false"})
    chk("stub written" in r.out and "REFUSED" not in r.out, "refresh --stub of a stale stopped seat is not refused by up's gate",
        "refresh --stub refused through up (rc=%s): %s" % (r.rc, r.out))


@pytest.mark.parametrize("dv", ["refresh", "up"])
def test_a_dry_run_stub_writes_nothing(fx, ua, dv):
    # A rehearsal changes nothing: --stub under --dry-run writes no file and leaves the pointer where
    # it was, for refresh and for up alike, and says it would write one.
    ua.fresh(ua.good)
    ua.transcript(ua.start + 600, 3)
    before = ua.fc("handoff", "zeta-canonical").out
    r = ua.fc(dv, "zeta-canonical", "--dry-run", "--stub", "x")
    after = ua.fc("handoff", "zeta-canonical").out
    chk(r.rc == 0 and before == after and before != "" and not (ua.g.gs2 / "stub-handoffs").exists()
        and "would write a stub handoff" in r.out and "stub written" not in r.out and str(ua.g.gs2 / "stub-handoffs") in r.out,
        "%s --dry-run --stub writes no stub, leaves the pointer alone and names the directory it would write to" % dv,
        "%s --dry-run --stub changed state or did not say so (rc=%s, ptr %s -> %s): %s" % (dv, r.rc, before, after, r.out))


def test_down_dry_run_stub_writes_nothing_and_names_its_directory(fx, ua):
    ua.fresh(ua.good)
    ua.transcript(ua.start + 600, 3)
    ua.live_row()
    before = ua.fc("handoff", "zeta-canonical").out
    r = ua.fc("down", "zeta-canonical", "--dry-run", "--stub", "x")
    after = ua.fc("handoff", "zeta-canonical").out
    d = ua.g.gs2 / "stub-handoffs"
    chk(r.rc == 0 and before == after and before != "" and not d.exists() and "would write a stub handoff" in r.out and str(d) in r.out,
        "down --dry-run --stub writes nothing, leaves the pointer alone and names the stub directory",
        "down --dry-run --stub (rc=%s, ptr %s -> %s, dir exists %s): %s" % (r.rc, before, after, d.exists(), r.out))


def test_the_work_since_park_check_fails_closed(fx, ua):
    # A listed seat whose transcript cannot be read cannot be shown not to have worked past its park,
    # so the gate refuses (it used to print "skipped" and pass), naming the hatches.
    ua.fresh(ua.good)
    ua.live_row()
    r = ua.fc("down", "zeta-canonical", "--dry-run")
    chk(r.rc != 0 and "no readable transcript" in r.out and "--force" in r.out and "--stub" in r.out and "handoff zeta-canonical --set" in r.out,
        "down refuses a listed seat whose transcript cannot be read (work-since-park fails closed)", "unreadable transcript passed the work check (rc=%s): %s" % (r.rc, r.out))
    r = ua.fc("down", "zeta-canonical", "--force", "x", "--dry-run")
    chk(r.rc == 0 and "FORCED" in r.out, "--force lifts the unreadable-transcript refusal", "--force unreadable transcript (rc=%s): %s" % (r.rc, r.out))
    ua.transcript(ua.start + 600, 40)
    r = ua.fc("down", "zeta-canonical", "--dry-run")
    chk(r.rc == 0 and "no readable transcript" not in r.out, "a transcript with 40 calls after the document passes (control)",
        "a readable transcript was refused (rc=%s): %s" % (r.rc, r.out))


def test_force_does_not_lift_the_no_pointer_refusal_and_the_equal_second_boundary(fx, ua):
    g = ua.g
    g.gs2.mkdir(parents=True)
    r = ua.fc("refresh", "zeta-canonical", "--dry-run", "--force", "x")
    chk(r.rc != 0 and "no handoff is recorded" in r.out and "FORCED" not in r.out, "refresh --force with no pointer is refused",
        "--force passed with no pointer (rc=%s): %s" % (r.rc, r.out))
    r = ua.fc("refresh", "zeta-canonical", "--dry-run", "--stub", "x")
    chk(r.rc == 0 and "would write a stub handoff" in r.out and not (g.gs2 / "stub-handoffs").exists(),
        "--stub stays the hatch for no pointer (dry run: writes nothing)", "--stub with no pointer (rc=%s): %s" % (r.rc, r.out))
    # a pointer recorded in the very second the session started predates its work: refused, as in the queue
    ua.live_row()
    g.gfresh("-", ua.start)
    r = ua.fc("refresh", "zeta-canonical", "--dry-run")
    chk(r.rc != 0 and "PREDATES" in r.out, "a pointer recorded at exactly the session's start second is refused",
        "equal-second pointer passed (rc=%s): %s" % (r.rc, r.out))
    g.gfresh("-", ua.start + 1)
    r = ua.fc("refresh", "zeta-canonical", "--dry-run")
    chk("PREDATES" not in r.out, "a pointer one second after the start is not refused as predating (control)",
        "pointer one second after start refused as PREDATES (rc=%s): %s" % (r.rc, r.out))


# ---- the gate when the seat's listing row is gone ----------------------------------------------------------
# `down`, `down --all` and `refresh` close a session with `claude rm`, which deletes its row, so the next
# `up` finds no row for the seat. The gate used to read "no row" as "a seat that never ran" and skip both
# the predates comparison and the work-since-park count, launching on a stale park unchecked. It now
# recovers the seat's LAST session from the transcripts filed under its launch directory, and a seat with
# neither a row nor a transcript passes only on the first-launch handoff `init` writes.

class NoRow:
    """zeta with no listing row anywhere, and transcripts filed where its launch directory says."""

    def __init__(self, fx, ua):
        self.fx, self.ua = fx, ua
        ua.all = fx.agents("ua/norow.json", [])
        self.tdir = ua.dir / "transcripts"
        self.key = re.sub(r"[^A-Za-z0-9]", "-", str(fx.T / "zeta"))
        (self.tdir / self.key).mkdir(parents=True, exist_ok=True)

    def session(self, sid, start, doc=None, calls=0, name="zeta-canonical", renamed_to=None, last=None):
        """A transcript for session <sid> naming the seat (the compact spelling a real transcript has),
        beginning at <start>, with <calls> main-thread tool calls after <doc>. A fork copies its source's
        `agent-name` entry and then records its own new name: <renamed_to> appends that entry, and <last>
        a final user entry at that epoch (when the fork was last active). Returns its path."""
        def dump(o):
            return json.dumps(o, separators=(",", ":")) + "\n"
        lines = [dump({"type": "agent-name", "agentName": name, "sessionId": sid}),
                 dump({"type": "user", "isSidechain": False, "timestamp": iso(start, ".250Z")})]
        for i in range(1, calls + 1):
            lines.append(dump({"type": "assistant", "isSidechain": False, "timestamp": iso(doc + 60 + i, ".250Z"),
                               "message": {"id": "%s-m%d" % (sid, i), "content": [{"type": "tool_use", "id": "%s-t%d" % (sid, i)}]}}))
        if renamed_to:
            lines.append(dump({"type": "agent-name", "agentName": renamed_to, "sessionId": sid}))
        if last:
            lines.append(dump({"type": "user", "isSidechain": False, "timestamp": iso(last, ".250Z")}))
        f = self.tdir / self.key / (sid + ".jsonl")
        f.write_text("".join(lines))
        return f


@pytest.fixture
def nr(fx, ua):
    return NoRow(fx, ua)


def test_the_gate_runs_without_a_row_and_refuses_a_park_older_than_the_last_session(fx, ua, nr):
    # (a) The pointer was recorded before the seat's last session began, and the row that would say so is gone.
    ua.g.gfresh(ua.stale, ua.start - 100)
    ua.g.gdoc(ua.stale)
    nr.session("sz", ua.start)
    r = ua.fc("up", "zeta-canonical", "--dry-run")
    chk(r.rc != 0 and seq(r.out, "REFUSED", "zeta-canonical", "PREDATES") and "would start" not in r.out and "from the transcript" in r.out,
        "up with no listing row compares the park against the last session found in the seat's transcripts",
        "up launched on a park older than the seat's last session (rc=%s): %s" % (r.rc, r.out))


def test_the_work_since_park_count_runs_without_a_row(fx, ua, nr):
    # (b) A session that began before its park and kept working after it: counted from its transcript.
    doc = ua.start + 600
    ua.fresh(ua.g.staged(doc))
    nr.session("sz", ua.start, doc, calls=41)
    r = ua.fc("up", "zeta-canonical", "--dry-run")
    chk(r.rc != 0 and "kept working" in r.out and "41" in r.out and "would start" not in r.out,
        "up with no listing row counts the tool calls the last session made after its park",
        "up launched on a park the last session worked past (rc=%s): %s" % (r.rc, r.out))


def test_a_seat_with_no_row_and_no_transcript_is_refused_unless_it_never_ran(fx, ua, nr):
    # (c) Nothing shows the seat never ran: fail closed, naming the places looked and the hatches.
    ua.fresh(ua.good)
    r = ua.fc("up", "zeta-canonical", "--dry-run")
    chk(r.rc != 0 and "would start" not in r.out and "no row" in r.out and "--force" in r.out and "--stub" in r.out
        and "transcript" in r.out and nr.key in r.out,
        "up with no row and no transcript refuses, naming what was looked for, where, and both hatches",
        "up passed a seat with no row and no transcript (rc=%s): %s" % (r.rc, r.out))
    r = ua.fc("up", "zeta-canonical", "--force", "x", "--dry-run")
    chk(r.rc == 0 and "FORCED" in r.out and "would start" in r.out, "--force lifts that refusal (control)", "--force (rc=%s): %s" % (r.rc, r.out))
    r = ua.fc("up", "zeta-canonical", "--stub", "x", "--dry-run")
    chk(r.rc == 0 and "would write a stub handoff" in r.out and "would start" in r.out, "--stub lifts that refusal (control)", "--stub (rc=%s): %s" % (r.rc, r.out))


def test_a_seat_with_no_row_passes_on_a_fresh_park_with_little_work_after_it(fx, ua, nr):
    # (d) Control: the last session began before the park and did little after it.
    doc = ua.start + 600
    ua.fresh(ua.g.staged(doc))
    nr.session("sz", ua.start, doc, calls=3)
    r = ua.fc("up", "zeta-canonical", "--dry-run")
    chk(r.rc == 0 and seq(r.out, "would start", "zeta-canonical") and "REFUSED" not in r.out and "listing has no row" in r.out,
        "up with no row passes a fresh park, and says the session start came from the transcript",
        "up refused a fresh park (rc=%s): %s" % (r.rc, r.out))


def test_a_first_launch_handoff_passes_for_a_seat_that_never_ran(fx, ua, nr):
    # (e) Control: `init` wrote the pointer's target; no row, no transcript. theta is the seat whose
    # declaration is complete enough for init (see the init case above).
    ua.g.gs2.mkdir(parents=True)
    r = ua.fc("init", "theta-canonical")
    chk(r.rc == 0 and "first-launch" in r.out, "init writes the first-launch handoff", "init (rc=%s): %s" % (r.rc, r.out))
    r = ua.fc("up", "theta-canonical", "--dry-run")
    chk(r.rc == 0 and seq(r.out, "would start", "theta-canonical") and "REFUSED" not in r.out,
        "up with no row and no transcript passes on the first-launch handoff init wrote",
        "up refused a never-run seat (rc=%s): %s" % (r.rc, r.out))
    # The same file name somewhere else is not init's file: a copy outside the stub directory is refused.
    other = fx.T / "elsewhere"
    other.mkdir()
    copy = other / Path(ua.fc("handoff", "theta-canonical").out).name
    copy.write_text("x\n")
    fx.pointer(ua.g.gs2, "theta-canonical", copy, fx.now)
    r = ua.fc("up", "theta-canonical", "--dry-run")
    chk(r.rc != 0 and "would start" not in r.out, "a first-launch-shaped file outside the stub directory does not pass",
        "up passed a look-alike (rc=%s): %s" % (r.rc, r.out))


# ---- `handoff --check`: the gate, read-only, runnable from any seat -----------------------------------------
# A seat said its handoff was ready and the refresh then run was refused (2026-12-05 09:40, 123 tool calls
# past the document's stamp): nothing let a seat run the gate a refresh runs without running the refresh,
# and a sandboxed `refresh --dry-run` stops at "not in the sessions list here" before it reaches the gate.
# `handoff --check` runs the same gate, writes nothing, and needs no listing row: from a sandbox, where the
# listing omits other seats, the seat's last session comes from its transcripts, as for `up`.

def tree_bytes(*dirs):
    """Every file under DIRS with its bytes: what a read-only verb must leave exactly as it found it."""
    got = {}
    for d in dirs:
        for p in sorted(Path(d).rglob("*")):
            if p.is_file():
                got[str(p)] = p.read_bytes()
    return got


def test_handoff_check_passes_a_fresh_park_and_writes_nothing(fx, ua, nr):
    doc = ua.start + 600
    ua.fresh(ua.g.staged(doc))
    nr.session("sz", ua.start, doc, calls=3)
    before = tree_bytes(ua.g.gs2, ua.g.gh2, ua.dir)
    r = ua.fc("handoff", "--check", "zeta-canonical")
    chk(r.rc == 0 and seq(r.out, "READY", "zeta-canonical") and "NOT READY" not in r.out and "listing has no row" in r.out,
        "handoff --check passes a fresh park with no listing row, reading the seat's transcripts",
        "handoff --check refused a fresh park (rc=%s): %s" % (r.rc, r.out))
    chk(tree_bytes(ua.g.gs2, ua.g.gh2, ua.dir) == before and not (ua.g.gs2 / "stub-handoffs").exists(),
        "handoff --check writes nothing on a pass", "handoff --check changed the state or handoff trees")


def test_handoff_check_refuses_a_park_the_session_worked_past(fx, ua, nr):
    doc = ua.start + 600
    ua.fresh(ua.g.staged(doc))
    nr.session("sz", ua.start, doc, calls=41)
    before = tree_bytes(ua.g.gs2, ua.g.gh2, ua.dir)
    r = ua.fc("handoff", "--check", "zeta-canonical")
    chk(r.rc != 0 and "kept working" in r.out and "41" in r.out and seq(r.out, "NOT READY", "zeta-canonical"),
        "handoff --check refuses a park with 41 main-thread tool calls after its stamp, as refresh does",
        "handoff --check passed a park worked past (rc=%s): %s" % (r.rc, r.out))
    chk("refresh zeta-canonical --force" in r.out and "handoff --check zeta-canonical --force" not in r.out
        and "handoff zeta-canonical --set" in r.out,
        "handoff --check's refusal names the hatches of the verbs it stands in for, not hatches it lacks",
        "handoff --check named a hatch it does not have: %s" % r.out)
    chk(tree_bytes(ua.g.gs2, ua.g.gh2, ua.dir) == before and not (ua.g.gs2 / "stub-handoffs").exists(),
        "handoff --check writes nothing on a refusal", "handoff --check changed the state or handoff trees")
    # control, the boundary: 40 after the stamp passes
    nr.session("sz", ua.start, doc, calls=40)
    r = ua.fc("handoff", "--check", "zeta-canonical")
    chk(r.rc == 0 and "NOT READY" not in r.out, "handoff --check passes exactly 40 tool calls after the stamp",
        "handoff --check refused 40 calls (rc=%s): %s" % (r.rc, r.out))


def test_handoff_check_refuses_a_park_older_than_the_last_session(fx, ua, nr):
    ua.g.gfresh(ua.stale, ua.start - 100)
    ua.g.gdoc(ua.stale)
    nr.session("sz", ua.start)
    r = ua.fc("handoff", "--check", "zeta-canonical")
    chk(r.rc != 0 and "PREDATES" in r.out and "NOT READY" in r.out,
        "handoff --check refuses a pointer recorded before the seat's last session began",
        "handoff --check passed a stale park (rc=%s): %s" % (r.rc, r.out))


def test_handoff_check_reads_a_listed_session_too(fx, ua):
    # The seat is listed (a check run outside a sandbox): its row's session is the one counted.
    ua.live_row()
    doc = ua.start + 600
    ua.fresh(ua.g.staged(doc))
    ua.transcript(doc, 41)
    r = ua.fc("handoff", "--check", "zeta-canonical")
    chk(r.rc != 0 and "kept working" in r.out and "NOT READY" in r.out,
        "handoff --check refuses a listed seat that worked past its park",
        "handoff --check passed a listed seat 41 calls past its park (rc=%s): %s" % (r.rc, r.out))
    ua.transcript(doc, 3)
    r = ua.fc("handoff", "--check", "zeta-canonical")
    chk(r.rc == 0 and "NOT READY" not in r.out, "handoff --check passes a listed seat with a fresh park",
        "handoff --check refused a listed seat's fresh park (rc=%s): %s" % (r.rc, r.out))


def test_handoff_check_refuses_a_missing_pointer_and_its_misuse(fx, ua, nr):
    ua.g.gs2.mkdir(parents=True, exist_ok=True)
    nr.session("sz", ua.start)
    r = ua.fc("handoff", "--check", "zeta-canonical")
    chk(r.rc != 0 and "no handoff is recorded" in r.out and "NOT READY" in r.out,
        "handoff --check refuses a seat with no recorded handoff", "no pointer passed (rc=%s): %s" % (r.rc, r.out))
    doc = ua.g.staged(ua.start + 600)
    ua.fresh(doc)
    Path(doc).unlink()
    r = ua.fc("handoff", "--check", "zeta-canonical")
    chk(r.rc != 0 and "missing file" in r.out and "NOT READY" in r.out,
        "handoff --check refuses a pointer whose file is gone", "a dangling pointer passed (rc=%s): %s" % (r.rc, r.out))
    r = ua.fc("handoff", "--check", "zeta-canonical", "--set", str(doc))
    chk(r.rc != 0 and "--check" in r.out and "--set" in r.out, "handoff --check with --set is refused (a check records nothing)",
        "--check --set was accepted (rc=%s): %s" % (r.rc, r.out))
    r = ua.fc("handoff", "--check")
    chk(r.rc != 0 and "need a canonical name" in r.out, "handoff --check with no name is refused",
        "--check with no name (rc=%s): %s" % (r.rc, r.out))


def test_the_gate_compares_against_the_seats_newest_session_not_the_first_match(fx, ua, nr):
    # (f) Two sessions name the seat. The park lies between their starts, so against the older session it
    # would pass and against the newer it predates. The older one sorts first by name and is newer by file
    # time, so choosing by name, by file time or by first match all pick it.
    ua.g.gfresh(ua.g.staged(fx.now - 5000), fx.now - 5000)
    ua.g.gdoc(ua.g.staged(fx.now - 5000))
    old = nr.session("aa-old", fx.now - 7200)
    new = nr.session("zz-new", fx.now - 3600)
    os.utime(new, (fx.now - 9000, fx.now - 9000))
    os.utime(old, (fx.now, fx.now))
    r = ua.fc("up", "zeta-canonical", "--dry-run")
    chk(r.rc != 0 and "PREDATES" in r.out and "would start" not in r.out,
        "the gate compares against the session that started last, not the first or the most recently written transcript",
        "up compared against the older session (rc=%s): %s" % (r.rc, r.out))
    # Control: with only the older session on file, the same pointer passes.
    new.unlink()
    r = ua.fc("up", "zeta-canonical", "--dry-run")
    chk(r.rc == 0 and "would start" in r.out, "the same pointer passes against the older session alone (control)",
        "up refused against the older session (rc=%s): %s" % (r.rc, r.out))


# ---- one unparseable transcript line does not decide the gate ---------------------------------------
# A session cut off mid-write leaves a truncated last line. The count skips that line and counts the rest,
# as the queue's tool_calls_after does; it must neither pass a seat that worked past its park (with no row,
# the gate used to fall to "skipped" and pass) nor refuse one that did not (with a row, it used to refuse
# the whole transcript as unreadable).

TRUNCATED = '{"type":"assistant","timesta'


def test_one_bad_line_does_not_pass_a_seat_with_no_row_that_worked_past_its_park(fx, ua, nr):
    doc = ua.start + 600
    ua.fresh(ua.g.staged(doc))
    f = nr.session("sz", ua.start, doc, calls=41)
    with open(f, "a") as h:
        h.write(TRUNCATED)
    r = ua.fc("up", "zeta-canonical", "--dry-run")
    chk(r.rc != 0 and "kept working" in r.out and "41" in r.out and "would start" not in r.out,
        "with no row, a truncated transcript line is skipped and the 41 calls after the park still refuse",
        "up passed a park the session worked past, its transcript ending in a bad line (rc=%s): %s" % (r.rc, r.out))
    # Control: 40 calls and the same bad line pass, so the line is skipped rather than refused.
    f = nr.session("sz", ua.start, doc, calls=40)
    with open(f, "a") as h:
        h.write(TRUNCATED)
    r = ua.fc("up", "zeta-canonical", "--dry-run")
    chk(r.rc == 0 and "would start" in r.out, "with no row, 40 calls and a bad line pass (the boundary; control)",
        "up refused 40 calls and a bad line (rc=%s): %s" % (r.rc, r.out))


def test_one_bad_line_does_not_make_a_listed_session_uncountable(fx, gate):
    w = Wsp(fx, gate)
    w.build(40, 0, 0)
    with open(w.dir / "proj" / "swp.jsonl", "a") as h:
        h.write(TRUNCATED)
    w.fresh()
    r = w.fc("refresh", "zeta-canonical", "--dry-run")
    chk(r.rc == 0 and "would refresh" in r.out and "cannot be counted" not in r.out,
        "a listed session whose transcript ends in a bad line is counted, not refused as unreadable",
        "refresh refused a countable transcript with one bad line (rc=%s): %s" % (r.rc, r.out))
    w.build(41, 0, 0)
    with open(w.dir / "proj" / "swp.jsonl", "a") as h:
        h.write(TRUNCATED)
    w.fresh()
    r = w.fc("refresh", "zeta-canonical", "--dry-run")
    chk(r.rc != 0 and "kept working" in r.out and "41" in r.out,
        "a listed session with 41 calls after the park and a bad line is refused as having kept working",
        "41 calls and a bad line (rc=%s): %s" % (r.rc, r.out))


def test_a_bad_first_line_does_not_hide_the_seats_newest_session(fx, ua, nr):
    # The park lies between the two sessions' starts, so it predates the newer one. A bad FIRST line in the
    # newer transcript used to make its start unreadable, so it was skipped and the older one compared.
    ua.g.gfresh(ua.g.staged(fx.now - 5000), fx.now - 5000)
    ua.g.gdoc(ua.g.staged(fx.now - 5000))
    nr.session("aa-old", fx.now - 7200)
    new = nr.session("zz-new", fx.now - 3600)
    new.write_text(TRUNCATED + "\n" + new.read_text())
    r = ua.fc("up", "zeta-canonical", "--dry-run")
    chk(r.rc != 0 and "PREDATES" in r.out and "would start" not in r.out,
        "a bad first line does not hide the newest session: the park is compared against it and refused",
        "up compared against the older session (rc=%s): %s" % (r.rc, r.out))


# ---- the gate compares against the seat's most recently active session ----------------------------------------
# Every listing row for the name and every transcript naming it are candidates, and the one whose transcript was
# written to last is the session the park must describe. A row left by an older session that stopped without
# close_one (idle-stopped, crashed, rebooted) must not hide a later one; a fork, which copies its source's history
# with the original timestamps and so ties it on its first entry, must not be decided by file order.

def leftover_row(fx, ua, nr, sid="sold", age=86400):
    """An older session's transcript, and its `done` row still in the full listing."""
    nr.session(sid, fx.now - age)
    ua.all = fx.agents("ua/leftover.json", [{"pid": None, "id": "old1", "name": "zeta-canonical", "sessionId": sid,
                                             "state": "done", "startedAt": (fx.now - age) * 1000}])


def test_a_leftover_older_row_does_not_hide_the_seats_last_session(fx, ua, nr):
    doc = ua.start + 600
    ua.fresh(ua.g.staged(doc))
    nr.session("snew", ua.start, doc, calls=60)
    leftover_row(fx, ua, nr)
    r = ua.fc("up", "zeta-canonical", "--dry-run")
    chk(r.rc != 0 and "kept working" in r.out and "60" in r.out and "snew" in r.out and "would start" not in r.out,
        "a leftover row from an older session does not hide the later session that worked past its park",
        "up compared against the leftover row's older session (rc=%s): %s" % (r.rc, r.out))
    # Control: the same state with no work after the park passes, so the refusal is the later session's work.
    nr.session("snew", ua.start, doc, calls=0)
    r = ua.fc("up", "zeta-canonical", "--dry-run")
    chk(r.rc == 0 and "would start" in r.out, "the same leftover row with a later session that did not keep working passes (control)",
        "up refused a later session with no work after its park (rc=%s): %s" % (r.rc, r.out))


def test_a_leftover_older_row_does_not_pass_the_older_sessions_park(fx, ua, nr):
    # The pointer names a park written in the OLDER session's sitting; the later session never parked.
    old_start = fx.now - 86400
    doc = old_start + 600
    ua.fresh(ua.g.staged(doc))
    nr.session("snew", ua.start)
    leftover_row(fx, ua, nr)
    r = ua.fc("up", "zeta-canonical", "--dry-run")
    chk(r.rc != 0 and "would start" not in r.out and ("PREDATES" in r.out or "BEFORE the session started" in r.out),
        "an older session's park is refused against the later session a leftover row would have hidden",
        "up handed the successor the older session's park (rc=%s): %s" % (r.rc, r.out))


@pytest.mark.parametrize("names", [("aa-orig", "zz-fork"), ("zz-orig", "aa-fork")])
def test_a_fork_tied_with_its_source_is_decided_by_activity_not_file_order(fx, ua, nr, names):
    orig, fork = names
    doc = ua.start + 600
    ua.fresh(ua.g.staged(doc))
    nr.session(orig, ua.start, doc, calls=0)
    nr.session(fork, ua.start, doc, calls=60)
    r = ua.fc("up", "zeta-canonical", "--dry-run")
    chk(r.rc != 0 and "kept working" in r.out and fork in r.out and "would start" not in r.out,
        "of a fork and its source, which share a first entry, the one active last is compared (%s beside %s)" % (fork, orig),
        "up compared against the fork's idle source (rc=%s): %s" % (r.rc, r.out))
    # Control: when neither did work after the park, the pair passes.
    nr.session(fork, ua.start, doc, calls=0)
    r = ua.fc("up", "zeta-canonical", "--dry-run")
    chk(r.rc == 0 and "would start" in r.out, "a fork and its source with no work after the park pass (control)",
        "up refused an idle fork pair (rc=%s): %s" % (r.rc, r.out))


def test_an_identified_session_whose_transcript_cannot_be_counted_is_refused(fx, ua, nr):
    # The fail-closed branch for a session found from its transcripts. Real session ids are UUIDs; an id with a
    # glob character is the one way a single run can find and date a transcript that the count, which looks the
    # session up by id, then cannot open. A plain id is the control.
    doc = ua.start + 600
    ua.fresh(ua.g.staged(doc))
    f = nr.session("s[1]", ua.start, doc, calls=3)
    r = ua.fc("up", "zeta-canonical", "--dry-run")
    chk(r.rc != 0 and "cannot be counted" in r.out and "would start" not in r.out,
        "a session found from its transcripts whose work cannot be counted is refused, not skipped",
        "up passed an identified session it could not count (rc=%s): %s" % (r.rc, r.out))
    f.unlink()
    nr.session("s1", ua.start, doc, calls=3)
    r = ua.fc("up", "zeta-canonical", "--dry-run")
    chk(r.rc == 0 and "would start" in r.out, "the same session under a plain id is counted and passes (control)",
        "up refused a countable session (rc=%s): %s" % (r.rc, r.out))


# ---- a fork renamed away from the seat does not stand in for the seat's session --------------------------------
# A fork copies its source's history, `agent-name` entries included, and then records its own new name. Matching
# the seat's name anywhere in a file counts the renamed fork as the seat's session; only a transcript whose LAST
# `agent-name` entry names the seat is the seat's.

@pytest.mark.parametrize("with_row", [False, True])
def test_a_renamed_fork_active_last_does_not_stand_in_for_the_seat(fx, ua, nr, with_row):
    doc = ua.start + 600
    ua.fresh(ua.g.staged(doc))
    nr.session("sseat", ua.start, doc, calls=60)
    nr.session("sfork", ua.start, doc, renamed_to="scratch-fork", last=doc + 5000)
    if with_row:
        ua.all = fx.agents("ua/seatrow.json", [{"pid": None, "id": "old1", "name": "zeta-canonical", "sessionId": "sseat",
                                                "state": "done", "startedAt": ua.start * 1000}])
    r = ua.fc("up", "zeta-canonical", "--dry-run")
    chk(r.rc != 0 and "kept working" in r.out and "60" in r.out and "would start" not in r.out,
        "a fork renamed away from the seat, active after it, is not judged in the seat's place (row present: %s)" % with_row,
        "up judged the renamed fork (rc=%s): %s" % (r.rc, r.out))
    # Control: the seat's own session with no work past the park passes beside the same renamed fork.
    nr.session("sseat", ua.start, doc, calls=0)
    r = ua.fc("up", "zeta-canonical", "--dry-run")
    chk(r.rc == 0 and "would start" in r.out, "the same renamed fork beside a seat session with no work past its park passes (control)",
        "up refused (rc=%s): %s" % (r.rc, r.out))


def test_a_fork_renamed_back_to_the_seat_still_counts(fx, ua, nr):
    # Control for the last-name rule: the LAST entry decides, so a session whose final name is the seat's counts.
    doc = ua.start + 600
    ua.fresh(ua.g.staged(doc))
    nr.session("sseat", ua.start, doc, calls=0)
    f = nr.session("sback", ua.start, doc, calls=60, renamed_to="scratch-fork")
    f.write_text(f.read_text() + json.dumps({"type": "agent-name", "agentName": "zeta-canonical", "sessionId": "sback"}, separators=(",", ":")) + "\n")
    r = ua.fc("up", "zeta-canonical", "--dry-run")
    chk(r.rc != 0 and "kept working" in r.out and "sback" in r.out,
        "a session whose last name is the seat's counts even after another name", "up ignored it (rc=%s): %s" % (r.rc, r.out))


def test_init_first_launch_check_is_not_fooled_by_a_renamed_fork(fx, gate):
    # init refuses a seat that has run. A transcript that only a fork renamed away from the seat left is not the seat's.
    itd = fx.T / "init-transcripts-fork"
    itd.mkdir()
    key = itd / re.sub(r"[^A-Za-z0-9]", "-", str(fx.T / "theta"))
    key.mkdir()

    def initfc():
        return gate.zfc("init", "--dry-run", "theta-canonical", listing=gate.empty, env={"FLEET_TRANSCRIPT_DIR": itd})
    copied = '{"type":"agent-name","agentName":"theta-canonical","sessionId":"s1"}\n'
    (key / "s1.jsonl").write_text(copied + '{"type":"agent-name","agentName":"scratch-fork","sessionId":"s1"}\n')
    r = initfc()
    chk(r.rc == 0 and "would init" in r.out, "init does not read a renamed fork's transcript as the seat having run",
        "init refused on a renamed fork (rc=%s): %s" % (r.rc, r.out))
    (key / "s1.jsonl").write_text(copied)
    r = initfc()
    chk(r.rc != 0 and "has a session transcript" in r.out, "init still refuses a transcript whose last name is the seat's (control)",
        "init passed a seat that has run (rc=%s): %s" % (r.rc, r.out))


# ---- a park stamped after its pointer was recorded is refused ---------------------------------------------------
# `stage` records the pointer right after it stamps, so a genuine park's stamp minute is never after the pointer's
# set-at. A later stamp (a mistyped stamp, a hand-named file) would put the document's date past the session's
# work, so the newer-handoff and work-since-park checks would see nothing.

def test_a_park_stamped_after_its_pointer_was_recorded_is_refused(fx, ua, nr):
    doc = ua.start + 600
    nr.session("sz", ua.start, doc, calls=0)
    ua.fresh(ua.g.staged(fx.now + 3600))
    r = ua.fc("up", "zeta-canonical", "--dry-run")
    chk(r.rc != 0 and "STAMPED AFTER" in r.out and "would start" not in r.out and "--force" in r.out,
        "a park whose stamp is later than the pointer's set-at is refused", "up passed a future stamp (rc=%s): %s" % (r.rc, r.out))
    # Controls: a stamp in the set-at minute, and one before it, pass.
    for stamp in (fx.now - 60, doc):
        ua.fresh(ua.g.staged(stamp))
        r = ua.fc("up", "zeta-canonical", "--dry-run")
        chk(r.rc == 0 and "would start" in r.out, "a stamp at or before the set-at minute passes (control)",
            "up refused stamp %s (rc=%s): %s" % (stamp, r.rc, r.out))


# ---- up and resume from a sandbox refuse a seat a fresh snapshot lacks -----------------------------------------

def in_sandbox_snapshot(fx, seats, taken=None):
    """Make this case's process tree read as the Linux sandbox, and write the snapshot's seats."""
    (fx.proc / "1").mkdir(exist_ok=True)
    (fx.proc / "1" / "comm").write_text("bwrap\n")
    (fx.T / "sessions.json").write_text(json.dumps({"version": 1, "takenAt": taken or fx.now, "seats": seats}) + "\n")


@pytest.mark.parametrize("verb", ["up", "resume"])
def test_from_a_sandbox_a_seat_the_snapshot_lacks_is_refused(fx, ua, verb):
    ua.fresh(ua.good)
    ua.transcript(ua.start + 600, 3)
    ua.live = fx.agents("ua/live.json", [])
    in_sandbox_snapshot(fx, {})
    r = ua.fc(verb, "zeta-canonical", "--dry-run")
    chk(r.rc != 0 and "snapshot lacks" in r.out and "fleet-canonicals request %s zeta-canonical" % verb in r.out
        and "would start" not in r.out and "would wake" not in r.out and "would fork" not in r.out,
        "%s from a sandbox refuses a seat the fresh snapshot does not list, pointing at the request queue" % verb,
        "%s acted on the blind reading (rc=%s): %s" % (verb, r.rc, r.out))
    # Controls: the same seat listed dead goes on; out of the sandbox the absent seat is read directly.
    in_sandbox_snapshot(fx, {"zeta-canonical": {"state": "dead", "why": "no session"}})
    r = ua.fc(verb, "zeta-canonical", "--dry-run")
    chk("snapshot lacks" not in r.out and "REFUSED" not in r.out, "%s proceeds for a seat the snapshot lists dead (control)" % verb,
        "%s refused a dead seat (rc=%s): %s" % (verb, r.rc, r.out))
    shutil.rmtree(fx.proc / "1")
    (fx.T / "sessions.json").write_text(json.dumps({"version": 1, "takenAt": fx.now, "seats": {}}) + "\n")
    r = ua.fc(verb, "zeta-canonical", "--dry-run")
    chk("snapshot lacks" not in r.out and "REFUSED" not in r.out, "%s outside a sandbox reads the absent seat directly, as before (control)" % verb,
        "%s refused outside a sandbox (rc=%s): %s" % (verb, r.rc, r.out))


# ---- an unreadable pid record newer than the snapshot -----------------------------------------------------------

@pytest.mark.parametrize("snap_state", ["dead", None])
def test_an_unreadable_pid_record_newer_than_the_snapshot_reads_unknown(fx, snap_state):
    taken = fx.now - 100
    seats = {"zeta-canonical": {"state": snap_state, "why": "no session"}} if snap_state else {}
    (fx.T / "sessions.json").write_text(json.dumps({"version": 1, "takenAt": taken, "seats": seats}) + "\n")
    rec = fx.pids / "4999888.json"
    rec.write_text('{"pid": 4999888, "name": "zeta-can')     # caught mid-write
    line = lambda: [l for l in fx.run("status").out.split("\n") if l.startswith("zeta-canonical")][0]
    got = line()
    chk("UNKNOWN" in got and "MISSING" not in got, "status reads UNKNOWN, not MISSING, when a half-written pid record is newer than the snapshot",
        "status line: %s" % got)
    r = fx.run("up", "zeta-canonical", "--dry-run")
    if snap_state:
        chk("REFUSED" in r.out and "would start" not in r.out and "unreadable pid record" in r.out,
            "up refuses on that record too", "up (rc=%s): %s" % (r.rc, r.out))
    # Control: the same file older than the snapshot changes nothing.
    t = taken - 1000
    os.utime(rec, (t, t))
    got = line()
    chk("UNKNOWN" not in got and "MISSING" in got, "a garbage pid record older than the snapshot is still skipped (control)", "status line: %s" % got)


# ---- the scan for a record newer than the snapshot reads every record, not the first -------------------------

def test_the_newer_record_scan_reads_every_pid_record(fx):
    """A record naming the seat that started after the snapshot, and an unparseable one written after it,
    are found past an earlier record that is neither: the scan stops at nothing but a match."""
    taken = fx.now - 100
    (fx.T / "sessions.json").write_text(json.dumps(
        {"version": 1, "takenAt": taken, "seats": {"zeta-canonical": {"state": "dead", "why": "no session"}}}) + "\n")
    line = lambda: [l for l in fx.run("status").out.split("\n") if l.startswith("zeta-canonical")][0]
    # The first record by name belongs to another seat and is older than the snapshot.
    (fx.pids / "4999001.json").write_text(json.dumps({"pid": 4999001, "name": "other-canonical", "startedAt": (taken - 50) * 1000}))
    chk("MISSING" in line(), "no record names the seat: it is absent (control)", "status line: %s" % line())
    (fx.pids / "4999002.json").write_text(json.dumps({"pid": 4999002, "name": "zeta-canonical", "startedAt": (taken + 10) * 1000}))
    got = line()
    chk("STARTING" in got and "pid 4999002" in got, "a record naming the seat, newer than the snapshot, is found after an earlier record that does not",
        "status line: %s" % got)
    os.remove(fx.pids / "4999002.json")
    (fx.pids / "4999003.json").write_text('{"pid": 4999003, "name": "zeta-can')
    got = line()
    chk("UNKNOWN" in got and "4999003.json" in got, "an unparseable record newer than the snapshot is found after an earlier record that parses",
        "status line: %s" % got)


# ============================================================================== deferred fixes
# Six defects the shell-to-Python port kept for parity (the port changed no behavior), fixed afterwards.
# Each case below was seen failing on the code before its fix.

PROBE_PY = """
import importlib.machinery, importlib.util, sys, json, os
loader = importlib.machinery.SourceFileLoader("fleet_canonicals_entry", sys.argv[1])
mod = importlib.util.module_from_spec(importlib.util.spec_from_loader(loader.name, loader))
loader.exec_module(mod)
exec(sys.argv[2])
"""


def probe(fx, code, env=None):
    """Run CODE with the tool loaded as `mod`, in the case's environment; returns its stdout. The code
    prints with `emit(...)` (JSON on one line)."""
    e = dict(fx.env)
    for k, v in (env or {}).items():
        if v is None:
            e.pop(k, None)
        else:
            e[k] = str(v)
    # The probe runs under `python -c`, so the tool cannot find the queue beside its own path.
    e.setdefault("FLEET_CANONICALS_QUEUE", str(TOOL.parent / "executable_fleet-canonicals-queue"))
    prelude = "def emit(v):\n    print(json.dumps(v))\n"
    p = subprocess.run([sys.executable, "-c", PROBE_PY, str(TOOL), prelude + code], stdin=subprocess.DEVNULL,
                       stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True, env=e, timeout=60)
    assert p.returncode == 0, "probe failed: %s" % p.stdout
    return json.loads(p.stdout.strip().splitlines()[-1])


# ---- a fleet-decl that fails is named as failing, not as an undeclared seat ---------------------------------

def decl_stub_path(fx, exit_code):
    """A `fleet-decl` ahead of the real one on PATH: names a seat and a machine, and fails every
    `--canonical` read with EXIT_CODE (a timeout is 124, a missing tool 127)."""
    d = fx.T / "declbin"
    d.mkdir(exist_ok=True)
    stub = d / "fleet-decl"
    stub.write_text('#!/bin/sh\ncase "$1" in\n  --canonicals) echo alpha-canonical ;;\n'
                    "  --canonical-list) echo %s ;;\n  --values) printf 'alpha\\talpha-canonical\\n' ;;\n"
                    "  --check) exit 0 ;;\n  --canonical) exit %d ;;\n  *) exit 1 ;;\nesac\n" % (HOST, exit_code))
    stub.chmod(0o755)
    return str(d) + os.pathsep + fx.env["PATH"]


FAILING_DECL_VERBS = {
    # verb -> (arguments, what it must not say instead)
    "up": (("up", "--dry-run", "alpha-canonical"), "not a canonical declared"),
    "list": (("list",), "no canonicalIdentity declared"),
    "refresh": (("refresh", "alpha-canonical"), "not a canonical declared"),
    "init": (("init", "alpha-canonical"), "not fully declared"),
}


@pytest.mark.parametrize("verb", sorted(FAILING_DECL_VERBS))
@pytest.mark.parametrize("code", [124, 127])
def test_a_fleet_decl_failure_is_named_as_the_tool_failing(fx, code, verb):
    args, instead = FAILING_DECL_VERBS[verb]
    r = fx.run(*args, env={"PATH": decl_stub_path(fx, code)})
    want = "fleet-decl failed (exit %d)" % code
    chk(want in r.out and instead not in r.out,
        "%s names a failing fleet-decl, not %r" % (verb, instead), "%s (exit %d, rc %s): %s" % (verb, code, r.rc, r.out))


def test_a_fleet_decl_exit_one_is_still_an_undeclared_canonical(fx):
    # The control: the status fleet-decl does give for "not declared" keeps its meaning.
    path = decl_stub_path(fx, 1)
    r = fx.run("up", "--dry-run", "alpha-canonical", env={"PATH": path})
    chk(r.rc != 0 and "not a canonical declared for this machine" in r.out and "fleet-decl failed" not in r.out,
        "a fleet-decl exit 1 is still an undeclared canonical", "up: %s" % r.out)


# ---- a listed pid below 2 is never signaled ---------------------------------------------------------------------

KILL_PROBE = """
sent = []
mod.os.kill = lambda pid, sig: sent.append([pid, sig])
res = {"zero": mod.signal_pid("0", 15), "one": mod.signal_pid("1", 9), "probe0": mod.signal_pid("0", 0),
       "probe1": mod.signal_pid("1", 0), "two": mod.signal_pid("2", 0)}
res["sent"] = sent
emit(res)
"""

CLOSE_PROBE = """
sent = []
mod.os.kill = lambda pid, sig: sent.append([pid, sig])
mod.time.sleep = lambda n: None
import io, contextlib
buf = io.StringIO()
with contextlib.redirect_stdout(buf):
    mod.close_one("x-canonical", "%s", "", 0)
emit({"sent": sent, "said": buf.getvalue()})
"""


def test_a_pid_below_two_is_never_signaled(fx):
    # os.kill is replaced by a recorder in the probe: nothing real is signaled, which is the point.
    res = probe(fx, KILL_PROBE)
    chk(res["sent"] == [[2, 0]], "only pid 2 reaches os.kill", "os.kill was called with %s" % res["sent"])
    chk(res["zero"] is False and res["one"] is False and res["probe0"] is False and res["probe1"] is False,
        "signal_pid refuses 0 and 1, whatever the signal", "got %s" % res)
    chk(res["two"] is True, "a pid of 2 or more is signaled as before", "got %s" % res)


@pytest.mark.parametrize("pid", ["0", "1"])
def test_closing_a_row_that_lists_a_pid_below_two_says_it_sent_nothing(fx, pid):
    res = probe(fx, CLOSE_PROBE % pid)
    chk(res["sent"] == [], "closing a row with pid %s signals nothing" % pid, "os.kill was called with %s" % res["sent"])
    chk("not signaling pid %s" % pid in res["said"] and "no signal was sent" in res["said"],
        "the message says why nothing was signaled", res["said"])


# ---- rows without a pid: the process behind a listed session is read from the pid records ----------------------
# Claude Code 2.1.330 and later list rows of cwd, id, kind, name, sessionId, startedAt and state: no `pid`.
# Every case here lists rows in that shape and leaves the process in a pid record (live_holder), which the
# tool matches by the row's sessionId.

def real_row(ident, name, sid, started, state="running"):
    return {"id": ident, "name": name, "sessionId": sid, "startedAt": started, "cwd": "/x", "kind": "background", "state": state}


def test_dedupe_stops_the_process_of_a_row_that_lists_no_pid(fx):
    with fx.sleeper(2) as (old, new):
        fx.live_holder(old.pid, "beta-canonical", "sess-old")
        fx.live_holder(new.pid, "beta-canonical", "sess-new")
        rows = [real_row("old1", "beta-canonical", "sess-old", 1000), real_row("new1", "beta-canonical", "sess-new", 9000)]
        env = dict(rost(fx), FLEET_AGENTS_JSON_CMD=fx.cat(fx.agents("rp-dd.json", rows)))
        r = fx.run("dedupe", "beta-canonical", env=env)
        chk(not alive(old.pid) and alive(new.pid), "dedupe stops the older duplicate's process, found by its session id, and only that one",
            "dedupe (rc=%s): %s" % (r.rc, r.out))
        chk("pid %d (id old1)" % old.pid in r.out, "dedupe names the process it stops", r.out)


def test_a_pid_record_whose_pid_now_belongs_to_another_process_is_not_signaled(fx):
    # The record was written for a process that ended; its pid is now a different, live process (its start
    # time differs from the record's procStart). A row's process is the one the record was written for.
    with fx.sleeper(2) as (other, new):
        fx.live_holder(other.pid, "beta-canonical", "sess-old", start="777")
        (fx.proc / str(other.pid) / "stat").write_text("%d (sleep) S 1 1 1 0 -1 0 0 0 0 0 0 0 0 0 20 0 1 0 888 1 1\n" % other.pid)
        fx.live_holder(new.pid, "beta-canonical", "sess-new")
        rows = [real_row("old1", "beta-canonical", "sess-old", 1000), real_row("new1", "beta-canonical", "sess-new", 9000)]
        env = dict(rost(fx), FLEET_AGENTS_JSON_CMD=fx.cat(fx.agents("rp-reuse.json", rows)))
        r = fx.run("dedupe", "beta-canonical", env=env)
        chk(alive(other.pid) and alive(new.pid), "dedupe does not signal a pid that a different process now holds", "dedupe (rc=%s): %s" % (r.rc, r.out))
        chk("pid none (id old1)" in r.out, "dedupe deletes only the row when no live process is its session's", r.out)


# close_one reads the process's start time right before each signal. A pid cannot be made to change hands on
# demand, so these cases rewrite the start time the fixture's /proc gives a real `sleep` the case started.
# os.kill is a recorder that forwards nothing but the `kill -0` probe.
IDENTITY_PROBE = """
import io, contextlib
pid, proc, when = %d, %r, %r
stat = os.path.join(proc, str(pid), "stat")
def holds(start):
    open(stat, "w").write("%%d (sleep) S 1 1 1 0 -1 0 0 0 0 0 0 0 0 0 20 0 1 0 %%s 1 1\\n" %% (pid, start))
sent, real = [], os.kill
def kill(p, sig):
    if sig == 0:
        return real(p, sig)
    sent.append(int(sig))
    if when == "after-term":
        holds("888")
    elif when == "unreadable-after-term":
        os.remove(stat)
mod.os.kill = kill
mod.time.sleep = lambda n: None
if when == "unreadable":
    os.remove(stat)
row = {"id": "a1", "sessionId": "sess-a"}
found = mod.row_pid(row)
if when == "before-term":
    holds("888")
buf = io.StringIO()
with contextlib.redirect_stdout(buf):
    closed = mod.close_one("x-canonical", found or str(pid), "", 0)
emit({"found": found, "sent": sent, "said": buf.getvalue(), "closed": closed})
"""


def identity_case(fx, when):
    with fx.sleeper() as (proc,):
        fx.live_holder(proc.pid, "beta-canonical", "sess-a")
        return probe(fx, IDENTITY_PROBE % (proc.pid, str(fx.proc), when))


def test_a_pid_that_changed_hands_since_it_was_looked_up_gets_no_signal(fx):
    res = identity_case(fx, "before-term")
    chk(res["sent"] == [], "a pid another process now holds is not signaled", str(res))
    chk(res["closed"] is True and "now belongs to another process" in res["said"],
        "the session reads as ended, and the output says why nothing was sent", str(res))


def test_a_pid_that_changed_hands_after_term_gets_no_kill(fx):
    res = identity_case(fx, "after-term")
    chk(res["sent"] == [signal.SIGTERM], "TERM only: the pid's new holder gets no KILL", str(res))
    chk(res["closed"] is True and "sending KILL" not in res["said"], "the session reads as ended", str(res))


@pytest.mark.parametrize("when", ["unreadable", "unreadable-after-term"])
def test_a_process_whose_start_time_cannot_be_read_gets_term_and_no_kill(fx, when):
    res = identity_case(fx, when)
    chk(res["sent"] == [signal.SIGTERM], "TERM as before, and no KILL to a process not shown to be that one", str(res))
    chk("not sending KILL" in res["said"] and res["closed"] is False, "the output says so, and it is not closed", str(res))


def test_a_process_that_outlives_term_and_is_still_itself_gets_kill(fx):
    res = identity_case(fx, "never")
    chk(res["sent"] == [signal.SIGTERM, signal.SIGKILL], "TERM, then KILL", str(res))
    chk("did not exit on TERM after 5s; sending KILL" in res["said"], "the line is unchanged", res["said"])


def test_a_start_time_is_read_through_ps_where_there_is_no_proc(fx):
    res = probe(fx, "emit([mod.proc_start(str(os.getpid())), mod.proc_start(str(os.getpid()))])",
                env={"FLEET_PROC_ROOT": fx.T / "no-proc"})
    chk(res[0] != "" and res[0] == res[1], "ps gives one start time for one process", str(res))


# Where the record's procStart cannot be checked (no /proc, as on macOS), a process that started well after
# the record says its session did is a stranger. The no-proc root makes `ps` answer, on Linux too.
STRANGER_PROBE = """
pid = %d
row = {"id": "a1", "sessionId": "sess-a"}
emit({"by_record": mod.row_pid(row), "by_row": mod.row_pid({"pid": pid, "id": "a1"}),
      "holder": mod.live_holder_ids("beta-canonical"), "seen": str(pid) in mod.SEEN_STARTS})
"""


def stranger_case(fx, started_ms):
    with fx.sleeper() as (proc,):
        (fx.pids / ("%s.json" % proc.pid)).write_text(json.dumps(
            {"pid": proc.pid, "sessionId": "sess-a", "kind": "bg", "name": "beta-canonical", "startedAt": started_ms}))
        return proc.pid, probe(fx, STRANGER_PROBE % proc.pid, env={"FLEET_PROC_ROOT": fx.T / "no-proc"})


def test_a_process_that_started_after_its_record_is_not_the_session(fx):
    pid, res = stranger_case(fx, 1000)
    chk(res == {"by_record": "", "by_row": "", "holder": "", "seen": False},
        "a stale record's reused pid is no session's process, by any of the three lookups", str(res))


def test_a_process_older_than_its_record_is_the_session(fx):
    pid, res = stranger_case(fx, int(time.time() * 1000) + 1000)
    chk(res["by_record"] == str(pid) and res["by_row"] == str(pid) and res["holder"].split()[0] == str(pid),
        "a process that was running when the record was written is taken as its session's", str(res))


# A start time seen when the pid was looked up, from a row that carries the pid and from the unlisted
# holder's record: each must be remembered, or a later change reads as the process meant.
REMEMBER_PROBE = """
import io, contextlib
pid, proc, how = %d, %r, %r
def holds(start):
    open(os.path.join(proc, str(pid), "stat"), "w").write(
        "%%d (sleep) S 1 1 1 0 -1 0 0 0 0 0 0 0 0 0 20 0 1 0 %%s 1 1\\n" %% (pid, start))
sent, real = [], os.kill
mod.os.kill = lambda p, s: real(p, s) if s == 0 else sent.append(int(s))
mod.time.sleep = lambda n: None
if how == "row":
    mod.row_pid({"pid": pid, "id": "a1"})
else:
    mod.live_holder_ids("beta-canonical")
holds("888")
with contextlib.redirect_stdout(io.StringIO()):
    mod.close_one("x-canonical", str(pid), "", 0)
emit(sent)
"""


@pytest.mark.parametrize("how", ["row", "holder"])
def test_the_start_time_is_remembered_from_each_lookup(fx, how):
    with fx.sleeper() as (proc,):
        fx.live_holder(proc.pid, "beta-canonical", "sess-a")
        sent = probe(fx, REMEMBER_PROBE % (proc.pid, str(fx.proc), how))
        chk(sent == [], "a pid that changed hands since that lookup gets no signal", str(sent))


def test_down_keeps_the_temp_root_and_fails_when_the_process_is_not_shown_to_have_ended(fx):
    e2e = fx.T / "deaf-e2e"
    state, prefix = e2e / "state", e2e / "tmproots"
    for d in (state, prefix):
        d.mkdir(parents=True)
    (e2e / "handoff.md").write_text("orientation\n")
    fx.hcommit(e2e, "handoff.md")
    fx.pointer(state, "stop-canonical", e2e / "handoff.md", fx.now)
    # Deaf to TERM, and with no entry in the fixture's /proc, so its start time cannot be read.
    proc = subprocess.Popen(["sh", "-c", 'trap "" TERM; echo ready; exec sleep 300'], stdout=subprocess.PIPE, text=True)
    try:
        assert proc.stdout.readline().strip() == "ready"
        removed = e2e / "removed"
        rm = e2e / "claude.sh"
        rm.write_text('#!/bin/sh\n[ "$1" = rm ] && : > "%s"\nexit 0\n' % removed)
        rm.chmod(0o755)
        agents = e2e / "agents.sh"
        agents.write_text("#!/bin/sh\nif [ ! -e '%s' ]; then\n"
                          "  printf '[{\"pid\":%d,\"id\":\"stopid1\",\"name\":\"stop-canonical\",\"sessionId\":\"stop-sess\",\"startedAt\":1}]'\n"
                          "else\n  printf '[]'\nfi\n" % (removed, proc.pid))
        agents.chmod(0o755)
        root = prefix / "c-stop-aB3xYz"
        root.mkdir()
        (state / "stop-canonical.tmproot").write_text("%s\n" % root)
        fx.ftd_from(fx.agents("deaf-row.json", [{"sessionId": "stop-sess", "startedAt": 1}]))
        r = fx.run("down", "stop-canonical", env={"FLEET_STATE": state, "FLEET_TMPROOT_PREFIX": prefix,
                                                  "FLEET_CLAUDE_CMD": rm, "FLEET_AGENTS_JSON_CMD": agents})
        chk(proc.poll() is None and not removed.exists(), "TERM only, and the row of a process still there is kept", r.out)
        chk(root.is_dir() and "still running" in r.out, "the live process keeps its temp root", r.out)
        chk(r.rc == 1 and "1 session(s) found and not stopped" in r.out, "down does not exit 0", "rc=%s: %s" % (r.rc, r.out))
    finally:
        proc.kill()
        proc.wait()
        proc.stdout.close()


def test_down_stops_the_process_of_a_row_that_lists_no_pid(fx):
    with fx.sleeper() as (proc,):
        fx.live_holder(proc.pid, "beta-canonical", "sess-b")
        agents = fx.T / "rp-agents.sh"
        agents.write_text("#!/bin/sh\nif kill -0 %d 2>/dev/null; then\n"
                          "  printf '[{\"id\":\"bbb2\",\"name\":\"beta-canonical\",\"sessionId\":\"sess-b\",\"startedAt\":1}]'\n"
                          "else\n  printf '[]'\nfi\n" % proc.pid)
        agents.chmod(0o755)
        r = fx.run("down", "--all", env=dict(rost(fx), FLEET_AGENTS_JSON_CMD=agents))
        chk(not alive(proc.pid), "down stops the process of a listed row that carries no pid", "down (rc=%s): %s" % (r.rc, r.out))
        chk("pid %d (id bbb2)" % proc.pid in r.out, "down names the process it stops", r.out)


def test_down_gates_a_listed_row_whose_process_it_cannot_read(fx, gate):
    # A row with no pid and no readable pid record is still the name's holder: the handoff gate runs on it.
    # (It was skipped whenever the row named no pid, which is every row Claude Code now lists.)
    rows = [real_row("aaa1", "alpha-canonical", "s1", fx.now * 1000)]
    env = dict(rost(fx), FLEET_STATE=gate.gstate, FLEET_AGENTS_JSON_CMD=fx.cat(fx.agents("rp-gate.json", rows)))
    r = fx.run("down", "alpha-canonical", "--dry-run", env=env)
    chk(r.rc != 0 and "no handoff is recorded" in r.out, "down gates a listed row whose process it cannot read",
        "down skipped the gate for a row with no pid (rc=%s): %s" % (r.rc, r.out))


def test_down_names_its_own_session_by_the_pid_record_of_an_ancestor(fx):
    # This process is an ancestor of the tool; its pid record carries the session id of the listed row.
    fx.live_holder(os.getpid(), "self-canonical", "sx")
    p = fx.agents("rp-self.json", [real_row("self", "self-canonical", "sx", 1)])
    r = fx.run("down", "self-canonical", "--dry-run", env={"FLEET_AGENTS_JSON_CMD": fx.cat(p)})
    chk("is this session" in r.out and "would stop" not in r.out, "down finds its own session through an ancestor's pid record",
        "no self-protection for a row with no pid (rc=%s): %s" % (r.rc, r.out))


def test_down_names_its_own_session_by_id_when_its_process_cannot_be_seen(fx):
    # A sandbox hides the process, so no pid record reads live; CLAUDE_SESSION_ID still names the row.
    p = fx.agents("rp-self-id.json", [real_row("self", "self-canonical", "sx", 1)])
    r = fx.run("down", "self-canonical", "--dry-run", env={"FLEET_AGENTS_JSON_CMD": fx.cat(p), "CLAUDE_SESSION_ID": "sx"})
    chk("is this session" in r.out and "would stop" not in r.out, "down leaves its own row alone when it knows only the session id",
        "down would close its own session (rc=%s): %s" % (r.rc, r.out))


@pytest.mark.parametrize("verb", ["down", "dedupe"])
def test_a_seat_names_its_own_session_by_the_variable_claude_code_exports(fx, verb):
    # Claude Code exports CLAUDE_CODE_SESSION_ID into a session's shell (read inside a seat on 2.1.337,
    # 2026-12-04); CLAUDE_SESSION_ID is not set there. Inside a sandbox the pid records cannot be
    # matched to a process, so this variable is the only way a seat recognizes its own row.
    if verb == "down":      # the fixture of the CLAUDE_SESSION_ID case above, which passes the gate
        rows, name, env = [real_row("self", "self-canonical", "sx", 1)], "self-canonical", {}
    else:                   # dedupe needs a rostered name and a second row to keep
        rows = [real_row("self", "beta-canonical", "sx", 1), real_row("new1", "beta-canonical", "s-new", 9000)]
        name, env = "beta-canonical", rost(fx)
    p = fx.agents("rp-self-cc-%s.json" % verb, rows)
    env = dict(env, FLEET_AGENTS_JSON_CMD=fx.cat(p), CLAUDE_CODE_SESSION_ID="sx")
    r = fx.run(verb, name, "--dry-run", env=env)
    chk("is this session" in r.out and "would stop" not in r.out and "would close" not in r.out,
        "%s leaves its own row alone when CLAUDE_CODE_SESSION_ID names it" % verb,
        "%s would close its own session (rc=%s): %s" % (verb, r.rc, r.out))


def test_dedupe_names_its_own_session_by_the_pid_record_of_an_ancestor(fx):
    fx.live_holder(os.getpid(), "beta-canonical", "sx")
    rows = [real_row("me1", "beta-canonical", "sx", 1), real_row("new1", "beta-canonical", "s-new", 9000)]
    p = fx.agents("rp-dd-self.json", rows)
    r = fx.run("dedupe", "beta-canonical", "--dry-run", env=dict(rost(fx), FLEET_AGENTS_JSON_CMD=fx.cat(p)))
    chk("is this session" in r.out and "would close" not in r.out, "dedupe skips its own session's row, found through the pid record",
        "dedupe would close its own session (rc=%s): %s" % (r.rc, r.out))


def test_refresh_refuses_the_session_it_runs_inside_when_the_row_lists_no_pid(fx, gate):
    fx.live_holder(os.getpid(), "self2-canonical", "sy")
    me = fx.agents("rp-self2.json", [real_row("self2", "self2-canonical", "sy", fx.now * 1000)])
    r = gate.zfc("refresh", "self2-canonical", "--dry-run", listing=me)
    chk(r.rc != 0 and "is the session this is running inside" in r.out, "refresh refuses its own session, found through the pid record",
        "refresh self-refusal did not fire (rc=%s): %s" % (r.rc, r.out))
    me2 = fx.agents("rp-self2b.json", [real_row("self2", "self2-canonical", "sy", fx.now * 1000)])
    fx.drop_holder(os.getpid())
    r = gate.zfc("refresh", "self2-canonical", "--dry-run", listing=me2, env={"CLAUDE_SESSION_ID": "sy"})
    chk(r.rc != 0 and "is the session this is running inside" in r.out, "refresh refuses its own row when it knows only the session id",
        "refresh self-refusal did not fire on the session id (rc=%s): %s" % (r.rc, r.out))


def test_refresh_stops_the_process_of_a_row_that_lists_no_pid(fx):
    # The old session's process is found by its session id, and is gone before the successor starts.
    alpha_handoff(fx)
    with fx.sleeper() as (proc,):
        fx.live_holder(proc.pid, "alpha-canonical", "sess-a")
        agents = fx.T / "rp-refresh.sh"
        agents.write_text("#!/bin/sh\nif kill -0 %d 2>/dev/null; then\n"
                          "  printf '[{\"id\":\"aaa1\",\"name\":\"alpha-canonical\",\"sessionId\":\"sess-a\",\"startedAt\":1}]'\n"
                          "else\n  printf '[]'\nfi\n" % proc.pid)
        agents.chmod(0o755)
        fx.ftd_from(fx.agents("rp-refresh-row.json", [{"sessionId": "sess-a", "startedAt": 1}]))
        r = fx.run("refresh", "alpha-canonical", env=dict(rost(fx), FLEET_AGENTS_JSON_CMD=agents))
        chk(not alive(proc.pid), "refresh stops the process of a listed row that carries no pid", "refresh (rc=%s): %s" % (r.rc, r.out))


def test_resume_refuses_a_live_session_whose_row_lists_no_pid(fx, rs):
    with rs.fx.sleeper() as procs:
        fx.live_holder(procs[0].pid, "one-canonical", RESUME_UUID)
        live = rs.row("a1a1a1a1", None, 2000, running=True)
        rs.listing([live], [live], rs.after_fork())
        r = rs.run()
        chk(r.rc == 0 and rs.calls() == [] and seq(r.out, "live     one-canonical", "is already running (pid %d)" % procs[0].pid, "claude attach a1a1a1a1"),
            "resume of a live session whose row lists no pid starts nothing", "a live session was woken (rc=%s): %s / %s" % (r.rc, rs.calls(), r.out))
        r = rs.run("--fork")
        chk(r.rc == 1 and rs.calls() == [] and "--fork is REFUSED on a live session" in r.out,
            "--fork on that live session is refused", "--fork branched a live session (rc=%s): %s / %s" % (r.rc, rs.calls(), r.out))


def test_resume_names_the_session_it_runs_inside_when_the_row_lists_no_pid(fx, rs):
    fx.live_holder(os.getpid(), "one-canonical", RESUME_UUID)
    me = rs.row("a1a1a1a1", None, 2000, running=True)
    rs.listing([me], [me], rs.after_fork())
    r = rs.run()
    chk(r.rc == 0 and rs.calls() == [] and "that is THIS session (pid %d)" % os.getpid() in r.out,
        "resume names the session it runs inside, found through the pid record", "(rc=%s): %s / %s" % (r.rc, rs.calls(), r.out))


def test_resume_fork_names_and_closes_the_older_rows_processes_by_session_id(fx, rs):
    with rs.fx.sleeper() as procs:
        fx.live_holder(procs[0].pid, "one-canonical", "b2b2b2b2")
        old = rs.row("a1a1a1a1", None, 2000)
        older = rs.row("b2b2b2b2", None, 1000, running=True)
        rs.listing([older], [old, older])
        r = rs.run("--dry-run", "--fork")
        chk(seq(r.out, "would close id a1a1a1a1 pid none", "would close id b2b2b2b2 pid %d" % procs[0].pid),
            "the dry run of a fork names the process of a row that lists no pid", "(rc=%s): %s" % (r.rc, r.out))
        new = rs.row("c3c3c3c3", None, 9000, running=True)
        rs.listing([older], [old, older], ("fork", [new, older], [new, old, older]))
        r = rs.run("--fork")
        chk(r.rc == 0 and not alive(procs[0].pid), "the fork closes the older row's process, found by its session id",
            "the older row's process was left running (rc=%s): %s" % (r.rc, r.out))


# ---- inside a sandbox: the environment variable, and the Linux process -------------------------------------------

SANDBOX_PROBE = "emit(mod.in_sandbox())"


def test_in_sandbox_reads_the_sandbox_variable_or_the_bubblewrap_process(fx):
    proc = fx.proc
    base = {"SANDBOX_RUNTIME": None, "FLEET_PROC_ROOT": proc}
    chk(probe(fx, SANDBOX_PROBE, base) is False, "neither the variable nor a bwrap pid 1: not sandboxed", "")
    chk(probe(fx, SANDBOX_PROBE, dict(base, SANDBOX_RUNTIME="1")) is True,
        "SANDBOX_RUNTIME set: sandboxed (no /proc entry needed, as on macOS)", "")
    chk(probe(fx, SANDBOX_PROBE, dict(base, SANDBOX_RUNTIME="")) is True,
        "only its presence counts: an empty value is still sandboxed", "")
    (proc / "1").mkdir()
    (proc / "1" / "comm").write_text("bwrap\n")
    chk(probe(fx, SANDBOX_PROBE, base) is True, "a bwrap pid 1 alone still reads sandboxed", "")


# ---- one unparseable file in the usage cache ----------------------------------------------------------------------

def test_one_unparseable_usage_file_does_not_empty_the_cache(fx):
    cache = fx.T / "run" / "claude-usage"
    cache.mkdir()
    (cache / "a-good.json").write_text(json.dumps({"five_hour_resets_at": 1793466000}))
    (cache / "b-bad.json").write_text('{"five_hour_resets_at": 17934')        # cut off
    (cache / "c-good.json").write_text(json.dumps({"five_hour_resets_at": 1793476800}))
    (cache / "d-array.json").write_text("[1, 2]")                              # valid JSON, not a payload
    res = probe(fx, 'emit(mod.usage_reset_epoch())', {"XDG_RUNTIME_DIR": fx.T / "run"})
    chk(res == ["1793476800", True], "the newest valid file still wins when others do not parse", "got %s" % res)
    r = fx.run("wait-for-reset", "--dry-run", env={"TZ": "UTC"})
    want = time.strftime("window resets %H:%M UTC", time.gmtime(1793476800))
    chk(r.rc == 0 and want in r.out, "wait-for-reset reads past an unparseable file", "rc=%s: %s" % (r.rc, r.out))


# ---- `--at @N` without GNU date ---------------------------------------------------------------------------------------

AT_PROBE = """
def refuse(*a, **k):
    raise AssertionError("date was launched for " + repr(a))
mod.date_out = refuse
emit([mod.parse_time(v) for v in json.loads(sys.argv[3])])
"""


def test_an_epoch_at_is_read_in_process_as_gnu_date_reads_it(fx):
    # The expected values are what GNU `date -d @N +%s` printed for the same words (measured with
    # coreutils date); the probe makes any `date` launch an error, so it holds on a Mac.
    cases = {"@0": "0", "@1700000000": "1700000000", "@-5": "-5", "@+7": "7", "@007": "7", "@1.9": "1",
             "@-1.5": "-2", "@-0.5": "-1", "@-0.0": "0", "@-2.000": "-2", "@1.99999999999": "1"}
    code = AT_PROBE.replace("json.loads(sys.argv[3])", repr(list(cases)))
    res = probe(fx, code)
    chk(res == list(cases.values()), "@N is read as epoch seconds, a fraction taken down to the second below",
        "got %s, wanted %s" % (res, list(cases.values())))


def test_an_epoch_at_reaches_the_waiting_verbs(fx):
    r = fx.run("wait-for-reset", "--dry-run", "--at", "@1793476800", env={"TZ": "UTC"})
    want = time.strftime("window resets %H:%M UTC", time.gmtime(1793476800))
    chk(r.rc == 0 and want in r.out, "wait-for-reset --at @N waits for that second", "rc=%s: %s" % (r.rc, r.out))


# ============================================================================== no leak into the real /tmp

TMPROOT_SHAPE = re.compile(r"^%s/c-[A-Za-z0-9-]+-[A-Za-z0-9]{6}$" % re.escape(WATCH_TMP.rstrip("/")))
SUITE_OWN_SHAPE = re.compile(r"^%s/c-test-[A-Za-z0-9]{6}$" % re.escape(WATCH_TMP.rstrip("/")))


def real_tmproots():
    """Only what a launch makes is a temp root: a DIRECTORY named c-<short>-XXXXXX. Another session's
    stray file named c-* is not one."""
    try:
        names = os.listdir(WATCH_TMP)
    except OSError:
        return set()
    out = set()
    for n in names:
        p = os.path.join(WATCH_TMP, n)
        if n.startswith("c-") and os.path.isdir(p) and not os.path.islink(p) and TMPROOT_SHAPE.match(p):
            out.add(p)
    return out


def live_session_roots():
    """The real fleet records each live root in its own state, which this suite never writes, so a
    new root recorded there is a running session's (a live canonical can be REFRESHED while the suite
    runs, making a new root mid-run), not a leak."""
    named = os.environ.get("FLEET_SUITE_LIVE_STATE")
    state = Path(named) if named else (
        Path(os.environ.get("XDG_STATE_HOME") or Path.home() / ".local" / "state") / "fleet-canonicals")
    if not state.is_dir():
        print("\nnote: FLEET_SUITE_LIVE_STATE names no folder (%s), so no running session's temp root is known"
              % state, file=sys.stderr)
    roots = set()
    for f in state.glob("*.tmproot"):
        with contextlib.suppress(OSError):
            roots.update(l.strip() for l in f.read_text().split("\n") if l.strip())
    return roots


def leaked_roots(before, after, live):
    """Directories that appeared during the run and that no running session owns. The exact shape
    `c-test-XXXXXX` is another suite's (the scratch-hook suite makes its fixtures there because the
    guard it tests acts only there), and no seat in this suite shortens to `test`."""
    return sorted(p for p in set(after) - set(before) - set(live) if not SUITE_OWN_SHAPE.match(p))


class TmpRootLeakCheck:
    """A plugin of the entry point below: no temp-root directory may appear in the real /tmp during the
    whole run. Every launch here is redirected under a case's scratch directory, so one that appears
    escaped the redirect. It lives in the process that runs the workers and compares before the first
    case and after the last, so it spans every worker."""

    def __init__(self):
        self.before = None

    def pytest_configure(self, config):
        if not hasattr(config, "workerinput"):
            self.before = real_tmproots()

    def pytest_sessionfinish(self, session, exitstatus):
        if hasattr(session.config, "workerinput") or self.before is None:
            return
        leaked = leaked_roots(self.before, real_tmproots(), live_session_roots())
        if leaked:
            print("\nFAILED: found real %s temp-root leftovers during this suite: %s" % (WATCH_TMP, " ".join(leaked)), file=sys.stderr)
            session.exitstatus = 1
        else:
            print("\nok: no temp-root directories leaked into the real %s during this suite" % WATCH_TMP)


def test_the_leak_check_names_a_new_root_and_spares_what_it_should():
    w = WATCH_TMP.rstrip("/")
    before = {w + "/c-alpha-aaaaaa"}
    after = {w + "/c-alpha-aaaaaa", w + "/c-beta-bbbbbb", w + "/c-gamma-cccccc", w + "/c-test-dddddd"}
    chk(leaked_roots(before, after, live={w + "/c-gamma-cccccc"}) == [w + "/c-beta-bbbbbb"],
        "the end check reports a new root nothing owns, and ignores one that was there before, a running session's, and the scratch-hook suite's")



def test_the_leak_check_reads_the_live_records_from_the_folder_it_is_given(monkeypatch, tmp_path, capsys):
    (tmp_path / "one.tmproot").write_text("/made-up/c-one-aaaaaa\n")
    monkeypatch.setenv("FLEET_SUITE_LIVE_STATE", str(tmp_path))
    monkeypatch.setenv("XDG_STATE_HOME", str(tmp_path / "not-this"))
    chk(live_session_roots() == {"/made-up/c-one-aaaaaa"}, "the folder named is the one read")
    monkeypatch.setenv("FLEET_SUITE_LIVE_STATE", str(tmp_path / "gone"))
    chk(live_session_roots() == set(), "a folder that is not there records nothing")
    said = capsys.readouterr().err
    chk("FLEET_SUITE_LIVE_STATE" in said, "and the check says which variable named no folder", said)


if __name__ == "__main__":
    # pytest-xdist runs the cases on several workers. The plugin is the end check: it spans them all.
    # apply-suites.py's share of the CPUs when it runs this suite beside others; alone, up to 8.
    workers = os.environ.get("DOTFILES_SUITE_WORKERS") or str(min(8, os.cpu_count() or 2))
    # pytest (and xdist) make a pytest-of-<user> directory under $TMPDIR for tmp_path; this file's
    # basetemp is one directory of its own, removed afterwards.
    base = tempfile.mkdtemp(prefix="fcs-basetemp-", dir=ORIGINAL_TMP)
    try:
        status = pytest.main([__file__, "-q", "-p", "no:cacheprovider", "--basetemp", base, "-n", workers, *sys.argv[1:]],
                             plugins=[TmpRootLeakCheck()])
    finally:
        shutil.rmtree(base, ignore_errors=True)
    sys.exit(status)


# ---- whose process a pid is: one answer for down, up, refresh, the listing and the queue -----------------------
# The macOS cases take away /proc and put a stand-in `ps` first on PATH, which gives every pid one start time.
REAL_PS = shutil.which("ps")


def stand_in_ps(fx, born):
    """The environment of a machine with no /proc where every process started at BORN (epoch seconds), printed in
    the time zone `ps` is given, as `ps -o lstart=` does. Every other `ps` call goes to the real one."""
    d = fx.T / "psbin"
    d.mkdir(exist_ok=True)
    stub = d / "ps"
    stub.write_text("#!%s\nimport os, sys, time\nif 'lstart=' in sys.argv:\n"
                    "    print(time.strftime('%%a %%b %%d %%H:%%M:%%S %%Y', time.localtime(%d)))\n"
                    "else:\n    os.execv(%r, ['ps'] + sys.argv[1:])\n" % (sys.executable, born, REAL_PS))
    stub.chmod(0o755)
    return {"PATH": "%s:%s" % (d, fx.env["PATH"]), "FLEET_PROC_ROOT": fx.T / "no-proc"}


def pid_file(fx, pid, name, sid, file=None, **more):
    """A pid record with no procStart unless MORE gives one, for a session that started long ago."""
    doc = dict({"pid": pid, "sessionId": sid, "kind": "bg", "name": name, "status": "idle", "startedAt": 1000}, **more)
    (fx.pids / (file or "%s.json" % pid)).write_text(json.dumps(doc))


def doubted_holder(fx, pid, name, sid):
    """On the fixture's /proc: a record with no procStart whose startedAt is long before its process started."""
    fx.live_holder(pid, name, sid)
    pid_file(fx, pid, name, sid)


@pytest.mark.parametrize("tz", ["XXX-5", "XXX+5"], ids=["east", "west"])
@pytest.mark.parametrize("behind, owner", [(3, "own"), (20, "doubt")])
def test_the_start_estimate_has_a_small_slack_and_ignores_the_time_zone(fx, tz, behind, owner):
    born = int(time.time())
    res = probe(fx, "emit([mod.queue_module().pid_owner(os.getpid(), {'startedAt': %d}), mod.proc_start(str(os.getpid()))])"
                % ((born - behind) * 1000), env=dict(stand_in_ps(fx, born), TZ=tz))
    chk(res == [owner, time.strftime("%a %b %d %H:%M:%S %Y", time.gmtime(born))],
        "a process %ds newer than startedAt is %s, and its start is read in UTC" % (behind, owner), str(res))


@pytest.mark.parametrize("verb", ["status", "down", "up", "refresh"])
def test_a_leftover_record_of_a_stranger_holds_no_name(fx, verb):
    e2e = fx.T / "leftover"
    state = e2e / "state"
    for d in (e2e / "dir", state, e2e / "tmproots"):
        d.mkdir(parents=True)
    rec = e2e / "rec.yaml"
    rec.write_text(RECORD_HEAD + seat_yaml("rfp", "rfp", "rf-canonical", "dir", "fable"))
    # A seat with no listing row and no transcript passes the handoff gate on its first launch's handoff.
    fx.pointer(state, "rf-canonical", fx.first_launch_handoff(state, "rf-canonical"), fx.now)
    with fx.sleeper() as (other,):
        pid_file(fx, other.pid, "rf-canonical", "rf-old-sess")
        args = () if verb == "status" else ("rf-canonical",)
        r = fx.run(verb, *args, env=dict(stand_in_ps(fx, int(time.time())), FLEET_ROOT=e2e, FLEET_RECORD=rec,
                                         FLEET_STATE=state, FLEET_TMPROOT_PREFIX=e2e / "tmproots",
                                         FLEET_AGENTS_JSON_CMD="echo []"))
        # `status` exits 1 for a seat that is MISSING, which this one is.
        chk(r.rc == (1 if verb == "status" else 0) and other.poll() is None, "%s signals nobody" % verb, "rc=%s: %s" % (r.rc, r.out))
        chk("a live process" not in r.out and "LIVE-UNLISTED" not in r.out, "no live process holds the name", r.out)
        if verb in ("up", "refresh"):
            chk("--bg -n rf-canonical" in fx.launches(), "%s starts the seat" % verb, r.out)


@pytest.mark.parametrize("macos", [False, True], ids=["proc", "no-proc"])
@pytest.mark.parametrize("verb", ["down", "refresh"])
def test_a_listed_session_whose_process_only_the_estimate_disowns_is_left_alone(fx, verb, macos):
    e2e = fx.T / "doubt"
    state, prefix = e2e / "state", e2e / "tmproots"
    for d in (e2e / "dir", state, prefix):
        d.mkdir(parents=True)
    rec = e2e / "rec.yaml"
    rec.write_text(RECORD_HEAD + seat_yaml("rfp", "rfp", "rf-canonical", "dir", "fable"))
    (e2e / "handoff.md").write_text("orientation\n")
    fx.hcommit(e2e, "handoff.md")
    fx.pointer(state, "rf-canonical", e2e / "handoff.md", fx.now)
    root = prefix / "c-rf-aB3xYz"
    root.mkdir()
    (state / "rf-canonical.tmproot").write_text("%s\n" % root)
    listing = fx.agents("doubt.json", [real_row("rfold1", "rf-canonical", "rf-old-sess", 1000)])
    fx.ftd_from(listing)
    env = {"FLEET_ROOT": e2e, "FLEET_RECORD": rec, "FLEET_STATE": state, "FLEET_TMPROOT_PREFIX": prefix,
           "FLEET_AGENTS_JSON_CMD": fx.cat(listing)}
    if macos:
        env.update(stand_in_ps(fx, int(time.time())))
    with fx.sleeper() as (proc,):
        doubted_holder(fx, proc.pid, "rf-canonical", "rf-old-sess")
        r = fx.run(verb, "rf-canonical", env=env)
        said = [l for l in r.out.split("\n") if "ps -p %d" % proc.pid in l]
        chk(len(said) == 1 and "claude rm rfold1" in said[0] and "may be another program" in r.out,
            "one line says why and what to do", r.out)
        if verb == "refresh":
            chk("Nothing was stopped, changed or started" in r.out and "still has a live row" not in r.out,
                "refused at once, before any wait", r.out)
        chk(r.rc != 0 and proc.poll() is None and root.is_dir(), "no signal, the folder stays, and %s fails" % verb,
            "rc=%s: %s" % (r.rc, r.out))
        chk("rm rfold1" not in fx.launches().split("\n") and "--bg" not in fx.launches(),
            "no `claude rm`, and nothing is started", fx.launches())


@pytest.mark.parametrize("args", [(), ("--fork",), ("--dry-run",)], ids=["wake", "fork", "dry-run"])
def test_resume_refuses_a_session_whose_process_only_the_estimate_disowns(fx, rs, args):
    rs.stopped()
    with fx.sleeper() as (proc,):
        doubted_holder(fx, proc.pid, "one-canonical", RESUME_UUID)
        r = rs.run(*args, env={"FLEET_VERB_FROM_RUNNER": "1", "FLEET_VERB_MESSAGE": "go on",
                               "FLEET_VERB_MESSAGE_FROM": "director-canonical"})
        chk(r.rc != 0 and rs.calls() == [], "a queued resume fails, and nothing is woken", "rc=%s: %s" % (r.rc, r.out))
        chk("may still be running: pid %d" % proc.pid in r.out and "no message was delivered" in r.out
            and "claude rm a1a1a1a1" in r.out and "attach" not in r.out, "it says what is in doubt and what to do", r.out)


def test_a_reused_pid_of_an_old_record_is_not_a_wake(fx, rs):
    rs.stopped()
    with fx.sleeper() as (proc,):
        fx.live_holder(proc.pid, "one-canonical", RESUME_UUID, start="888")
        pid_file(fx, proc.pid, "one-canonical", RESUME_UUID, procStart="1")
        r = rs.run()
        chk(r.rc == 1 and "did not come back" in r.out and "woken in place" not in r.out,
            "a process another now holds is not the woken session", "rc=%s: %s" % (r.rc, r.out))


def test_a_row_pid_is_judged_against_the_records_of_its_session(fx):
    with fx.sleeper() as (proc,):
        fx.live_holder(proc.pid, "beta-canonical", "sess-a")
        row = {"pid": proc.pid, "id": "a1", "sessionId": "sess-a", "startedAt": 1000}
        ask = "found = mod.row_pid(%r)\nemit([found, mod.DOUBTED.get('a1', '')])" % row
        chk(probe(fx, ask) == [str(proc.pid), ""], "the record's procStart matches: the session's")
        pid_file(fx, proc.pid, "beta-canonical", "sess-a", procStart="1")
        chk(probe(fx, ask) == ["", ""], "another procStart: another's, exactly")
        for first, second in (("1", "777"), ("777", "1")):
            pid_file(fx, proc.pid, "beta-canonical", "sess-a", procStart=first)
            pid_file(fx, proc.pid, "beta-canonical", "sess-a", file="a-second.json", procStart=second)
            chk(probe(fx, ask) == [str(proc.pid), ""], "one record that matches is enough", "%s then %s" % (first, second))
        (fx.pids / "a-second.json").unlink()
        (fx.pids / ("%s.json" % proc.pid)).unlink()
        chk(probe(fx, ask) == ["", str(proc.pid)], "with no record, the row's startedAt is what judges")


def test_down_signals_no_process_a_row_lists_that_its_record_disowns(fx):
    with fx.sleeper() as (proc,):
        fx.live_holder(proc.pid, "beta-canonical", "sess-b")
        pid_file(fx, proc.pid, "beta-canonical", "sess-b", procStart="1")
        rows = [dict(real_row("bbb2", "beta-canonical", "sess-b", 1000), pid=proc.pid)]
        r = fx.run("down", "--all", env=dict(rost(fx), FLEET_AGENTS_JSON_CMD=fx.cat(fx.agents("row-pid.json", rows))))
        chk(proc.poll() is None, "the process is another's: no signal", "rc=%s: %s" % (r.rc, r.out))
        chk(r.rc == 0 and "rm bbb2" in fx.launches(), "the session's process has ended, so its row is deleted", r.out)


def test_down_reports_a_stopped_session_whose_row_stays_as_stopped(fx):
    with fx.sleeper() as (proc,):
        fx.live_holder(proc.pid, "beta-canonical", "sess-b")
        rows = [real_row("bbb2", "beta-canonical", "sess-b", 1000)]
        r = fx.run("down", "--all", env=dict(rost(fx), FLEET_AGENTS_JSON_CMD=fx.cat(fx.agents("rm-fails.json", rows)),
                                             FLEET_CLAUDE_CMD="/usr/bin/false"))
        chk(not alive(proc.pid) and r.rc == 0, "the session is stopped, so down exits 0", "rc=%s: %s" % (r.rc, r.out))
        chk("1 session(s) stopped, but their row was not deleted" in r.out and "not stopped" not in r.out,
            "the row is reported as that", r.out)


def two_rows(fx, proc, other, name="beta-canonical"):
    """A real session (PROC, the older row) and one in doubt (OTHER, the newer), listed in that order."""
    fx.live_holder(proc.pid, name, "sess-real")
    doubted_holder(fx, other.pid, name, "sess-doubt")
    return [real_row("real1", name, "sess-real", 1000), real_row("dbt1", name, "sess-doubt", 2000)]


def test_down_stops_the_rows_beside_one_in_doubt_and_says_so(fx):
    with fx.sleeper(2) as (proc, other):
        rows = two_rows(fx, proc, other)
        rows.reverse()
        r = fx.run("down", "--all", env=dict(rost(fx), FLEET_AGENTS_JSON_CMD=fx.cat(fx.agents("two.json", rows))))
        chk(not alive(proc.pid) and alive(other.pid) and fx.launches().split("\n").count("rm real1") == 1
            and "rm dbt1" not in fx.launches(), "the real one is stopped, the doubted one left", r.out)
        chk("stopping beta-canonical" in r.out and "not stopping beta-canonical" in r.out
            and "1 session(s) found and not stopped" in r.out and r.rc == 1, "and both are reported", r.out)


@pytest.mark.parametrize("verb", ["refresh", "down"])
def test_a_session_in_doubt_gets_no_stub(fx, verb):
    e2e = fx.T / "stub"
    state = e2e / "state"
    for d in (e2e / "dir", state, e2e / "tmproots"):
        d.mkdir(parents=True)
    rec = e2e / "rec.yaml"
    rec.write_text(RECORD_HEAD + seat_yaml("rfp", "rfp", "rf-canonical", "dir", "fable"))
    with fx.sleeper(2) as (proc, other):
        rows = two_rows(fx, proc, other, "rf-canonical")
        if verb == "down":
            rows = rows[1:]
        listing = fx.agents("stub.json", rows)
        fx.ftd_from(listing)
        r = fx.run(verb, "--stub", "why", "rf-canonical", env={
            "FLEET_ROOT": e2e, "FLEET_RECORD": rec, "FLEET_STATE": state, "FLEET_TMPROOT_PREFIX": e2e / "tmproots",
            "FLEET_AGENTS_JSON_CMD": fx.cat(listing)})
        chk(r.rc != 0 and alive(proc.pid) and alive(other.pid), "nothing is stopped", "rc=%s: %s" % (r.rc, r.out))
        chk(not (state / "rf-canonical.handoff").exists() and not list(state.glob("stub-handoffs/*")),
            "no stub is written and no pointer set", r.out)
        chk("rm " not in fx.launches() and "--bg" not in fx.launches(), "no row is deleted, nothing started", fx.launches())


CLOSE_DOUBT = """
import io, contextlib
root = os.path.join(mod.TMPROOT_PREFIX, "c-%s-aB3xYz" % mod.tmproot_short("x-canonical"))
os.makedirs(root)
os.makedirs(os.path.dirname(mod.tmproot_path("x-canonical")), exist_ok=True)
open(mod.tmproot_path("x-canonical"), "w").write(root + "\\n")
mod.row_pid({"id": "a1", "sessionId": "sess-a"})
with contextlib.redirect_stdout(io.StringIO()):
    closed = mod.close_one("x-canonical", "", "a1", 0)
    mod.rm_tmproot("x-canonical")
emit([closed, os.path.isdir(root)])
"""


def test_the_temp_root_of_a_session_in_doubt_is_kept(fx):
    (fx.T / "kept-roots").mkdir()
    with fx.sleeper() as (proc,):
        doubted_holder(fx, proc.pid, "x-canonical", "sess-a")
        res = probe(fx, CLOSE_DOUBT, env={"FLEET_STATE": fx.T / "kept-state", "FLEET_TMPROOT_PREFIX": fx.T / "kept-roots"})
        chk(res == [False, True], "no row is needed to keep it", str(res))


ADHOC_PROBE = """
import types
q = mod.queue_module()
ctx = types.SimpleNamespace(live=lambda: [], audit=[], t=0)
emit(sorted(q.live_adhoc_names(ctx)))
"""


def test_a_leftover_record_is_no_running_ad_hoc_session(fx):
    with fx.sleeper(2) as (proc, other):
        fx.live_holder(proc.pid, "adhoc-live", "sess-live")
        doubted_holder(fx, other.pid, "adhoc-leftover", "sess-left")
        res = probe(fx, ADHOC_PROBE)
        chk(res == ["adhoc-live"], "only the session's own process counts", str(res))


def test_a_pid_record_in_doubt_is_not_the_woken_session(fx):
    with fx.sleeper() as (proc,):
        doubted_holder(fx, proc.pid, "beta-canonical", "sess-a")
        doc = {"pid": proc.pid, "startedAt": 1000}
        res = probe(fx, "emit([mod.holds_own_process(%r), mod.holds_own_process(%r)])"
                    % (doc, dict(doc, startedAt=int(time.time() * 1000) + 1000)))
        chk(res == [False, True], "only a process older than its record", str(res))


def own_row_in_doubt(fx, ident, name, started):
    """A row carrying the pid of this process, an ancestor of the tool, with no record: the row's own
    startedAt puts it in doubt, and no session id names it, so only the pid says it is this session."""
    pid = os.getpid()
    (fx.proc / str(pid)).mkdir(parents=True, exist_ok=True)
    (fx.proc / str(pid) / "stat").write_text("%d (pytest) S 1 1 1 0 -1 0 0 0 0 0 0 0 0 0 20 0 1 0 5 1 1\n" % pid)
    return dict(real_row(ident, name, "nobody-" + ident, started), pid=pid)


@pytest.mark.parametrize("verb", ["down", "dedupe", "refresh"])
def test_a_row_in_doubt_that_is_this_session_is_known_as_that(fx, verb):
    e2e = fx.T / "self"
    for d in (e2e / "dir", e2e / "state"):
        d.mkdir(parents=True)
    rec = e2e / "rec.yaml"
    rec.write_text(RECORD_HEAD + seat_yaml("rfp", "rfp", "rf-canonical", "dir", "fable"))
    rows = [own_row_in_doubt(fx, "me1", "rf-canonical", 1000)]
    if verb == "dedupe":
        rows.append(real_row("new1", "rf-canonical", "sess-new", 9000))
    env = dict(FLEET_ROOT=e2e, FLEET_RECORD=rec, FLEET_STATE=e2e / "state",
               FLEET_AGENTS_JSON_CMD=fx.cat(fx.agents("self.json", rows)))
    r = fx.run(verb, "rf-canonical", env=env)
    said = "the session this is running inside" if verb == "refresh" else "is this session"
    chk(said in r.out and "may be another program" not in r.out, "%s knows its own session" % verb, "rc=%s: %s" % (r.rc, r.out))


def test_a_fork_knows_an_old_row_in_doubt_as_this_session(fx, rs):
    rs.stopped()
    mine = own_row_in_doubt(fx, "b2b2b2b2", "one-canonical", 1000)
    old = rs.row("a1a1a1a1", None, 2000)
    new = rs.row("c3c3c3c3", None, 9000, running=True)
    rs.listing([old, mine], [old, mine], ("fork", [new], [new, old, mine]))
    r = rs.run("--fork")
    # Nonzero: the old session is left running.
    chk(r.rc == 1 and "skip     %-24s" % "one-canonical" in r.out and "is this session" in r.out
        and "may be another program" not in r.out, "the fork leaves its own session alone", "rc=%s: %s" % (r.rc, r.out))


SLOW_END = """
import threading, time
pid, when, real_kill, real_sleep = %d, %r, os.kill, time.sleep
sent = []
def kill(p, s):
    if s == 0:
        return real_kill(p, s)
    sent.append(int(s))
    if s == 9:
        threading.Timer(0.5, real_kill, (p, 9)).start()
mod.os.kill = kill
time.sleep = lambda n: real_sleep(min(n, 0.1))
if when == "zombie":
    real_kill(pid, 9)
    real_sleep(0.3)
import io, contextlib
with contextlib.redirect_stdout(io.StringIO()):
    closed = mod.close_one("x-canonical", str(pid), "", 0)
emit([closed, sent])
"""


def test_a_process_that_takes_a_moment_to_die_after_kill_counts_as_ended(fx):
    with fx.sleeper() as (proc,):
        res = probe(fx, SLOW_END % (proc.pid, "slow"), env={"FLEET_PROC_ROOT": "/proc"})
        chk(res == [True, [signal.SIGTERM, signal.SIGKILL]], "waited for after KILL", str(res))


@pytest.mark.parametrize("root", ["/proc", "none"], ids=["proc", "no-proc"])
def test_a_zombie_counts_as_ended(fx, root):
    proc = subprocess.Popen([REAL_SLEEP, "300"])       # nobody waits for it until the case is over
    try:
        res = probe(fx, SLOW_END % (proc.pid, "zombie"), env={"FLEET_PROC_ROOT": root if root == "/proc" else fx.T / root})
        chk(res[0] is True and signal.SIGKILL not in res[1], "an exited process is not running", str(res))
    finally:
        proc.kill()
        proc.wait()


ENDED_LATER = """
import io, contextlib, time
pid, real_kill, real_sleep = %d, os.kill, time.sleep
mod.os.kill = lambda p, s: real_kill(p, s) if s == 0 else None
time.sleep = lambda n: None
root = os.path.join(mod.TMPROOT_PREFIX, "c-%%s-aB3xYz" %% mod.tmproot_short("x-canonical"))
os.makedirs(root)
os.makedirs(os.path.dirname(mod.tmproot_path("x-canonical")), exist_ok=True)
open(mod.tmproot_path("x-canonical"), "w").write(root + "\\n")
kept = []
with contextlib.redirect_stdout(io.StringIO()):
    closed = mod.close_one("x-canonical", str(pid), "", 0)
    mod.rm_tmproot("x-canonical")
    kept.append(os.path.isdir(root))
    real_kill(pid, 9)
    for _ in range(500):
        try:
            real_kill(pid, 0)
        except ProcessLookupError:
            break
        real_sleep(0.01)
    mod.rm_tmproot("x-canonical")
    kept.append(os.path.isdir(root))
emit([closed, kept])
"""


def test_a_process_that_ends_before_its_folder_is_judged_no_longer_keeps_it(fx):
    (fx.T / "ended-roots").mkdir()
    with fx.sleeper() as (proc,):
        res = probe(fx, ENDED_LATER % proc.pid, env={"FLEET_STATE": fx.T / "ended-state",
                                                     "FLEET_TMPROOT_PREFIX": fx.T / "ended-roots"})
        chk(res == [False, [True, False]], "kept while the process runs, deleted once it has ended", str(res))


QUEUE_PROBE = """
q = mod.queue_module()
pid, row = %d, {"id": "a1", "name": "beta-canonical", "sessionId": "sess-a", "state": "working"}
def seat(rows):
    q.agents = lambda *a: rows
    return q.take_snapshot("h", ["beta-canonical"], {})["seats"]["beta-canonical"]["pids"]
emit({"unlisted": q.live_pid_entries("beta-canonical"), "gone": q.process_gone("beta-canonical", "sess-a"),
      "statuses": q.pid_record_statuses("beta-canonical", "sess-a"), "snapshot": [seat([row]), seat([]), seat(None)],
      "clean": sorted(mod.live_process_names("beta-canonical"))})
"""


def test_the_queue_counts_a_doubted_process_only_beside_its_listed_session(fx):
    with fx.sleeper() as (proc,):
        doubted_holder(fx, proc.pid, "beta-canonical", "sess-a")
        res = probe(fx, QUEUE_PROBE % proc.pid)
        chk(res["unlisted"] == [] and res["snapshot"] == [[proc.pid], [], [proc.pid]], "a leftover record, unless a row shows it or the listing is unread", str(res))
        chk("still holds" in (res["gone"] or "") and res["statuses"] == ["idle"], "beside its row it may still run", str(res))
        chk(res["clean"] == ["beta-canonical"], "and clean keeps its temp root either way", str(res))


# ---- a process that may still live never loses its row ----------------------------------------------------------
# The tool runs under a wrapper that stands between it and os.kill. For a pid in TEST_REFUSE_PIDS every signal,
# 0 included, is refused as a sandbox or another user's process refuses it (EPERM). For a pid in TEST_DEAF_PIDS
# TERM and KILL are swallowed, so the process lives on after both. No other pid is touched.

SIGNAL_WRAPPER = """#!%s
import os, runpy, sys
real = os.kill
refused = {int(p) for p in os.environ.get("TEST_REFUSE_PIDS", "").split()}
deaf = {int(p) for p in os.environ.get("TEST_DEAF_PIDS", "").split()}


def kill(pid, sig):
    if pid in refused:
        raise PermissionError(1, "Operation not permitted")
    if pid in deaf and sig:
        return
    real(pid, sig)


os.kill = kill
tool = os.environ["TEST_WRAPPED_TOOL"]
sys.argv[0] = tool
runpy.run_path(tool, run_name="__main__")
"""


def wrapped(fx):
    """(tool, environment) that run the tool under SIGNAL_WRAPPER."""
    w = fx.T / "signal-wrapper"
    w.write_text(SIGNAL_WRAPPER % sys.executable)
    w.chmod(0o755)
    return w, {"TEST_WRAPPED_TOOL": str(TOOL), "FLEET_CANONICALS_QUEUE": str(TOOL.parent / "executable_fleet-canonicals-queue")}


def close_case(fx, verb, pid):
    """A listing in which VERB closes the row `aaa1`, whose process is PID; returns (arguments, environment)."""
    (fx.ftd / "proj" / "aaa1-transcript.jsonl").write_text('{"type":"user","timestamp":"2026-01-01T00:00:00.000Z"}\n')
    rows = [{"pid": pid, "id": "aaa1", "cwd": str(fx.T), "name": "alpha-canonical", "sessionId": "s1", "startedAt": 1000}]
    env = dict(rost(fx))
    if verb == "dedupe":
        rows.append({"pid": P6, "id": "new1", "cwd": "/x", "name": "alpha-canonical", "sessionId": "s9", "startedAt": 9000})
    listing = fx.agents("close.json", rows)
    fx.ftd_from(listing)
    fx.pointer(fx.state, "alpha-canonical", fx.hdoc("alpha-handoff.md"), fx.now)
    env["FLEET_AGENTS_JSON_CMD"] = fx.cat(listing)
    return (verb, "alpha-canonical"), env


@pytest.mark.parametrize("verb", ["dedupe", "down", "refresh"])
def test_a_refused_signal_keeps_the_row(fx, verb):
    tool, wenv = wrapped(fx)
    args, env = close_case(fx, verb, P1)
    r = fx.run(*args, tool=tool, env=dict(env, TEST_REFUSE_PIDS=str(P1), **wenv))
    chk("rm aaa1" not in fx.launches(), "%s deletes no row of a process that refused the signal" % verb, r.out)
    chk(r.rc != 0 and "still running" in r.out and "ps -p %s" % P1 in r.out and "from a terminal" not in r.out,
        "%s says so and names the pid to look at" % verb, "rc=%s: %s" % (r.rc, r.out))
    if verb == "refresh":
        chk("was not stopped" in r.out and "--bg" not in fx.launches(), "refresh starts nothing beside it", r.out)


@pytest.mark.parametrize("verb", ["dedupe", "down", "refresh"])
def test_a_process_that_lives_on_after_term_and_kill_keeps_its_row(fx, verb):
    tool, wenv = wrapped(fx)
    with fx.sleeper() as (proc,):
        fx.live_holder(proc.pid, "other-name", "s1")
        args, env = close_case(fx, verb, proc.pid)
        r = fx.run(*args, tool=tool, env=dict(env, TEST_DEAF_PIDS=str(proc.pid), **wenv))
        chk(proc.poll() is None, "the process is still there (control)", r.out)
    chk("sending KILL" in r.out, "KILL was tried", r.out)
    chk("rm aaa1" not in fx.launches() and r.rc != 0 and "still running" in r.out,
        "%s keeps the row of a process that outlived TERM and KILL" % verb, "rc=%s: %s" % (r.rc, r.out))


SLOW_TO_END = "import signal, sys, time\nsignal.signal(signal.SIGTERM, lambda *a: (time.sleep(1.5), sys.exit(0)))\n" \
              "print('ready', flush=True)\ntime.sleep(60)\n"


@pytest.mark.parametrize("verb", ["dedupe", "down", "refresh"])
def test_a_process_that_ends_between_two_polls_loses_its_row(fx, verb):
    proc = subprocess.Popen([sys.executable, "-c", SLOW_TO_END], stdout=subprocess.PIPE, text=True)
    try:
        assert proc.stdout.readline() == "ready\n"
        threading.Thread(target=proc.wait, daemon=True).start()
        args, env = close_case(fx, verb, proc.pid)
        if verb == "refresh":       # it then waits for the row to leave the listing, and starts the seat
            env["FLEET_CLAUDE_CMD"] = command_stub(fx)
            env["FLEET_AGENTS_JSON_CMD"] = fx.cat(fx.T / "close.json")
        r = fx.run(*args, env=env)
    finally:
        proc.kill()
    chk(r.rc == 0 and "rm aaa1" in (fx.launches() + called(fx)), "%s deletes the row once the process has ended" % verb,
        "rc=%s: %s" % (r.rc, r.out))


def test_resume_reads_a_process_that_refuses_signals_as_running(fx):
    tool, wenv = wrapped(fx)
    args, env = close_case(fx, "down", P1)
    r = fx.run("resume", "alpha-canonical", "--dry-run", tool=tool, env=dict(env, TEST_REFUSE_PIDS=str(P1), **wenv))
    chk("already running" in r.out and "would wake" not in r.out, "resume wakes nothing beside it", r.out)


def test_the_fork_s_close_keeps_the_row_of_a_process_that_refuses_the_signal(fx, rs):
    tool, wenv = wrapped(fx)
    _verb, live, all_ = rs.after_fork()
    rs.arm(("fork", live, all_ + [rs.row("b2b2b2b2", P2, 1000)]))
    env = {"FLEET_ROOT": rs.leak.dir, "FLEET_RECORD": rs.leak.rec, "FLEET_STATE": rs.leak.st, "PIDDIR": fx.pids,
           "FLEET_CLAUDE_CMD": rs.d / "resume-stub", "LEAKDIR": rs.d, "FLEET_RESUME_WAIT": "0", "FLEET_REMOTE_CONTROL": "",
           "FLEET_AGENTS_JSON_CMD": "cat %s" % (rs.d / "live.json"), "FLEET_AGENTS_JSON_ALL_CMD": "cat %s" % (rs.d / "all.json")}
    (rs.d / "calls.log").write_text("")
    r = fx.run("resume", "one-canonical", "--fork", tool=tool, env=dict(env, TEST_REFUSE_PIDS=str(P2), **wenv))
    calls = rs.calls()
    chk("rm: rm b2b2b2b2" not in calls, "the row is kept", "%s / %s" % (calls, r.out))
    chk("still running" in r.out and "ps -p %s" % P2 in r.out, "and the line names the pid to look at", r.out)
    chk("rm: rm a1a1a1a1" in calls, "control: the other old row is closed", "%s / %s" % (calls, r.out))


@pytest.mark.parametrize("verb", ["dedupe", "down", "refresh", "resume"])
def test_from_a_sandbox_a_closing_verb_refuses_before_it_acts(fx, verb):
    # A sandbox with its own process list answers ESRCH for a live process outside it, so `claude rm` would be next.
    args, env = close_case(fx, "dedupe" if verb == "dedupe" else "down", P1)
    args = {"dedupe": args, "down": args, "refresh": ("refresh", "alpha-canonical"),
            "resume": ("resume", "alpha-canonical", "--fork")}[verb]
    (fx.proc / "1").mkdir()
    (fx.proc / "1" / "comm").write_text("bwrap\n")
    if verb == "resume":        # a seat the snapshot reads dead passes resume's own check of the snapshot
        (fx.T / "sessions.json").write_text(json.dumps(
            {"version": 1, "takenAt": fx.now, "seats": {"alpha-canonical": {"state": "dead", "why": "x"}}}))
    r = fx.run(*args, env=env)
    chk(r.rc != 0 and "sandbox" in r.out and "terminal" in r.out and fx.launches() == "",
        "%s refuses in a sandbox, having called nothing" % verb, "rc=%s: %s" % (r.rc, r.out))
    if verb != "dedupe":
        r = fx.run(*args, "--dry-run", env=env)
        chk("refused in a sandbox" not in r.out and fx.launches() == "", "%s --dry-run still works there" % verb, r.out)


# ---- what a stopped seat is told to do next is what the gate refresh runs would say ----------------------------

def command_stub(fx):
    """A `claude` that does what the commands a line names need: it logs each call; `rm` empties the listings and
    retakes the snapshot; a wake leaves the pid record of the woken session."""
    stub = fx.T / "command-stub"
    stub.write_text("""#!/bin/sh
[ "$1" = --help ] && { echo "  --append-system-prompt-file <file>"; exit 0; }
printf '%%s\\n' "$*" >> '%(T)s/called.log'
if [ "$1" = rm ]; then
  for f in close.json stopped-all.json stopped-live.json; do [ -f '%(T)s'/$f ] && echo '[]' > '%(T)s'/$f; done
  printf '{"version": 1, "takenAt": %%s, "seats": {}}' $(( $(date +%%s) + 2 )) > '%(T)s/sessions.json'
fi
if [ "$2" = --resume ]; then
  printf '{"pid": 4999955, "sessionId": "s1", "name": "alpha-canonical", "startedAt": %%s}' \\
    $(( $(date +%%s) * 1000 + 999 )) > '%(T)s/pids/4999955.json'
fi
""" % {"T": fx.T})
    stub.chmod(0o755)
    return stub


def called(fx):
    f = fx.T / "called.log"
    return f.read_text() if f.exists() else ""


def stopped_case(fx, listed, gate, transcript=True):
    """alpha, which the snapshot reads stopped. LISTED: the sessions list still shows its row. GATE: what the gate
    `refresh` runs finds: it passes; refuses; cannot compare (no transcript to count the work in, no session found,
    no start, no date for the document); or the pointer is wrong (its file is gone, a newer handoff exists).
    TRANSCRIPT: whether `resume` has one. Returns the environment."""
    row = {"id": "aaa1", "cwd": str(fx.T), "name": "alpha-canonical", "sessionId": "s1", "startedAt": 5000000}
    (fx.T / "sessions.json").write_text(json.dumps(
        {"version": 1, "takenAt": fx.now, "seats": {"alpha-canonical": {"state": "stopped", "why": "no process"}}}))
    if gate == "no-start":
        del row["startedAt"]
    listing = fx.agents("stopped-all.json", [] if gate == "no-session" else [row])
    fx.ftd_from(listing)
    if transcript:
        (fx.ftd / "proj" / "aaa1-transcript.jsonl").write_text('{"type":"user","timestamp":"2026-01-01T00:00:00.000Z"}\n')
    target = fx.hdoc("alpha-handoff.md")
    if gate == "undated":       # a name with no stamp, in no git repository
        target = fx.state / "handoff-staging" / "alpha-undated.md"
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text("undated\n")
    set_at = {"refuse": 1000, "newer": fx.now - 600}.get(gate, fx.now)
    fx.pointer(fx.state, "alpha-canonical", target, set_at)
    if gate in ("cannot", "no-start"):     # no transcript of s1: its work cannot be counted, nor its start read
        (fx.ftd / "proj" / "s1.jsonl").unlink()
    if gate == "gone":
        fx.pointer(fx.state, "alpha-canonical", fx.T / "no-such-handoff.md", set_at)
    if gate == "newer":
        newer = fx.state / "handoff-staging" / ("%s-alpha-canonical-park.md" % gstamp(fx.now - 300))
        newer.parent.mkdir(parents=True, exist_ok=True)
        newer.write_text("newer\n")
    live = listing if listed else fx.agents("stopped-live.json", [])
    return {"FLEET_AGENTS_JSON_CMD": fx.cat(live), "FLEET_AGENTS_JSON_ALL_CMD": fx.cat(listing)}


NAMED = re.compile(r"fleet-canonicals (?:handoff alpha-canonical --set (?:<path-to-handoff>|[^ ,]+)"
                   r"|request (?:resume|refresh) alpha-canonical --reason '<why>'"
                   r"|(?:resume|refresh) alpha-canonical(?: --force '<why>')?)")


def advice_of(line):
    """The commands the line names, each cut to its verbs and flags."""
    def short(c):
        w = c.split()[1:]
        return ("request " if w[0] == "request" else "") + (w[1] if w[0] == "request" else w[0]) \
            + (" --force" if "--force" in w else "")
    return sorted(short(c) for c in NAMED.findall(line))


def expected_advice(listed, gate, transcript, sandbox):
    refresh = "request refresh" if sandbox else "refresh"
    resume = "request resume" if sandbox else "resume"
    # Outside a sandbox every refresh of an unlisted seat refuses until the next snapshot, so none is named.
    wait = not listed and not sandbox
    record = ["handoff"] if wait else ["handoff", refresh]
    if gate == "pass":
        return [] if wait else [refresh]
    if gate == "refuse":
        return [resume] if transcript else sorted(record)
    if gate in ("gone", "newer"):
        return sorted(record)
    ways = [resume] if transcript else []
    if listed:      # unlisted, `--force` refreshes nothing: the refresh refuses, or only the runner may make it
        ways.append("refresh --force")
    return sorted(ways)


def stopped_line(r, word):
    lines = [l for l in r.out.split("\n") if "alpha-canonical" in l and word in l]
    chk(len(lines) == 1, "one %s line" % word, r.out)
    return lines[0]


CASES = [(listed, gate, transcript, sandbox)
         for listed in (True, False) for gate in ("pass", "refuse", "cannot", "gone", "newer")
         for transcript, sandbox in ((True, False), (False, False), (True, True))]


@pytest.mark.parametrize("listed,gate,transcript,sandbox", CASES)
def test_status_and_up_name_commands_that_serve_a_stopped_seat(fx, listed, gate, transcript, sandbox):
    env = stopped_case(fx, listed, gate, transcript)
    if sandbox:
        (fx.proc / "1").mkdir()
        (fx.proc / "1" / "comm").write_text("bwrap\n")
    pointer = (fx.state / "alpha-canonical.handoff").read_text()
    want = expected_advice(listed, gate, transcript, sandbox)
    for args, word in ((("status",), "LISTED-STOPPED"), (("up", "--dry-run", "alpha-canonical"), "REFUSED")):
        line = stopped_line(fx.run(*args, env=env), word)
        chk(advice_of(line) == want, "%s names %s" % (args[0], want), line)
        if gate == "cannot" and want:
            chk(" if " in line, "and says when each is right", line)
        if gate == "gone":
            chk("missing file" in line, "and says the file is gone", line)
        if gate == "newer":
            chk("newer handoff" in line, "and says a newer handoff exists", line)
    chk((fx.state / "alpha-canonical.handoff").read_text() == pointer and fx.launches() == "", "nothing is written", "")


@pytest.mark.parametrize("listed,gate,transcript,sandbox", [c for c in CASES if expected_advice(*c)])
def test_each_command_a_stopped_seat_s_line_names_runs(fx, listed, gate, transcript, sandbox):
    env = dict(stopped_case(fx, listed, gate, transcript), FLEET_CLAUDE_CMD=command_stub(fx), FLEET_RESUME_WAIT="0",
               PIDDIR=fx.pids, FLEET_REFRESH_SNAPSHOT_WAIT="10")
    if sandbox:
        (fx.proc / "1").mkdir()
        (fx.proc / "1" / "comm").write_text("bwrap\n")
    line = stopped_line(fx.run("status", env=env), "LISTED-STOPPED")
    kept = {p: p.read_bytes() for p in [fx.T / "sessions.json", fx.T / "stopped-all.json", fx.T / "stopped-live.json",
                                        fx.state / "alpha-canonical.handoff"] if p.exists()}
    commands = NAMED.findall(line)
    record = [c for c in commands if " handoff " in c]
    for command in [c for c in commands if c not in record] or [None]:
        for p, data in kept.items():
            p.write_bytes(data)
        (fx.pids / "4999955.json").unlink(missing_ok=True)
        for queued in fx.T.rglob("*.request.json"):     # an earlier command's request is not this one's state
            queued.unlink()
        # A command for a terminal is run outside the sandbox; a request is made from inside it.
        shutil.rmtree(fx.proc / "1", ignore_errors=True)
        if sandbox and " request " in command:
            (fx.proc / "1").mkdir()
            (fx.proc / "1" / "comm").write_text("bwrap\n")
        for first in record:
            path = first.split("--set ")[1]
            if path == "<path-to-handoff>":
                path = str(fx.hdoc("alpha-recorded.md"))
            r = fx.run("handoff", "alpha-canonical", "--set", path, env=env)
            chk(r.rc == 0, "%s runs" % first, r.out)
        if command is None:     # only the recording: the line says to wait before the refresh
            continue
        words = shlex.split(command.replace("'<why>'", "why"))[1:]
        asking = env
        if words[0] == "request":       # asked from inside the seat's own session, whose name the queue reads
            (fx.T / "run" / "claude-usage").mkdir(parents=True, exist_ok=True)
            (fx.T / "run" / "claude-usage" / "sx.json").write_text('{"session_name": "alpha-canonical"}')
            asking = dict(env, XDG_RUNTIME_DIR=fx.T / "run", CLAUDE_CODE_SESSION_ID="sx")
        r = fx.run(*words, env=asking)
        chk(r.rc == 0, "%s runs" % command, "rc=%s: %s" % (r.rc, r.out))


@pytest.mark.parametrize("gate", ["cannot", "no-session", "no-start", "undated"])
def test_a_gate_that_cannot_compare_is_not_read_as_a_refusal(fx, gate):
    env = stopped_case(fx, gate != "no-session", gate)
    line = stopped_line(fx.run("status", env=env), "LISTED-STOPPED")
    chk("cannot tell" in line, "the line says the gate cannot tell", line)


def test_status_reads_the_full_listing_at_most_once(fx):
    env = stopped_case(fx, False, "pass")
    (fx.T / "sessions.json").write_text(json.dumps({"version": 1, "takenAt": fx.now, "seats": {
        n: {"state": "stopped", "why": "no process"} for n in ("alpha-canonical", "beta-canonical")}}))
    counted = fx.T / "counted-listing"      # the listing command is run without a shell
    counted.write_text("#!/bin/sh\necho read >> %s\nexec %s\n" % (fx.T / "reads.log", env["FLEET_AGENTS_JSON_ALL_CMD"]))
    counted.chmod(0o755)
    env["FLEET_AGENTS_JSON_ALL_CMD"] = str(counted)
    r = fx.run("status", env=env)
    chk(r.out.count("LISTED-STOPPED") == 2 and (fx.T / "reads.log").read_text() == "read\n", "one read", r.out)


@pytest.mark.parametrize("sandbox", [False, True])
def test_the_held_seats_line_names_what_starts_them_from_here(fx, sandbox):
    (fx.state / "resume-held").write_text("delta-canonical\n")
    if sandbox:
        (fx.proc / "1").mkdir()
        (fx.proc / "1" / "comm").write_text("bwrap\n")
    line = [l for l in fx.run("status").out.split("\n") if l.startswith("resume-at HELD")]
    want = "fleet-canonicals request up delta-canonical --reason" if sandbox else "fleet-canonicals up delta-canonical"
    chk(len(line) == 1 and want in line[0], "the line names %s" % want, str(line))


def test_init_up_with_a_kickoff_in_a_sandbox_names_the_request_that_carries_it(fx):
    (fx.proc / "1").mkdir()
    (fx.proc / "1" / "comm").write_text("bwrap\n")
    kickoff = fx.T / "kickoff.md"
    r = fx.run("init", "--up", "--handoff", kickoff, "theta-canonical")
    chk(r.rc != 0 and "fleet-canonicals request init theta-canonical --handoff %s" % kickoff in r.out,
        "the refusal names the kickoff", r.out)


def test_resume_at_in_a_sandbox_names_a_terminal(fx):
    (fx.proc / "1").mkdir()
    (fx.proc / "1" / "comm").write_text("bwrap\n")
    r = fx.run("resume-at", "--at", at_wall_clock(fx.now - 3600), timeout=60)
    chk(r.rc != 0 and "from a terminal" in r.out and "request up <seat>" in r.out and "one seat now" in r.out,
        "a terminal is the way, and a request only starts one seat now", r.out)


CLOSE_DEAF = """
import io, contextlib
mod.os.kill = lambda pid, sig: None
mod.time.sleep = lambda n: None
buf = io.StringIO()
with contextlib.redirect_stdout(buf):
    mod.close_one("x-canonical", "%d", "a1", 0, "stop", "stopping")
emit(buf.getvalue())
"""


def test_the_still_running_line_in_a_sandbox_names_a_terminal_or_the_queue(fx):
    (fx.proc / "1").mkdir()
    (fx.proc / "1" / "comm").write_text("bwrap\n")
    said = probe(fx, CLOSE_DEAF % P1)
    chk("from a terminal" in said and "fleet-canonicals request down x-canonical" in said, "where to run it", said)


@pytest.mark.parametrize("ran", ["never", "listed", "transcript"])
def test_refresh_with_no_handoff_names_the_verb_that_serves(fx, ran):
    name = "alpha-canonical" if ran == "listed" else "delta-canonical"
    (fx.state / (name + ".handoff")).unlink()
    if ran == "transcript":
        tdir = fx.ftd / "proj"
        tdir.mkdir(exist_ok=True)
        probe_dir = probe(fx, "emit(mod.launch_transcript_dir(%r))" % name)
        Path(probe_dir).mkdir(parents=True, exist_ok=True)
        (Path(probe_dir) / "dddd.jsonl").write_text("".join(json.dumps(line, separators=(",", ":")) + "\n" for line in (
            {"type": "agent-name", "agentName": name, "sessionId": "dddd"},
            {"type": "user", "isSidechain": False, "timestamp": iso(fx.now - 600)})))
    r = fx.run("refresh", name)
    chk(r.rc != 0 and "no handoff is recorded" in r.out and fx.launches() == "", "refresh refuses and starts nothing", r.out)
    init, resume = "fleet-canonicals init --up %s" % name in r.out, "fleet-canonicals resume %s" % name in r.out
    chk((init, resume) == (ran == "never", ran != "never"), "it names the verb that serves a seat that %s ran"
        % ("never" if ran == "never" else "has"), r.out)


# ---- up in a sandbox stops before it acts ----------------------------------------------------------------------

@pytest.mark.parametrize("args", [("up", "theta-canonical"), ("up",), ("start", "theta-canonical"),
                                  ("init", "--up", "theta-canonical"), ("resume-at",)],
                         ids=["up-name", "up-bare", "start", "init-up", "resume-at"])
def test_up_in_a_sandbox_stops_before_it_acts(fx, args):
    (fx.proc / "1").mkdir()
    (fx.proc / "1" / "comm").write_text("bwrap\n")
    (fx.T / "sessions.json").write_text(json.dumps(     # a seat the snapshot reads dead passed every check before
        {"version": 1, "takenAt": fx.now, "seats": {"theta-canonical": {"state": "dead", "why": "x"}}}))
    if args[0] == "init":
        (fx.state / "theta-canonical.handoff").unlink()
    before = sorted(str(p) for p in fx.state.rglob("*"))
    env = {"FLEET_AGENTS_JSON_CMD": fx.cat(fx.agents("none.json", []))}
    if args == ("resume-at",):
        args = ("resume-at", "--at", at_wall_clock(fx.now - 3600))
    r = fx.run(*args, env=env, timeout=60)
    asked = "request init" if args[0] == "init" else "request up"
    chk(r.rc != 0 and "sandbox" in r.out and "fleet-canonicals %s" % asked in r.out, "%s is refused, naming the runner" % args[0],
        "rc=%s: %s" % (r.rc, r.out))
    chk(fx.launches() == "" and sorted(str(p) for p in fx.state.rglob("*")) == before, "nothing was done", r.out)


def test_up_dry_run_still_works_in_a_sandbox(fx):
    (fx.proc / "1").mkdir()
    (fx.proc / "1" / "comm").write_text("bwrap\n")
    (fx.T / "sessions.json").write_text(json.dumps(
        {"version": 1, "takenAt": fx.now, "seats": {"theta-canonical": {"state": "dead", "why": "x"}}}))
    r = fx.run("up", "--dry-run", "theta-canonical", env={"FLEET_AGENTS_JSON_CMD": fx.cat(fx.agents("none.json", []))})
    chk("refused in a sandbox" not in r.out and fx.launches() == "", "up --dry-run is not refused for the sandbox", r.out)


# ---- a row whose process cannot be found is not proof that it ended --------------------------------------------

def no_pid_case(fx, verb):
    """close_case with a row that lists no pid, as Claude Code's rows are; returns (arguments, environment)."""
    args, env = close_case(fx, verb, P1)
    rows = json.loads((fx.T / "close.json").read_text())
    del rows[0]["pid"]
    fx.agents("close.json", rows)
    return args, env


def roster(fx, text):
    p = fx.T / "roster.json"
    p.write_text(text)
    return {"FLEET_DAEMON_ROSTER": p}


def unfindable(fx, how, pid):
    """A live process PID of session s1 that no pid record shows; returns (environment, what the line names)."""
    fx.live_holder(pid, "other-name", "s1")
    record = fx.pids / ("%s.json" % pid)
    if how == "half-written":
        record.write_text('{"pid": %d, "sess' % pid)
        return {}, str(record)
    if how == "unreadable":
        record.chmod(0)
        return {}, str(record)
    record.unlink()
    if how == "roster-worker":
        return roster(fx, json.dumps({"workers": {"a": {"sessionId": "s1"}}})), "roster"
    return roster(fx, "{"), "roster.json"


HOWS = ["half-written", "unreadable", "roster-worker", "roster-unreadable"]


@pytest.mark.parametrize("how", HOWS)
@pytest.mark.parametrize("verb", ["dedupe", "down", "refresh"])
def test_a_row_whose_process_cannot_be_found_is_kept(fx, verb, how):
    args, env = no_pid_case(fx, verb)
    with fx.sleeper() as (proc,):
        more, named = unfindable(fx, how, proc.pid)
        r = fx.run(*args, env=dict(env, **more))
        chk(proc.poll() is None, "the process runs on (control)", r.out)
    chk("rm aaa1" not in fx.launches() and r.rc != 0 and named in r.out,
        "%s keeps the row and names what it could not rule out" % verb, "rc=%s: %s" % (r.rc, r.out))


@pytest.mark.parametrize("how", HOWS)
def test_the_fork_s_close_keeps_a_row_whose_process_cannot_be_found(fx, rs, how):
    _verb, live, all_ = rs.after_fork()
    rs.arm(("fork", live, all_ + [rs.row("b2b2b2b2", None, 1000, sid="s1")]))
    with fx.sleeper() as (proc,):
        more, named = unfindable(fx, how, proc.pid)
        # A record that does not parse and reads as written after the snapshot refuses the fork before it starts,
        # which is not the close under test. So the record is dated before the snapshot here, whatever second the
        # snapshot and the record were written in.
        taken = int(time.time())
        (fx.T / "sessions.json").write_text(json.dumps({"version": 1, "takenAt": taken, "seats": {}}))
        record = fx.pids / ("%s.json" % proc.pid)
        if record.exists():     # the roster cases leave none
            os.utime(record, (taken - 1, taken - 1))
        r = rs.run("--fork", env=more)
    calls = rs.calls()
    chk("rm: rm b2b2b2b2" not in calls and r.rc != 0 and named in r.out, "the row is kept and the fork says so",
        "rc=%s: %s / %s" % (r.rc, calls, r.out))


@pytest.mark.parametrize("verb", ["dedupe", "down"])
def test_a_row_of_a_seat_that_is_gone_is_still_deleted_with_every_source_read(fx, verb):
    args, env = no_pid_case(fx, verb)
    (fx.pids / ("%s.json" % P2)).write_text("{")        # the unreadable record of a process that is gone
    env.update(roster(fx, json.dumps({"workers": {"a": {"sessionId": "another"}}})))
    r = fx.run(*args, env=env)
    chk("rm aaa1" in fx.launches() and r.rc == 0, "%s deletes the row" % verb, "rc=%s: %s" % (r.rc, r.out))


def two_processes(fx, procs):
    for p in procs:
        fx.live_holder(p.pid, "alpha-canonical", "s1")


@pytest.mark.parametrize("listed", ["row", "row-with-pid", "unlisted"])
@pytest.mark.parametrize("verb", ["dedupe", "down", "refresh"])
def test_every_process_of_a_session_is_stopped_before_its_row_goes(fx, verb, listed):
    if verb == "dedupe" and listed == "unlisted":
        pytest.skip("dedupe closes listed rows only")
    args, env = no_pid_case(fx, verb)
    with fx.sleeper(2) as procs:
        two_processes(fx, procs)
        rows = json.loads((fx.T / "close.json").read_text())
        if listed == "row-with-pid":
            rows[0]["pid"] = procs[0].pid
            fx.agents("close.json", rows)
        elif listed == "unlisted":      # the live listing omits it; the full one has its row
            env["FLEET_AGENTS_JSON_ALL_CMD"] = fx.cat(fx.agents("close-all.json", rows))
            fx.agents("close.json", [])
        r = fx.run(*args, env=env)
        time.sleep(0.2)
        chk([p.poll() is not None for p in procs] == [True, True], "both processes are stopped", r.out)


def test_the_row_stays_while_one_of_a_session_s_processes_lives(fx):
    tool, wenv = wrapped(fx)
    args, env = no_pid_case(fx, "down")
    with fx.sleeper(2) as procs:
        two_processes(fx, procs)
        r = fx.run(*args, tool=tool, env=dict(env, TEST_DEAF_PIDS=str(procs[1].pid), **wenv))
    chk("rm aaa1" not in fx.launches() and r.rc != 0, "the row is kept", "rc=%s: %s" % (r.rc, r.out))


@pytest.mark.parametrize("start", ["reused", "same"])
@pytest.mark.parametrize("row_pid", [False, True], ids=["row", "row-with-pid"])
def test_without_the_queue_a_record_s_start_time_says_whose_the_process_is(fx, row_pid, start):
    args, env = no_pid_case(fx, "down")
    env["FLEET_CANONICALS_QUEUE"] = fx.T / "no-such-queue"
    with fx.sleeper() as (proc,):
        fx.live_holder(proc.pid, "alpha-canonical", "s1")
        if start == "reused":
            record = fx.pids / ("%s.json" % proc.pid)
            record.write_text(record.read_text().replace('"777"', '"111"'))
        if row_pid:
            rows = json.loads((fx.T / "close.json").read_text())
            rows[0]["pid"] = proc.pid
            fx.agents("close.json", rows)
        r = fx.run(*args, env=env)
        time.sleep(0.2)
        signalled = proc.poll() is not None
    chk(signalled == (start == "same"), "only the session's own process is signalled", r.out)
    chk("rm aaa1" in fx.launches() and r.rc == 0, "the row is deleted", "rc=%s: %s" % (r.rc, r.out))


# ---- a live process that holds the seat's name keeps the row --------------------------------------------------
@pytest.mark.parametrize("sid", ["s-other", ""], ids=["another-id", "no-id"])
@pytest.mark.parametrize("row", ["no-pid", "live-pid"])
@pytest.mark.parametrize("verb", ["dedupe", "down", "refresh"])
def test_a_live_process_that_holds_the_name_keeps_the_row(fx, verb, row, sid):
    with fx.sleeper(2) as (own, holder):
        if row == "live-pid":
            args, env = close_case(fx, verb, own.pid)
        else:
            args, env = no_pid_case(fx, verb)
        fx.live_holder(holder.pid, "alpha-canonical", sid)
        r = fx.run(*args, env=env)
        chk(alive(holder.pid) or verb != "dedupe", "the holder gets no signal from dedupe", r.out)
    chk("rm aaa1" not in fx.launches(), "%s keeps the row" % verb, r.out)
    chk(r.rc != 0 and str(holder.pid) in r.out, "%s fails and names the process" % verb, "rc=%s: %s" % (r.rc, r.out))


def test_dedupe_closes_the_older_row_while_the_newer_session_holds_the_name(fx):
    args, env = no_pid_case(fx, "dedupe")
    with fx.sleeper(1) as (holder,):
        fx.live_holder(holder.pid, "alpha-canonical", "s9")         # the id of the newer row
        r = fx.run(*args, env=env)
    chk(r.rc == 0 and "rm aaa1" in fx.launches(), "the older row is closed", "rc=%s: %s" % (r.rc, r.out))


# ---- --stub replaces the pointer only once the seat is stopped ------------------------------------------------
def pointer_of(fx):
    return (fx.state / "alpha-canonical.handoff").read_text()


@pytest.mark.parametrize("verb", ["down", "refresh"])
def test_a_stub_is_recorded_only_once_the_seat_is_stopped(fx, verb):
    tool, wenv = wrapped(fx)
    args, env = close_case(fx, verb, P1)
    before = pointer_of(fx)
    r = fx.run(*args, "--stub", "why", tool=tool, env=dict(env, TEST_REFUSE_PIDS=str(P1), **wenv))
    chk(r.rc != 0 and pointer_of(fx) == before, "%s leaves the pointer alone" % verb, r.out)
    chk("handoff is unchanged" in r.out, "and says so", r.out)


def test_down_with_a_stub_records_it_once_the_seat_is_stopped(fx):
    args, env = no_pid_case(fx, "down")
    before = pointer_of(fx)
    r = fx.run(*args, "--stub", "why", env=env)
    chk(r.rc == 0 and "rm aaa1" in fx.launches() and pointer_of(fx) != before, "the stub is recorded", r.out)


def two_row_case(fx, blocked):
    """alpha with two listed rows and no live process; the roster lists a worker for BLOCKED's session."""
    args, env = no_pid_case(fx, "refresh")
    rows = json.loads((fx.T / "close.json").read_text())
    rows[0]["startedAt"] = 2000000
    rows.append(dict(rows[0], id="bbb2", sessionId="s2", startedAt=1000000))
    fx.ftd_from(fx.agents("close.json", rows))
    env.update(roster(fx, json.dumps({"workers": {"w": {"sessionId": blocked}}})))
    return args, env


@pytest.mark.parametrize("extra", [[], ["--stub", "why"], ["--dry-run"], ["--dry-run", "--stub", "why"]],
                         ids=["plain", "stub", "dry", "dry-stub"])
@pytest.mark.parametrize("blocked", ["s1", "s2"])
def test_refresh_deletes_no_row_when_another_would_be_kept(fx, blocked, extra):
    args, env = two_row_case(fx, blocked)
    before = pointer_of(fx)
    r = fx.run(*args, *extra, env=env)
    chk("rm " not in fx.launches() and "--bg" not in fx.launches(), "nothing is deleted or started", r.out)
    chk(r.rc != 0 and pointer_of(fx) == before and "roster" in r.out, "and the line says why", "rc=%s: %s" % (r.rc, r.out))
    if "--dry-run" in extra:
        chk("would keep" in r.out and "would start" not in r.out and "would write" not in r.out,
            "the rehearsal says that the row would be kept", r.out)


# ---- the request a line names is one that the runner takes from that reader -------------------------------------

ASKED = re.compile(r"fleet-canonicals (request (?:up|down|refresh|resume) \S+ --reason '<why>'(?: --as \S+)?)")
ASK_WHOM = re.compile(r"ask (\S+) to run it")


def reading_as(fx, who):
    """The environment of a command run inside the session named WHO; "" for a plain terminal."""
    if not who:
        return {}
    usage = fx.T / ("run-%s" % who)
    (usage / "claude-usage").mkdir(parents=True, exist_ok=True)
    (usage / "claude-usage" / "sx.json").write_text(json.dumps({"session_name": who}))
    return {"XDG_RUNTIME_DIR": usage, "CLAUDE_CODE_SESSION_ID": "sx"}


def refusals(fx, verb, name, requester, env):
    """What the runner's own checks of who may ask say of this request: None where they pass it."""
    code = ("from types import SimpleNamespace\n"
            "q = mod.queue_module()\n"
            "ctx = SimpleNamespace(cfg=q.config())\n"
            "req = %r\n"
            "emit(q.check_requester(req, ctx, None) or q.check_self_refresh(req, ctx, None))\n"
            % {"verb": verb, "name": name, "requester": requester})
    return probe(fx, code, env)


def queue_config(fx, text):
    p = fx.T / "queue-config"
    p.write_text(text)
    return {"FLEET_CANONICALS_CONFIG": p}


def sandbox_on(fx):
    (fx.proc / "1").mkdir(exist_ok=True)
    (fx.proc / "1" / "comm").write_text("bwrap\n")


def advice_case(fx, where):
    """Makes one line that advises a request about alpha (or zeta, or delta); returns (verb, seat, arguments,
    environment, the word the line holds)."""
    if where == "status":
        env = stopped_case(fx, True, "pass")
        return "refresh", "alpha-canonical", ("status",), env, "LISTED-STOPPED"
    if where == "held":
        (fx.state / "resume-held").write_text("delta-canonical\n")
        return "up", "delta-canonical", ("status",), {}, "resume-at HELD"
    if where in ("down", "refresh"):
        return where, "alpha-canonical", (where, "alpha-canonical"), dict(rost(fx)), "request queue"
    if where == "up":
        return "up", "alpha-canonical", ("up", "alpha-canonical"), {}, "Ask the runner"
    state = {"live": "live", "unknown": "unknown"}[where]
    (fx.T / "sessions.json").write_text(json.dumps(
        {"version": 1, "takenAt": fx.now, "seats": {"zeta-canonical": {"state": state, "why": "x"}}}))
    return "refresh", "zeta-canonical", ("refresh", "--dry-run", "zeta-canonical"), {}, "fleet-canonicals request"


@pytest.mark.parametrize("reader", ["beta-canonical", "director-canonical", "alpha-canonical", ""],
                         ids=["another-seat", "hub", "itself", "unnamed"])
@pytest.mark.parametrize("where", ["status", "held", "down", "refresh", "up", "live", "unknown"])
def test_the_request_a_line_names_is_one_the_runner_takes_from_its_reader(fx, where, reader):
    verb, seat, args, env, word = advice_case(fx, where)
    sandbox_on(fx)
    r = fx.run(*args, env=dict(env, **reading_as(fx, reader)))
    lines = r.out.split("\n")
    at = [i for i, l in enumerate(lines) if word in l]
    chk(at, "the line is there", r.out)
    said = "\n".join(lines[at[0]:])
    named = ASKED.search(said)
    chk(named, "it names a request", r.out)
    whom = ASK_WHOM.search(said)
    mine = reader and refusals(fx, verb, seat, reader, env) is None
    chk(bool(whom) == (not mine), "it says whom to ask exactly where the runner would not take it from the reader",
        "%r: %s" % (reader, r.out))
    asker = whom.group(1) if whom else reader
    chk(refusals(fx, verb, seat, asker, env) is None, "the runner takes it from %s" % asker, r.out)
    words = shlex.split(named.group(1).replace("'<why>'", "why"))
    r = fx.run(*words, env=dict(env, **reading_as(fx, asker)))
    chk(r.rc == 0, "and `request` queues it", "rc=%s: %s" % (r.rc, r.out))


def newer_record_case(fx):
    """zeta, dead in the snapshot, with a pid record that names it and started since."""
    (fx.T / "sessions.json").write_text(json.dumps(
        {"version": 1, "takenAt": fx.now - 30, "seats": {"zeta-canonical": {"state": "dead", "why": "x"}}}))
    (fx.pids / "9.json").write_text(json.dumps({"pid": P1, "name": "zeta-canonical", "startedAt": (fx.now - 10) * 1000}))


def test_a_plain_terminal_gets_the_whole_request(fx):
    newer_record_case(fx)
    r = fx.run("up", "--dry-run", "zeta-canonical")
    named = ASKED.search(r.out)
    chk(named and named.group(1).endswith(" --as director-canonical"), "the command says who asks", r.out)
    words = shlex.split(named.group(1).replace("'<why>'", "why"))
    r = fx.run(*words)
    chk(r.rc == 0, "it runs as printed", "rc=%s: %s" % (r.rc, r.out))
    chk(refusals(fx, "up", "zeta-canonical", "director-canonical", {}) is None, "and the runner takes it", "")


@pytest.mark.parametrize("config,verb", [("never-touch = alpha-canonical\n", "down"),
                                         ("request-any =\n", "refresh")], ids=["never-touch", "no-hub"])
def test_where_no_request_serves_the_line_says_so(fx, config, verb):
    sandbox_on(fx)
    r = fx.run(verb, "alpha-canonical", env=dict(queue_config(fx, config), **reading_as(fx, "alpha-canonical")))
    chk(r.rc != 0 and "No request serves" in r.out and not ASKED.search(r.out), "no command is named", r.out)


# ---- a refresh is named only where the runner would accept it ---------------------------------------------------

@pytest.mark.parametrize("gate", ["pass", "refuse", "cannot", "gone", "newer"])
def test_an_unlisted_stopped_seat_is_told_to_wait_for_the_next_snapshot(fx, gate):
    env = stopped_case(fx, False, gate, transcript=gate not in ("refuse", "cannot"))     # no `resume` to name
    for args, word in ((("status",), "LISTED-STOPPED"), (("up", "--dry-run", "alpha-canonical"), "REFUSED")):
        line = stopped_line(fx.run(*args, env=env), word)
        chk("request refresh" not in line and "canonicals refresh" not in line and "after the next snapshot" in line,
            "%s names no refresh, and says to wait" % args[0], line)


@pytest.mark.parametrize("state", ["stopped", "live", "unknown"])
@pytest.mark.parametrize("who", ["terminal", "runner"])
@pytest.mark.parametrize("extra", [[], ["--dry-run"]], ids=["real", "dry"])
@pytest.mark.parametrize("verb", ["down", "refresh"])
def test_outside_a_sandbox_a_refused_refresh_or_down_names_no_request(fx, verb, extra, who, state):
    if verb == "down" and who == "runner":
        pytest.skip("the runner's down does not read the snapshot")
    (fx.T / "sessions.json").write_text(json.dumps(
        {"version": 1, "takenAt": fx.now, "seats": {"zeta-canonical": {"state": state, "why": "x"}}}))
    env = {"FLEET_VERB_FROM_RUNNER": "1"} if who == "runner" else {}
    r = fx.run(verb, *extra, "zeta-canonical", env=env)
    chk(r.rc != 0 and "would start" not in r.out and "nothing to stop" not in r.out and fx.launches() == "",
        "%s is refused and calls nothing" % verb, r.out)
    chk("request " not in r.out and "after the next snapshot" in r.out, "so the line names the wait", r.out)


# ---- a row that lists a dead pid is checked as any other --------------------------------------------------------

@pytest.mark.parametrize("extra", [[], ["--dry-run"]], ids=["real", "dry"])
@pytest.mark.parametrize("verb", ["dedupe", "down", "refresh"])
def test_a_row_with_a_dead_pid_is_kept_while_the_roster_lists_its_session(fx, verb, extra):
    args, env = close_case(fx, verb, P1)
    env.update(roster(fx, json.dumps({"workers": {"w": {"sessionId": "s1"}}})))
    r = fx.run(*args, *extra, env=env)
    chk("rm aaa1" not in fx.launches() and "roster" in r.out, "%s keeps the row" % verb, r.out)
    if not (verb == "dedupe" and extra):     # dedupe's rehearsal exits 0
        chk(r.rc != 0 or extra and verb == "down", "and says it failed", "rc=%s: %s" % (r.rc, r.out))


@pytest.mark.parametrize("verb", ["dedupe", "down"])
def test_a_row_with_a_dead_pid_is_deleted_when_the_roster_does_not_list_it(fx, verb):
    args, env = close_case(fx, verb, P1)
    env.update(roster(fx, json.dumps({"workers": {"w": {"sessionId": "another"}}})))
    r = fx.run(*args, env=env)
    chk("rm aaa1" in fx.launches() and r.rc == 0, "%s deletes the row" % verb, "rc=%s: %s" % (r.rc, r.out))


# A session's process that, told to stop, leaves a record of another process of its session and goes.
SUCCESSOR = """import signal, sys, time
def stop(*_):
    with open(sys.argv[1], "w") as f:
        f.write(sys.argv[2])
    sys.exit(0)
signal.signal(signal.SIGTERM, stop)
print("ready", flush=True)
time.sleep(300)
"""


@pytest.mark.parametrize("verb", ["dedupe", "down", "refresh"])
def test_a_process_that_started_for_the_session_during_the_stop_keeps_the_row(fx, verb):
    with fx.sleeper() as (later,):
        fx.live_holder(later.pid, "other-name", "s1")
        record = fx.pids / ("%s.json" % later.pid)
        text = record.read_text()
        record.unlink()                  # not there until the first process is told to stop
        first = subprocess.Popen([sys.executable, "-c", SUCCESSOR, str(record), text], stdout=subprocess.PIPE, text=True)
        reaper = threading.Thread(target=first.wait, daemon=True)
        try:
            assert first.stdout.readline() == "ready\n"
            reaper.start()
            args, env = close_case(fx, verb, first.pid)
            r = fx.run(*args, env=env)
            chk(record.exists() and alive(later.pid), "the later process is there (control)", r.out)
        finally:
            first.kill()
            first.stdout.close()
    chk("rm aaa1" not in fx.launches() and r.rc != 0 and str(later.pid) in r.out,
        "%s keeps the row and names the process" % verb, "rc=%s: %s" % (r.rc, r.out))


# ---- a kept row names a way out ---------------------------------------------------------------------------------

@pytest.mark.parametrize("how", ["roster-worker", "roster-unreadable"])
@pytest.mark.parametrize("verb", ["dedupe", "down", "refresh"])
def test_a_row_kept_for_the_roster_names_the_command_that_deletes_it(fx, verb, how):
    args, env = no_pid_case(fx, verb)
    env.update(roster(fx, json.dumps({"workers": {"a": {"sessionId": "s1"}}}) if how == "roster-worker" else "{"))
    r = fx.run(*args, env=env)
    chk(r.rc != 0 and "`claude rm aaa1`" in r.out, "%s names the way out" % verb, "rc=%s: %s" % (r.rc, r.out))


@pytest.mark.parametrize("verb", ["dedupe", "down", "refresh"])
def test_a_record_whose_name_is_no_number_is_named_with_what_to_do(fx, verb):
    args, env = no_pid_case(fx, verb)
    bad = fx.pids / "notes.json"
    bad.write_text("{")
    r = fx.run(*args, env=env)
    chk("rm aaa1" not in fx.launches() and r.rc != 0 and str(bad) in r.out and "move that file out of" in r.out,
        "%s says what to do with the file" % verb, "rc=%s: %s" % (r.rc, r.out))
    bad.rename(fx.T / "notes.json")
    r = fx.run(*args, env=env)
    chk("rm aaa1" in fx.launches(), "and that works", "rc=%s: %s" % (r.rc, r.out))


# ---- after a stop, the daemon's roster is asked for the row's session before the row goes -----------------------

def rm_sees_roster(fx, env):
    """A `claude` that keeps what the roster held each time `rm` was called, then does what the case's does."""
    stub = fx.T / "roster-at-rm"
    stub.write_text('#!/bin/sh\n[ "$1" = rm ] && cat "%s" > "%s" 2>/dev/null\nexec "%s" "$@"\n'
                    % (fx.T / "roster.json", fx.T / "at-rm.json", fx.env["FLEET_CLAUDE_CMD"]))
    stub.chmod(0o755)
    return dict(env, FLEET_CLAUDE_CMD=stub)


def worker(sid):
    return json.dumps({"workers": {"w": {"sessionId": sid}}})


@contextlib.contextmanager
def later(seconds, what):
    t = threading.Timer(seconds, what)
    t.start()
    try:
        yield
    finally:
        t.cancel()
        t.join()


@contextlib.contextmanager
def after_end(proc, seconds, what):
    """WHAT, SECONDS after PROC has ended: by then the tool, which polls each second, has had its first look."""
    def run():
        with contextlib.suppress(subprocess.TimeoutExpired):
            proc.wait(timeout=120)
            time.sleep(seconds)
            what()
    t = threading.Thread(target=run)
    t.start()
    try:
        yield
    finally:
        t.join()


@pytest.mark.parametrize("verb", ["dedupe", "down", "refresh"])
def test_a_roster_that_lags_after_a_stop_is_waited_for(fx, verb):
    with fx.sleeper() as (proc,):
        args, env = close_case(fx, verb, proc.pid)
        env = rm_sees_roster(fx, dict(env, FLEET_ROSTER_WAIT="30", **roster(fx, worker("s1"))))
        with after_end(proc, 3, lambda: (fx.T / "roster.json").write_text(worker("another"))):
            r = fx.run(*args, env=env)
    chk("rm aaa1" in fx.launches() and (fx.T / "at-rm.json").read_text() == worker("another"),
        "%s deletes the row once the roster has cleared, not before" % verb, "rc=%s: %s" % (r.rc, r.out))


@pytest.mark.parametrize("verb,listing", [(v, l) for v in ("dedupe", "down", "refresh") for l in ("stays", "unreadable")
                                          if (v, l) != ("refresh", "unreadable")])    # refused before the stop, below
def test_a_roster_that_does_not_clear_keeps_the_row_of_a_stopped_process(fx, verb, listing):
    with fx.sleeper() as (proc,):
        args, env = close_case(fx, verb, proc.pid)
        env.update(FLEET_ROSTER_WAIT="1", **roster(fx, worker("s1") if listing == "stays" else "{"))
        r = fx.run(*args, env=env)
        chk(proc.wait(timeout=10) is not None, "the process was stopped (control)", r.out)
    chk("rm aaa1" not in fx.launches() and r.rc != 0 and "`claude rm aaa1`" in r.out,
        "%s keeps the row and says how to delete it" % verb, "rc=%s: %s" % (r.rc, r.out))
    chk("has ended" in r.out and "not stopped" not in r.out, "and says that the process ended", r.out)


def test_the_roster_is_not_waited_for_when_it_does_not_list_the_session(fx):
    with fx.sleeper() as (proc,):
        args, env = close_case(fx, "down", proc.pid)
        env.update(FLEET_ROSTER_WAIT="120", **roster(fx, worker("another")))
        r = fx.run(*args, env=env, timeout=60)
    chk("rm aaa1" in fx.launches() and r.rc == 0, "the row is deleted at once", "rc=%s: %s" % (r.rc, r.out))


def test_the_pid_records_are_read_again_after_the_roster_wait(fx):
    with fx.sleeper(2) as (own, successor):
        args, env = close_case(fx, "down", own.pid)
        env.update(FLEET_ROSTER_WAIT="30", **roster(fx, worker("s1")))

        def appear():
            fx.live_holder(successor.pid, "other-name", "s1")
            (fx.T / "roster.json").write_text(worker("another"))
        with after_end(own, 3, appear):
            r = fx.run(*args, env=env)
    chk("rm aaa1" not in fx.launches() and str(successor.pid) in r.out, "the row is kept for the new process",
        "rc=%s: %s" % (r.rc, r.out))


def test_the_fork_s_close_asks_the_roster_after_its_stop(fx, rs):
    _verb, live, all_ = rs.after_fork()
    rs.arm(("fork", live, all_ + [rs.row("b2b2b2b2", None, 1000, sid="s1")]))
    with fx.sleeper() as (proc,):
        fx.live_holder(proc.pid, "one-canonical", "s1")
        r = rs.run("--fork", env=dict(FLEET_ROSTER_WAIT="1", **roster(fx, worker("s1"))))
    chk("rm: rm b2b2b2b2" not in rs.calls() and r.rc != 0 and "`claude rm b2b2b2b2`" in r.out, "the row is kept",
        "rc=%s: %s" % (r.rc, r.out))


# ---- a roster entry that names a pid counts only while that process runs ---------------------------------------

def entry(pid=None, sid="s1", **more):
    """A roster whose one worker is SID's, naming PID when given."""
    w = dict(sessionId=sid, **more)
    if pid is not None:
        w["pid"] = pid
    return json.dumps({"workers": {"w": w}})


def proc_entry(fx, pid, start="777"):
    """PID's /proc entry alone: a live process that no pid record names."""
    (fx.proc / str(pid)).mkdir(parents=True, exist_ok=True)
    (fx.proc / str(pid) / "stat").write_text("%s (claude) S 1 1 1 0 -1 0 0 0 0 0 0 0 0 0 20 0 1 0 %s 1 1\n" % (pid, start))


def stoppable(fx, verb, pid):
    """close_case, where `refresh` can go on to start the seat: `rm` empties the listing."""
    args, env = close_case(fx, verb, pid)
    if verb == "refresh":
        env = dict(env, FLEET_CLAUDE_CMD=command_stub(fx), FLEET_AGENTS_JSON_CMD=fx.cat(fx.T / "close.json"))
    return args, env


def removed(fx):
    return "rm aaa1" in fx.launches() + called(fx)


def started(fx):
    return "--bg" in fx.launches() + called(fx)


@pytest.mark.parametrize("which", ["the-stopped-one", "another-ended"])
@pytest.mark.parametrize("verb", ["dedupe", "down", "refresh"])
def test_a_roster_entry_whose_process_has_ended_is_stale(fx, verb, which):
    with fx.sleeper() as (proc,):
        args, env = stoppable(fx, verb, proc.pid)
        env.update(FLEET_ROSTER_WAIT="120", **roster(fx, entry(proc.pid if which == "the-stopped-one" else P2)))
        r = fx.run(*args, env=env, timeout=60)
    chk(removed(fx) and r.rc == 0, "%s deletes the row at once" % verb, "rc=%s: %s" % (r.rc, r.out))
    chk(re.search(r"daemon roster: .*named a pid.*judged stale after 0\.\ds", r.out), "and says what it saw", r.out)
    if verb == "refresh":
        chk(started(fx), "and starts the seat", r.out)


@pytest.mark.parametrize("how", ["own-start", "no-proc-entry"])
@pytest.mark.parametrize("verb", ["dedupe", "down", "refresh"])
def test_a_live_pid_that_only_the_roster_lists_keeps_the_row(fx, verb, how):
    with fx.sleeper(2) as (own, successor):
        args, env = stoppable(fx, verb, own.pid)
        more = {}
        if how == "own-start":
            proc_entry(fx, successor.pid)
            more = {"procStart": "777"}
        env.update(FLEET_ROSTER_WAIT="1", **roster(fx, entry(successor.pid, **more)))
        r = fx.run(*args, env=env)
        chk(successor.poll() is None, "the other process gets no signal (control)", r.out)
    chk(not removed(fx) and not started(fx) and r.rc != 0, "%s keeps the row" % verb, "rc=%s: %s" % (r.rc, r.out))
    chk(("a second `refresh` works once the roster has cleared" in r.out) == (verb == "refresh"),
        "refresh says that a second one works", r.out)
    chk("judged stale" not in r.out and "cleared after" not in r.out, "no line says that the roster let go", r.out)


@pytest.mark.parametrize("pid", [None, "123", True, 0, 1, 10 ** 30],
                         ids=["none", "string", "bool", "zero", "one", "huge"])
def test_a_roster_entry_with_no_usable_pid_is_waited_for_and_keeps_the_row(fx, pid):
    with fx.sleeper() as (proc,):
        args, env = close_case(fx, "down", proc.pid)
        env.update(FLEET_ROSTER_WAIT="1", **roster(fx, entry(pid)))
        r = fx.run(*args, env=env)
    chk(not removed(fx) and r.rc != 0 and "`claude rm aaa1`" in r.out, "the row is kept", "rc=%s: %s" % (r.rc, r.out))


@pytest.mark.parametrize("start", ["reused", "same"])
@pytest.mark.parametrize("verb", ["dedupe", "down", "refresh"])
def test_a_roster_pid_that_another_program_now_holds_is_stale_where_the_start_time_tells(fx, verb, start):
    with fx.sleeper(2) as (own, other):
        args, env = stoppable(fx, verb, own.pid)
        proc_entry(fx, other.pid)
        env.update(FLEET_ROSTER_WAIT="1", **roster(fx, entry(other.pid, procStart="111" if start == "reused" else "777")))
        r = fx.run(*args, env=env)
        chk(other.poll() is None, "the other program gets no signal (control)", r.out)
    chk(removed(fx) == (start == "reused"), "%s deletes the row only for a reused pid" % verb,
        "rc=%s: %s" % (r.rc, r.out))


@pytest.mark.parametrize("named", [True, False], ids=["pid", "no-pid"])
def test_a_roster_entry_that_clears_is_reported_with_the_wait(fx, named):
    with fx.sleeper(2) as (own, other):
        args, env = close_case(fx, "down", own.pid)
        proc_entry(fx, other.pid)
        env.update(FLEET_ROSTER_WAIT="30", **roster(fx, entry(other.pid if named else None)))
        with after_end(own, 3, lambda: (fx.T / "roster.json").write_text(worker("another"))):
            r = fx.run(*args, env=env)
    said = re.search(r"daemon roster: .*named (a|no) pid.*cleared after (\d+\.\d)s", r.out)
    chk(removed(fx) and said and said.group(1) == ("a" if named else "no") and float(said.group(2)) >= 0.5,
        "one line gives the wait and whether a pid was named", r.out)
    chk(len([l for l in r.out.split("\n") if "daemon roster:" in l]) == 1, "one line", r.out)


def no_session_id(fx):
    rows = json.loads((fx.T / "close.json").read_text())
    del rows[0]["sessionId"]
    fx.agents("close.json", rows)


BLOCKERS = ["roster-unreadable", "no-session-id"]


def blocked_case(fx, verb, pid, what):
    args, env = stoppable(fx, verb, pid)
    if what == "no-session-id":
        no_session_id(fx)
    env.update(FLEET_RECORD_WAIT="0.3", FLEET_ROSTER_WAIT="1",
               **roster(fx, "{" if what == "roster-unreadable" else worker("another")))
    return args, env


@pytest.mark.parametrize("extra", [[], ["--dry-run"], ["--stub", "why"]], ids=["real", "dry", "stub"])
@pytest.mark.parametrize("what", BLOCKERS)
def test_refresh_stops_nothing_where_the_roster_would_keep_the_row_for_certain(fx, what, extra):
    with fx.sleeper() as (proc,):
        args, env = blocked_case(fx, "refresh", proc.pid, what)
        if what == "no-session-id" and "--stub" not in extra:
            extra = [*extra, "--force"]     # the gate cannot count the work of a session with no id
        before = pointer_of(fx)
        r = fx.run(*args, *extra, env=env)
        time.sleep(0.2)
        chk(proc.poll() is None, "no signal is sent", r.out)
    chk(r.rc != 0 and not removed(fx) and not started(fx) and pointer_of(fx) == before, "nothing changes",
        "rc=%s: %s" % (r.rc, r.out))
    chk("Nothing was stopped, changed or started" in r.out and "run this again" in r.out
        and ("roster.json" if what == "roster-unreadable" else "claude rm aaa1") in r.out, "and it says what to do", r.out)
    chk("To start" not in r.out, "no start command where nothing was stopped", r.out)


@pytest.mark.parametrize("what", BLOCKERS)
@pytest.mark.parametrize("verb", ["dedupe", "down"])
def test_down_and_dedupe_still_stop_where_refresh_refuses(fx, verb, what):
    with fx.sleeper() as (proc,):
        args, env = blocked_case(fx, verb, proc.pid, what)
        if what == "no-session-id" and verb == "down":
            args += ("--force",)
        r = fx.run(*args, env=env)
        chk(proc.wait(timeout=10) is not None, "the process is stopped", r.out)
    chk(not removed(fx) and r.rc != 0, "and the row is kept", "rc=%s: %s" % (r.rc, r.out))


def test_refresh_with_no_roster_stops_a_row_with_no_session_id(fx):
    with fx.sleeper() as (proc,):
        args, env = stoppable(fx, "refresh", proc.pid)
        no_session_id(fx)
        r = fx.run(*args, "--force", env=env)
    chk(removed(fx) and started(fx) and r.rc == 0, "refreshed", "rc=%s: %s" % (r.rc, r.out))


def test_refresh_waits_for_a_roster_that_is_being_written(fx):
    with fx.sleeper() as (proc,):
        args, env = stoppable(fx, "refresh", proc.pid)
        env.update(FLEET_RECORD_WAIT="30", **roster(fx, "{"))
        with later(1.0, lambda: (fx.T / "roster.json").write_text(worker("another"))):
            r = fx.run(*args, env=env)
    chk(removed(fx) and started(fx) and r.rc == 0, "it goes on once the roster reads", "rc=%s: %s" % (r.rc, r.out))


# ---- the entry as the daemon writes it: the session's own process, and the parent that holds its terminal ------

def real_entry(repl=None, parent=None, sid="s1", **more):
    """A roster whose one worker is SID's: `replPid` is the session's own process, `pid` its parent."""
    w = dict(sessionId=sid, **more)
    w.update({k: v for k, v in (("replPid", repl), ("pid", parent)) if v is not None})
    return json.dumps({"workers": {"w": w}})


# What the daemon also keeps in an entry, with stand-in values.
ENTRY_SECRETS = {"rvAuth": "stand-in-rv-auth", "ptyAuth": "stand-in-pty-auth",
                 "dispatch": {"env": {"STAND_IN_NAME": "stand-in-env-value"}}}


@pytest.mark.parametrize("parent", ["ended", "live"])
@pytest.mark.parametrize("verb", ["dedupe", "down", "refresh"])
def test_an_entry_whose_session_process_has_ended_is_stale_whatever_its_parent_does(fx, verb, parent):
    """The parent is the one the entry named while the session ran, so it is the old parent, which may outlive
    the session for a while. A parent that was not there before is the case below, and keeps the row."""
    with fx.sleeper(2) as (own, holder):
        args, env = stoppable(fx, verb, own.pid)
        env.update(FLEET_ROSTER_WAIT="120", **roster(fx, real_entry(
            own.pid, holder.pid if parent == "live" else P2, **ENTRY_SECRETS)))
        r = fx.run(*args, env=env, timeout=60)
        chk(holder.poll() is None, "the parent gets no signal (control)", r.out)
    chk(removed(fx) and r.rc == 0 and "judged stale after 0." in r.out, "%s deletes the row at once" % verb,
        "rc=%s: %s" % (r.rc, r.out))
    chk("stand-in" not in r.out, "nothing else of the entry is printed", r.out)


@pytest.mark.parametrize("parent", ["ended", "live"])
@pytest.mark.parametrize("verb", ["dedupe", "down", "refresh"])
def test_a_session_that_came_back_with_a_new_process_keeps_the_row(fx, verb, parent):
    with fx.sleeper(3) as (own, back, holder):
        args, env = stoppable(fx, verb, own.pid)
        env.update(FLEET_ROSTER_WAIT="1", **roster(fx, real_entry(
            back.pid, holder.pid if parent == "live" else P2, **ENTRY_SECRETS)))
        r = fx.run(*args, env=env)
        chk(back.poll() is None, "it gets no signal (control)", r.out)
    chk(not removed(fx) and not started(fx) and r.rc != 0, "%s keeps the row" % verb, "rc=%s: %s" % (r.rc, r.out))
    chk("stand-in" not in r.out, "and prints nothing else of the entry", r.out)


@pytest.mark.parametrize("repl", [None, "not-a-number"], ids=["none-yet", "unusable"])
def test_an_entry_with_no_session_process_is_judged_by_its_parent_only_where_none_is_named(fx, repl):
    with fx.sleeper(2) as (own, holder):
        args, env = close_case(fx, "down", own.pid)
        env.update(FLEET_ROSTER_WAIT="1", **roster(fx, real_entry(repl, holder.pid if repl is None else P2)))
        r = fx.run(*args, env=env)
    chk(not removed(fx) and r.rc != 0, "the row is kept", "rc=%s: %s" % (r.rc, r.out))


@pytest.mark.parametrize("start", ["reused", "same"])
def test_the_session_process_is_told_apart_by_its_own_start_time(fx, start):
    with fx.sleeper(2) as (own, other):
        args, env = close_case(fx, "down", own.pid)
        proc_entry(fx, other.pid)
        env.update(FLEET_ROSTER_WAIT="1", **roster(fx, real_entry(
            other.pid, P2, replProcStart="111" if start == "reused" else "777", procStart="999")))
        r = fx.run(*args, env=env)
    chk(removed(fx) == (start == "reused"), "the row goes only for a reused pid", "rc=%s: %s" % (r.rc, r.out))


# ---- the daemon starts a signaled session again after 10 s unless `claude rm` ran first -------------------------

# Writes when it got TERM to the file it is given, and ends the number of seconds after that.
SLOW_TO_END = """
import signal, sys, time
def told(*_):
    with open(sys.argv[1], "w") as f:
        f.write(repr(time.time()))
    time.sleep(float(sys.argv[2]))
    sys.exit(0)
signal.signal(signal.SIGTERM, told)
print("ready", flush=True)
time.sleep(300)
"""


@contextlib.contextmanager
def slow_to_end(fx, seconds):
    """A process that takes SECONDS to end on TERM, and the file that gets the time of the signal."""
    at = fx.T / "term-at"
    p = subprocess.Popen([sys.executable, "-c", SLOW_TO_END, str(at), str(seconds)], stdout=subprocess.PIPE, text=True)
    try:
        assert p.stdout.readline() == "ready\n"
        threading.Thread(target=p.wait, daemon=True).start()
        yield p, at
    finally:
        p.kill()
        p.stdout.close()


@pytest.mark.parametrize("seconds", [0, 4.3], ids=["quick", "full-polls"])
def test_the_wait_for_the_roster_is_counted_from_the_signal_and_ends_before_the_session_is_back(fx, seconds):
    with slow_to_end(fx, seconds) as (own, at):
        args, env = close_case(fx, "down", own.pid)
        env.update(roster(fx, real_entry()))     # names no process, and never clears
        r = fx.run(*args, env=env)
        ran = time.time() - float(at.read_text())
    chk(not removed(fx) and r.rc != 0, "the row is kept (control)", "rc=%s: %s" % (r.rc, r.out))
    chk(ran < 8, "the run is over within 8 s of the signal", "%.1fs: %s" % (ran, r.out))


@pytest.mark.parametrize("verb", ["dedupe", "down", "refresh"])
def test_the_row_is_deleted_within_8_seconds_of_the_signal(fx, verb):
    with slow_to_end(fx, 4.3) as (own, at):
        args, env = stoppable(fx, verb, own.pid)
        rm_at = fx.T / "rm-at"
        stub = fx.T / "timed-rm"
        stub.write_text('#!/bin/sh\n[ "$1" = rm ] && "%s" -c "import time; print(time.time())" > "%s"\nexec "%s" "$@"\n'
                        % (sys.executable, rm_at, env.get("FLEET_CLAUDE_CMD") or fx.env["FLEET_CLAUDE_CMD"]))
        stub.chmod(0o755)
        env.update(FLEET_CLAUDE_CMD=stub, **roster(fx, real_entry(own.pid, P2)))
        r = fx.run(*args, env=env)
        ran = float(rm_at.read_text()) - float(at.read_text())
    chk(ran < 8, "`claude rm` ran in time", "%.1fs: %s" % (ran, r.out))


# A session that comes back between the look at the records and `claude rm`, after a stop that took past the wait.
LATE_PY = """
import importlib.machinery, importlib.util, sys, time
loader = importlib.machinery.SourceFileLoader("fleet_canonicals_entry", sys.argv[1])
mod = importlib.util.module_from_spec(importlib.util.spec_from_loader(loader.name, loader))
loader.exec_module(mod)
looked = mod.kept_by
def kept_by(*a, **k):
    with open(sys.argv[2], "w") as f:
        f.write(sys.argv[3])
    return looked(*a, **k)
mod.kept_by = kept_by
mod.SESSION_OF["aaa1"] = "s1"
print("why: %s" % mod.roster_after_stop("alpha-canonical", "aaa1", "4999911", [], "down", time.monotonic() - 20, []))
"""


def test_a_late_stop_looks_at_the_roster_again_right_before_the_row_goes(fx):
    with fx.sleeper() as (back,):
        e = dict(fx.env, FLEET_CANONICALS_QUEUE=str(BIN / "executable_fleet-canonicals-queue"),
                 **{k: str(v) for k, v in roster(fx, worker("another")).items()})
        p = subprocess.run([sys.executable, "-c", LATE_PY, str(TOOL), str(fx.T / "roster.json"),
                            real_entry(back.pid, P2)], stdin=subprocess.DEVNULL, capture_output=True, text=True, env=e,
                           timeout=60)
    chk("why: " in p.stdout and "lists a worker for session s1" in p.stdout, "the row is kept", p.stdout + p.stderr[-600:])


# ---- a refresh that stopped the seat and did not start it ends with the command that does ------------------------

def last_line(r):
    return r.out.split("\n")[-1].strip()


def run_printed(fx, r, env):
    words = shlex.split(last_line(r))
    chk(words[0] == "fleet-canonicals", "the last line is a command", r.out)
    return fx.run(*words[1:], env=env)


@pytest.mark.parametrize("flags", [[], ["--force", "it's parked"], ["--stub", "nothing to hand over"]],
                         ids=["plain", "force", "stub"])
def test_the_command_a_stopped_refresh_prints_starts_the_seat(fx, flags):
    with fx.sleeper() as (proc,):
        args, env = stoppable(fx, "refresh", proc.pid)
        env.update(FLEET_ROSTER_WAIT="1", **roster(fx, worker("s1")))
        r = fx.run(*args, *flags, env=env)
        chk(proc.wait(timeout=10) is not None and r.rc != 0 and not started(fx), "stopped, not started", r.out)
    chk(shlex.split(last_line(r)) == ["fleet-canonicals", "refresh", "alpha-canonical", *flags],
        "the last line repeats the command", r.out)
    (fx.T / "roster.json").write_text(worker("another"))
    again = run_printed(fx, r, env)
    chk(again.rc == 0 and started(fx), "and it brings the seat up", "rc=%s: %s" % (again.rc, again.out))


def test_a_refresh_the_runner_runs_prints_a_request(fx):
    with fx.sleeper() as (proc,):
        args, env = stoppable(fx, "refresh", proc.pid)
        env.update(FLEET_ROSTER_WAIT="1", **roster(fx, worker("s1")))
        r = fx.run(*args, env=dict(env, FLEET_VERB_FROM_RUNNER="1", FLEET_VERB_MESSAGE_FROM="director-canonical"))
    chk(r.rc != 0 and last_line(r).startswith("fleet-canonicals request refresh alpha-canonical --reason ")
        and last_line(r).endswith(" --as director-canonical") and "<why>" not in last_line(r),
        "the last line is a whole request", r.out)
    queued = run_printed(fx, r, env)
    chk(queued.rc == 0 and "queued" in queued.out, "and `request` takes it", "rc=%s: %s" % (queued.rc, queued.out))


def test_a_refresh_whose_launch_fails_after_the_stop_prints_the_command(fx):
    with fx.sleeper() as (proc,):
        args, env = stoppable(fx, "refresh", proc.pid)
        r = fx.run(*args, env=dict(env, FLEET_REFRESH_SNAPSHOT_WAIT="0",
                                   FLEET_AGENTS_JSON_CMD=fx.cat(fx.T / "close.json"),
                                   FLEET_CLAUDE_CMD=failing_launch(fx)))
        chk(proc.wait(timeout=10) is not None, "stopped (control)", r.out)
    chk(r.rc != 0 and last_line(r).startswith("fleet-canonicals refresh alpha-canonical --force "),
        "the last line is the command", r.out)
    again = run_printed(fx, r, env)
    chk(again.rc == 0 and started(fx), "and it brings the seat up", "rc=%s: %s" % (again.rc, again.out))


def failing_launch(fx):
    """A `claude` whose `rm` works and whose launch fails."""
    stub = fx.T / "failing-launch"
    stub.write_text("""#!/bin/sh
[ "$1" = --help ] && { echo "  --append-system-prompt-file <file>"; exit 0; }
[ "$1" = rm ] && exec '%s' "$@"
exit 7
""" % command_stub(fx))
    stub.chmod(0o755)
    return stub


# ---- --stub and a live process that no list shows --------------------------------------------------------------

@pytest.mark.parametrize("extra", [[], ["--dry-run"]], ids=["real", "dry"])
@pytest.mark.parametrize("snapshot", ["lacks", "dead"])
def test_refresh_with_a_stub_refuses_a_holder_with_no_session_id_before_it_writes(fx, snapshot, extra):
    seats = {"alpha-canonical": {"state": "dead", "why": "x"}} if snapshot == "dead" else {}
    (fx.T / "sessions.json").write_text(json.dumps({"version": 1, "takenAt": fx.now, "seats": seats}))
    fx.agents("agents.json", [])
    before = pointer_of(fx)
    with fx.sleeper() as (holder,):
        fx.live_holder(holder.pid, "alpha-canonical", "")
        r = fx.run("refresh", "alpha-canonical", "--stub", "why", *extra)
    chk(pointer_of(fx) == before and r.rc != 0 and str(holder.pid) in r.out and "handoff is unchanged" in r.out
        and "would start" not in r.out and fx.launches() == "", "refused before the stub",
        "rc=%s: %s" % (r.rc, r.out))


# ---- the lines for a holder that no list shows ------------------------------------------------------------------

def test_the_line_for_a_live_holder_names_what_ends_the_state(fx):
    args, env = no_pid_case(fx, "down")
    with fx.sleeper() as (holder,):
        fx.live_holder(holder.pid, "alpha-canonical", "s-other")
        r = fx.run(*args, env=env)
    chk("once it has ended by itself" in r.out and "do not stop it" in r.out
        and str(fx.pids / ("%s.json" % holder.pid)) in r.out, "the line names the end and the record", r.out)
    chk("kill" not in r.out, "and tells nobody to kill it", r.out)


def old_record(fx, pid, **keys):
    """A record naming alpha under another session id for process PID, written long before that process started."""
    fx.live_holder(pid, "alpha-canonical", "s-other")
    p = fx.pids / ("%s.json" % pid)
    p.write_text(json.dumps(dict(json.loads(p.read_text()), **keys)))


@pytest.mark.parametrize("extra", [[], ["--dry-run"]], ids=["real", "dry"])
def test_a_holder_only_suspected_to_be_another_program_keeps_the_row_and_is_not_called_live(fx, extra):
    args, env = no_pid_case(fx, "down")
    env["FLEET_PROC_ROOT"] = fx.T / "no-proc"       # as on a system with no /proc
    with fx.sleeper() as (holder,):
        old_record(fx, holder.pid, startedAt=1000000)
        r = fx.run(*args, *extra, env=env)
    chk("rm aaa1" not in fx.launches() and str(holder.pid) in r.out and "may be another program" in r.out,
        "the row is kept, in doubt", "rc=%s: %s" % (r.rc, r.out))
    chk("a live process holds the name" not in r.out, "and no live holder is claimed", r.out)


def test_a_holder_whose_start_time_shows_another_program_keeps_nothing(fx):
    args, env = no_pid_case(fx, "down")
    with fx.sleeper() as (holder,):
        old_record(fx, holder.pid, procStart="111")
        r = fx.run(*args, env=env)
    chk("rm aaa1" in fx.launches() and r.rc == 0, "the row is deleted (control)", "rc=%s: %s" % (r.rc, r.out))


# ---- a half-written record is seen before the stop --------------------------------------------------------------

def half_written(fx, pid):
    """The path of a record for the running process PID, not there yet, with its entry in the fixture's /proc."""
    fx.live_holder(pid, "other-name", "s9")
    (fx.pids / ("%s.json" % pid)).unlink()
    return fx.pids / ("%s.json" % pid)


@pytest.mark.parametrize("verb", ["dedupe", "down", "refresh"])
def test_a_record_that_stays_half_written_is_seen_before_anything_is_stopped(fx, verb):
    with fx.sleeper(2) as (own, other):
        args, env = close_case(fx, verb, own.pid)
        half_written(fx, other.pid).write_text("{")
        r = fx.run(*args, env=env)
        time.sleep(0.2)
        chk(own.poll() is None, "%s stops nothing" % verb, r.out)
    chk("rm aaa1" not in fx.launches() and r.rc != 0 and str(fx.pids / ("%s.json" % other.pid)) in r.out,
        "and names the record", "rc=%s: %s" % (r.rc, r.out))


@pytest.mark.parametrize("verb", ["dedupe", "down", "refresh"])
def test_a_record_half_written_for_a_moment_is_read_again(fx, verb):
    with fx.sleeper() as (other,):
        record = half_written(fx, other.pid)

        def mend():     # half-written from the moment of the stop, whole three seconds later
            end = time.monotonic() + 60
            while not record.exists() and time.monotonic() < end:
                time.sleep(0.05)
            time.sleep(3)       # past the verb's own one-second poll for the stopped process
            record.write_text(json.dumps({"pid": other.pid, "name": "other-name"}))
        first = subprocess.Popen([sys.executable, "-c", SUCCESSOR, str(record), "{"], stdout=subprocess.PIPE, text=True)
        mender = threading.Thread(target=mend, daemon=True)
        try:
            assert first.stdout.readline() == "ready\n"
            threading.Thread(target=first.wait, daemon=True).start()
            mender.start()
            args, env = close_case(fx, verb, first.pid)
            r = fx.run(*args, env=dict(env, FLEET_RECORD_WAIT="30"))
        finally:
            first.kill()
            first.stdout.close()
        mender.join()
    chk("rm aaa1" in fx.launches(), "%s closes the row" % verb, "rc=%s: %s" % (r.rc, r.out))


@pytest.mark.parametrize("verb", ["down", "refresh"])
def test_a_record_half_written_during_the_stop_is_not_reported_as_a_failed_stop(fx, verb):
    with fx.sleeper() as (other,):
        record = half_written(fx, other.pid)
        first = subprocess.Popen([sys.executable, "-c", SUCCESSOR, str(record), "{"], stdout=subprocess.PIPE, text=True)
        try:
            assert first.stdout.readline() == "ready\n"
            threading.Thread(target=first.wait, daemon=True).start()
            args, env = close_case(fx, verb, first.pid)
            r = fx.run(*args, env=dict(env, FLEET_RECORD_WAIT="0.5"))
        finally:
            first.kill()
            first.stdout.close()
    chk("rm aaa1" not in fx.launches() and r.rc != 0 and "has ended" in r.out, "the row is kept after the stop", r.out)
    chk("not stopped" not in r.out, "%s does not say that the session was not stopped" % verb, r.out)


# ---- the printed commands ---------------------------------------------------------------------------------------

def test_the_refused_resume_prints_a_command_that_runs(fx):
    (fx.T / "sessions.json").write_text(json.dumps({"version": 1, "takenAt": fx.now - 30, "seats": {}}))
    (fx.pids / "notes.json").write_text("{")
    r = fx.run("resume", "alpha-canonical", "--dry-run")
    named = re.search(r"ask the runner: (.*)", r.out)
    chk(named, "the refusal names the runner", r.out)
    words = shlex.split(named.group(1).replace("'<why>'", "why"))
    chk(words[:4] == ["fleet-canonicals", "request", "resume", "alpha-canonical"], "the command is right", r.out)
    r = fx.run(*words[1:])
    chk(r.rc == 0, "and it runs", "rc=%s: %s" % (r.rc, r.out))


@pytest.mark.parametrize("verb", ["down", "refresh"])
def test_where_no_request_serves_nobody_is_told_to_ask_the_runner_for_one(fx, verb):
    sandbox_on(fx)
    r = fx.run(verb, "alpha-canonical", env=queue_config(fx, "never-touch = alpha-canonical\n"))
    chk("No request serves" in r.out and "runner: No" not in r.out and "runner: no " not in r.out,
        "the line does not contradict itself", r.out)


# ---- a stub that cannot be written is refused before the stop ---------------------------------------------------

@pytest.mark.parametrize("verb", ["down", "refresh"])
def test_a_stub_that_cannot_be_written_stops_nothing(fx, verb):
    folder = fx.state / "stub-handoffs"
    with fx.sleeper() as (proc,):
        args, env = close_case(fx, verb, proc.pid)
        before = pointer_of(fx)
        folder.chmod(0o500)
        try:
            r = fx.run(*args, "--stub", "why", env=env)
        finally:
            folder.chmod(0o755)
        time.sleep(0.2)
        chk(proc.poll() is None, "%s stops nothing" % verb, r.out)
    chk(r.rc != 0 and "rm aaa1" not in fx.launches() and pointer_of(fx) == before and "stub" in r.out,
        "and says why", "rc=%s: %s" % (r.rc, r.out))


def test_refresh_with_a_stub_whose_row_stays_listed_says_that_the_handoff_is_unchanged(fx):
    args, env = no_pid_case(fx, "refresh")      # the fixture's `rm` leaves the listing as it is
    before = pointer_of(fx)
    r = fx.run(*args, "--stub", "why", env=env)
    chk(r.rc != 0 and "still has a live row" in r.out and pointer_of(fx) == before, "refused (control)", r.out)
    chk("handoff is unchanged" in r.out, "and says that the handoff is unchanged", r.out)


# ---- a session the daemon has just started again keeps its row --------------------------------------------------

# A session's process that, told to stop, puts in place the roster the daemon writes on starting it again, and goes.
RESTARTER = """import os, signal, sys, time
def stop(*_):
    with open(sys.argv[2]) as new, open(sys.argv[1], "w") as f:
        f.write(new.read())
    sys.exit(0)
signal.signal(signal.SIGTERM, stop)
print("ready", flush=True)
time.sleep(300)
"""

# In its first entry after the restart the daemon names the new parent, and the session process that ended.
RESTARTS = ["new-parent", "new-parent-no-attempt", "higher-attempt-only"]


@pytest.mark.parametrize("how", RESTARTS)
@pytest.mark.parametrize("verb", ["dedupe", "down", "refresh"])
def test_the_first_entry_after_a_restart_keeps_the_row(fx, verb, how):
    with fx.sleeper(2) as (parent, back):
        more = {} if how == "new-parent-no-attempt" else {"attempt": 1}
        new = parent if how == "higher-attempt-only" else back
        rost_file, rewrite = fx.T / "roster.json", fx.T / "after-restart.json"
        first = subprocess.Popen([sys.executable, "-c", RESTARTER, str(rost_file), str(rewrite)],
                                 stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, text=True)
        try:
            assert first.stdout.readline() == "ready\n"
            threading.Thread(target=first.wait, daemon=True).start()
            args, env = stoppable(fx, verb, first.pid)
            rewrite.write_text(real_entry(first.pid, new.pid, **(dict(attempt=2) if more else {})))
            env.update(FLEET_ROSTER_WAIT="1", **roster(fx, real_entry(first.pid, parent.pid, **more)))
            r = fx.run(*args, env=env)
            chk(rost_file.read_text() == rewrite.read_text(), "the daemon's new entry is there (control)", r.out)
        finally:
            first.kill()
            first.stdout.close()
    chk(not removed(fx) and not started(fx) and r.rc != 0, "%s keeps the row" % verb, "rc=%s: %s" % (r.rc, r.out))


@pytest.mark.parametrize("start", ["abc", True, 777.0, ["777"]], ids=["text", "bool", "float", "list"])
@pytest.mark.parametrize("key", ["replProcStart", "procStart"])
def test_a_start_time_that_cannot_be_read_as_one_keeps_the_row(fx, key, start):
    with fx.sleeper(2) as (own, other):
        args, env = close_case(fx, "down", own.pid)
        proc_entry(fx, other.pid)
        text = (real_entry(other.pid, P2, replProcStart=start) if key == "replProcStart"
                else real_entry(None, other.pid, procStart=start))
        env.update(FLEET_ROSTER_WAIT="1", **roster(fx, text))
        r = fx.run(*args, env=env)
    chk(not removed(fx) and r.rc != 0, "the row is kept", "rc=%s: %s" % (r.rc, r.out))


# ---- a stale entry does not keep a dead seat from being refreshed -----------------------------------------------

@pytest.mark.parametrize("text", [real_entry(P2, P3), entry(P2)], ids=["both-ended", "no-session-process"])
def test_a_dead_seat_with_a_stale_entry_is_refreshed(fx, text):
    args, env = stoppable(fx, "refresh", P1)
    env.update(roster(fx, text))
    r = fx.run(*args, env=env)
    chk(removed(fx) and started(fx) and r.rc == 0, "refreshed", "rc=%s: %s" % (r.rc, r.out))


@pytest.mark.parametrize("how", ["a-live-parent", "a-live-session", "an-unusable-parent"])
def test_a_dead_seat_whose_entry_is_in_doubt_is_refused(fx, how):
    with fx.sleeper() as (live,):
        args, env = stoppable(fx, "refresh", P1)
        text = {"a-live-parent": real_entry(P2, live.pid), "a-live-session": real_entry(live.pid, P2),
                "an-unusable-parent": real_entry(P2, "x")}[how]
        env.update(roster(fx, text))
        r = fx.run(*args, env=env)
        chk(live.poll() is None, "it gets no signal (control)", r.out)
    chk(not removed(fx) and not started(fx) and r.rc != 0, "the row is kept", "rc=%s: %s" % (r.rc, r.out))


def test_the_command_printed_after_a_failed_rm_works(fx):
    with fx.sleeper() as (proc,):
        args, env = stoppable(fx, "refresh", proc.pid)
        env.update(roster(fx, real_entry(proc.pid, P2)))
        bad = fx.T / "failing-rm"
        bad.write_text('#!/bin/sh\n[ "$1" = rm ] && exit 1\nexec "%s" "$@"\n' % env["FLEET_CLAUDE_CMD"])
        bad.chmod(0o755)
        r = fx.run(*args, env=dict(env, FLEET_CLAUDE_CMD=bad, FLEET_REFRESH_SNAPSHOT_WAIT="0"))
        chk(proc.wait(timeout=10) is not None and r.rc != 0 and not started(fx), "stopped, not started", r.out)
    again = run_printed(fx, r, env)
    chk(again.rc == 0 and started(fx), "it brings the seat up", "rc=%s: %s" % (again.rc, again.out))


# ---- the command printed after a failed launch passes the gate --------------------------------------------------

def failed_launch(fx, proc, **extra):
    """A `refresh` that stops alpha and fails to launch it; returns (result, environment with a working launch)."""
    args, env = stoppable(fx, "refresh", proc.pid)
    r = fx.run(*args, env=dict(env, FLEET_REFRESH_SNAPSHOT_WAIT="0", FLEET_CLAUDE_CMD=failing_launch(fx), **extra))
    chk(proc.wait(timeout=10) is not None and r.rc != 0, "stopped, not started (control)", r.out)
    return r, env


@pytest.mark.parametrize("runner", [False, True], ids=["terminal", "runner"])
def test_the_command_printed_after_a_failed_launch_works_with_no_transcript_under_the_launch_folder(fx, runner):
    extra = {"FLEET_VERB_FROM_RUNNER": "1", "FLEET_VERB_MESSAGE_FROM": "director-canonical"} if runner else {}
    with fx.sleeper() as (proc,):
        r, env = failed_launch(fx, proc, **extra)
    chk(shlex.split(last_line(r))[:4] == ["fleet-canonicals", "refresh", "alpha-canonical", "--force"],
        "the last line keeps the handoff that had passed the gate", r.out)
    before = pointer_of(fx)
    again = run_printed(fx, r, env)
    chk(again.rc == 0 and started(fx) and pointer_of(fx) == before, "it brings the seat up",
        "rc=%s: %s" % (again.rc, again.out))


def test_the_command_printed_after_a_failed_launch_is_plain_where_the_gate_can_compare(fx):
    d = fx.ftd / re.sub(r"[^A-Za-z0-9]", "-", os.path.realpath(fx.T / "alpha"))
    d.mkdir()
    (d / "s1.jsonl").write_text('{"type":"user","timestamp":"2026-01-01T00:00:00.000Z","agentName":"alpha-canonical"}\n')
    with fx.sleeper() as (proc,):
        r, env = failed_launch(fx, proc)
    chk(last_line(r) == "fleet-canonicals refresh alpha-canonical", "no hatch is named", r.out)
    again = run_printed(fx, r, env)
    chk(again.rc == 0 and started(fx), "and it brings the seat up", "rc=%s: %s" % (again.rc, again.out))


def test_the_command_printed_after_a_failed_launch_is_plain_where_the_listing_failed(fx):
    """A listing that could not be read says nothing of the stopped session, so no `--force` is named."""
    failed = fx.T / "launch-failed"
    with fx.sleeper() as (proc,):
        args, env = stoppable(fx, "refresh", proc.pid)
        launch = fx.T / "marking-launch"
        launch.write_text('#!/bin/sh\n[ "$1" = --help ] && { echo "  --append-system-prompt-file <file>"; exit 0; }\n'
                          '[ "$1" = rm ] && exec "%s" "$@"\n: > "%s"\nexit 7\n' % (env["FLEET_CLAUDE_CMD"], failed))
        launch.chmod(0o755)
        broken = fx.T / "broken-after"
        broken.write_text('#!/bin/sh\n[ -e "%s" ] && exit 1\ncat "%s"\n' % (failed, fx.T / "close.json"))
        broken.chmod(0o755)
        r = fx.run(*args, env=dict(env, FLEET_CLAUDE_CMD=launch, FLEET_AGENTS_JSON_ALL_CMD=broken,
                                   FLEET_REFRESH_SNAPSHOT_WAIT="0"))
        chk(proc.wait(timeout=10) is not None and failed.exists() and r.rc != 0, "stopped, not started (control)", r.out)
    chk(last_line(r) == "fleet-canonicals refresh alpha-canonical" and "can no longer find" not in r.out,
        "the last line is the plain command", r.out)


# ---- TERM, HUP and INT during a refresh -------------------------------------------------------------------------

def interrupted(fx, args, env, ready, signum):
    """Run the tool, and send it SIGNUM once READY() is true."""
    e = dict(fx.env, **{k: str(v) for k, v in env.items()})
    p = subprocess.Popen([str(TOOL), *args], stdin=subprocess.DEVNULL, stdout=subprocess.PIPE,
                         stderr=subprocess.STDOUT, text=True, env=e)
    try:
        end = time.monotonic() + 120
        while not ready() and p.poll() is None and time.monotonic() < end:
            time.sleep(0.05)
        chk(ready() and p.poll() is None, "the run is where the signal is meant for (control)")
        time.sleep(0.5)
        p.send_signal(signum)
        text = p.communicate(timeout=120)[0]
    finally:
        p.kill()
    return R(p.returncode, text.rstrip("\n"))


SIGNALS = [signal.SIGTERM, signal.SIGHUP, signal.SIGINT]


@pytest.mark.parametrize("signum", SIGNALS, ids=["term", "hup", "int"])
def test_a_refresh_ended_during_the_wait_prints_the_command(fx, signum):
    with fx.sleeper() as (proc,):
        args, env = stoppable(fx, "refresh", proc.pid)
        env.update(FLEET_ROSTER_WAIT="90", **roster(fx, worker("s1")))
        r = interrupted(fx, args, env, lambda: proc.poll() is not None, signum)
    chk(r.rc != 0 and "Traceback" not in r.out and not removed(fx)
        and last_line(r) == "fleet-canonicals refresh alpha-canonical", "the last line is the command",
        "rc=%s: %s" % (r.rc, r.out))
    (fx.T / "roster.json").write_text(worker("another"))
    again = run_printed(fx, r, env)
    chk(again.rc == 0 and started(fx), "and it brings the seat up", "rc=%s: %s" % (again.rc, again.out))


@pytest.mark.parametrize("signum", SIGNALS, ids=["term", "hup", "int"])
def test_a_refresh_ended_during_the_launch_prints_the_command(fx, signum):
    at = fx.T / "launching"
    slow = fx.T / "slow-launch"
    with fx.sleeper() as (proc,):
        args, env = stoppable(fx, "refresh", proc.pid)
        slow.write_text('#!/bin/sh\n[ "$1" = --help ] && { echo "  --append-system-prompt-file <file>"; exit 0; }\n'
                        '[ "$1" = rm ] && exec "%s" "$@"\n: > "%s"\nexec "%s" 60\n'
                        % (env["FLEET_CLAUDE_CMD"], at, REAL_SLEEP))
        slow.chmod(0o755)
        r = interrupted(fx, args, dict(env, FLEET_CLAUDE_CMD=slow, FLEET_REFRESH_SNAPSHOT_WAIT="0"), at.exists, signum)
    chk(r.rc != 0 and "Traceback" not in r.out and last_line(r).startswith("fleet-canonicals refresh alpha-canonical"),
        "the last line is the command", "rc=%s: %s" % (r.rc, r.out))
    again = run_printed(fx, r, env)
    chk(again.rc == 0 and started(fx), "and it brings the seat up", "rc=%s: %s" % (again.rc, again.out))


@pytest.mark.parametrize("signum", SIGNALS, ids=["term", "hup", "int"])
def test_a_refresh_ended_before_its_first_signal_claims_no_stop(fx, signum):
    at = fx.T / "listing"
    with fx.sleeper() as (proc,):
        args, env = stoppable(fx, "refresh", proc.pid)
        slow = fx.T / "slow-listing"
        slow.write_text('#!/bin/sh\n: > "%s"\n"%s" 3\ncat "%s"\n' % (at, REAL_SLEEP, fx.T / "close.json"))
        slow.chmod(0o755)
        r = interrupted(fx, args, dict(env, FLEET_AGENTS_JSON_CMD=slow), at.exists, signum)
        chk(proc.poll() is None, "nothing is stopped", r.out)
    chk(r.rc != 0 and "To start" not in r.out and not removed(fx) and not started(fx), "and no stop is claimed",
        "rc=%s: %s" % (r.rc, r.out))


@pytest.mark.parametrize("signum", SIGNALS, ids=["term", "hup", "int"])
def test_a_signal_while_the_closing_lines_are_built_still_prints_the_command(fx, signum):
    failed, at = fx.T / "launch-failed", fx.T / "listing"
    with fx.sleeper() as (proc,):
        args, env = stoppable(fx, "refresh", proc.pid)
        launch = fx.T / "marking-launch"
        launch.write_text('#!/bin/sh\n[ "$1" = --help ] && { echo "  --append-system-prompt-file <file>"; exit 0; }\n'
                          '[ "$1" = rm ] && exec "%s" "$@"\n: > "%s"\nexit 7\n' % (env["FLEET_CLAUDE_CMD"], failed))
        launch.chmod(0o755)
        slow = fx.T / "slow-after"
        slow.write_text('#!/bin/sh\n[ -e "%s" ] && { : > "%s"; "%s" 3; }\ncat "%s"\n'
                        % (failed, at, REAL_SLEEP, fx.T / "close.json"))
        slow.chmod(0o755)
        r = interrupted(fx, args, dict(env, FLEET_CLAUDE_CMD=launch, FLEET_AGENTS_JSON_ALL_CMD=slow,
                                       FLEET_REFRESH_SNAPSHOT_WAIT="0"), at.exists, signum)
    chk(r.rc != 0 and "Traceback" not in r.out and last_line(r).startswith("fleet-canonicals refresh alpha-canonical"),
        "the last line is the command", "rc=%s: %s" % (r.rc, r.out))
    again = run_printed(fx, r, env)
    chk(again.rc == 0 and started(fx), "and it brings the seat up", "rc=%s: %s" % (again.rc, again.out))
