#!/usr/bin/env -S uv run --script
# /// script
# requires-python = ">=3.15"
# dependencies = ["pytest==8.4.2", "pytest-xdist==3.8.0"]
# ///
"""Tests for tests/apply-suites.py, which runs the suites through Nx around `chezmoi apply`, at
commit (`check`) and at landing (`land`), and for its two chezmoi hooks, tests/pre-apply.sh and
tests/post-apply.sh.

Run: python3 tests/apply-suites.py run suite-apply-suites
 or: uv run --script tests/test-apply-suites.py [-k <pattern>]

What is held: `pre` runs `nx run-many -t test --exclude=tag:apply:post` (the fast tier and the
critical slow suites) under the Node the repository pins (mise.toml's
`[tools] node`, else .nvmrc; both present must agree, or the apply is refused naming both): through
mise where mise is active (DOTFILES_MISE_SHIMS set, and mise on PATH) with its installing and
network access off, else through fnm, else a node on PATH of the pinned major. It runs `npm ci` only when node_modules does not hold what
package-lock.json names, gives Nx no socket to open, removes chezmoi's CHEZMOI_* variables, and
aborts the apply on a failure, naming the suite, the log and how to re-run it. Node that is missing
or of the wrong version refuses the apply; a skip switch or a missing suite tool skips it, loudly.
`post` returns at once while an uncached run of the `apply:post` suites goes on detached, one at a time, with a status file,
a bounded set of logs and the alert hook on a failure. The generated chezmoi config names both hooks.
`check` runs the fast tier only (`--exclude=tag:tier:slow`), counting the slow suites it left to `land` by asking
Nx; with staged changes it runs only the suites the plugin's `--suites-for` names for the staged paths (read from
the caller's own git environment, so a partial commit's temporary index counts), the whole fast tier when nothing is
staged or the mapping fails, and nothing when the files map to no suite; `check --all` runs both. `nightly` fails an undeclared suite over 60 s, naming it. `check` otherwise runs the same cached run but never skips and never installs: a missing tool or a stale
node_modules refuses it, naming the fix, and a failure prints an excerpt of each failing suite.
`land` runs on any system, without inotifywait, and runs every suite
through Nx with the cache and without RUN_MUTANTS, and nothing else: no uncached run, no mutant
tests, no verify-task-io, no scope computation.
`nightly`, in a fresh clone of the commit last applied on the machine (never of main as it is now), runs every suite uncached with RUN_MUTANTS=1, then
verify-task-io over every suite, both even when the first fails, and alerts (waiting for the hook)
on a failing suite, a gap or any reason the run could not happen.
Where the machine's nightly-busy hook answers busy, `nightly` waits for it, bounded, then runs anyway;
what it names before and during the run is in the status line and the alert, and a hook that cannot
tell never holds the run.

`check`, `run` and `land` hold a `fleet-slot share` claim around their Nx call where that tool is on
PATH (`share --hold`, its cores and job name from the run), and run as without it, saying so, when
the claim cannot be had; where the tool enforces they queue, and stop without running a suite when
the tool gives up; inside another claim they take none, and `pre`, `post` and `audit` take none. The
suites' own environment (tools/nx/suites.js) holds no claim of the run's.

Everything runs in a scratch copy: the script beside a stand-in `node_modules/.bin/nx` that records
how it was called and prints a canned Nx log, and a PATH of stand-ins for fnm, node, npm and the
tools the suites need (and, where a test adds it, for mise), so no suite, no install and no apply
runs, and the machine's own mise and fnm are never reached. Each refusal has a control beside
it that the same rig passes.
"""
import ast
import contextlib
import hashlib
import importlib.util
import json
import os
import re
import shlex
import shutil
import signal
import subprocess
import sys
import time
import zlib
from pathlib import Path

import pytest

from source_copy import chezmoi_source  # noqa: E402  (a placeholder-free copy for chezmoi's --source)
from source_dir import source_path  # noqa: E402

HERE = Path(__file__).resolve().parent
SRC = HERE.parent
KEEP_PROFILES = 30   # apply-suites.py's count of dated profiles kept per mode
PIN = "26.13.0"
OTHER = "26.14.1"

# Nx's static output, as `nx run-many -t test --outputStyle=static` writes it (shortened).
NX_PASS = """
> nx run suite-good:test  [local cache]

PASS   test-good.sh

 NX   Successfully ran target test for 2 projects (1s)

Nx read the output from the cache instead of running the command for 1 out of 2 tasks.
"""
# Nx's profile (NX_PROFILE), trace events in microseconds; only "X" events are tasks.
NX_PROFILE_EVENTS = [
    {"name": "thread_name", "ph": "M", "pid": 1, "tid": 0, "ts": 0, "args": {"name": "Group #1"}},
    {"name": "suite-mid:test", "ph": "X", "ts": 0, "dur": 30_000_000, "pid": 1, "tid": 1},
    {"name": "suite-slow:test", "ph": "X", "ts": 0, "dur": 90_400_000, "pid": 1, "tid": 0},
    {"name": "suite-tiny:test", "ph": "X", "ts": 0, "dur": 100_000, "pid": 1, "tid": 2},
    {"name": "suite-fast:test", "ph": "X", "ts": 0, "dur": 2_000_000, "pid": 1, "tid": 2},
]
SLOWEST = "slowest: suite-slow 90s, suite-mid 30s, suite-fast 2s"

NX_FAIL = """
> nx run suite-good:test

> GIT_CONFIG_GLOBAL="$PWD/tests/git-isolated.gitconfig" exec sh tests/test-good.sh < /dev/null

PASS

> nx run suite-broken:test

> GIT_CONFIG_GLOBAL="$PWD/tests/git-isolated.gitconfig" exec sh tests/test-broken.sh < /dev/null

  ok    a case that passed
  FAIL  the specific case XYZ
        the reason it failed

 NX   Ran target test for 2 projects (1s)

   ✔  1/2 succeeded [0 read from cache]

   ✖  1/2 targets failed, including the following:

      - suite-broken:test

Failed tasks:

- suite-broken:test
"""

LOCK = {
    "name": "dotfiles-base",
    "lockfileVersion": 3,
    "requires": True,
    "packages": {
        "": {"name": "dotfiles-base", "devDependencies": {"nx": "24.0.5"}},
        "node_modules/nx": {"version": "24.0.5", "dev": True},
        "node_modules/@nx/nx-linux-x64-gnu": {"version": "24.0.5", "dev": True, "optional": True},
        "node_modules/@nx/nx-darwin-arm64": {"version": "24.0.5", "dev": True, "optional": True},
    },
}


def installed_record(lock: dict) -> dict:
    """What npm writes to node_modules/.package-lock.json: no root entry, no other platform's binary."""
    packages = {k: v for k, v in lock["packages"].items() if k and "darwin" not in k}
    return {k: v for k, v in lock.items() if k != "packages"} | {"packages": packages}


def stub(path: Path, body: str) -> None:
    path.write_text(f"#!{sys.executable}\nimport os, sys, json, time\n{body}")
    path.chmod(0o755)


class Rig:
    def __init__(self, root: Path):
        self.root = root
        self.src = root / "src"
        self.bin = root / "bin"
        self.rec = root / "rec"
        for d in (self.src / "tests", self.bin, self.rec, root / "logs", root / "state",
                  root / "cfg" / "dotfiles", root / "home", self.src / "node_modules" / ".bin",
                  root / "nodebin"):
            d.mkdir(parents=True, exist_ok=True)
        shutil.copy(HERE / "apply-suites.py", self.src / "tests" / "apply-suites.py")
        shutil.copy(HERE / "pre-apply.sh", self.src / "tests" / "pre-apply.sh")
        shutil.copy(HERE / "post-apply.sh", self.src / "tests" / "post-apply.sh")
        shutil.copy(HERE / "seed-uv-cache.py", self.src / "tests" / "seed-uv-cache.py")
        shutil.copy(HERE / "small_env.py", self.src / "tests" / "small_env.py")
        shutil.copy(HERE / "source_dir.py", self.src / "tests" / "source_dir.py")
        (self.src / "tests" / "test-uv.py").write_text("#!/usr/bin/env -S uv run --script\n")
        tool = self.src / source_path("private_dot_local") / "bin"
        tool.mkdir(parents=True)
        shutil.copy(SRC / source_path("private_dot_local") / "bin" / "executable_apply-status", tool)
        shutil.copy(SRC / source_path("private_dot_local") / "bin" / "executable_repo-read", tool)   # it asks git for it
        for name in ("test-good.sh", "test-broken.sh"):
            (self.src / "tests" / name).write_text("#!/bin/sh\nexit 0\n")
        (self.src / ".nvmrc").write_text(PIN + "\n")
        (self.src / ".gitignore").write_text("node_modules/\n.nx/\n")
        self.write_lock(LOCK)
        self.write_installed(installed_record(LOCK))
        self.nx_out = root / "nx.out"
        self.nx_out.write_text(NX_PASS)
        # The profile the stand-in writes where NX_PROFILE points, as Nx does (joined to the
        # workspace root); delete it for a run that writes none.
        self.nx_profile = root / "nx.profile.json"
        self.nx_profile.write_text(json.dumps(NX_PROFILE_EVENTS))
        # The stand-in Nx: records its argv, the environment it got, the Node it ran under, then
        # prints the canned log and exits NX_STUB_RC. With NX_STUB_HOLD it waits for the release file.
        # `nx show projects --projects tag:tier:slow --json` answers the canned list in slow.json
        # (NX_STUB_SHOW_RC makes it fail) and is recorded apart, so nx_calls() holds run-many alone.
        self.slow_list = root / "slow.json"
        self.slow_list.write_text(json.dumps(["suite-slow"]))
        stub(self.src / "node_modules" / ".bin" / "nx", f"""
rec = {str(self.rec)!r}
if sys.argv[1:2] == ["show"]:
    with open(os.path.join(rec, "nx.show.calls"), "a") as f:
        f.write(json.dumps(sys.argv[1:]) + "\\n")
    sys.stdout.write(open({str(self.slow_list)!r}).read())
    sys.exit(int(os.environ.get("NX_STUB_SHOW_RC", "0")))
with open(os.path.join(rec, "nx.calls"), "a") as f:
    f.write(json.dumps({{"argv": sys.argv[1:], "env": dict(os.environ),
                        "seeded": os.path.exists(os.path.join(rec, "uv.calls")),
                        "ledger": open({str(root / "state" / "dotfiles" / "apply.log")!r}).read()
                                  if os.path.exists({str(root / "state" / "dotfiles" / "apply.log")!r}) else ""}}) + "\\n")
if os.environ.get("NX_STUB_DIRTY"):
    open({str(self.src / "dirtied")!r}, "w").write("x")
if os.environ.get("NX_STUB_HOLD"):
    while not os.path.exists({str(root / "release")!r}):
        time.sleep(0.05)
# NX_STUB_FAIL_PROJECT: that suite fails, but only in a run that includes it (no --projects, or it is
# named there), as a real Nx run of the suites a --projects list leaves out would not run it.
fp = os.environ.get("NX_STUB_FAIL_PROJECT")
if fp:
    named = [a[len("--projects="):] for a in sys.argv if a.startswith("--projects=")]
    if not named or fp in named[0].split(","):
        sys.stdout.write({NX_FAIL!r}.replace("suite-broken", fp))
        sys.exit(1)
# NX_STUB_CPU: {{suite file: line}}, written into SUITE_CPU_DIR as the suites' wrapper writes them.
cpu = os.environ.get("NX_STUB_CPU")
if cpu:
    for name, line in json.loads(cpu).items():
        open(os.path.join(os.environ["SUITE_CPU_DIR"], name), "w").write(line)
prof = os.environ.get("NX_PROFILE")
if prof and os.path.exists({str(self.nx_profile)!r}):
    full = os.path.join(os.getcwd(), prof.lstrip("/"))
    os.makedirs(os.path.dirname(full), exist_ok=True)
    open(full, "w").write(open({str(self.nx_profile)!r}).read())
sys.stdout.write(open({str(self.nx_out)!r}).read())
sys.exit(int(os.environ.get("NX_STUB_RC", "0")))
""")
        # The stand-in fnm: `fnm exec --using=V -- cmd ...` runs cmd with the stand-in node first on
        # PATH, reporting V, when V is in FNM_INSTALLED; otherwise fails as fnm does.
        stub(self.bin / "fnm", f"""
args = sys.argv[1:]
assert args[0] == "exec" and args[1].startswith("--using=") and args[2] == "--", args
v = args[1][len("--using="):]
if v not in os.environ.get("FNM_INSTALLED", "").split():
    sys.stderr.write(f"error: Requested version v{{v}} is not currently installed\\n")
    sys.exit(1)
os.environ["NODE_VERSION"] = v
os.environ["FNM_USED"] = v
os.environ["PATH"] = {str(root / "nodebin")!r} + os.pathsep + os.environ["PATH"]
os.execvp(args[3], args[3:])
""")
        for d in (self.bin, root / "nodebin"):
            # The stand-in node reports the Node version.
            # With `--suites-for`, the plugin's mapping mode: it records the paths and names one
            # project per path (`suite-<file name without extension>`), or prints NODE_STUB_MAP_OUT
            # when that is set, and exits NODE_STUB_MAP_RC.
            stub(d / "node", f"""
if "--suites-for" in sys.argv:
    paths = sys.argv[sys.argv.index("--suites-for") + 1:]
    with open(os.path.join({str(self.rec)!r}, "map.calls"), "a") as f:
        f.write(json.dumps(paths) + "\\n")
    out = os.environ.get("NODE_STUB_MAP_OUT")
    if out is None:
        out = "".join("suite-" + p.rsplit("/", 1)[-1].split(".")[0] + "\\n" for p in paths)
    sys.stdout.write(out)
    sys.exit(int(os.environ.get("NODE_STUB_MAP_RC", "0")))
print("v" + os.environ.get("NODE_VERSION", "0.0.0"))
""")
            # The stand-in npm: records each call; `ci` writes the install record npm would.
            stub(d / "npm", f"""
with open(os.path.join({str(self.rec)!r}, "npm.calls"), "a") as f:
    f.write(" ".join(sys.argv[1:]) + "\\n")
if sys.argv[1:2] == ["ci"]:
    with open(os.path.join({str(self.rec)!r}, "npm.nocopy"), "a") as f:
        f.write(os.environ.get("NX_SKIP_NATIVE_FILE_CACHE", "") + "\\n")
    if os.environ.get("NPM_STUB_RC", "0") != "0":
        print("npm error: the install failed")
        sys.exit(int(os.environ["NPM_STUB_RC"]))
    lock = json.load(open("package-lock.json"))
    pk = {{k: v for k, v in lock["packages"].items() if k and "darwin" not in k}}
    os.makedirs("node_modules", exist_ok=True)
    json.dump(dict(lock, packages=pk), open("node_modules/.package-lock.json", "w"))
    # What npm ci installs for Nx: the rig's stand-in, so a fresh clone can run it.
    src_nx = {str(self.src / "node_modules" / ".bin" / "nx")!r}
    if os.path.exists(src_nx) and not os.path.exists("node_modules/.bin/nx"):
        import shutil
        os.makedirs("node_modules/.bin", exist_ok=True)
        shutil.copy2(src_nx, "node_modules/.bin/nx")
""")
        # The stand-in uv records each call and exits UV_STUB_RC (seeding with it set fails).
        stub(self.bin / "uv", f"""
with open(os.path.join({str(self.rec)!r}, "uv.calls"), "a") as f:
    f.write(" ".join(sys.argv[1:]) + "\\n")
sys.exit(int(os.environ.get("UV_STUB_RC", "0")))
""")
        for tool in ("jq", "yq", "gitleaks", "wt"):
            stub(self.bin / tool, "sys.exit(0)\n")
        os.symlink(sys.executable, self.bin / "python3")
        os.symlink(shutil.which("git"), self.bin / "git")
        os.symlink(shutil.which("dirname"), self.bin / "dirname")
        self.git("init", "-q")
        # No automatic maintenance or gc: git starts them in the background after some commands, and their
        # lock files then come and go while a case copies a git folder.
        # In this repository's own config: some cases assert on the GIT_CONFIG_* names that a run passes on.
        self.git("config", "maintenance.auto", "false")
        self.git("config", "gc.auto", "0")
        self.git("add", "-A")
        self.git("commit", "-q", "-m", "one")

    def git(self, *args: str) -> str:
        return subprocess.run(["git", "-C", str(self.src), "-c", "user.name=t", "-c", "user.email=t@t",
                               "-c", "commit.gpgsign=false", *args], env=self.env(), check=True,
                              capture_output=True, text=True).stdout

    def write_lock(self, lock: dict) -> None:
        (self.src / "package-lock.json").write_text(json.dumps(lock))

    def write_installed(self, record: dict) -> None:
        (self.src / "node_modules" / ".package-lock.json").write_text(json.dumps(record))

    def env(self, **extra: str) -> dict:
        env = {
            "PATH": str(self.bin),
            "HOME": str(self.root / "home"),
            "TMPDIR": str(self.root / "logs"),
            "XDG_STATE_HOME": str(self.root / "state"),
            "XDG_CONFIG_HOME": str(self.root / "cfg"),
            "GIT_CONFIG_GLOBAL": os.devnull,
            "GIT_CONFIG_NOSYSTEM": "1",
            "FNM_INSTALLED": PIN,
            "CHEZMOI": "1",
            "CHEZMOI_ARGS": "chezmoi apply",
        }
        env.update(extra)
        return {k: v for k, v in env.items() if v is not None}

    def run(self, *args: str, **extra: str) -> subprocess.CompletedProcess:
        return subprocess.run([sys.executable, str(self.src / "tests" / "apply-suites.py"), *args],
                              env=self.env(**extra), capture_output=True, text=True,
                              stdin=subprocess.DEVNULL, timeout=60)

    def applied(self, commit: str = "main", *, event: str = "deployed", head: str = "", full: str | None = None,
                source: str = "") -> str:
        """Record an apply of COMMIT in the ledger, as the apply's hooks do; its full id. HEAD, FULL and
        SOURCE replace what the line's columns would hold."""
        sha = self.git("rev-parse", commit).strip()
        self.ledger_file.parent.mkdir(parents=True, exist_ok=True)
        with open(self.ledger_file, "a") as f:
            f.write("\t".join(["2026-12-01T10:00:00Z", "host", "base", event, head or sha[:7],
                               source or str(self.src), "", sha if full is None else full]) + "\n")
        return sha

    def nightly(self, **extra: str) -> subprocess.CompletedProcess:
        """`nightly` on a machine that applied main as it is now."""
        self.applied()
        return self.run("nightly", XDG_CACHE_HOME=str(self.root / "cache"), **extra)

    def add_fleet_slot(self) -> None:
        """A stand-in `fleet-slot` for `share --hold`: it records its argv, whether Nx had run when it
        admitted, then holds until standard input closes and records that too. SLOT_STUB picks a way of
        being unusable: `old` (no `share`), `broken` (an unwritable state directory), `refused`,
        `protocol` (an admitting line of another version), `waiting` (no admission until its input
        closes), `silent` (no answer) and `stuck` (it admits,
        then never releases)."""
        rec = str(self.rec)
        stub(self.bin / "fleet-slot", f"""
rec = {rec!r}
def note(name, value):
    with open(os.path.join(rec, name), "a") as f:
        f.write(json.dumps(value) + "\\n")
ran = lambda: os.path.exists(os.path.join(rec, "nx.calls"))
if "--print-timeout" in sys.argv and os.environ.get("SLOT_STUB", "") != "old":
    print("none")   # record mode
    sys.exit(0)
note("slot.calls", {{"argv": sys.argv[1:], "nx_ran": ran()}})
how = os.environ.get("SLOT_STUB", "")
if how == "old":
    sys.stderr.write("fleet-slot: unknown command 'share'\\n")
    sys.exit(2)
if how == "broken":
    sys.stderr.write("fleet-slot: [Errno 13] Permission denied\\n")
    sys.exit(2)
if how == "refused":
    print("refused gave up after 1s", flush=True)
    sys.exit(3)
if how == "waiting":   # never admits, and ends when its input closes, as a queued claim does
    sys.stdin.read()
    note("slot.released", {{"nx_ran": ran()}})
    sys.exit(0)
if how == "silent":
    time.sleep(120)
    sys.exit(0)
print(("admitted v2" if how == "protocol" else "admitted v1") + " ticket-1", flush=True)
sys.stdin.read()
note("slot.released", {{"nx_ran": ran()}})
if how == "stuck":
    time.sleep(120)
""")

    def slot_calls(self) -> list:
        f = self.rec / "slot.calls"
        return [json.loads(line) for line in f.read_text().splitlines()] if f.exists() else []

    def slot_releases(self) -> list:
        f = self.rec / "slot.released"
        return [json.loads(line) for line in f.read_text().splitlines()] if f.exists() else []

    def nx_calls(self) -> list:
        f = self.rec / "nx.calls"
        return [json.loads(line) for line in f.read_text().splitlines()] if f.exists() else []

    def map_calls(self) -> list:
        """The path lists the stand-in node was asked to map (`--suites-for`)."""
        f = self.rec / "map.calls"
        return [json.loads(line) for line in f.read_text().splitlines()] if f.exists() else []

    def stage(self, rel: str, text: str) -> None:
        """Edit a tracked file and stage it."""
        (self.src / rel).write_text(text)
        self.git("add", rel)

    def npm_calls(self) -> list:
        f = self.rec / "npm.calls"
        return f.read_text().splitlines() if f.exists() else []

    def drop_fnm(self) -> None:
        (self.bin / "fnm").unlink()

    def write_mise_toml(self, node: str) -> None:
        (self.src / "mise.toml").write_text(f'[tools]\nnode = "{node}"\npython = "3.15.2"\n')

    def add_mise(self) -> None:
        """The stand-in mise: `mise exec node@V -- cmd ...` records its argv and environment, then
        runs cmd with the stand-in node first on PATH, reporting V, when V is in MISE_INSTALLED.
        Otherwise it does what mise 2026.11.5 did with installing switched off (measured in scratch
        mise directories): a warning, then cmd on the PATH it was given. Anything else fails."""
        stub(self.bin / "mise", f"""
args = sys.argv[1:]
with open(os.path.join({str(self.rec)!r}, "mise.calls"), "a") as f:
    f.write(json.dumps({{"argv": args, "env": dict(os.environ)}}) + "\\n")
if args == ["env", "--json"] and os.environ.get("MISE_ENV_FAILS"):
    sys.exit(1)
if args == ["env", "--json"]:
    # What mise resolves for the tree: its tools' directories ahead of the PATH it was given.
    print(json.dumps({{"PATH": {str(self.root / "pybin")!r} + os.pathsep + os.environ["PATH"],
                      "SOME_TOOL_VAR": "1"}}))
    sys.exit(0)
if len(args) < 4 or args[0] != "exec" or not args[1].startswith("node@") or args[2] != "--":
    sys.stderr.write(f"stub mise: unexpected call {{args}}\\n")
    sys.exit(2)
v = args[1][len("node@"):]
if v in os.environ.get("MISE_INSTALLED", "").split():
    os.environ["NODE_VERSION"] = v
    os.environ["MISE_USED"] = v
    os.environ["PATH"] = {str(self.root / "nodebin")!r} + os.pathsep + os.environ["PATH"]
else:
    sys.stderr.write(f"mise WARN  node@{{v}} is not installed and auto-install is disabled, so mise "
                     f"looks for node on PATH instead. Install it with: mise install node@{{v}}\\n")
os.execvp(args[3], args[3:])
""")

    def mise_call_list(self) -> list:
        f = self.rec / "mise.calls"
        return [json.loads(line) for line in f.read_text().splitlines()] if f.exists() else []

    def mise_calls(self) -> list:
        return [c["argv"] for c in self.mise_call_list()]

    def mise_call_envs(self) -> list:
        return [c["env"] for c in self.mise_call_list()]

    def run_without_tomllib(self, *args: str, **extra: str) -> subprocess.CompletedProcess:
        """The script under a Python that cannot import tomllib, as Python 3.9 cannot."""
        script = str(self.src / "tests" / "apply-suites.py")
        boot = ("import runpy, sys; sys.modules['tomllib'] = None; "
                f"sys.argv = [{script!r}] + sys.argv[1:]; runpy.run_path({script!r}, run_name='__main__')")
        return subprocess.run([sys.executable, "-c", boot, *args], env=self.env(**extra),
                              capture_output=True, text=True, stdin=subprocess.DEVNULL, timeout=60)

    @property
    def status(self) -> Path:
        return self.root / "state" / "dotfiles" / "post-apply.last"

    @property
    def ledger_file(self) -> Path:
        return self.root / "state" / "dotfiles" / "apply.log"

    def ledger(self) -> list:
        """The apply ledger as (instance, event, head, detail) rows."""
        if not self.ledger_file.exists():
            return []
        rows = [ln.split("\t") for ln in self.ledger_file.read_text().splitlines()]
        return [(r[2], r[3], r[4], r[6]) for r in rows]

    def events(self) -> list:
        return [r[1] for r in self.ledger()]

    def alert_stub(self) -> Path:
        alert = self.root / "cfg" / "dotfiles" / "alert"
        stub(alert, f"open({str(self.rec / 'alert')!r}, 'a').write(sys.argv[1] + '\\n')\n")
        return self.rec / "alert"

    def slow_alert(self) -> None:
        """An alert hook that marks its start, then does not return until the test releases it
        (the fixture does, at teardown; 600 s is only a backstop). A caller that waits for it
        therefore runs into run()'s 60 s timeout instead of returning a little late: the old
        15 s hook against an 8 s bound could not tell a wait from a loaded machine (the Mac CI
        node's night of 2026-12-07 ran this case in 19 s beside an encode, nothing waiting)."""
        alert = self.root / "cfg" / "dotfiles" / "alert"
        stub(alert, f"open({str(self.alert_started)!r}, 'w').close()\n"
                    f"for _ in range(12000):\n"
                    f"    if os.path.exists({str(self.root / 'release')!r}): break\n"
                    f"    time.sleep(0.05)\n"
                    f"open({str(self.alert_finished)!r}, 'w').close()\n")

    @property
    def alert_started(self) -> Path:
        return self.root / "alert-started"

    @property
    def alert_finished(self) -> Path:
        return self.root / "alert-finished"

    def assert_alert_still_held(self, what: str) -> None:
        """The slow hook was started and was still blocked when `what` returned."""
        assert self.wait_for(self.alert_started), "the alert hook was never started"
        assert not self.alert_finished.exists(), f"{what} waited on the alert hook"

    def wait_text(self, path: Path, seconds: float = 20) -> str:
        end = time.monotonic() + seconds
        while time.monotonic() < end:
            if path.exists() and path.read_text():
                return path.read_text()
            time.sleep(0.05)
        return path.read_text() if path.exists() else ""

    @property
    def lock(self) -> Path:
        return self.src / ".git" / "post-apply.lock"

    def wait_for(self, path: Path, seconds: float = 20) -> bool:
        end = time.monotonic() + seconds
        while time.monotonic() < end:
            if path.exists():
                return True
            time.sleep(0.05)
        return path.exists()

    def wait_until(self, check, seconds: float = 20) -> bool:
        end = time.monotonic() + seconds
        while not check() and time.monotonic() < end:
            time.sleep(0.05)
        return check()

    def wait_idle(self, seconds: float = 20) -> None:
        end = time.monotonic() + seconds
        while self.lock.exists() and time.monotonic() < end:
            time.sleep(0.05)


@pytest.fixture
def rig(tmp_path):
    r = Rig(tmp_path)
    yield r
    # A detached run still holding is released and waited for, so none outlives the test.
    (tmp_path / "release").touch()
    r.wait_idle()


# --- pre: the run ----------------------------------------------------------------------------------

def test_pre_runs_all_but_the_post_suites_through_nx_under_the_pinned_node(rig):
    out = rig.run("pre")
    assert out.returncode == 0, out.stderr
    [call] = rig.nx_calls()
    assert call["argv"] == ["run-many", "-t", "test", "--outputStyle=static", "--exclude=tag:apply:post"]
    assert call["env"].get("FNM_USED") == PIN, "Nx did not run under fnm's pinned Node"
    assert "Successfully ran target test for 2 projects" in out.stderr
    assert "read the output from the cache instead of running the command for 1 out of 2" in out.stderr
    assert f"Node v{PIN} via fnm" in out.stderr
    assert not list((rig.root / "logs").iterdir()), "a passing run's log is removed"


def test_pre_gives_nx_no_socket_to_open_and_the_runner_s_concurrency(rig):
    rig.run("pre")
    env = rig.nx_calls()[0]["env"]
    assert env["NX_DAEMON"] == "false"
    assert env["NX_ISOLATE_PLUGINS"] == "false"
    assert env["NX_TUI"] == "false"
    assert 1 <= int(env["NX_PARALLEL"]) <= 8


def test_pre_has_nx_keep_no_copy_of_its_compiled_file(rig):
    rig.run("pre", NX_SKIP_NATIVE_FILE_CACHE="")
    given = rig.nx_calls()[0]["env"].get("NX_SKIP_NATIVE_FILE_CACHE")
    assert given == "true"


def test_pre_keeps_a_concurrency_the_caller_set(rig):
    rig.run("pre", NX_PARALLEL="2")
    assert rig.nx_calls()[0]["env"]["NX_PARALLEL"] == "2"


@pytest.mark.parametrize("parallel", ["1", "2", "8"])
def test_pre_gives_the_xdist_suites_a_share_of_the_cpus(rig, parallel):
    # One CPU budget for Nx and the suites that run their own workers: twice a slot's share of the
    # CPUs (cpus / NX_PARALLEL), since those workers mostly wait; at least 2, at most 8. On the work
    # Mac's 14 CPUs at NX_PARALLEL 8 that is 4 where each took 8 (2026-11-30, load 112 to 200).
    rig.run("pre", NX_PARALLEL=parallel)
    cpus = os.cpu_count() or 4
    want = min(8, max(2, -(-2 * cpus // int(parallel))))
    assert rig.nx_calls()[0]["env"]["DOTFILES_SUITE_WORKERS"] == str(want)


def test_post_shares_the_cpus_among_the_suites_it_runs(rig):
    # Post runs only the `apply:post` suites, fewer than NX_PARALLEL's slots, so each slot's share
    # is cpus / that count: one machine's post ran 5 suites at NX_PARALLEL 8, and seam-probe got 3
    # workers on 10 CPUs where 4 keep the same two-per-CPU budget (122 s, over the suite budget).
    rig.slow_list.write_text(json.dumps(["s1", "s2", "s3", "s4", "s5"]))
    rig.run("post", "--run", NX_PARALLEL="8")
    cpus = os.cpu_count() or 4
    want = min(8, max(2, -(-2 * cpus // 5)))
    assert rig.nx_calls()[0]["env"]["DOTFILES_SUITE_WORKERS"] == str(want)
    shows = [json.loads(line) for line in (rig.rec / "nx.show.calls").read_text().splitlines()]
    assert ["show", "projects", "--projects", "tag:apply:post", "--json"] in shows


def test_post_with_more_suites_than_slots_keeps_the_slots_share(rig):
    rig.slow_list.write_text(json.dumps(["s1", "s2", "s3", "s4", "s5"]))
    rig.run("post", "--run", NX_PARALLEL="2")
    cpus = os.cpu_count() or 4
    assert rig.nx_calls()[0]["env"]["DOTFILES_SUITE_WORKERS"] == str(min(8, max(2, -(-2 * cpus // 2))))


def test_post_falls_back_to_the_slots_when_nx_cannot_list_its_suites(rig):
    rig.run("post", "--run", NX_PARALLEL="8", NX_STUB_SHOW_RC="1")
    cpus = os.cpu_count() or 4
    want = min(8, max(2, -(-2 * cpus // 8)))
    assert rig.nx_calls()[0]["env"]["DOTFILES_SUITE_WORKERS"] == str(want)


def test_pre_shares_the_cpus_among_the_slots_whatever_post_runs(rig):
    rig.slow_list.write_text(json.dumps(["s1"]))
    rig.run("pre", NX_PARALLEL="8")
    cpus = os.cpu_count() or 4
    assert rig.nx_calls()[0]["env"]["DOTFILES_SUITE_WORKERS"] == str(min(8, max(2, -(-2 * cpus // 8))))


def test_pre_keeps_suite_workers_the_caller_set(rig):
    rig.run("pre", DOTFILES_SUITE_WORKERS="3")
    assert rig.nx_calls()[0]["env"]["DOTFILES_SUITE_WORKERS"] == "3"


def test_the_report_names_the_cpu_budget_the_suites_ran_under(rig):
    # A slow or failed apply on another machine is judged from its kept report, and whether the
    # budget ran there (and at what size) was otherwise readable only from the deployed source.
    rig.nx_out.write_text(NX_FAIL)
    rig.run("pre", NX_STUB_RC="1", NX_PARALLEL="2", DOTFILES_SUITE_WORKERS="3")
    [report] = (rig.root / "state" / "dotfiles").glob("pre-apply-*.log")
    assert "NX_PARALLEL=2 DOTFILES_SUITE_WORKERS=3" in report.read_text()


@pytest.mark.parametrize("mode", ["pre", "check"])
def test_git_configuration_passed_in_the_environment_does_not_reach_the_suites(rig, mode):
    rig.run(mode, GIT_CONFIG_COUNT="1", GIT_CONFIG_KEY_0="land.gate", GIT_CONFIG_VALUE_0="x",
            GIT_CONFIG_PARAMETERS="'user.name'='x'")
    env = rig.nx_calls()[0]["env"]
    assert not [k for k in env if k.startswith("GIT_CONFIG_") and k not in ("GIT_CONFIG_GLOBAL", "GIT_CONFIG_NOSYSTEM")]
    assert env["GIT_CONFIG_NOSYSTEM"] == "1", "the rig's own isolation is kept"


@pytest.mark.parametrize("mode", ["pre", "check"])
def test_git_s_repository_variables_from_a_hook_do_not_reach_the_suites(rig, mode):
    # git gives a hook GIT_DIR and GIT_PREFIX (GIT_INDEX_FILE for a partial commit). A suite that
    # inherited them ran its fixtures' git commands on the repository being committed to: on
    # 2026-12-01 one set core.bare in the real .git/config and one rewrote a worktree's index.
    rig.run(mode, GIT_DIR="/real/.git", GIT_INDEX_FILE="/real/.git/index", GIT_PREFIX="sub/",
            GIT_WORK_TREE="/real", GIT_COMMON_DIR="/real/.git", GIT_OBJECT_DIRECTORY="/real/objects")
    env = rig.nx_calls()[0]["env"]
    leaked = [k for k in ("GIT_DIR", "GIT_INDEX_FILE", "GIT_PREFIX", "GIT_WORK_TREE", "GIT_COMMON_DIR",
                          "GIT_OBJECT_DIRECTORY") if k in env]
    assert not leaked, leaked


KEEP_GIT = ("GIT_AUTHOR_NAME", "GIT_AUTHOR_EMAIL", "GIT_AUTHOR_DATE", "GIT_COMMITTER_NAME",
            "GIT_COMMITTER_EMAIL", "GIT_COMMITTER_DATE", "GIT_EDITOR", "GIT_PAGER", "GIT_SSH",
            "GIT_SSH_COMMAND", "GIT_SSH_VARIANT", "GIT_TERMINAL_PROMPT", "GIT_CONFIG_NOSYSTEM")


@pytest.mark.parametrize("mode", ["pre", "check"])
def test_every_git_variable_outside_the_allowlist_is_dropped_and_the_allowlist_survives(rig, mode):
    # An allowlist, not a list of what to drop: a git variable nobody has named (GIT_FUTURE_REDIRECT)
    # must not reach a suite, and GIT_CONFIG_GLOBAL is set per suite by the plugin, never inherited.
    rig.run(mode, GIT_FUTURE_REDIRECT="/real", GIT_CONFIG_GLOBAL="/real/gitconfig",
            **{k: "kept-" + k for k in KEEP_GIT})
    env = rig.nx_calls()[0]["env"]
    assert "GIT_FUTURE_REDIRECT" not in env and "GIT_CONFIG_GLOBAL" not in env, sorted(
        k for k in env if k.startswith("GIT_"))
    lost = [k for k in KEEP_GIT if env.get(k) != "kept-" + k]
    assert not lost, lost


def test_pre_removes_chezmoi_s_variables(rig):
    rig.run("pre", CHEZMOI="1", CHEZMOI_SOURCE_DIR="/somewhere")
    env = rig.nx_calls()[0]["env"]
    assert not [k for k in env if k.startswith("CHEZMOI")]


def test_a_failing_suite_aborts_the_apply_naming_it_and_its_log(rig):
    rig.nx_out.write_text(NX_FAIL)
    out = rig.run("pre", NX_STUB_RC="1")
    assert out.returncode == 1
    assert "apply ABORTED, nothing was deployed" in out.stderr
    assert "FAIL   test-broken.sh" in out.stderr
    assert "python3 tests/apply-suites.py run suite-broken" in out.stderr
    assert "the reason it failed" not in out.stderr, "the suite's own output stays in the log"
    log = Path(out.stderr.split("why, in full: ")[1].split()[0])
    assert "the reason it failed" in log.read_text()


def test_the_run_before_an_apply_names_each_suite_that_ran_as_ended(rig):
    out = rig.run("pre")
    assert "ended:" not in out.stderr, "a suite replayed from the cache is named"
    rig.nx_out.write_text(NX_FAIL)
    out = rig.run("pre", NX_STUB_RC="1")
    ended = [ln for ln in out.stderr.splitlines() if "ended:" in ln]
    assert ended == ["dotfiles pre-apply: ended: test-good.sh", "dotfiles pre-apply: ended: test-broken.sh"]


def test_a_suite_is_named_while_nx_still_runs(rig):
    """A run in which the next suite hangs has named those that ended."""
    code = """if True:
        import importlib.util, sys, tempfile, time
        spec = importlib.util.spec_from_file_location("runner", sys.argv[1])
        runner = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(runner)
        said = []
        runner.say = lambda tag, text: said.append(text)
        with tempfile.TemporaryFile("w+") as log:
            log.write("> nx run suite-before:test\\n")
            log.flush()
            with runner.naming_ended(log):
                log.write("> nx run suite-")
                log.flush()
                time.sleep(1.5)
                log.write("one:test\\n\\nPASS\\n")
                log.flush()
                until = time.time() + 20
                while not said and time.time() < until:
                    time.sleep(0.05)
                print(said)
        """
    out = subprocess.run([sys.executable, "-c", code, str(rig.src / "tests" / "apply-suites.py")],
                         capture_output=True, text=True, timeout=60)
    assert out.stdout == "['ended: suite-one']\n", out.stderr


def test_an_nx_failure_with_no_suite_named_still_aborts_and_shows_why(rig):
    rig.nx_out.write_text("Error: suites plugin: tests/coverage.map:3: a line with no globs\n")
    out = rig.run("pre", NX_STUB_RC="1")
    assert out.returncode == 1
    assert "apply ABORTED" in out.stderr
    assert "a line with no globs" in out.stderr


# --- pre: skips ------------------------------------------------------------------------------------

def test_the_skip_switch_skips_loudly(rig):
    out = rig.run("pre", DOTFILES_SKIP_PRE_APPLY="1", NX_STUB_RC="1")
    assert out.returncode == 0
    assert "SKIPPED by DOTFILES_SKIP_PRE_APPLY=1" in out.stderr
    assert rig.nx_calls() == []


def test_a_missing_suite_tool_skips_loudly(rig):
    (rig.bin / "uv").unlink()
    out = rig.run("pre", NX_STUB_RC="1")
    assert out.returncode == 0
    assert "suites SKIPPED, not installed: uv" in out.stderr
    assert rig.nx_calls() == []


# --- pre: Node -------------------------------------------------------------------------------------

def test_a_pin_fnm_has_not_installed_refuses_naming_the_install(rig):
    out = rig.run("pre", FNM_INSTALLED="24.18.0")
    assert out.returncode == 1
    assert f"fnm install {PIN}" in out.stderr
    assert "Apply ABORTED" in out.stderr
    assert rig.nx_calls() == []


def test_without_fnm_a_node_of_the_pinned_major_is_used(rig):
    rig.drop_fnm()
    out = rig.run("pre", NODE_VERSION="26.1.0")
    assert out.returncode == 0, out.stderr
    [call] = rig.nx_calls()
    assert "FNM_USED" not in call["env"]
    assert "Node v26.1.0 from PATH (no fnm)" in out.stderr


def test_without_fnm_a_node_of_another_major_refuses(rig):
    rig.drop_fnm()
    out = rig.run("pre", NODE_VERSION="24.18.0")
    assert out.returncode == 1
    assert "is v24.18.0, but .nvmrc pins 26.13.0" in out.stderr
    assert f"fnm install {PIN}" in out.stderr
    assert rig.nx_calls() == []


def test_without_fnm_or_node_the_apply_is_refused(rig):
    rig.drop_fnm()
    (rig.bin / "node").unlink()
    out = rig.run("pre")
    assert out.returncode == 1
    assert "no fnm and no node on PATH" in out.stderr
    assert rig.nx_calls() == []


# --- pre: the pin, from mise.toml or .nvmrc --------------------------------------------------------

def test_a_mise_toml_pin_alone_is_used(rig):
    (rig.src / ".nvmrc").unlink()
    rig.write_mise_toml(PIN)
    out = rig.run("pre")
    assert out.returncode == 0, out.stderr
    [call] = rig.nx_calls()
    assert call["env"].get("FNM_USED") == PIN


def test_the_mise_toml_pin_is_the_one_selected(rig):
    # fnm has only the pin installed and mise.toml names another version: the refusal names that
    # file and that version, so the version reached fnm from mise.toml.
    (rig.src / ".nvmrc").unlink()
    rig.write_mise_toml(OTHER)
    out = rig.run("pre")
    assert out.returncode == 1
    assert f"Node {OTHER} (mise.toml) is not installed in fnm" in out.stderr
    assert f"fnm install {OTHER}" in out.stderr


def test_a_mise_toml_and_an_nvmrc_that_agree_are_used(rig):
    rig.write_mise_toml(PIN)
    out = rig.run("pre")
    assert out.returncode == 0, out.stderr
    assert rig.nx_calls()[0]["env"].get("FNM_USED") == PIN


def test_a_mise_toml_and_an_nvmrc_that_disagree_refuse_naming_both(rig):
    rig.write_mise_toml(OTHER)
    out = rig.run("pre", FNM_INSTALLED=f"{PIN} {OTHER}")
    assert out.returncode == 1
    assert f"mise.toml pins Node {OTHER}" in out.stderr
    assert f".nvmrc pins {PIN}" in out.stderr
    assert "Apply ABORTED" in out.stderr
    assert rig.nx_calls() == []


def test_a_mise_toml_without_a_node_pin_falls_back_to_the_nvmrc(rig):
    (rig.src / "mise.toml").write_text('[tools]\npython = "3.15.2"\n\n[env]\nX = "1"\n')
    out = rig.run("pre")
    assert out.returncode == 0, out.stderr
    assert rig.nx_calls()[0]["env"].get("FNM_USED") == PIN


def test_neither_pin_file_refuses(rig):
    (rig.src / ".nvmrc").unlink()
    out = rig.run("pre")
    assert out.returncode == 1
    assert "mise.toml" in out.stderr and ".nvmrc" in out.stderr
    assert rig.nx_calls() == []


@pytest.mark.parametrize("value", ['"latest"', '"lts"', '["26.13.0"]', '{ version = "26.13.0" }'])
def test_a_mise_toml_pin_that_is_not_a_version_number_refuses(rig, value):
    (rig.src / ".nvmrc").unlink()
    (rig.src / "mise.toml").write_text(f"[tools]\nnode = {value}\n")
    out = rig.run("pre")
    assert out.returncode == 1
    assert "mise.toml" in out.stderr and "not a version number" in out.stderr
    assert rig.nx_calls() == []


def test_a_mise_toml_that_does_not_parse_refuses_naming_it(rig):
    (rig.src / "mise.toml").write_text("[tools\nnode = \n")
    out = rig.run("pre")
    assert out.returncode == 1
    assert "mise.toml" in out.stderr and "cannot be read" in out.stderr
    assert rig.nx_calls() == []


def test_a_python_without_tomllib_reads_a_plain_mise_toml_pin(rig):
    # macOS's command-line tools ship Python 3.9, which has no tomllib, and a hook may meet it first
    # on PATH (a managed Mac without Homebrew's Python). The pin is read the way bootstrap-mac.sh
    # reads it, so such a machine applies instead of being refused.
    (rig.src / ".nvmrc").unlink()
    rig.write_mise_toml(OTHER)
    out = rig.run_without_tomllib("pre", FNM_INSTALLED=f"{PIN} {OTHER}")
    assert out.returncode == 0, out.stderr
    [call] = rig.nx_calls()
    assert call["env"].get("FNM_USED") == OTHER


@pytest.mark.parametrize("text", [
    "# a comment\n[tools]\n  'node' = 'v{v}'  # the pin\n",
    'tools.node = "{v}"\n\n[env]\nX = "1"\n',
    '[env]\nnode = "1.2.3"\n\n[tools]\npython = "3.15.2"\n"node" = "{v}"\n',
])
def test_a_python_without_tomllib_reads_the_forms_bootstrap_mac_takes(rig, text):
    (rig.src / ".nvmrc").unlink()
    (rig.src / "mise.toml").write_text(text.replace("{v}", OTHER))
    out = rig.run_without_tomllib("pre", FNM_INSTALLED=f"{PIN} {OTHER}")
    assert out.returncode == 0, out.stderr
    assert rig.nx_calls()[0]["env"].get("FNM_USED") == OTHER


@pytest.mark.parametrize("text", [
    '[tools]\nnode = { version = "26.13.0" }\n',
    '[tools]\nnode = ["26.13.0"]\n',
    '[tools.node]\nversion = "26.13.0"\n',
    '[tools]\nnode = "26.13.0" extra\n',
    '[tools]\nnode = "latest"\n',
])
def test_a_python_without_tomllib_refuses_a_pin_it_cannot_take(rig, text):
    (rig.src / ".nvmrc").unlink()
    (rig.src / "mise.toml").write_text(text)
    out = rig.run_without_tomllib("pre")
    assert out.returncode == 1
    assert "mise.toml" in out.stderr and "3.11" in out.stderr
    assert rig.nx_calls() == []


def test_a_python_without_tomllib_and_an_nvmrc_that_disagrees_refuse_naming_both(rig):
    rig.write_mise_toml(OTHER)
    out = rig.run_without_tomllib("pre", FNM_INSTALLED=f"{PIN} {OTHER}")
    assert out.returncode == 1
    assert f"mise.toml pins Node {OTHER}" in out.stderr and f".nvmrc pins {PIN}" in out.stderr
    assert rig.nx_calls() == []


def test_a_python_without_tomllib_still_reads_an_nvmrc_alone(rig):
    out = rig.run_without_tomllib("pre")
    assert out.returncode == 0, out.stderr
    assert rig.nx_calls()[0]["env"].get("FNM_USED") == PIN


# --- pre: Node through mise, where mise is active (DOTFILES_MISE_SHIMS set) ------------------------

def test_mise_active_runs_node_through_mise_for_the_pin(rig):
    rig.add_mise()
    out = rig.run("pre", DOTFILES_MISE_SHIMS=str(rig.root / "shims"), MISE_INSTALLED=PIN)
    assert out.returncode == 0, out.stderr
    [call] = rig.nx_calls()
    assert call["env"].get("MISE_USED") == PIN, "Nx did not run under mise's pinned Node"
    assert "FNM_USED" not in call["env"]
    assert f"Node v{PIN} via mise" in out.stderr
    calls = rig.mise_calls()
    assert calls and all(c[:3] == ["exec", f"node@{PIN}", "--"] for c in calls), calls


def test_mise_active_gives_the_suites_the_tools_mise_resolves_not_its_shims(rig):
    # A shim finds its version through mise's configuration under HOME, and a suite that isolates
    # HOME takes that away, so a Python tool reached through the python3 shim failed only inside
    # such a suite (77 failures in one, 2026-11-30). The suites get the directories mise resolves
    # for this tree instead, once, and nothing else of mise's environment.
    rig.add_mise()
    shims = rig.root / "shims"
    shims.mkdir()
    out = rig.run("pre", DOTFILES_MISE_SHIMS=str(shims), MISE_INSTALLED=PIN,
                  PATH=str(shims) + os.pathsep + str(rig.bin))
    assert out.returncode == 0, out.stderr
    [call] = rig.nx_calls()
    path = call["env"]["PATH"].split(os.pathsep)
    assert str(shims) not in path, path
    assert str(rig.root / "pybin") in path, path
    assert "SOME_TOOL_VAR" not in call["env"]


def test_mise_active_refuses_when_mise_cannot_resolve_the_tools(rig):
    rig.add_mise()
    shims = rig.root / "shims"
    shims.mkdir()
    out = rig.run("pre", DOTFILES_MISE_SHIMS=str(shims), MISE_INSTALLED=PIN, MISE_ENV_FAILS="1",
                  PATH=str(shims) + os.pathsep + str(rig.bin))
    assert out.returncode != 0
    assert "mise env --json` gave no PATH" in out.stderr
    assert not rig.nx_calls()


def test_mise_active_with_no_shims_on_path_leaves_path_alone(rig):
    rig.add_mise()
    rig.run("pre", DOTFILES_MISE_SHIMS=str(rig.root / "shims"), MISE_INSTALLED=PIN)
    assert ["env", "--json"] not in rig.mise_calls()


def test_mise_active_takes_the_pin_from_mise_toml(rig):
    (rig.src / ".nvmrc").unlink()
    rig.write_mise_toml(PIN)
    rig.add_mise()
    out = rig.run("pre", DOTFILES_MISE_SHIMS=str(rig.root / "shims"), MISE_INSTALLED=PIN)
    assert out.returncode == 0, out.stderr
    assert rig.nx_calls()[0]["env"].get("MISE_USED") == PIN


def test_mise_active_never_lets_mise_install_or_reach_the_network(rig):
    rig.add_mise()
    rig.run("pre", DOTFILES_MISE_SHIMS=str(rig.root / "shims"), MISE_INSTALLED=PIN)
    envs = rig.mise_call_envs()
    assert envs, "mise was not called"
    for env in envs:
        assert env.get("MISE_EXEC_AUTO_INSTALL") == "false"
        assert env.get("MISE_AUTO_INSTALL") == "false"
        assert env.get("MISE_NOT_FOUND_AUTO_INSTALL") == "false"
        assert env.get("MISE_OFFLINE") == "1"


def test_mise_active_a_pin_mise_has_not_installed_refuses_naming_the_install(rig):
    rig.add_mise()
    out = rig.run("pre", DOTFILES_MISE_SHIMS=str(rig.root / "shims"), MISE_INSTALLED=OTHER)
    assert out.returncode == 1
    assert f"Node {PIN} (.nvmrc) is not installed in mise" in out.stderr
    assert f"mise install node@{PIN}" in out.stderr
    assert "fnm install" not in out.stderr
    assert rig.nx_calls() == []


def test_mise_active_a_path_node_of_another_version_is_not_taken_for_the_pin(rig):
    # With installing off, mise falls back to a node on PATH (measured on mise 2026.11.5, with a
    # warning); one of another version than the pin is refused.
    rig.add_mise()
    out = rig.run("pre", DOTFILES_MISE_SHIMS=str(rig.root / "shims"), MISE_INSTALLED="",
                  NODE_VERSION="26.1.0")
    assert out.returncode == 1
    assert f"mise install node@{PIN}" in out.stderr
    assert rig.nx_calls() == []


@pytest.mark.parametrize("shims", [None, ""])
def test_mise_on_path_but_not_active_selects_through_fnm_as_before(rig, shims):
    rig.add_mise()
    out = rig.run("pre", DOTFILES_MISE_SHIMS=shims, MISE_INSTALLED=PIN)
    assert out.returncode == 0, out.stderr
    assert rig.nx_calls()[0]["env"].get("FNM_USED") == PIN
    assert rig.mise_calls() == []


def test_mise_active_without_mise_on_path_selects_through_fnm_as_before(rig):
    out = rig.run("pre", DOTFILES_MISE_SHIMS=str(rig.root / "shims"))
    assert out.returncode == 0, out.stderr
    assert rig.nx_calls()[0]["env"].get("FNM_USED") == PIN


# --- pre: npm ci -----------------------------------------------------------------------------------

def test_npm_ci_is_skipped_when_the_install_matches_the_lockfile(rig):
    out = rig.run("pre")
    assert out.returncode == 0, out.stderr
    assert rig.npm_calls() == []
    assert "npm ci skipped" in out.stderr


def test_another_platform_s_optional_binary_missing_is_not_a_stale_install(rig):
    # The control for the cases below: the installed record lacks the darwin binary and the root.
    assert "node_modules/@nx/nx-darwin-arm64" not in json.loads(
        (rig.src / "node_modules" / ".package-lock.json").read_text())["packages"]
    rig.run("pre")
    assert rig.npm_calls() == []


@pytest.mark.parametrize("change", ["no-record", "version", "new-package"])
def test_npm_ci_runs_when_the_install_is_stale(rig, change):
    if change == "no-record":
        (rig.src / "node_modules" / ".package-lock.json").unlink()
    else:
        lock = json.loads(json.dumps(LOCK))
        if change == "version":
            lock["packages"]["node_modules/nx"]["version"] = "24.0.6"
        else:
            lock["packages"]["node_modules/undici"] = {"version": "7.30.1", "dev": True}
        rig.write_lock(lock)
    out = rig.run("pre")
    assert out.returncode == 0, out.stderr
    assert rig.npm_calls() == ["ci --engine-strict --no-audit --no-fund"]
    assert "npm ci ran" in out.stderr
    assert len(rig.nx_calls()) == 1


def test_the_runner_s_npm_ci_keeps_no_copy_of_nx_s_compiled_file(rig):
    (rig.src / "node_modules" / ".package-lock.json").unlink()
    rig.run("pre", NX_SKIP_NATIVE_FILE_CACHE="")
    given = (rig.rec / "npm.nocopy").read_text().splitlines()
    assert given == ["true"]


def test_a_failed_npm_ci_refuses_the_apply(rig):
    (rig.src / "node_modules" / ".package-lock.json").unlink()
    out = rig.run("pre", NPM_STUB_RC="1")
    assert out.returncode == 1
    assert "npm ci failed" in out.stderr
    assert rig.nx_calls() == []


# --- post ------------------------------------------------------------------------------------------

def test_post_returns_at_once_and_the_detached_run_records_a_pass(rig):
    out = rig.run("post", NX_STUB_HOLD="1")
    assert out.returncode == 0
    assert rig.wait_for(rig.rec / "nx.calls"), "the run did not start"
    assert not rig.status.exists(), "the hook waited for the run"
    (rig.root / "release").touch()
    assert rig.wait_for(rig.status)
    rig.wait_idle()
    tree = rig.git("rev-parse", "HEAD^{tree}").strip()
    when, label, result, log = rig.status.read_text().split()
    assert (label, result) == (tree, "pass")
    assert "PASS   test-good.sh" in Path(log).read_text()
    assert rig.nx_calls()[0]["argv"] == ["run-many", "-t", "test", "--outputStyle=static",
                                         "--skip-nx-cache", "--projects=tag:apply:post"]


def test_post_failure_calls_the_alert_hook_with_the_suites_and_the_log(rig):
    rig.nx_out.write_text(NX_FAIL)
    alert = rig.root / "cfg" / "dotfiles" / "alert"
    stub(alert, f"open({str(rig.rec / 'alert')!r}, 'w').write(sys.argv[1])\n")
    out = rig.run("post", "--run", NX_STUB_RC="1")
    assert out.returncode == 1
    msg = rig.wait_text(rig.rec / "alert")
    log = rig.status.read_text().split()[3]
    assert "test-broken.sh" in msg and log in msg
    assert " FAIL " in rig.status.read_text()


# --- the profile: each mode's latest run keeps what every suite took ------------------------------

@pytest.mark.parametrize("mode", ["pre", "check"])
def test_a_pass_names_the_three_slowest_suites_from_its_own_profile(rig, mode):
    out = rig.run(mode)
    assert out.returncode == 0, out.stderr
    [call] = rig.nx_calls()
    assert call["env"].get("NX_PROFILE") == f".nx/profile-{mode}.json"
    assert (rig.src / ".nx" / f"profile-{mode}.json").exists(), "the profile is kept after a pass"
    assert SLOWEST in out.stderr, out.stderr


def test_a_profile_the_caller_set_is_used_and_read(rig):
    out = rig.run("pre", NX_PROFILE="mine/p.json")
    assert out.returncode == 0, out.stderr
    assert rig.nx_calls()[0]["env"].get("NX_PROFILE") == "mine/p.json"
    assert SLOWEST in out.stderr and not (rig.src / ".nx" / "profile-pre.json").exists()


def test_a_run_that_writes_no_profile_reports_none_and_never_the_last_runs(rig):
    old = rig.src / ".nx" / "profile-pre.json"
    old.parent.mkdir()
    old.write_text(json.dumps(NX_PROFILE_EVENTS))
    rig.nx_profile.unlink()
    out = rig.run("pre")
    assert out.returncode == 0, out.stderr
    assert "slowest" not in out.stderr and not old.exists()


def test_an_unreadable_profile_reports_none_and_the_pass_stands(rig):
    rig.nx_profile.write_text("{not json")
    out = rig.run("pre")
    assert out.returncode == 0 and "slowest" not in out.stderr, out.stderr


def kept_profiles(rig, mode):
    return sorted((rig.root / "state" / "dotfiles" / "nx-profiles").glob(f"profile-{mode}-*.json"))


@pytest.mark.parametrize("mode,args", [("pre", ()), ("check", ()), ("post", ("--run",))])
def test_each_run_keeps_a_dated_copy_of_its_profile(rig, mode, args):
    out = rig.run(mode, *args)
    assert out.returncode == 0, out.stderr
    [kept] = kept_profiles(rig, mode)
    assert re.fullmatch(rf"profile-{mode}-\d{{8}}T\d{{6}}Z\.json", kept.name), kept.name
    assert json.loads(kept.read_text()) == NX_PROFILE_EVENTS


def test_a_failing_run_keeps_its_profile_too(rig):
    rig.nx_out.write_text(NX_FAIL)
    out = rig.run("check", NX_STUB_RC="1")
    assert out.returncode == 1 and len(kept_profiles(rig, "check")) == 1, out.stderr


def test_a_run_that_writes_no_profile_keeps_no_copy(rig):
    rig.nx_profile.unlink()
    assert rig.run("pre").returncode == 0
    assert kept_profiles(rig, "pre") == []


def test_only_the_newest_copies_of_each_mode_are_kept(rig):
    d = rig.root / "state" / "dotfiles" / "nx-profiles"
    d.mkdir(parents=True)
    for i in range(KEEP_PROFILES + 3):
        (d / f"profile-pre-2020010{i // 10}T0000{i % 10:02d}Z.json").write_text("[]")
    (d / "profile-post-20200101T000000Z.json").write_text("[]")
    assert rig.run("pre").returncode == 0
    kept = kept_profiles(rig, "pre")
    assert len(kept) == KEEP_PROFILES and kept[-1].read_text() != "[]", [k.name for k in kept]
    assert not (d / "profile-pre-20200100T000000Z.json").exists()
    assert kept_profiles(rig, "post"), "another mode's copies are not pruned"


def test_a_copy_that_cannot_be_kept_leaves_the_run_s_result_alone(rig):
    d = rig.root / "state" / "dotfiles"
    d.mkdir(parents=True)
    (d / "nx-profiles").write_text("not a directory")
    out = rig.run("pre")
    assert out.returncode == 0 and SLOWEST in out.stderr, out.stderr


# --- CPU seconds per suite, written by each suite's wrapper (tools/nx/suites.js) ------------------

CPU = {"test-fast.sh": "2.00 1.50 0.50\n", "test-slow.py": "50.25 120.00 30.00\n", "test-junk.sh": "x y\n"}


def post_log(rig):
    [log] = sorted((rig.root / "state" / "dotfiles").glob("post-apply-*.log"))
    return log.read_text()


def kept_cpu(rig, mode):
    return sorted((rig.root / "state" / "dotfiles" / "nx-profiles").glob(f"cpu-{mode}-*.json"))


def test_the_log_lists_each_suite_s_cpu_longest_first_and_keeps_a_copy(rig):
    out = rig.run("post", "--run", NX_STUB_CPU=json.dumps(CPU))
    assert out.returncode == 0, out.stderr
    lines = [ln for ln in post_log(rig).splitlines() if ln.startswith("apply-suites: ")]
    i = lines.index("apply-suites: seconds per suite that ran: wall, user CPU, system CPU, system share of CPU")
    rows = [ln.split() for ln in lines[i + 1:i + 4]]
    assert rows == [["apply-suites:", "test-slow.py", "50.2", "120.0", "30.0", "20%"],
                    ["apply-suites:", "test-fast.sh", "2.0", "1.5", "0.5", "25%"],
                    ["apply-suites:", "total", "CPU", "121.5", "30.5", "20%"]], lines
    assert not any("test-junk.sh" in ln for ln in lines), "a line that does not parse is skipped"
    [kept] = kept_cpu(rig, "post")
    assert re.fullmatch(r"cpu-post-\d{8}T\d{6}Z\.json", kept.name), kept.name
    assert json.loads(kept.read_text()) == {"mode": "post", "suites": {
        "test-fast.sh": {"wall": 2.0, "user": 1.5, "system": 0.5},
        "test-slow.py": {"wall": 50.25, "user": 120.0, "system": 30.0}}}
    d = rig.nx_calls()[0]["env"]["SUITE_CPU_DIR"]
    assert d and not os.path.exists(d), "the run's own directory is removed"


def test_no_suite_ran_no_cpu_report_and_no_copy(rig):
    assert rig.run("post", "--run").returncode == 0
    assert "seconds per suite" not in post_log(rig) and kept_cpu(rig, "post") == []
    assert rig.nx_calls()[0]["env"].get("SUITE_CPU_DIR"), "the suites are always given a directory"


def test_a_cpu_directory_the_caller_set_is_used_and_left(rig):
    mine = rig.root / "mine-cpu"
    mine.mkdir()
    out = rig.run("pre", SUITE_CPU_DIR=str(mine), NX_STUB_CPU=json.dumps(CPU))
    assert out.returncode == 0, out.stderr
    assert rig.nx_calls()[0]["env"]["SUITE_CPU_DIR"] == str(mine)
    assert (mine / "test-slow.py").exists() and len(kept_cpu(rig, "pre")) == 1


def test_only_the_newest_cpu_copies_of_each_mode_are_kept(rig):
    d = rig.root / "state" / "dotfiles" / "nx-profiles"
    d.mkdir(parents=True)
    for i in range(KEEP_PROFILES + 3):
        (d / f"cpu-pre-2020010{i // 10}T0000{i % 10:02d}Z.json").write_text("{}")
    assert rig.run("pre", NX_STUB_CPU=json.dumps(CPU)).returncode == 0
    kept = kept_cpu(rig, "pre")
    assert len(kept) == KEEP_PROFILES and kept[-1].read_text() != "{}", [k.name for k in kept]


@pytest.mark.parametrize("rc", ["0", "1"])
def test_post_s_ledger_line_names_the_slowest_suites_pass_or_fail(rig, rc):
    if rc == "1":
        rig.nx_out.write_text(NX_FAIL)
    out = rig.run("post", "--run", NX_STUB_RC=rc)
    assert out.returncode == int(rc), out.stderr
    [row] = [r for r in rig.ledger() if r[1] in ("post-pass", "post-FAIL")]
    assert row[1] == ("post-pass" if rc == "0" else "post-FAIL") and row[3].endswith("; " + SLOWEST), row


def test_post_without_an_alert_hook_fails_quietly_and_a_plain_file_is_not_run(rig):
    rig.nx_out.write_text(NX_FAIL)
    out = rig.run("post", "--run", NX_STUB_RC="1")
    assert (out.returncode, out.stderr) == (1, "")
    alert = rig.root / "cfg" / "dotfiles" / "alert"
    alert.write_text(f"#!/bin/sh\necho ran > {rig.rec / 'alert'}\n")
    rig.run("post", "--run", NX_STUB_RC="1")
    time.sleep(0.5)
    assert not (rig.rec / "alert").exists()


def test_post_names_a_refused_setup_in_the_alert(rig):
    alert = rig.root / "cfg" / "dotfiles" / "alert"
    stub(alert, f"open({str(rig.rec / 'alert')!r}, 'w').write(sys.argv[1])\n")
    out = rig.run("post", "--run", FNM_INSTALLED="")
    assert out.returncode == 1
    assert f"fnm install {PIN}" in rig.wait_text(rig.rec / "alert")


def test_a_dirty_tree_is_tested_and_labelled_dirty(rig):
    (rig.src / ".nvmrc").write_text(PIN + "\n\n")
    rig.run("post", "--run")
    assert " dirty pass " in rig.status.read_text()


def test_a_second_run_while_one_holds_the_lock_tests_nothing(rig):
    rig.run("post", NX_STUB_HOLD="1")
    assert rig.wait_for(rig.rec / "nx.calls")
    second = rig.run("post", "--run", NX_STUB_HOLD="1")
    assert second.returncode == 0
    assert len(rig.nx_calls()) == 1
    (rig.root / "release").touch()
    assert rig.wait_for(rig.status)
    rig.wait_idle()
    assert len(rig.nx_calls()) == 1


def test_a_lock_whose_holder_is_gone_is_reclaimed(rig):
    rig.lock.mkdir()
    (rig.lock / "pid").write_text("999999\n")
    out = rig.run("post", "--run")
    assert out.returncode == 0
    assert len(rig.nx_calls()) == 1
    assert not rig.lock.exists()


def test_post_keeps_the_newest_five_logs(rig):
    d = rig.root / "state" / "dotfiles"
    d.mkdir(parents=True, exist_ok=True)
    for i in range(1, 8):
        (d / f"post-apply-2020010{i}T000000Z.log").touch()
    rig.run("post", "--run")
    logs = sorted(p.name for p in d.glob("post-apply-*.log"))
    assert len(logs) == 5
    assert "post-apply-20200101T000000Z.log" not in logs


@pytest.mark.parametrize("why", ["switch", "tool"])
def test_post_skips_loudly(rig, why):
    extra = {"DOTFILES_SKIP_POST_APPLY": "1"} if why == "switch" else {}
    if why == "tool":
        (rig.bin / "gitleaks").unlink()
    out = rig.run("post", **extra)
    assert out.returncode == 0
    assert "SKIPPED" in out.stderr
    time.sleep(0.3)
    assert rig.nx_calls() == []


# --- the apply ledger ------------------------------------------------------------------------------

def test_a_passing_pre_records_its_start_and_its_end_with_the_source_head(rig):
    out = rig.run("pre")
    assert out.returncode == 0, out.stderr
    head = rig.git("rev-parse", "--short", "HEAD").strip()
    assert rig.ledger() == [("base", "start", head, ""), ("base", "checked", head, "pre: 0 ran, 0 replayed")]


def test_a_dirty_source_is_recorded_dirty(rig):
    (rig.src / ".nvmrc").write_text(PIN + "\n\n")
    rig.run("pre")
    assert rig.ledger()[0][2].endswith("-dirty")


# An apply reads every .chezmoidata file and .chezmoidata/ directory BELOW the source root too, outside
# a dot folder not named .chezmoi*, and a later one replaces an earlier one's lists. Pre refuses every
# nested data file, a copy of the checkout's file at the same relative path included. A
# worktree under .claude/worktrees or .worktrees is not read by an apply, so pre passes it (only
# `chezmoi data` and `execute-template` read it, which is why the suites render from a copy).

def nested(rig, rel: str, text: str) -> Path:
    p = rig.src / rel
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(text)
    return p


def root_data(rig):
    nested(rig, ".chezmoidata.yaml", "a: 1\n")
    nested(rig, ".chezmoidata/grants.toml", "x = [1, 2]\n")


@pytest.mark.parametrize("folder", [".claude/worktrees/w", ".worktrees/w"])
def test_pre_passes_a_worktree_whose_data_matches_the_checkout(rig, folder):
    root_data(rig)
    nested(rig, f"{folder}/.chezmoidata.yaml", "a: 1\n")
    nested(rig, f"{folder}/.chezmoidata/grants.toml", "x = [1, 2]\n")
    out = rig.run("pre")
    assert out.returncode == 0, out.stderr
    assert len(rig.nx_calls()) == 1


@pytest.mark.parametrize("rel,text", [
    ("somewhere/.chezmoidata.yaml", "a: 1\n"),
    ("somewhere/.chezmoidata/grants.toml", "x = [1, 2]\n"),
    ("node_modules/pkg/.chezmoidata.yaml", "a: 1\n"),
    ("ci-x/sub/.chezmoidata/grants.toml", "x = [1, 2]\n"),
])
def test_pre_refuses_nested_data_that_matches_the_checkout_byte_for_byte(rig, rel, text):
    root_data(rig)
    nested(rig, rel, text)
    out = rig.run("pre")
    assert out.returncode == 1
    assert rig.nx_calls() == [], "the suites ran although the apply was refused"
    assert rel in out.stderr and "same bytes as the checkout's" in out.stderr and "Apply ABORTED" in out.stderr
    assert rig.events() == ["start", "refused"]
    assert "nested chezmoi data" in rig.ledger()[1][3] and rel in rig.ledger()[1][3]
    assert "identical" not in out.stderr and "up to date" not in out.stderr


@pytest.mark.parametrize("rel,text", [
    (".claude/worktrees/w/.chezmoidata/grants.toml", "x = [1]\n"),
    (".worktrees/w/.chezmoidata.yaml", "a: 2\n"),
])
def test_pre_passes_a_worktree_whose_data_differs_since_an_apply_never_reads_it(rig, rel, text):
    root_data(rig)
    nested(rig, rel, text)
    out = rig.run("pre")
    assert out.returncode == 0, out.stderr
    assert len(rig.nx_calls()) == 1


@pytest.mark.parametrize("rel,text", [
    ("wt/w/.chezmoidata/grants.toml", "x = [1]\n"),                   # a list an older base had
    ("wt/w/.chezmoidata.yaml", "a: 2\n"),                             # the root file, changed
    ("wt/w/.chezmoidata/new.toml", "y = 1\n"),                        # no counterpart at all
    ("somewhere/deeper/.chezmoidata/grants.toml", "x = [1]\n"),       # not only one folder
    ("somewhere/.chezmoidata/deep/new.toml", "y = 1\n"),              # below the first level
    ("node_modules/pkg/.chezmoidata.yaml", "a: 2\n"),                 # an apply reads node_modules data
    ("node_modules/a/node_modules/b/.chezmoidata/g.toml", "x = [1]\n"),  # at any depth
])
def test_pre_refuses_nested_data_that_would_change_what_the_apply_renders(rig, rel, text):
    root_data(rig)
    nested(rig, rel, text)
    out = rig.run("pre")
    assert out.returncode == 1
    assert rig.nx_calls() == [], "the suites ran although the apply was refused"
    assert rel in out.stderr and "Apply ABORTED" in out.stderr
    assert rig.events() == ["start", "refused"]
    assert "nested chezmoi data" in rig.ledger()[1][3] and rel in rig.ledger()[1][3]


# The line `pre` prints for a finding must be true of every kind the guard returns: chezmoi reads some,
# ignores some (`.chezmoidata.txt`, a dot file in `.chezmoidata/`), fails on some (`.chezmoidata/README.md`,
# data in `.chezmoitemplates/`), and for some the render is the same. So it says only that the file is
# chezmoi data below the source root, by name.
NEUTRAL = "is chezmoi data below the source root"
KINDS = [
    ("sub/.chezmoidata.txt", "a: 2\n"),                      # a name chezmoi does not read
    ("sub/.chezmoidata.yaml.bak", "a: 2\n"),                 # likewise
    ("sub/.chezmoidata/.hidden.yaml", "a: 2\n"),             # a dot file inside the folder: ignored
    ("sub/.chezmoidata/.hid/a.yaml", "a: 2\n"),              # a dot folder inside the folder: ignored
    ("sub/.chezmoidata.yaml", ""),                            # empty: changes nothing
    (".chezmoitemplates/.chezmoidata.yaml", "a: 2\n"),       # chezmoi fails first
    (".chezmoiscripts/.chezmoidata.yaml", "a: 2\n"),
    (".chezmoiexternals/.chezmoidata.yaml", "a: 2\n"),
    ("sub/.chezmoidata/README.md", "text\n"),                # chezmoi fails on a non-data file
]


@pytest.mark.parametrize("rel,text", KINDS)
def test_pre_says_of_every_kind_only_that_it_is_chezmoi_data_below_the_root_and_names_the_file(rig, rel, text):
    root_data(rig)
    nested(rig, rel, text)
    out = rig.run("pre")
    assert out.returncode == 1 and rig.nx_calls() == []
    assert rel in out.stderr and NEUTRAL in out.stderr
    for false in ("change the data an apply renders", "changes what an apply renders", "folder that holds",
                  "Remove each folder"):
        assert false not in out.stderr and false not in rig.ledger()[1][3], false
    assert_no_step(out.stderr)
    assert "nested chezmoi data below the source root" in rig.ledger()[1][3] and rel in rig.ledger()[1][3]


# What an apply does with each kind, as `chezmoi cat` shows it (tests/test-nested-data-cli.py measures each
# one against the chezmoi on the machine); a same-bytes line must say that and no more. Its part before
# the comma is the twin the guard compares with.
KIND_TAIL = {
    "sub/.chezmoidata.txt": "an apply ignores it",
    "sub/.chezmoidata.yaml.bak": "an apply ignores it",
    "sub/.chezmoidata/.hidden.yaml": "an apply ignores it",
    "sub/.chezmoidata/.hid/a.yaml": "an apply ignores it",
    "sub/.chezmoidata.yaml": "of a kind an apply reads unless .chezmoiignore names a plain folder above it",
    ".chezmoitemplates/.chezmoidata.yaml": "chezmoi fails: not allowed in .chezmoitemplates directory",
    ".chezmoiscripts/.chezmoidata.yaml": "chezmoi fails: not allowed in .chezmoiscripts directory",
    ".chezmoiexternals/.chezmoidata.yaml": "chezmoi fails: not allowed in .chezmoiexternals directory",
    "sub/.chezmoidata/README.md": "chezmoi fails: unknown format unless .chezmoiignore names a plain folder above it",
}


@pytest.mark.parametrize("rel,text", KINDS)
def test_pre_says_of_a_same_bytes_copy_of_every_kind_only_what_an_apply_does_with_that_kind(rig, rel, text):
    twin = rel.split("/.chezmoidata/", 1)
    twin_rel = ".chezmoidata/" + twin[1] if len(twin) == 2 else rel.rsplit("/", 1)[-1]
    nested(rig, twin_rel, text)
    nested(rig, rel, text)
    out = rig.run("pre")
    assert out.returncode == 1 and rig.nx_calls() == []
    line = next(ln.strip() for ln in out.stderr.splitlines() if ln.strip().startswith(f"'{rel}' ("))
    assert line == f"'{rel}' (same bytes as the checkout's '{twin_rel}', {KIND_TAIL[rel]})", line
    if "an apply reads" not in KIND_TAIL[rel]:
        assert "an apply reads" not in line


def test_pre_says_of_a_same_bytes_copy_beside_a_single_root_file_only_that_it_is_chezmoi_data(rig):
    nested(rig, ".chezmoidata.yaml", "a: 1\n")
    nested(rig, "sub/.chezmoidata.yaml", "a: 1\n")
    out = rig.run("pre")
    assert out.returncode == 1
    assert "'sub/.chezmoidata.yaml' (same bytes" in out.stderr and NEUTRAL in out.stderr
    assert "renders" not in out.stderr and "renders" not in rig.ledger()[1][3]


def test_pre_does_not_claim_a_finding_it_could_not_read_changes_the_render(rig):
    root_data(rig)
    d = rig.src / "sub" / ".chezmoidata"
    d.mkdir(parents=True)
    (d / "gone.yaml").symlink_to(rig.src / "nowhere.yaml")
    out = rig.run("pre")
    assert out.returncode == 1 and rig.nx_calls() == []
    assert "cannot read the source tree" in out.stderr and "renders" not in out.stderr


NOTE = ("Paths are relative to the source root. Chezmoi reads data by name in folders below the root. A finding is"
        " such a file or folder, or a link that may lead to one. Nothing was changed. This check prints no command: a"
        " session works out the step. First it checks four things. Is there a Git repository around or inside the data,"
        " with or without a .git entry? Is the data in a worktree or a clone? Does a link lead into its folder or out"
        " of it? Does that folder hold files that exist nowhere else? Until each of these is answered, it moves the"
        " data aside and does not delete it.")


def assert_no_step(stderr: str) -> None:
    """The fixed text is there once, on its own line, and nothing outside it holds a step."""
    assert [ln.strip() for ln in stderr.splitlines()].count(NOTE) == 1, stderr
    rest = stderr.replace(NOTE, "")
    assert not [w for w in ("unlink", "rm ", "git worktree", "remove", "move", "delete", "leave ") if w in rest], rest


def refused_for_a_link(rig, *starts: str) -> None:
    """`pre` refuses, names each of `starts` on a line of its own, and prints no step for any of them."""
    out = rig.run("pre")
    assert out.returncode == 1 and rig.nx_calls() == []
    lines = [ln.strip() for ln in out.stderr.splitlines()]
    assert all(any(ln.startswith(s) for ln in lines) for s in starts), out.stderr
    assert "Apply ABORTED, nothing was deployed." in out.stderr
    assert_no_step(out.stderr)


def test_pre_names_a_link_that_is_data_and_prints_no_command(rig):
    root_data(rig)
    (rig.src / "store").mkdir()
    (rig.src / "store" / "x.yaml").write_text("who: linked\n")
    (rig.src / "sub").mkdir()
    (rig.src / "sub" / ".chezmoidata").symlink_to(rig.src / "store", target_is_directory=True)
    refused_for_a_link(rig, "'sub/.chezmoidata' -> ")


@pytest.mark.parametrize("link", [".chezmoidata.yaml", ".chezmoitemplates/t", ".chezmoiignore"])
def test_pre_names_the_data_and_the_link_that_reaches_it_and_prints_no_command(rig, link):
    nested(rig, "sub/.chezmoidata.yaml", "a: 1\n")
    nested(rig, "other/.chezmoidata.toml", "b = 1\n")
    (rig.src / link).parent.mkdir(exist_ok=True)
    (rig.src / link).unlink(missing_ok=True)
    (rig.src / link).symlink_to(rig.src / "sub" / ".chezmoidata.yaml")
    refused_for_a_link(rig, "'sub/.chezmoidata.yaml' (", "'other/.chezmoidata.toml' (", f"'{link}' -> ")


@pytest.mark.parametrize("git_entry", ["file", "folder"])
def test_pre_gives_no_step_for_a_repository_or_a_worktree(rig, git_entry):
    root_data(rig)
    nested(rig, "sub/.chezmoidata.yaml/" + (".git" if git_entry == "file" else ".git/HEAD"), "x\n")
    nested(rig, "wt/.chezmoidata/grants.toml", "x = [1]\n")
    nested(rig, "wt/.git", "gitdir: /elsewhere\n")
    out = rig.run("pre")
    assert out.returncode == 1 and rig.nx_calls() == []
    assert "'sub/.chezmoidata.yaml' (" in out.stderr and "'wt/.chezmoidata/grants.toml' (" in out.stderr
    assert_no_step(out.stderr)


@pytest.mark.skipif(os.geteuid() == 0, reason="root reads a mode-000 file")
def test_pre_prints_a_finding_beside_a_file_it_cannot_read(rig):
    root_data(rig)
    nested(rig, "sub/.chezmoidata.yaml", "a: 2\n")
    f = nested(rig, "other/.chezmoidata.yaml", "a: 3\n")
    f.chmod(0)
    try:
        out = rig.run("pre")
    finally:
        f.chmod(0o644)
    assert out.returncode == 1 and rig.nx_calls() == []
    assert "'sub/.chezmoidata.yaml' (" in out.stderr and "cannot read the source tree" in out.stderr
    assert "'other/.chezmoidata.yaml': Permission denied" in out.stderr
    assert_no_step(out.stderr)


@pytest.mark.skipif(os.geteuid() == 0, reason="root reads a mode-000 file")
def test_pre_error_for_a_file_below_a_linked_folder_names_the_link_and_no_path_through_it(rig):
    root_data(rig)
    store = rig.src.parent / "outside-store"
    store.mkdir()
    f = store / "real.yaml"
    f.write_text("who: real\n")
    (rig.src / "sub").mkdir()
    (rig.src / "sub" / ".chezmoidata").symlink_to(store, target_is_directory=True)
    f.chmod(0)
    try:
        out = rig.run("pre")
    finally:
        f.chmod(0o644)
    assert out.returncode == 1 and rig.nx_calls() == []
    assert "cannot read the source tree" in out.stderr and "'sub/.chezmoidata' -> " in out.stderr
    assert "unlink" not in out.stderr
    assert " is a link to a folder, and 'real.yaml' below it cannot be read" in out.stderr, out.stderr
    assert "/real.yaml" not in out.stderr and "sub/.chezmoidata/" not in out.stderr, out.stderr


def test_pre_does_not_look_inside_git_or_a_dot_folder_an_apply_never_enters(rig):
    root_data(rig)
    nested(rig, ".git/x/.chezmoidata.yaml", "a: 9\n")
    nested(rig, ".chezmoifoo/.chezmoidata.yaml", "a: 9\n")
    nested(rig, "node_modules/pkg/.hid/.chezmoidata.yaml", "a: 9\n")
    nested(rig, "node_modules/pkg/package.json", "{}")
    nested(rig, "node_modules/pkg/other.toml", "x = [9]\n")
    out = rig.run("pre")
    assert out.returncode == 0, out.stderr


def test_pre_refuses_a_chezmoiroot_that_names_no_folder(rig):
    nested(rig, ".chezmoiroot", "nowhere\n")
    out = rig.run("pre")
    assert out.returncode == 1
    assert rig.nx_calls() == []
    assert ".chezmoiroot" in out.stderr and "Apply ABORTED" in out.stderr
    assert rig.events() == ["start", "refused"]


# --- the pinning test runs before the missing-tool skip ---------------------------------------------
# `pre` runs tests/test-chezmoi-skips-worktrees.py (`--plain`: python3 and chezmoi only) once the nested
# data guard has passed, and before it looks for the tools the other suites need, so a machine missing
# one of those still refuses an apply its chezmoi would corrupt. chezmoi or python3 missing: it does
# not run, as before. DOTFILES_SKIP_PRE_APPLY=1 skips it with the rest.

real_chezmoi = pytest.mark.skipif(shutil.which("chezmoi") is None, reason="chezmoi not installed")


def add_pin(rig, broken: bool = False) -> None:
    """The pinning test in the rig's tree, and a chezmoi on its PATH: the real one, or a stand-in that
    fails every call (so that the pin cannot pass)."""
    shutil.copy(HERE / "test-chezmoi-skips-worktrees.py", rig.src / "tests" / "test-chezmoi-skips-worktrees.py")
    if broken:
        stub(rig.bin / "chezmoi", "sys.exit(1)\n")
    else:
        os.symlink(shutil.which("chezmoi"), rig.bin / "chezmoi")


@real_chezmoi
def test_the_pin_runs_and_passes_before_the_suites(rig):
    add_pin(rig)
    out = rig.run("pre")
    assert out.returncode == 0, out.stderr
    assert "ran with chezmoi" in out.stderr
    assert len(rig.nx_calls()) == 1


@real_chezmoi
def test_the_pin_runs_although_another_suite_tool_is_missing(rig):
    add_pin(rig)
    (rig.bin / "uv").unlink()
    out = rig.run("pre")
    assert out.returncode == 0, out.stderr
    assert "ran with chezmoi" in out.stderr and "suites SKIPPED, not installed: uv" in out.stderr
    assert rig.nx_calls() == []
    assert rig.events() == ["start", "skipped"]


def test_a_failing_pin_refuses_the_apply_although_another_suite_tool_is_missing(rig):
    add_pin(rig, broken=True)
    (rig.bin / "uv").unlink()
    out = rig.run("pre")
    assert out.returncode == 1
    assert "test-chezmoi-skips-worktrees.py failed" in out.stderr and "Apply ABORTED" in out.stderr
    assert rig.nx_calls() == []
    assert rig.events() == ["start", "refused"]
    assert "chezmoi no longer skips worktrees" in rig.ledger()[1][3]


def test_a_failing_pin_refuses_the_apply_with_every_tool_present(rig):
    add_pin(rig, broken=True)
    out = rig.run("pre")
    assert out.returncode == 1
    assert rig.nx_calls() == [], "the suites ran although the apply was refused"
    assert rig.events() == ["start", "refused"]


def test_the_pin_runs_in_the_small_environment_not_the_callers(rig):
    """A stand-in for the pinning test records the names it was given, and its HOME. Names only: a
    failure here must print no value."""
    seen = rig.rec / "pin-env.json"
    (rig.src / "tests" / "test-chezmoi-skips-worktrees.py").write_text(
        "import json, os\n"
        f"json.dump({{'names': sorted(os.environ), 'home': os.environ.get('HOME')}}, open({str(seen)!r}, 'w'))\n")
    stub(rig.bin / "chezmoi", "sys.exit(0)\n")
    out = rig.run("pre", ZZ_PIN_MADE_UP="made-up-value")
    assert out.returncode == 0, out.stderr
    got = json.loads(seen.read_text())
    assert "ZZ_PIN_MADE_UP" not in got["names"]
    assert "MISE_NO_ENV" in got["names"]
    assert got["home"] != str(rig.root / "home")
    assert not os.path.exists(got["home"])
    assert not (rig.src / "tests" / "__pycache__").exists(), "loading the builder left bytecode in the checkout"


def test_without_chezmoi_the_pin_does_not_run_and_a_missing_tool_still_skips(rig):
    shutil.copy(HERE / "test-chezmoi-skips-worktrees.py", rig.src / "tests" / "test-chezmoi-skips-worktrees.py")
    (rig.bin / "uv").unlink()
    out = rig.run("pre", NX_STUB_RC="1")
    assert out.returncode == 0
    assert "ran with chezmoi" not in out.stderr and "suites SKIPPED, not installed: uv" in out.stderr
    assert rig.events() == ["start", "skipped"]


@real_chezmoi
def test_without_git_the_pin_still_runs(rig):
    """The pinning test calls no git, so a machine without it still tests its chezmoi."""
    add_pin(rig)
    (rig.bin / "git").unlink()
    out = rig.run("pre")
    assert out.returncode == 0, out.stderr
    assert "ran with chezmoi" in out.stderr and "suites SKIPPED, not installed: git" in out.stderr


def test_without_git_a_failing_pin_still_refuses(rig):
    add_pin(rig, broken=True)
    (rig.bin / "git").unlink()
    out = rig.run("pre")
    assert out.returncode == 1 and "test-chezmoi-skips-worktrees.py failed" in out.stderr


def test_the_skip_switch_skips_the_pin_too(rig):
    add_pin(rig, broken=True)
    out = rig.run("pre", DOTFILES_SKIP_PRE_APPLY="1")
    assert out.returncode == 0
    assert rig.events() == ["start", "skipped"]


def test_the_nested_data_guard_still_comes_before_the_pin(rig):
    add_pin(rig, broken=True)
    root_data(rig)
    nested(rig, "wt/w/.chezmoidata.yaml", "a: 2\n")
    out = rig.run("pre")
    assert out.returncode == 1 and "wt/w/.chezmoidata.yaml" in out.stderr
    assert "test-chezmoi-skips-worktrees.py failed" not in out.stderr


def test_the_skip_switch_records_a_start_and_a_skipped_with_its_reason(rig):
    rig.run("pre", DOTFILES_SKIP_PRE_APPLY="1")
    assert rig.events() == ["start", "skipped"]
    assert "DOTFILES_SKIP_PRE_APPLY" in rig.ledger()[1][3]


def test_a_missing_suite_tool_records_a_skipped_naming_it(rig):
    (rig.bin / "uv").unlink()
    rig.run("pre")
    assert rig.events() == ["start", "skipped"]
    assert "uv" in rig.ledger()[1][3]


def test_a_failing_suite_records_a_refusal_naming_the_suite_and_the_kept_report(rig):
    rig.nx_out.write_text(NX_FAIL)
    out = rig.run("pre", NX_STUB_RC="1")
    assert out.returncode == 1
    assert rig.events() == ["start", "refused"]
    detail = rig.ledger()[1][3]
    [report] = (rig.root / "state" / "dotfiles").glob("pre-apply-*.log")
    assert "test-broken.sh" in detail and str(report) in detail
    assert "the reason it failed" in report.read_text()
    assert f"why, in full: {report}" in out.stderr
    assert not list((rig.root / "logs").iterdir()), "the report left the temp directory"


def test_a_refused_setup_records_a_refusal_and_keeps_its_report(rig):
    out = rig.run("pre", FNM_INSTALLED="24.18.0")
    assert out.returncode == 1
    assert rig.events() == ["start", "refused"]
    [report] = (rig.root / "state" / "dotfiles").glob("pre-apply-*.log")
    assert str(report) in rig.ledger()[1][3]
    assert str(report) in out.stderr
    assert f"fnm install {PIN}" in rig.ledger()[1][3]


def test_a_refusal_calls_the_alert_hook_naming_the_suites_and_the_report(rig):
    rig.nx_out.write_text(NX_FAIL)
    alert = rig.alert_stub()
    rig.run("pre", NX_STUB_RC="1")
    [msg] = rig.wait_text(alert).splitlines()
    assert msg.startswith("dotfiles pre-apply: apply REFUSED: ")
    [report] = (rig.root / "state" / "dotfiles").glob("pre-apply-*.log")
    assert "test-broken.sh" in msg and str(report) in msg


def ending_alert(rig, body: str) -> Path:
    """An alert hook that writes its message down, then runs `body`, which ends it."""
    rec = rig.rec / "alert"
    stub(rig.root / "cfg" / "dotfiles" / "alert", f"open({str(rec)!r}, 'a').write(sys.argv[1] + '\\n')\n{body}\n")
    return rec


@pytest.mark.parametrize("args, event", [(("pre",), "refused"), (("post", "--run"), "post-FAIL")])
def test_an_alert_that_reached_no_phone_is_said_in_the_apply_log(rig, args, event):
    rig.nx_out.write_text(NX_FAIL)
    alert = ending_alert(rig, "sys.exit(3)")
    assert rig.run(*args, NX_STUB_RC="1").returncode == 1
    assert rig.wait_until(lambda: "no-phone-alert" in rig.events()), rig.events()
    failed, told = rig.ledger()[-2:]
    assert (failed[1], told[1]) == (event, "no-phone-alert") and told[2] == failed[2], rig.ledger()
    [message] = alert.read_text().splitlines()
    assert "no phone alert went out" in told[3] and message in told[3]


def test_a_refusal_does_not_wait_for_a_hook_that_will_exit_3(rig):
    rig.nx_out.write_text(NX_FAIL)
    release = rig.root / "release"
    ending_alert(rig, f"for _ in range(12000):\n    if os.path.exists({str(release)!r}): break\n"
                      f"    time.sleep(0.05)\nsys.exit(3)")
    assert rig.run("pre", NX_STUB_RC="1").returncode == 1
    assert rig.wait_for(rig.rec / "alert") and rig.events() == ["start", "refused"]
    release.touch()
    assert rig.wait_until(lambda: rig.events() == ["start", "refused", "no-phone-alert"]), rig.events()


@pytest.mark.parametrize("status", [0, 1, 2, 4, 77])
def test_only_an_exit_of_3_adds_a_line_to_the_apply_log(rig, monkeypatch, status):
    module = runner_module(rig)
    ending_alert(rig, f"sys.exit({status})")
    monkeypatch.setenv("XDG_CONFIG_HOME", str(rig.root / "cfg"))
    told = []
    monkeypatch.setattr(module, "ledger", lambda *a: told.append(a))
    assert module.main(["alert", "x", "abc1234"]) == 0 and told == []
    ending_alert(rig, "sys.exit(3)")
    assert module.main(["alert", "x", "abc1234"]) == 0
    assert [(t[0], t[2]) for t in told] == [("no-phone-alert", "abc1234")]


def test_a_pass_and_a_skip_do_not_call_the_alert_hook(rig):
    alert = rig.alert_stub()
    rig.run("pre")
    rig.run("pre", DOTFILES_SKIP_PRE_APPLY="1")
    time.sleep(0.5)
    assert not alert.exists()


def test_a_refusal_without_an_alert_hook_still_refuses(rig):
    rig.nx_out.write_text(NX_FAIL)
    assert rig.run("pre", NX_STUB_RC="1").returncode == 1


def test_pre_keeps_the_newest_five_reports_apart_from_the_post_logs(rig):
    d = rig.root / "state" / "dotfiles"
    d.mkdir(parents=True, exist_ok=True)
    for i in range(1, 8):
        (d / f"pre-apply-2020010{i}T000000Z.log").touch()
    (d / "post-apply-20200101T000000Z.log").touch()
    rig.nx_out.write_text(NX_FAIL)
    rig.run("pre", NX_STUB_RC="1")
    reports = sorted(p.name for p in d.glob("pre-apply-*.log"))
    assert len(reports) == 5
    assert "pre-apply-20200101T000000Z.log" not in reports
    assert (d / "post-apply-20200101T000000Z.log").exists()


def test_a_ledger_that_cannot_be_written_changes_no_exit_code(rig):
    (rig.root / "state").rmdir()
    (rig.root / "state").write_text("a file where the state directory must go\n")
    assert rig.run("pre").returncode == 0
    rig.nx_out.write_text(NX_FAIL)
    out = rig.run("pre", NX_STUB_RC="1")
    assert out.returncode == 1
    assert "why, in full: " in out.stderr, "the report stays where it was"
    assert rig.run("post").returncode == 0


def test_a_missing_ledger_tool_changes_no_exit_code(rig):
    (rig.src / source_path("private_dot_local") / "bin" / "executable_apply-status").unlink()
    assert rig.run("pre").returncode == 0
    assert rig.run("post", "--run").returncode == 0
    rig.nx_out.write_text(NX_FAIL)
    assert rig.run("pre", NX_STUB_RC="1").returncode == 1


def test_post_records_deployed_before_the_run_it_detaches(rig):
    rig.run("post", NX_STUB_HOLD="1")
    assert rig.wait_for(rig.rec / "nx.calls"), "the run did not start"
    assert rig.events() == ["deployed", "post-start"], "the run's start is written before its result"
    (rig.root / "release").touch()
    assert rig.wait_for(rig.status)
    rig.wait_idle()
    assert rig.events() == ["deployed", "post-start", "post-pass"]


def test_post_start_is_in_the_ledger_before_the_suites_run(rig):
    rig.run("post", "--run")
    [call] = rig.nx_calls()
    assert "post-start" in call["ledger"], "nothing said the run had begun when Nx started"


@pytest.mark.parametrize("why", ["switch", "tool"])
def test_post_records_deployed_even_when_its_suites_are_skipped(rig, why):
    extra = {"DOTFILES_SKIP_POST_APPLY": "1"} if why == "switch" else {}
    if why == "tool":
        (rig.bin / "gitleaks").unlink()
    rig.run("post", **extra)
    assert rig.events() == ["deployed"]


def test_a_post_pass_names_its_log(rig):
    rig.run("post", "--run")
    [_start, (inst, event, _head, detail)] = rig.ledger()
    log = rig.status.read_text().split()[3]
    assert (inst, event) == ("base", "post-pass") and log in detail


def test_a_post_failure_records_post_fail_with_the_suites_and_the_log(rig):
    rig.nx_out.write_text(NX_FAIL)
    rig.run("post", "--run", NX_STUB_RC="1")
    [_post_start, (inst, event, _head, detail)] = rig.ledger()
    log = rig.status.read_text().split()[3]
    assert (inst, event) == ("base", "post-FAIL")
    assert "test-broken.sh" in detail and log in detail


def test_a_second_run_that_finds_the_lock_held_records_nothing(rig):
    rig.lock.mkdir()
    (rig.lock / "pid").write_text(f"{os.getpid()}\n")
    try:
        rig.run("post", "--run")
        assert rig.ledger() == []
    finally:
        # The lock names this live process, so nothing would ever release it: the fixture's
        # wait for an idle rig would run to its 20 s cap.
        shutil.rmtree(rig.lock, ignore_errors=True)


# --- review fixes ----------------------------------------------------------------------------------

# The two cases below read no clock: the hook blocks until teardown, so a caller that waits for it
# fails on run()'s 60 s timeout, and one that returns finds the hook still held, however loaded the
# machine. Their resolution: a wait that gives up in under 60 s is not caught; the code's one
# waiting form, alert_status, waits up to 300 s and is.

def test_a_slow_alert_hook_does_not_hold_up_a_refusal(rig):
    rig.nx_out.write_text(NX_FAIL)
    rig.slow_alert()
    out = rig.run("pre", NX_STUB_RC="1")
    assert out.returncode == 1
    rig.assert_alert_still_held("the refusal")
    assert rig.events() == ["start", "refused"]


def test_a_slow_alert_hook_does_not_hold_up_post_run(rig):
    rig.nx_out.write_text(NX_FAIL)
    rig.slow_alert()
    assert rig.run("post", "--run", NX_STUB_RC="1").returncode == 1
    rig.assert_alert_still_held("post --run")


@pytest.mark.parametrize("args", ["chezmoi apply --dry-run", "chezmoi apply -n", "chezmoi apply -vn"])
def test_a_dry_run_is_recorded_as_a_dry_run_not_an_apply(rig, args):
    rig.run("pre", CHEZMOI_ARGS=args)
    rig.run("post", "--run", CHEZMOI_ARGS=args)
    assert rig.events() == ["dry-run", "dry-run", "dry-run", "dry-run"]
    assert [r[3] for r in rig.ledger()] == ["start", "checked: pre: 0 ran, 0 replayed", "post-start",
                                            "post-pass: log: " + rig.status.read_text().split()[3]
                                            + "; over 120s: none; " + SLOWEST]


def test_a_refusal_in_a_dry_run_is_not_recorded_as_a_refusal(rig):
    rig.nx_out.write_text(NX_FAIL)
    rig.run("pre", NX_STUB_RC="1", CHEZMOI_ARGS="chezmoi apply --dry-run")
    assert "refused" not in rig.events()


def test_a_hook_run_by_hand_is_recorded_as_by_hand(rig):
    rig.run("post", CHEZMOI=None, CHEZMOI_ARGS=None)
    assert rig.events() == ["by-hand"]


def test_the_post_result_records_the_head_from_before_the_run(rig):
    rig.run("post", "--run", NX_STUB_DIRTY="1")
    [(_i, started, start_head, _d), (_inst, event, head, _detail)] = rig.ledger()
    assert (started, event) == ("post-start", "post-pass")
    want = rig.git("rev-parse", "--short", "HEAD").strip()
    assert not head.endswith("-dirty") and head == want and start_head == want


# --- check: the commit gate and publish-check -------------------------------------------------------

# --- recheck: what land.recheck runs -------------------------------------------------------------

def test_recheck_runs_uncached_the_suites_nx_tags_as_judging_history(rig):
    rig.slow_list.write_text(json.dumps(["suite-h", "suite-i"]))
    out = rig.run("recheck")
    assert out.returncode == 0, out.stdout + out.stderr
    assert json.loads((rig.rec / "nx.show.calls").read_text()) == [
        "show", "projects", "--projects", "tag:judges:history", "--json"]
    [call] = rig.nx_calls()
    assert call["argv"] == ["run-many", "-t", "test", "--outputStyle=static",
                            "--projects=suite-h,suite-i", "--skip-nx-cache"]


@pytest.mark.parametrize("answer,rc", [("[]", "0"), ('["suite-h"]', "1"), ("not json", "0")])
def test_recheck_that_cannot_name_a_suite_fails_and_runs_nothing(rig, answer, rc):
    rig.slow_list.write_text(answer)
    out = rig.run("recheck", NX_STUB_SHOW_RC=rc)
    assert out.returncode == 1, out.stdout + out.stderr
    assert "nothing ran" in out.stderr, out.stderr
    assert not (rig.rec / "nx.calls").exists()


def test_recheck_fails_when_a_suite_fails(rig):
    rig.slow_list.write_text(json.dumps(["suite-h"]))
    out = rig.run("recheck", NX_STUB_RC="1")
    assert out.returncode == 1, out.stdout + out.stderr


def test_check_runs_the_fast_tier_cached_under_the_pinned_node(rig):
    out = rig.run("check")
    assert out.returncode == 0, out.stderr
    [call] = rig.nx_calls()
    assert call["argv"] == ["run-many", "-t", "test", "--outputStyle=static", "--exclude=tag:tier:slow"]
    assert "1 slow suite(s) left to `land`" in out.stderr, out.stderr
    assert call["env"].get("FNM_USED") == PIN
    assert call["env"]["NX_DAEMON"] == "false" and call["env"]["NX_ISOLATE_PLUGINS"] == "false"
    assert "read the output from the cache instead of running the command for 1 out of 2" in out.stderr
    assert not list((rig.root / "logs").iterdir()), "a passing run's log is removed"


def test_check_asks_nx_which_suites_are_slow_and_counts_them_in_its_summary(rig):
    rig.slow_list.write_text(json.dumps(["suite-a", "suite-b", "suite-c"]))
    out = rig.run("check")
    assert out.returncode == 0, out.stderr
    assert "3 slow suite(s) left to `land`" in out.stderr, out.stderr
    assert json.loads((rig.rec / "nx.show.calls").read_text()) == [
        "show", "projects", "--projects", "tag:tier:slow", "--json"]


def test_check_whose_slow_count_cannot_be_read_still_passes_and_says_so(rig):
    out = rig.run("check", NX_STUB_SHOW_RC="1")
    assert out.returncode == 0, out.stderr
    assert "could not be counted" in out.stderr, out.stderr


# A pass whose scratch-apply suite applied nothing, beside another suite's own SKIP.
NX_SKIPPED_APPLY = """
> nx run suite-scratch-apply:test

> uv run --script tests/test-scratch-apply.py

SKIP: the real apply is left out: writable in the real home
..s [100%]

> nx run suite-good:test

SKIP: no tmux on this machine

""" + NX_PASS
SKIPPED_APPLY = "test-scratch-apply.py: SKIP: the real apply is left out: writable in the real home"


@pytest.mark.parametrize("argv", [("check",), ("check", "--all")])
def test_a_passing_check_shows_a_skipped_real_apply_and_no_other_skip(rig, argv):
    rig.nx_out.write_text(NX_SKIPPED_APPLY)
    out = rig.run(*argv)
    assert out.returncode == 0, out.stderr
    assert "dotfiles suites: " + SKIPPED_APPLY in out.stderr, out.stderr
    assert "no tmux" not in out.stderr


def test_publish_check_shows_a_skipped_real_apply_when_the_suites_pass(rig):
    publish_rig(rig)
    # publish-check asks more than land does: main checked out, and held by origin.
    rig.git("checkout", "-q", "main")
    for name, text in (("setup/note", "something to publish\n"), (source_path("dot_claude/tooling.md"), "# Tools\n"),
                       (source_path("dot_claude/skills/alpha/SKILL.md"), "Read ~/.dotlocal/skills/alpha.md.\n"),
                       ("docs/reference/private-layer.md",
                        "### Skills: `~/.dotlocal/skills/`\n\nCurrently: `alpha`.\n")):
        (rig.src / name).parent.mkdir(parents=True, exist_ok=True)
        (rig.src / name).write_text(text)
    (rig.src / "CHANGELOG.md").write_text("# Changelog\n\nalpha, .claude/tooling.md, .claude/skills/alpha/SKILL.md\n")
    rig.git("add", "-A")
    rig.git("commit", "-q", "-m", "one to publish")
    rig.git("remote", "add", "origin", str(rig.root / "origin.git"))
    subprocess.run(["git", "init", "-q", "--bare", str(rig.root / "origin.git")], env=rig.env(), check=True)
    rig.git("push", "-q", "origin", "main")
    rig.nx_out.write_text(NX_SKIPPED_APPLY)
    done = subprocess.run(["sh", str(rig.src / "setup" / "publish-check")], capture_output=True, text=True,
                          env=rig.env(PATH=f"{rig.bin}{os.pathsep}/usr/bin{os.pathsep}/bin"),
                          stdin=subprocess.DEVNULL, timeout=60)
    assert "the suites pass" in done.stdout, done.stdout + done.stderr
    assert SKIPPED_APPLY in done.stdout, done.stdout
    assert "no tmux" not in done.stdout


FAST = ["run-many", "-t", "test", "--outputStyle=static"]


def test_check_with_staged_changes_runs_exactly_the_suites_they_map_to(rig):
    rig.stage("tests/test-good.sh", "#!/bin/sh\nexit 0 # a\n")
    rig.stage("tests/test-broken.sh", "#!/bin/sh\nexit 0 # b\n")
    out = rig.run("check", NODE_STUB_MAP_OUT="suite-a\nsuite-b\n")
    assert out.returncode == 0, out.stderr
    [call] = rig.nx_calls()
    assert call["argv"] == FAST + ["--projects=suite-a,suite-b", "--exclude=tag:tier:slow"]
    assert rig.map_calls() == [["tests/test-broken.sh", "tests/test-good.sh"]]
    assert "mapped to 2 suite(s)" in out.stderr and "1 slow suite(s) left to `land`" in out.stderr, out.stderr


def test_check_runs_a_slow_suite_whose_own_file_the_commit_changes(rig):
    # A commit that edits a slow suite's own tests runs that suite: the fast tier alone would pass it
    # with its changed tests never run. The other mapped slow suite still waits for `land`.
    rig.slow_list.write_text(json.dumps(["suite-good", "suite-slow"]))
    rig.stage("tests/test-good.sh", "#!/bin/sh\nexit 0 # a\n")
    out = rig.run("check", NODE_STUB_MAP_OUT="suite-good\nsuite-slow\nsuite-a\n")
    assert out.returncode == 0, out.stderr
    [call] = rig.nx_calls()
    assert call["argv"] == FAST + ["--projects=suite-a,suite-good"], call["argv"]
    assert "slow suite(s) whose own file the commit changes: test-good.sh" in out.stderr, out.stderr


def test_check_whose_slow_list_cannot_be_read_leaves_an_own_file_s_slow_suite_to_land(rig):
    rig.stage("tests/test-good.sh", "#!/bin/sh\nexit 0 # a\n")
    out = rig.run("check", NODE_STUB_MAP_OUT="suite-good\nsuite-a\n", NX_STUB_SHOW_RC="1")
    assert out.returncode == 0, out.stderr
    [call] = rig.nx_calls()
    assert call["argv"] == FAST + ["--projects=suite-good,suite-a", "--exclude=tag:tier:slow"]
    assert "could not tell which suites are slow" in out.stderr, out.stderr


def test_check_with_nothing_staged_runs_the_whole_fast_tier_and_maps_nothing(rig):
    out = rig.run("check")
    assert out.returncode == 0, out.stderr
    [call] = rig.nx_calls()
    assert call["argv"] == FAST + ["--exclude=tag:tier:slow"]
    assert rig.map_calls() == []
    assert "mapped to" not in out.stderr


def test_check_whose_staged_files_map_to_no_suite_runs_nothing_and_says_so(rig):
    rig.stage("tests/test-good.sh", "#!/bin/sh\nexit 0 # a\n")
    out = rig.run("check", NODE_STUB_MAP_OUT="")
    assert out.returncode == 0, out.stderr
    assert rig.nx_calls() == []
    assert "map to no suite; nothing to run" in out.stderr, out.stderr
    assert not list((rig.root / "logs").iterdir()), "the log is removed"


@pytest.mark.parametrize("extra", [{"NODE_STUB_MAP_RC": "1"}, {"NODE_STUB_MAP_OUT": "not a project name\n"},
                                   {"NODE_STUB_MAP_RC": "2", "NODE_STUB_MAP_OUT": ""}])
def test_check_whose_mapping_fails_runs_the_whole_fast_tier_and_says_so(rig, extra):
    rig.stage("tests/test-good.sh", "#!/bin/sh\nexit 0 # a\n")
    out = rig.run("check", **extra)
    assert out.returncode == 0, out.stderr
    [call] = rig.nx_calls()
    assert call["argv"] == FAST + ["--exclude=tag:tier:slow"], "never a pass with nothing run"
    assert "could not name the suites" in out.stderr and "whole fast tier" in out.stderr, out.stderr


def test_check_with_a_deletion_and_a_rename_maps_both_sides(rig):
    rig.git("rm", "-q", "tests/test-broken.sh")
    rig.git("mv", "tests/test-good.sh", "tests/test-moved.sh")
    out = rig.run("check")
    assert out.returncode == 0, out.stderr
    [paths] = rig.map_calls()
    assert sorted(paths) == ["tests/test-broken.sh", "tests/test-good.sh", "tests/test-moved.sh"]


def test_a_partial_commit_maps_what_the_commit_holds_not_what_the_index_holds(rig):
    """`git commit <path>` stages the commit in a temporary index named by GIT_INDEX_FILE, which
    hook_env() strips before the suites run: the staged list has to be read before that."""
    hook = rig.src / ".git" / "hooks" / "pre-commit"
    hook.write_text("#!/bin/sh\nexec python3 tests/apply-suites.py check\n")
    hook.chmod(0o755)
    rig.stage("tests/test-good.sh", "#!/bin/sh\nexit 0 # staged, not in this commit\n")
    (rig.src / "tests" / "test-broken.sh").write_text("#!/bin/sh\nexit 0 # in this commit\n")
    rig.git("commit", "-q", "-m", "partial", "--", "tests/test-broken.sh")
    assert rig.map_calls() == [["tests/test-broken.sh"]]
    [call] = rig.nx_calls()
    assert call["argv"][-2:] == ["--projects=suite-test-broken", "--exclude=tag:tier:slow"]


def test_a_suite_the_commit_hook_skipped_is_caught_by_land(rig):
    """The commit's file maps to suite-good alone; suite-broken, which it does not map to, is the one
    that fails: `check` passes, `land` runs every suite and names suite-broken."""
    land_rig(rig)
    rig.stage("tests/test-good.sh", "#!/bin/sh\nexit 0 # another edit\n")
    out = rig.run("check", NODE_STUB_MAP_OUT="suite-good\n", NX_STUB_FAIL_PROJECT="suite-broken")
    assert out.returncode == 0, out.stderr
    assert rig.nx_calls()[-1]["argv"] == FAST + ["--projects=suite-good", "--exclude=tag:tier:slow"]
    landed = rig.run("land", NX_STUB_FAIL_PROJECT="suite-broken")
    assert landed.returncode == 1
    assert "suite-broken:test" in landed.stdout and "the suites failed" in landed.stderr


def test_check_all_runs_both_tiers_with_no_exclusion(rig):
    out = rig.run("check", "--all")
    assert out.returncode == 0, out.stderr
    [call] = rig.nx_calls()
    assert call["argv"] == ["run-many", "-t", "test", "--outputStyle=static"]
    assert "left to `land`" not in out.stderr and not (rig.rec / "nx.show.calls").exists()


def test_check_leaves_a_failing_slow_tier_to_land_and_a_fast_failure_still_fails(rig):
    rig.nx_out.write_text(NX_FAIL)
    out = rig.run("check", NX_STUB_RC="1")
    assert out.returncode == 1
    assert rig.nx_calls()[0]["argv"][-1] == "--exclude=tag:tier:slow"


def test_check_failure_shows_each_failing_suite_s_fail_lines_and_how_to_re_run(rig):
    rig.nx_out.write_text(NX_FAIL)
    out = rig.run("check", NX_STUB_RC="1")
    assert out.returncode == 1
    assert "FAIL   test-broken.sh" in out.stderr
    assert "| " + "  FAIL  the specific case XYZ" in out.stderr
    assert "a case that passed" not in out.stderr, "only the lines that say FAIL"
    assert "test-good.sh" not in out.stderr.split("why, in full:")[0]
    assert "python3 tests/apply-suites.py run suite-broken" in out.stderr
    log = Path(out.stderr.split("why, in full: ")[1].split()[0])
    assert "a case that passed" in log.read_text()


@pytest.mark.parametrize("name", ["test-broken.sh", "tests/test-broken.sh", "suite-broken", "broken"])
def test_run_runs_the_named_suite_uncached_and_prints_its_output(rig, name):
    # One suite by hand, through the environment the gates give it, its output on the terminal.
    # `npx nx run` passes the caller's PATH through, so in a session whose PATH puts mise's shims
    # first a suite reached a shimmed tool the gates never let it reach.
    rig.nx_out.write_text(NX_FAIL)
    out = rig.run("run", name)
    assert out.returncode == 0, out.stderr
    [call] = rig.nx_calls()
    assert call["argv"] == ["run-many", "-t", "test", "--outputStyle=static",
                            "--projects=suite-broken", "--skip-nx-cache"]
    assert "a case that passed" in out.stdout, "the suite's whole output, not a summary"


def test_run_takes_several_suites_and_passes_a_failure_through(rig):
    out = rig.run("run", "test-broken.sh", "suite-good", NX_STUB_RC="1")
    assert out.returncode == 1
    [call] = rig.nx_calls()
    assert "--projects=suite-broken,suite-good" in call["argv"]


def test_run_gives_the_suite_the_tools_mise_resolves_not_its_shims(rig):
    rig.add_mise()
    shims = rig.root / "shims"
    shims.mkdir()
    out = rig.run("run", "suite-good", DOTFILES_MISE_SHIMS=str(shims), MISE_INSTALLED=PIN,
                  PATH=str(shims) + os.pathsep + str(rig.bin))
    assert out.returncode == 0, out.stderr
    [call] = rig.nx_calls()
    assert str(shims) not in call["env"]["PATH"].split(os.pathsep)


def test_run_refuses_every_name_that_matches_no_suite_and_runs_nothing(rig):
    # Nx runs the projects it knows and says nothing of the rest, so one wrong name among several
    # passed for a run of them all.
    out = rig.run("run", "good", "nope", "test-broken.sh", "suite-gone", "control")
    assert out.returncode == 2, out.stderr
    for name in ("nope", "suite-gone", "control"):
        assert f"no suite is named {name}" in out.stderr, out.stderr
    assert "no suite is named good" not in out.stderr and "named test-broken.sh" not in out.stderr
    assert not rig.nx_calls()


def test_run_with_no_suite_is_a_usage_error(rig):
    out = rig.run("run")
    assert out.returncode == 2
    assert "run SUITE" in out.stderr
    assert not rig.nx_calls()


def test_check_failure_without_fail_lines_shows_the_suite_s_last_lines(rig):
    rig.nx_out.write_text(NX_FAIL.replace("  FAIL  the specific case XYZ\n", "")
                          .replace("the reason it failed", "Traceback: boom"))
    out = rig.run("check", NX_STUB_RC="1")
    assert out.returncode == 1
    assert "Traceback: boom" in out.stderr
    assert "exec sh tests/test-broken.sh" not in out.stderr, "Nx's echo of the command is not output"


def test_check_failure_with_a_huge_output_is_cut_and_the_cut_counted(rig):
    many = "".join(f"  FAIL  case-{i}\n" for i in range(1, 101))
    rig.nx_out.write_text(NX_FAIL.replace("  FAIL  the specific case XYZ\n", many))
    out = rig.run("check", NX_STUB_RC="1")
    assert "case-60\n" in out.stderr and "case-61\n" not in out.stderr
    assert "40 more FAIL lines not shown" in out.stderr


def test_check_failure_with_no_suite_named_shows_nx_s_last_lines(rig):
    rig.nx_out.write_text("Error: suites plugin: tests/coverage.map:3: a line with no globs\n")
    out = rig.run("check", NX_STUB_RC="1")
    assert out.returncode == 1
    assert "a line with no globs" in out.stderr


def test_check_refuses_a_stale_install_naming_npm_ci_and_installs_nothing(rig):
    lock = json.loads(json.dumps(LOCK))
    lock["packages"]["node_modules/nx"]["version"] = "24.0.6"
    rig.write_lock(lock)
    out = rig.run("check")
    assert out.returncode == 1
    assert f"fnm exec --using={PIN} -- npm ci --engine-strict" in out.stderr
    assert "node_modules/nx differs" in out.stderr
    assert rig.npm_calls() == [] and rig.nx_calls() == []


def test_check_never_skips(rig):
    (rig.bin / "uv").unlink()
    out = rig.run("check", DOTFILES_SKIP_PRE_APPLY="1")
    assert out.returncode == 1
    assert "not installed: uv" in out.stderr
    assert rig.nx_calls() == []


def test_check_refuses_a_missing_pin(rig):
    out = rig.run("check", FNM_INSTALLED="24.18.0")
    assert out.returncode == 1
    assert f"fnm install {PIN}" in out.stderr
    assert rig.nx_calls() == []


# --- land: the landing gate --------------------------------------------------------------------------

def land_rig(rig: Rig, audit_rc: int = 0) -> None:
    """A stand-in inotifywait, a stand-in verify-task-io that records how it was run, and a branch
    `work` one commit (an edit to test-good.sh) ahead of `main`, which holds a coverage.map. The
    audit is started by path with the system's Python, so the stand-in is the file at that path."""
    stub(rig.bin / "inotifywait", "sys.exit(0)\n")
    audit = rig.src / source_path("private_dot_local") / "bin" / "executable_verify-task-io"
    audit.parent.mkdir(parents=True, exist_ok=True)
    audit.write_text(f"""import json, os, sys, time
with open(os.path.join({str(rig.rec)!r}, "audit.calls"), "a") as f:
    f.write(json.dumps({{"argv": sys.argv, "isolated": sys.flags.isolated, "python": sys.executable,
                        "env": dict(os.environ),
                        "nx_ran": os.path.exists(os.path.join({str(rig.rec)!r}, "nx.calls"))}}) + "\\n")
if os.environ.get("AUDIT_STUB_HOLD"):
    while not os.path.exists({str(rig.root / "release")!r}):
        time.sleep(0.05)
sys.exit({audit_rc})
""")
    (rig.src / "tests" / "coverage.map").write_text("test-good.sh tests/test-good.sh\n")
    rig.git("add", "-A")
    rig.git("commit", "-q", "-m", "map")
    rig.git("branch", "-M", "main")
    rig.git("checkout", "-q", "-b", "work")
    commit_change(rig, "tests/test-good.sh", "#!/bin/sh\nexit 0 # edited\n")


def commit_change(rig: Rig, rel: str, text: str) -> None:
    (rig.src / rel).write_text(text)
    rig.git("add", rel)
    rig.git("commit", "-q", "-m", f"edit {rel}")


def audit_calls(rig: Rig) -> list:
    """verify-task-io's runs."""
    f = rig.rec / "audit.calls"
    return [json.loads(line) for line in f.read_text().splitlines()] if f.exists() else []


def run_many_calls(rig: Rig) -> list:
    return [c for c in rig.nx_calls() if c["argv"][:1] == ["run-many"]]


def test_land_runs_every_suite_cached_without_mutants_and_audits_nothing(rig):
    land_rig(rig)
    out = rig.run("land", RUN_MUTANTS="1")
    assert out.returncode == 0, out.stdout + out.stderr
    [call] = run_many_calls(rig)
    assert call["argv"] == ["run-many", "-t", "test", "--outputStyle=static"], "cached: no --skip-nx-cache"
    assert "RUN_MUTANTS" not in call["env"], "whatever the caller set"
    assert call["env"].get("FNM_USED") == PIN
    assert len(rig.nx_calls()) == 1, "no affected-suite computation, no other Nx call"
    assert audit_calls(rig) == [], "the input audit left the landing"
    assert "Successfully ran target test" in out.stdout, "Nx's output is shown as it goes"
    assert "passed" in out.stderr and "nightly" in out.stderr


def test_land_fails_on_a_failing_suite(rig):
    land_rig(rig)
    out = rig.run("land", NX_STUB_RC="1")
    assert out.returncode == 1
    assert "the suites failed" in out.stderr
    assert audit_calls(rig) == []


def publish_rig(rig: Rig) -> None:
    """land_rig with this repository's publish-check, a CHANGELOG, and a publish remote `pub` that
    holds `main`; the branch `work` sits one commit ahead of it."""
    land_rig(rig)
    rig.git("checkout", "-q", "main")
    (rig.src / "setup").mkdir()
    shutil.copy(SRC / "setup" / "publish-check", rig.src / "setup" / "publish-check")
    (rig.src / source_path()).mkdir(exist_ok=True)
    shutil.copy(SRC / ".chezmoiroot", rig.src)
    (rig.src / source_path(".chezmoiignore")).write_text("node_modules\n")
    (rig.src / "CHANGELOG.md").write_text("# Changelog\n")
    rig.git("add", "-A")
    rig.git("commit", "-q", "-m", "publishing")
    bare = rig.root / "pub.git"
    subprocess.run(["git", "init", "-q", "--bare", str(bare)], env=rig.env(), check=True)
    rig.git("remote", "add", "pub", str(bare))
    rig.git("config", "dotfiles.publishRemote", "pub")
    rig.git("push", "-q", "pub", "main")
    rig.git("checkout", "-q", "work")
    rig.git("rebase", "-q", "main")


def publish_land(rig: Rig):
    return rig.run("land", PATH=f"{rig.bin}{os.pathsep}/usr/bin{os.pathsep}/bin")


def publish_recheck(rig: Rig, **extra: str):
    rig.slow_list.write_text(json.dumps(["suite-h"]))
    return rig.run("recheck", PATH=f"{rig.bin}{os.pathsep}/usr/bin{os.pathsep}/bin", **extra)


def add_then_delete(rig: Rig) -> None:
    """Two commits that together change no file: the tree of the second is the tree before both."""
    commit_change(rig, source_path("dot_brief"), "x\n")
    rig.git("rm", "-q", source_path("dot_brief"))
    rig.git("commit", "-q", "-m", "delete dot_brief")


def test_recheck_judges_each_commit_by_the_changelog_check_as_land_does(rig):
    publish_rig(rig)
    out = publish_recheck(rig)
    assert out.returncode == 0, out.stdout + out.stderr
    tree = rig.git("rev-parse", "HEAD^{tree}")
    add_then_delete(rig)
    assert rig.git("rev-parse", "HEAD^{tree}") == tree
    ran = len(rig.nx_calls())
    out = publish_recheck(rig)
    assert out.returncode == 1, out.stdout + out.stderr
    assert "dot_brief" in out.stdout
    assert len(rig.nx_calls()) == ran, "refused before any suite, as land is"


def test_recheck_leaves_the_changelog_check_to_the_machine_that_lands(rig):
    publish_rig(rig)
    add_then_delete(rig)
    out = publish_recheck(rig, DOTFILES_SUITE_SESSION="job")
    assert out.returncode == 0, out.stdout + out.stderr
    assert "changelog check skipped" in out.stderr, out.stderr


def test_recheck_starts_no_macos_job(rig):
    publish_rig(rig)
    out = publish_recheck(rig, DOTFILES_LAND_MACOS_JOB=macos_job(rig))
    assert out.returncode == 0, out.stdout + out.stderr
    assert not (rig.rec / "job.calls").exists()


def test_land_refuses_a_deployed_file_the_changelog_does_not_name(rig):
    publish_rig(rig)
    commit_change(rig, source_path("dot_new"), "x\n")
    out = publish_land(rig)
    assert out.returncode == 1, out.stdout + out.stderr
    assert "dot_new" in out.stdout
    assert rig.nx_calls() == [], "refused before any suite"


def test_land_takes_a_deployed_file_the_changelog_names(rig):
    publish_rig(rig)
    commit_change(rig, source_path("dot_new"), "x\n")
    commit_change(rig, "CHANGELOG.md", "# Changelog\n\n- new\n")
    out = publish_land(rig)
    assert out.returncode == 0, out.stdout + out.stderr
    assert len(run_many_calls(rig)) == 1


@pytest.mark.parametrize("unknown,says", [
    (("update-ref", "-d", "refs/remotes/pub/main"), "git fetch pub"),
    (("config", "--unset", "dotfiles.publishRemote"), "git config dotfiles.publishRemote"),
], ids=["never-fetched", "no-remote-configured"])
def test_land_does_not_pass_without_the_publish_remote_s_tip(rig, unknown, says):
    publish_rig(rig)
    rig.git(*unknown)
    out = publish_land(rig)
    assert out.returncode == 1, out.stdout + out.stderr
    assert says in out.stderr
    assert rig.nx_calls() == []


def test_land_leaves_the_changelog_check_to_the_machine_that_lands(rig):
    publish_rig(rig)
    rig.git("config", "--unset", "dotfiles.publishRemote")
    commit_change(rig, source_path("dot_new"), "x\n")
    out = rig.run("land", DOTFILES_SUITE_SESSION="job",
                  PATH=f"{rig.bin}{os.pathsep}/usr/bin{os.pathsep}/bin")
    assert out.returncode == 0, out.stdout + out.stderr
    assert len(run_many_calls(rig)) == 1
    lines = [ln for ln in out.stderr.splitlines() if "DOTFILES_SUITE_SESSION" in ln]
    assert len(lines) == 1 and "changelog" in lines[0], out.stderr


def test_land_checks_the_changelog_when_the_suite_session_is_empty(rig):
    publish_rig(rig)
    rig.git("config", "--unset", "dotfiles.publishRemote")
    out = rig.run("land", DOTFILES_SUITE_SESSION="",
                  PATH=f"{rig.bin}{os.pathsep}/usr/bin{os.pathsep}/bin")
    assert out.returncode == 1, out.stdout + out.stderr
    assert rig.nx_calls() == []


def test_land_checks_the_changelog_before_the_macos_job(rig):
    publish_rig(rig)
    commit_change(rig, source_path("dot_new"), "x\n")
    out = rig.run("land", DOTFILES_LAND_MACOS_JOB=macos_job(rig),
                  PATH=f"{rig.bin}{os.pathsep}/usr/bin{os.pathsep}/bin")
    assert out.returncode == 1, out.stdout + out.stderr
    assert "run-id:" not in out.stdout, "the job did not start"


def test_land_keeps_a_hook_s_git_variables_from_the_changelog_check(rig):
    publish_rig(rig)
    out = rig.run("land", GIT_DIR=str(rig.root / "nowhere"),
                  PATH=f"{rig.bin}{os.pathsep}/usr/bin{os.pathsep}/bin")
    assert out.returncode == 0, out.stdout + out.stderr


def test_land_needs_no_inotifywait(rig):
    land_rig(rig)
    (rig.bin / "inotifywait").unlink()
    out = rig.run("land")
    assert out.returncode == 0, out.stderr
    assert len(rig.nx_calls()) == 1 and audit_calls(rig) == []


def test_land_refuses_a_stale_install(rig):
    land_rig(rig)
    (rig.src / "node_modules" / ".package-lock.json").unlink()
    out = rig.run("land")
    assert out.returncode == 1
    assert "npm ci" in out.stderr
    assert rig.nx_calls() == [] and rig.npm_calls() == []


# --- land's job on another system: the macOS job a machine names in DOTFILES_LAND_MACOS_JOB --------------------

def macos_job(rig: Rig, rc: int = 0, run_id: str | None = "20261205T200000Z-1-2") -> str:
    """A stand-in job command that records its argv, whether Nx had run before it, and its
    environment, prints a line of its own and (unless run_id is None) a `run-id:` line, and exits
    with `rc`. Returns its path, the value DOTFILES_LAND_MACOS_JOB is given."""
    say_id = f"print('run-id: {run_id}')\n" if run_id is not None else ""
    path = rig.bin / "macos-job"
    stub(path, f"""
with open(os.path.join({str(rig.rec)!r}, "job.calls"), "a") as f:
    f.write(json.dumps({{"argv": sys.argv[1:], "env": dict(os.environ),
                        "nx_ran": os.path.exists(os.path.join({str(rig.rec)!r}, "nx.calls"))}}) + "\\n")
print("job: waiting on the run")
{say_id}sys.exit({rc})
""")
    return str(path)


def job_calls(rig: Rig) -> list:
    f = rig.rec / "job.calls"
    return [json.loads(line) for line in f.read_text().splitlines()] if f.exists() else []


def test_land_without_a_macos_job_says_so_in_one_line_and_runs_the_suites(rig):
    land_rig(rig)
    for value in (None, ""):
        out = rig.run("land", DOTFILES_LAND_MACOS_JOB=value)
        assert out.returncode == 0, out.stdout + out.stderr
        lines = [ln for ln in out.stderr.splitlines() if "DOTFILES_LAND_MACOS_JOB" in ln]
        assert len(lines) == 1 and "no macOS job" in lines[0], out.stderr
    assert len(run_many_calls(rig)) == 2 and job_calls(rig) == []


def test_land_runs_the_macos_job_first_with_the_head_commit_and_names_its_run(rig):
    land_rig(rig)
    head = rig.git("rev-parse", "HEAD").strip()
    out = rig.run("land", DOTFILES_LAND_MACOS_JOB=macos_job(rig))
    assert out.returncode == 0, out.stdout + out.stderr
    [call] = job_calls(rig)
    assert call["argv"] == [head], "the head commit, and nothing else"
    assert call["nx_ran"] is False, "the job runs before any suite"
    assert "DOTFILES_LAND_MACOS_JOB" not in call["env"], "a job that runs `land` itself cannot recurse"
    assert len(run_many_calls(rig)) == 1, "the suites still run after the job passes"
    assert "job: waiting on the run" in out.stdout, "the job's output is shown as it goes"
    assert "20261205T200000Z-1-2" in out.stderr and "passed" in out.stderr


def test_land_takes_a_job_command_with_arguments(rig):
    land_rig(rig)
    head = rig.git("rev-parse", "HEAD").strip()
    out = rig.run("land", DOTFILES_LAND_MACOS_JOB=macos_job(rig) + " --project dotfiles")
    assert out.returncode == 0, out.stdout + out.stderr
    assert job_calls(rig)[0]["argv"] == ["--project", "dotfiles", head]


def test_land_fails_when_the_macos_job_fails_and_runs_no_suite(rig):
    land_rig(rig)
    out = rig.run("land", DOTFILES_LAND_MACOS_JOB=macos_job(rig, rc=1, run_id="R-FAIL"))
    assert out.returncode == 1
    assert "macOS job failed" in out.stderr and "R-FAIL" in out.stderr, out.stderr
    assert rig.nx_calls() == []


def test_land_fails_a_passing_macos_job_that_names_no_run(rig):
    land_rig(rig)
    out = rig.run("land", DOTFILES_LAND_MACOS_JOB=macos_job(rig, run_id=None))
    assert out.returncode == 1
    assert "no run id" in out.stderr, out.stderr
    assert rig.nx_calls() == []


def test_land_refuses_a_macos_job_that_cannot_run(rig):
    land_rig(rig)
    out = rig.run("land", DOTFILES_LAND_MACOS_JOB=str(rig.bin / "no-such-job"))
    assert out.returncode == 1
    assert "no-such-job" in out.stderr and "cannot run" in out.stderr, out.stderr
    assert rig.nx_calls() == []


def test_land_refuses_a_stale_install_before_starting_the_macos_job(rig):
    land_rig(rig)
    (rig.src / "node_modules" / ".package-lock.json").unlink()
    out = rig.run("land", DOTFILES_LAND_MACOS_JOB=macos_job(rig))
    assert out.returncode == 1 and "npm ci" in out.stderr
    assert job_calls(rig) == [], "a refusal costs seconds, not a job's ten minutes"


# --- nightly: the full audit in a fresh clone of the commit last applied ------------------------------

@pytest.mark.skipif(not sys.platform.startswith("linux"), reason="the audit runs on Linux only")
def test_nightly_audits_every_suite_in_a_fresh_clone_of_the_applied_commit(rig):
    land_rig(rig)
    alert = rig.alert_stub()
    clone = rig.root / "state" / "dotfiles" / "nightly-audit"
    clone.mkdir(parents=True)
    (clone / "stale").write_text("from last night")
    out = rig.nightly(RUN_MUTANTS="0")
    assert out.returncode == 0, out.stdout + out.stderr
    [uncached] = run_many_calls(rig)
    assert uncached["argv"] == ["run-many", "-t", "test", "--skip-nx-cache", "--outputStyle=static"]
    assert uncached["env"]["RUN_MUTANTS"] == "1"
    assert uncached["env"].get("FNM_USED") == PIN
    [audit] = audit_calls(rig)
    assert audit["nx_ran"], "the uncached run comes before the audit"
    assert "RUN_MUTANTS" not in audit["env"]
    assert audit["isolated"] == 1
    assert os.path.dirname(audit["python"]) == "/usr/bin", "the system's Python, not one from PATH"
    assert audit["argv"] == [str(clone / source_path("private_dot_local") / "bin" / "executable_verify-task-io"),
                             "--workspace", str(clone)]
    assert not (clone / "stale").exists(), "the clone is fresh"
    head = subprocess.run(["git", "-C", str(clone), "rev-parse", "HEAD"], capture_output=True,
                          text=True).stdout.strip()
    assert head == rig.git("rev-parse", "main").strip(), "the commit applied, not the checkout's branch"
    assert any(c.startswith("ci") for c in rig.npm_calls()), "the clone gets its own install"
    assert " pass " in (rig.root / "state" / "dotfiles" / "nightly-audit.last").read_text()
    assert not alert.exists()


@pytest.mark.parametrize("link", [False, True])
def test_nightly_removes_the_clone_it_used_to_keep_in_the_cache(rig, link):
    # A session can write the cache, so a link planted there is not followed.
    land_rig(rig)
    rig.alert_stub()
    cache = rig.root / "cache" / "dotfiles"
    real = rig.root / "elsewhere" if link else cache
    (real / "nightly-audit").mkdir(parents=True)
    (real / "nightly-audit" / "old").write_text("from the old path")
    (real / "gate-passed").write_text("kept")
    if link:
        cache.parent.mkdir(parents=True)
        cache.symlink_to(real)
    out = rig.nightly(RUN_MUTANTS="0")
    assert out.returncode == 0, out.stdout + out.stderr
    assert (real / "nightly-audit" / "old").exists() is link
    assert (real / "gate-passed").read_text() == "kept"


def object_links(repo: Path) -> dict:
    """The link count of each file under a repository's .git/objects."""
    return {str(f.relative_to(repo)): f.stat().st_nlink for f in (repo / ".git" / "objects").rglob("*") if f.is_file()}


def has_object(rig: Rig, repo: Path, sha: str) -> bool:
    return subprocess.run(["git", "-C", str(repo), "cat-file", "-e", sha], env=rig.env(),
                          capture_output=True).returncode == 0


def test_nightly_s_clone_shares_no_object_file_with_its_source(rig):
    # A hard-linked object is one file in both: a test writing it in the clone writes the source's.
    land_rig(rig)
    rig.alert_stub()
    plain = rig.root / "plain"
    rig.git("clone", "-q", str(rig.src), str(plain))
    assert max(object_links(plain).values()) > 1, \
        "a plain local clone does not hard-link here, so this test cannot tell the two clones apart"
    shutil.rmtree(plain)
    out = rig.nightly(RUN_MUTANTS="0")
    assert out.returncode == 0, out.stdout + out.stderr
    links = object_links(rig.root / "state" / "dotfiles" / "nightly-audit")
    assert links, "the clone holds its objects"
    assert {name: n for name, n in links.items() if n > 1} == {}


def test_nightly_s_clone_holds_nothing_that_never_landed(rig):
    land_rig(rig)
    rig.alert_stub()
    unlanded = rig.git("commit-tree", "-p", "main", "-m", "never landed", "main^{tree}").strip()
    rig.git("update-ref", "refs/git-snapshot/x", unlanded)
    plain = rig.root / "plain"
    rig.git("clone", "-q", "--branch", "main", "--single-branch", str(rig.src), str(plain))
    assert has_object(rig, plain, unlanded), "the control: a plain local clone takes every object"
    out = rig.nightly(RUN_MUTANTS="0")
    assert out.returncode == 0, out.stdout + out.stderr
    clone = rig.root / "state" / "dotfiles" / "nightly-audit"
    assert has_object(rig, clone, rig.git("rev-parse", "main").strip()), "main is there"
    assert not has_object(rig, clone, unlanded)


# --- nightly takes the commit that was applied, and no other -----------------------------------------

def clone_head(rig: Rig) -> str:
    return subprocess.run(["git", "-C", str(rig.root / "state" / "dotfiles" / "nightly-audit"), "rev-parse", "HEAD"],
                          env=rig.env(), capture_output=True, text=True).stdout.strip()


def move_main(rig: Rig, count: int = 1) -> str:
    """COUNT commits on main that no apply took; the last one's id."""
    rig.git("checkout", "-q", "main")
    for n in range(count):
        commit_change(rig, "tests/test-good.sh", f"#!/bin/sh\nexit 0 # landed later {n}\n")
    rig.git("checkout", "-q", "work")
    return rig.git("rev-parse", "main").strip()


def run_as_recorded(rig: Rig, **extra: str) -> subprocess.CompletedProcess:
    """`nightly` with the ledger as the test left it."""
    return rig.run("nightly", XDG_CACHE_HOME=str(rig.root / "cache"), **extra)


@pytest.mark.parametrize("count, said", [(1, "main is 1 commit ahead"), (2, "main is 2 commits ahead")])
def test_nightly_tests_the_applied_commit_when_main_has_moved(rig, count, said):
    land_rig(rig)
    rig.alert_stub()
    commit = rig.applied()
    short = commit[:12]
    later = move_main(rig, count)
    out = run_as_recorded(rig, NX_STUB_RC="1")
    assert out.returncode == 1
    clone = rig.root / "state" / "dotfiles" / "nightly-audit"
    assert clone_head(rig) == commit
    assert not has_object(rig, clone, later), "the clone holds the commit and its ancestors alone"
    assert has_object(rig, rig.src, later), "the control"
    held = subprocess.run(["git", "-C", str(clone), "rev-list", "--all"], env=rig.env(), capture_output=True,
                          text=True, check=True).stdout
    assert held == rig.git("rev-list", commit)
    [alert] = alerts(rig)
    for text in (alert, nightly_last(rig), suites_result(rig).read_text()):
        assert f"{short} ({said})" in text, text
    assert nightly_last(rig).endswith(f"; commit {commit}\n") and commit not in alert


def test_nightly_s_pass_names_the_applied_commit_and_how_far_main_is_ahead(rig):
    land_rig(rig)
    rig.alert_stub()
    rig.applied()
    short = main_head(rig)
    move_main(rig)
    out = run_as_recorded(rig)
    assert out.returncode == 0, out.stdout + out.stderr
    for text in (nightly_last(rig), suites_result(rig).read_text()):
        assert f" pass {short} (main is 1 commit ahead)" in text, text


def test_a_killed_nightly_s_alert_keeps_how_far_main_is_ahead(rig):
    rig.alert_stub()
    state = rig.root / "state" / "dotfiles"
    state.mkdir(parents=True)
    (state / "nightly-audit.last").write_text(
        "2026-12-01T03:30:00Z started abc1234 (main is 3 commits ahead); waited 5m for an idle machine\n")
    (state / "nightly-audit.mark").write_text("run-1 started\n")
    ended(rig, "timeout", "TERM")
    assert nightly_last(rig).endswith("; no result at abc1234 (main is 3 commits ahead)\n")
    [alert] = alerts(rig)
    assert "no result at abc1234 (main is 3 commits ahead);" in alert


def refused_nightly(rig: Rig, said: str) -> None:
    """A run that tests nothing and says why, main's own commit included."""
    out = run_as_recorded(rig)
    assert out.returncode == 1, out.stdout + out.stderr
    assert run_many_calls(rig) == [] and audit_calls(rig) == [], "nothing ran"
    assert not (rig.root / "state" / "dotfiles" / "nightly-audit").exists(), "nothing was cloned"
    [alert] = alerts(rig)
    for text in (alert, nightly_last(rig)):
        assert "nothing was tested" in text and said in text, text
    assert " FAIL " in nightly_last(rig)


@pytest.mark.parametrize("record, said", [
    (None, "no apply of the base"),
    ({"full": "1" * 40}, "is not in"),
    ({"head": "abc1234-dirty"}, "uncommitted changes"),
    ({"head": "unknown"}, "could not name its commit"),
    ({"event": "targeted"}, "no apply of the base"),
    ({"full": ""}, "recorded no full id"),
    ({"full": "short"}, "recorded no full id"),
    ({"full": "main"}, "recorded no full id"),
    ({"source": "/another/checkout"}, "no apply of the base"),
], ids=["no-record", "missing-commit", "dirty", "unknown", "targeted-alone", "no-full-id", "short-id", "branch",
        "other-source"])
def test_nightly_fails_and_never_takes_main_when_the_record_names_no_commit(rig, record, said):
    land_rig(rig)
    rig.alert_stub()
    if record is not None:
        if record.get("full") == "short":   # it names main's commit, but could name another one too
            record = {"full": main_head(rig)}
        rig.applied(**record)
    refused_nightly(rig, said)


def test_nightly_is_not_answered_by_a_replacement_for_a_commit_that_is_missing(rig):
    land_rig(rig)
    rig.alert_stub()
    gone = "1" * 40
    rig.applied(full=gone)
    rig.git("update-ref", f"refs/replace/{gone}", "main")
    refused_nightly(rig, "is not in")


def test_nightly_takes_the_full_id_where_another_commit_has_the_same_short_one(rig):
    # The short id on the line is the other commit's: the full one decides.
    land_rig(rig)
    rig.alert_stub()
    other = rig.git("rev-parse", "work").strip()
    commit = rig.applied(head=other[:7])
    out = run_as_recorded(rig)
    assert out.returncode == 0, out.stdout + out.stderr
    assert clone_head(rig) == commit != other


def test_nightly_passes_over_a_targeted_apply_after_the_last_whole_one(rig):
    land_rig(rig)
    rig.alert_stub()
    commit = rig.applied()
    rig.applied("work", event="targeted")
    out = run_as_recorded(rig)
    assert out.returncode == 0, out.stdout + out.stderr
    assert clone_head(rig) == commit


@pytest.mark.parametrize("moved", [False, True])
def test_nightly_reads_what_the_apply_s_own_hooks_recorded(rig, moved):
    # The hooks run from the checkout, so the first apply that has this record writes the full id.
    land_rig(rig)
    rig.alert_stub()
    applying = rig.git("rev-parse", "HEAD").strip()
    # The ledger pairs the two lines by the chezmoi above them: here bash, under that name.
    chezmoi = rig.root / "chezmoi"
    chezmoi.symlink_to("/bin/bash")
    script = shlex.join([sys.executable, str(rig.src / "tests" / "apply-suites.py")])
    between = shlex.join(["git", "-C", str(rig.src), "-c", "user.name=t", "-c", "user.email=t@t", "-c",
                          "commit.gpgsign=false", "commit", "-q", "--allow-empty", "-m", "moved during the apply"])
    subprocess.run([str(chezmoi), "--norc", "-c", f"{script} pre; {between if moved else 'true'}; {script} post; exit 0"],
                   env=rig.env(DOTFILES_SKIP_PRE_APPLY="1", DOTFILES_SKIP_POST_APPLY="1"), check=True,
                   capture_output=True, stdin=subprocess.DEVNULL, timeout=60)
    assert rig.events() == ["start", "skipped", "deployed"]
    if moved:
        refused_nightly(rig, "recorded no full id")
        return
    out = run_as_recorded(rig)
    assert out.returncode == 0, out.stdout + out.stderr
    assert clone_head(rig) == applying


def git_stand_in(rig: Rig, body: str) -> None:
    """A git first on the rig's PATH that runs BODY and then the real one."""
    real = shutil.which("git")
    (rig.bin / "git").unlink()
    stub(rig.bin / "git", f"{body}\nos.execv({real!r}, ['git', *sys.argv[1:]])\n")


def marker_program(rig: Rig, name: str) -> Path:
    """A program that leaves the file <name>.ran when started, and passes its input through, as a filter must."""
    program = rig.root / name
    stub(program, f"open({str(rig.root / (name + '.ran'))!r}, 'w').close()\n"
                  "sys.stdout.buffer.write(sys.stdin.buffer.read())\n")
    return program


@pytest.mark.parametrize("case", ["filter", "named-hook"])
def test_nightly_s_clone_runs_no_program_of_the_global_git_config(rig, case):
    # core.hooksPath stops hook files only: a filter the source's attributes name, and a hook that the
    # configuration itself declares, both start during a clone's checkout.
    land_rig(rig)
    rig.alert_stub()
    program = marker_program(rig, case)
    ran = rig.root / f"{case}.ran"
    if case == "filter":
        rig.git("checkout", "-q", "main")   # the commit applied
        (rig.src / ".gitattributes").write_text("tests/test-good.sh filter=planted\n")
        rig.git("add", ".gitattributes")
        rig.git("commit", "-q", "-m", "attributes")
        rig.git("checkout", "-q", "work")
        config = f'[filter "planted"]\n\tsmudge = {program}\n'
    else:
        config = f'[hook "planted"]\n\tcommand = {program} </dev/null\n\tevent = post-checkout\n'
    (rig.root / "home" / ".gitconfig").write_text(config)
    subprocess.run(["git", "-c", "core.hooksPath=/dev/null", "clone", "-q", "--no-local", "--branch", "main",
                    str(rig.src), str(rig.root / "control")], env=rig.env(GIT_CONFIG_GLOBAL=None), check=True,
                   capture_output=True)
    assert ran.exists(), "the control: with the global config read, the program starts"
    ran.unlink()
    out = rig.nightly(RUN_MUTANTS="0")
    assert out.returncode == 0, out.stdout + out.stderr
    assert not ran.exists()


def test_nightly_turns_the_global_and_system_git_config_off_for_the_clone_alone(rig):
    land_rig(rig)
    rig.alert_stub()
    git_stand_in(rig, f"""
step = [w for w in sys.argv if w in ("init", "cat-file", "rev-list", "remote", "fetch", "checkout")]
if step:
    with open(os.path.join({str(rig.rec)!r}, "clone.env"), "a") as f:
        f.write(json.dumps([step[0], sys.argv[1:3], dict(os.environ)]) + "\\n")
""")
    out = rig.nightly(RUN_MUTANTS="0",
                      GIT_CONFIG_NOSYSTEM=None)
    assert out.returncode == 0, out.stdout + out.stderr
    steps = [json.loads(line) for line in (rig.rec / "clone.env").read_text().splitlines()]
    assert [name for name, _, _ in steps] == ["init", "cat-file", "rev-list", "init", "remote", "fetch", "checkout"]
    for number, (name, first, step_env) in enumerate(steps):
        if number > 2:   # the first three make and ask the lender, which has no hook and no work tree
            assert first == ["-c", "core.hooksPath=/dev/null"], name
        assert step_env.get("GIT_CONFIG_GLOBAL") == os.devnull, name
        assert step_env.get("GIT_CONFIG_NOSYSTEM") == "1", name
    suites, audits = run_many_calls(rig), audit_calls(rig)
    assert suites, "the suites ran after the clone"
    assert len(audits) == (1 if sys.platform.startswith("linux") else 0), "a Mac runs no audit"
    for call in suites + audits:
        assert "GIT_CONFIG_GLOBAL" not in call["env"]
        assert "GIT_CONFIG_NOSYSTEM" not in call["env"]



@pytest.mark.parametrize("said, runs", [
    ("git version 2.44.9", False), ("git version 1.50.0", False), ("nonsense", False),
    ("git version 2.45.0", True), ("git version 2.50.1 (Apple Git-155)", True), ("git version 3.0.0", True)])
def test_nightly_ends_red_where_git_does_not_know_its_guards(rig, said, runs):
    land_rig(rig)
    rig.alert_stub()
    rig.applied()
    git_stand_in(rig, f"""
if sys.argv[-1:] == ["version"]:
    print({said!r})
    sys.exit(0)
""")
    if not runs:
        refused_nightly(rig, "git 2.45 or later is needed, which can leave the user's git configuration out"
                             " and refuse a lazy fetch")
        assert said in nightly_last(rig)
        return
    out = run_as_recorded(rig)
    assert out.returncode == 0, out.stdout + out.stderr


def foreign_commit(rig: Rig) -> str:
    """A commit of the source that is no ancestor of main."""
    return rig.git("commit-tree", "-m", "foreign", "main^{tree}").strip()


def parent_in_the_commit_graph(rig: Rig, child: str, extra: str) -> None:
    """A commit-graph of the source that gives CHILD, which has one parent, EXTRA as a second one."""
    rig.git("update-ref", "refs/heads/foreign", extra)
    rig.git("commit-graph", "write", "--reachable")
    graph = rig.src / ".git" / "objects" / "info" / "commit-graph"
    raw = bytearray(graph.read_bytes()[:-20])
    chunks = {bytes(raw[at:at + 4]): int.from_bytes(raw[at + 4:at + 12], "big") for at in range(8, 8 + 12 * raw[6], 12)}
    count = int.from_bytes(raw[chunks[b"OIDF"] + 1020:chunks[b"OIDF"] + 1024], "big")
    ids = [raw[chunks[b"OIDL"] + 20 * n:chunks[b"OIDL"] + 20 * n + 20].hex() for n in range(count)]
    second = chunks[b"CDAT"] + 36 * ids.index(child) + 24
    assert raw[second:second + 4] == b"\x70\x00\x00\x00", "the control: one parent"
    raw[second:second + 4] = ids.index(extra).to_bytes(4, "big")
    graph.chmod(0o644)
    graph.write_bytes(bytes(raw) + hashlib.sha1(raw).digest())


@pytest.mark.parametrize("how", ["graft", "commit-graph"])
def test_nightly_s_clone_takes_no_ancestor_that_a_session_wrote_into_the_source(rig, how):
    land_rig(rig)
    rig.alert_stub()
    first = rig.git("rev-parse", "main").strip()
    commit = move_main(rig)
    rig.applied()
    foreign = foreign_commit(rig)
    if how == "graft":
        (rig.src / ".git" / "info").mkdir(exist_ok=True)
        (rig.src / ".git" / "info" / "grafts").write_text(f"{commit} {first} {foreign}\n")
    else:
        parent_in_the_commit_graph(rig, commit, foreign)
    assert foreign in rig.git("rev-list", commit), "the control: the source's own git believes it"
    out = run_as_recorded(rig)
    assert out.returncode == 0, out.stdout + out.stderr
    clone = rig.root / "state" / "dotfiles" / "nightly-audit"
    assert clone_head(rig) == commit and not has_object(rig, clone, foreign)
    held = subprocess.run(["git", "-C", str(clone), "rev-list", "HEAD"], env=rig.env(), capture_output=True,
                          text=True, check=True).stdout.split()
    assert held[0] == commit and first in held


def test_nightly_ends_red_on_a_source_with_a_shallow_history(rig):
    # The control is the whole history before it: only the shallow file, and then the missing commit, differ.
    land_rig(rig)
    rig.alert_stub()
    first = rig.git("rev-parse", "main").strip()
    commit = move_main(rig)
    rig.applied()
    (rig.src / ".git" / "shallow").write_text(commit + "\n")
    out = run_as_recorded(rig)
    assert out.returncode == 0, out.stdout + out.stderr
    clone = rig.root / "state" / "dotfiles" / "nightly-audit"
    assert has_object(rig, clone, first), "the file alone cuts nothing off: the parent is there"
    (rig.src / ".git" / "objects" / first[:2] / first[2:]).unlink()
    out = run_as_recorded(rig)
    assert out.returncode == 1
    [alert] = alerts(rig)
    assert "was not made: git fetch failed" in alert and "was not made: git fetch failed" in nightly_last(rig)
    assert " none " in suites_result(rig).read_text()


def test_nightly_ends_red_on_an_object_that_does_not_match_its_name(rig):
    land_rig(rig)
    rig.alert_stub()
    rig.applied()
    blob = rig.git("rev-parse", "main:tests/test-good.sh").strip()
    path = rig.src / ".git" / "objects" / blob[:2] / blob[2:]
    path.unlink()
    path.write_bytes(zlib.compress(b"blob 7\0exit 9\n"))
    out = run_as_recorded(rig)
    assert out.returncode == 1 and run_many_calls(rig) == []
    assert "was not made: git fetch failed" in alerts(rig)[0]


def test_nightly_s_clone_has_no_tag(rig):
    # A plain fetch brings each tag of a commit that it takes, and a tag can be moved to name another one.
    land_rig(rig)
    rig.alert_stub()
    rig.git("tag", "planted", "main")
    out = rig.nightly()
    assert out.returncode == 0, out.stdout + out.stderr
    refs = subprocess.run(["git", "-C", str(rig.root / "state" / "dotfiles" / "nightly-audit"), "for-each-ref",
                           "--format=%(refname)"], env=rig.env(), capture_output=True, text=True, check=True).stdout
    assert sorted(refs.split()) == ["refs/heads/main", "refs/remotes/origin/main"]


def test_nightly_s_lender_asks_no_commit_graph_and_no_pack_bitmap(rig):
    # Both lie among the source's objects and say what a commit's ancestors are. The commit-graph has a case
    # with a forged one above; no case forges a bitmap, so this one holds the setting that turns them off.
    land_rig(rig)
    rig.alert_stub()
    git_stand_in(rig, f"""
if "fetch" in sys.argv:
    import shutil
    shutil.copy(os.path.join(sys.argv[-2], "config"), {str(rig.rec / "lender.config")!r})
""")
    out = rig.nightly()
    assert out.returncode == 0, out.stdout + out.stderr
    for key in ("core.commitGraph", "pack.useBitmaps"):
        assert rig.git("config", "--file", str(rig.rec / "lender.config"), "--get", key).strip() == "false", key


def test_nightly_leaves_no_lender_behind(rig):
    land_rig(rig)
    rig.alert_stub()
    lender = rig.root / "state" / "dotfiles" / "nightly-audit.lender"
    lender.mkdir(parents=True)
    (lender / "HEAD").write_text("left by a run that was killed\n")
    out = rig.nightly()
    assert out.returncode == 0, out.stdout + out.stderr
    assert not lender.exists()


def test_nightly_checks_what_the_clone_holds_before_it_runs_it(rig):
    land_rig(rig)
    rig.alert_stub()
    other = rig.git("rev-parse", "main").strip()
    commit = move_main(rig)
    rig.applied()
    git_stand_in(rig, f"""
if "checkout" in sys.argv:   # a git that checks out another commit than the one it is given
    sys.argv[-1] = {other!r}
""")
    out = run_as_recorded(rig)
    assert out.returncode == 1 and run_many_calls(rig) == []
    said = f"was not made: it holds {other}"
    assert said in alerts(rig)[0] and said in nightly_last(rig) and commit in nightly_last(rig)


def test_nightly_runs_no_program_that_the_source_s_own_git_config_names(rig):
    """Every key names one program. The controls show that it starts where git reads that config."""
    land_rig(rig)
    rig.alert_stub()
    program, ran = rig.root / "planted", rig.root / "planted.ran"
    stub(program, f"open({str(ran)!r}, 'w').close()\n")   # it reads nothing, so a git that talks to it ends
    rig.git("checkout", "-q", "main")
    (rig.src / ".gitattributes").write_text("tests/test-good.sh filter=planted diff=planted merge=planted\n")
    rig.git("add", ".gitattributes")
    rig.git("commit", "-q", "-m", "attributes")
    rig.git("checkout", "-q", "work")
    hooks = rig.src / ".git" / "planted-hooks"
    hooks.mkdir()
    for name in ("post-checkout", "reference-transaction", "pre-auto-gc", "fsmonitor-watchman"):
        shutil.copy(program, hooks / name)
        shutil.copy(program, rig.src / ".git" / "hooks" / name)
    # Not remote.origin.vcs: a path there starts nothing, and it keeps a lazy fetch from starting uploadpack.
    for key in ("core.fsmonitor", "core.sshCommand", "core.pager", "core.editor", "core.askPass", "core.gitProxy",
                "gpg.program", "diff.external", "diff.planted.textconv", "diff.planted.command",
                "filter.planted.smudge", "filter.planted.clean", "filter.planted.process", "merge.planted.driver",
                "uploadpack.packObjectsHook", "remote.origin.uploadpack", "credential.helper",
                "sequence.editor", "alias.fetch", "hook.planted.command"):
        rig.git("config", key, str(program))
    for key, value in (("core.hooksPath", str(hooks)), ("hook.planted.event", "post-checkout"),
                       ("extensions.partialClone", "origin"), ("remote.origin.promisor", "true"),
                       ("remote.origin.url", str(rig.root / "nowhere")), ("core.repositoryFormatVersion", "1")):
        rig.git("config", key, value)
    ran.unlink(missing_ok=True)
    asked = {"env": rig.env(), "capture_output": True, "stdin": subprocess.DEVNULL, "timeout": 60}
    subprocess.run(["git", "-C", str(rig.src), "status"], **asked)
    assert ran.exists(), "the control: git in the source starts it"
    ran.unlink()
    subprocess.run(["git", "-C", str(rig.src), "cat-file", "-t", "1" * 40], **asked)
    assert ran.exists(), "the control: asking the source for a commit that is missing starts it too"
    ran.unlink()
    out = rig.nightly()
    assert out.returncode == 0, out.stdout + out.stderr
    assert not ran.exists()
    shutil.rmtree(rig.root / "state" / "dotfiles" / "nightly-audit")
    (rig.rec / "nx.calls").unlink()
    (rig.rec / "audit.calls").unlink(missing_ok=True)
    rig.applied(full="1" * 40)
    refused_nightly(rig, "is not in")
    assert not ran.exists()


def test_nightly_says_what_a_git_step_that_fails_was(rig):
    land_rig(rig)
    rig.alert_stub()
    commit = rig.applied()
    git_stand_in(rig, """
if any(word.startswith("--initial-branch=") for word in sys.argv):
    sys.exit(128)
""")
    out = run_as_recorded(rig)
    assert out.returncode == 1 and run_many_calls(rig) == []
    said = f"the clone of {commit[:12]} (main is 0 commits ahead) from {rig.src} was not made: git init failed"
    [alert] = alerts(rig)
    assert said in alert and said in nightly_last(rig), alert


def test_a_night_that_tested_nothing_leaves_no_pass_of_an_earlier_one(rig):
    land_rig(rig)
    rig.alert_stub()
    out = rig.nightly()
    assert out.returncode == 0, out.stdout + out.stderr
    assert " pass " in suites_result(rig).read_text()
    rig.applied(head="unknown")
    out = run_as_recorded(rig)
    assert out.returncode == 1
    assert re.fullmatch(r"\S+Z none [^\n]*\n", suites_result(rig).read_text())


def test_nightly_writes_started_before_it_reads_the_record(rig):
    # A run killed at the record leaves no result of the night before.
    land_rig(rig)
    rig.alert_stub()
    out = rig.nightly(**RUN_ID_1)
    assert out.returncode == 0, out.stdout + out.stderr
    ledger = rig.src / source_path("private_dot_local") / "bin" / "executable_apply-status"
    ledger.write_text(f"import time\nopen({str(rig.rec / 'asked')!r}, 'w').close()\ntime.sleep(60)\n")
    with running_nightly(rig) as proc:
        assert rig.wait_for(rig.rec / "asked")
        assert re.fullmatch(r"\S+Z started\n", nightly_last(rig))
        assert " none " in suites_result(rig).read_text()
        os.killpg(proc.pid, signal.SIGKILL)
        proc.wait(timeout=30)
    ended(rig, "signal", "KILL")
    assert nightly_last(rig).endswith(" FAIL killed by signal KILL; no result at an unknown commit\n")
    assert len(alerts(rig)) == 1


@pytest.mark.parametrize("line, at, full", [
    ("started", "an unknown commit", ""),
    ("started; waited 5m for an idle machine", "an unknown commit", ""),
    ("started abc1234", "abc1234", ""),
    ("started abc1234; waited 5m for an idle machine", "abc1234", ""),
    ("started abc1234 (main is 3 commits ahead)", "abc1234 (main is 3 commits ahead)", ""),
    ("started 0123456789ab (main is 1 commit ahead); commit " + "0123456789ab" + "c" * 28 + "; waited 5m",
     "0123456789ab (main is 1 commit ahead)", "0123456789ab" + "c" * 28),
])
def test_nightly_ended_reads_each_form_of_the_started_line(rig, line, at, full):
    rig.alert_stub()
    state = rig.root / "state" / "dotfiles"
    state.mkdir(parents=True)
    (state / "nightly-audit.last").write_text(f"2026-12-01T03:30:00Z {line}\n")
    (state / "nightly-audit.mark").write_text("run-1 started\n")
    ended(rig, "timeout", "TERM")
    assert nightly_last(rig).endswith(f"; no result at {at}" + (f"; commit {full}" if full else "") + "\n")
    assert f"; no result at {at};" in alerts(rig)[0]


def render(rig: Rig, template: str, data: str = "") -> str:
    """A base template rendered by chezmoi against this checkout, with a scratch config and state."""
    config = rig.root / "chezmoi.toml"
    config.write_text(f'[data]\n    domain = "personal"\n{data}')
    done = subprocess.run([shutil.which("chezmoi"), "--config", str(config), "--source", str(chezmoi_source(SRC, __file__)),
                           "--persistent-state", str(rig.root / "chezmoi-state.db"), "execute-template"],
                          input=(SRC / template).read_text(), capture_output=True, text=True)
    assert done.returncode == 0, done.stderr
    return done.stdout


needs_chezmoi = pytest.mark.skipif(shutil.which("chezmoi") is None, reason="chezmoi not installed")
INSTALLED = ".local/libexec/dotfiles/apply-suites.py"
UNIT = source_path("dot_config/systemd/user/dotfiles-nightly-audit.service.tmpl")
PLIST = source_path("private_Library/LaunchAgents/local.dotfiles.nightly-audit.plist.tmpl")
COPY = source_path("private_dot_local/libexec/dotfiles/executable_apply-suites.py.tmpl")


@needs_chezmoi
def test_the_timer_and_the_agent_start_the_installed_copy_and_name_the_source_apart(rig):
    unit = render(rig, UNIT)
    [start] = [ln for ln in unit.splitlines() if ln.startswith("ExecStart=")]
    assert start == f"ExecStart=/usr/bin/python3 %h/{INSTALLED} nightly"
    assert f"Environment=DOTFILES_NIGHTLY_SOURCE={chezmoi_source(SRC, __file__)}" in unit.splitlines()
    plist = render(rig, PLIST)
    args = re.search(r"<key>ProgramArguments</key>\s*<array>(.*?)</array>", plist, re.S).group(1)
    assert re.findall(r"<string>(.*?)</string>", args) == [
        "/usr/bin/python3", "-I", f"{Path.home()}/{INSTALLED}", "nightly"]
    assert f"<key>DOTFILES_NIGHTLY_SOURCE</key><string>{chezmoi_source(SRC, __file__)}</string>" in plist


@needs_chezmoi
@pytest.mark.skipif(not sys.platform.startswith("linux"), reason="the audit runs on Linux only")
def test_nightly_starts_from_an_installed_path_and_ignores_what_a_session_writes_in_the_source(rig):
    land_rig(rig)
    installed = rig.root / "home" / INSTALLED
    installed.parent.mkdir(parents=True)
    installed.write_text(render(rig, COPY))
    assert installed.read_text() == (SRC / "tests" / "apply-suites.py").read_text(), "the copy is the script"
    # A session writes the checkout's working tree (uncommitted): what the old unit would have started.
    (rig.src / "tests" / "apply-suites.py").write_text("raise SystemExit(99)\n")
    cache = {"XDG_CACHE_HOME": str(rig.root / "cache"), "RUN_MUTANTS": "0"}
    commit = rig.applied()
    tools = rig.root / "home" / ".local" / "bin"   # the ledger's reader, installed beside the copy
    tools.mkdir(parents=True)
    for name in ("apply-status", "repo-read"):
        shutil.copy(SRC / source_path("private_dot_local") / "bin" / f"executable_{name}", tools / name)
    # Nor does the checkout's own copy of that reader answer.
    (rig.src / source_path("private_dot_local") / "bin" / "executable_apply-status").write_text("raise SystemExit(98)\n")
    old = rig.run("nightly", **cache)
    assert old.returncode == 99, "the control: started from the source, a session's edit is what runs"
    out = subprocess.run([sys.executable, str(installed), "nightly"], capture_output=True, text=True,
                         env=rig.env(DOTFILES_NIGHTLY_SOURCE=str(rig.src), **cache),
                         stdin=subprocess.DEVNULL, timeout=60)
    assert out.returncode == 0, out.stdout + out.stderr
    clone = rig.root / "state" / "dotfiles" / "nightly-audit"
    assert clone_head(rig) == commit
    [uncached] = run_many_calls(rig)
    assert uncached["argv"] == ["run-many", "-t", "test", "--skip-nx-cache", "--outputStyle=static"]
    [audit] = audit_calls(rig)
    assert audit["argv"][0] == str(clone / source_path("private_dot_local") / "bin" / "executable_verify-task-io"), \
        "the audit is the clone's, committed as applied"
    assert "DOTFILES_NIGHTLY_SOURCE" not in audit["env"], "the clone's run works on the clone"
    assert (clone / "tests" / "apply-suites.py").read_text() != "raise SystemExit(99)\n"
    assert " pass " in (rig.root / "state" / "dotfiles" / "nightly-audit.last").read_text()


def nightly_profile(rig: Rig, **seconds: float) -> None:
    """The profile the uncached run leaves: one suite-<name> task per keyword, in seconds."""
    rig.nx_profile.write_text(json.dumps([
        {"name": f"suite-{n}:test", "ph": "X", "ts": 0, "dur": int(v * 1_000_000), "pid": 1, "tid": 1}
        for n, v in seconds.items()]))


@pytest.mark.skipif(not sys.platform.startswith("linux"), reason="the audit runs on Linux only")
@pytest.mark.parametrize("secs, passes", [(61, False), (59, True), (60, True)])
def test_nightly_fails_an_undeclared_suite_over_the_slow_threshold(rig, secs, passes):
    land_rig(rig)
    alert = rig.alert_stub()
    nightly_profile(rig, slow=200, quick=secs)   # suite-slow is declared slow by the stand-in Nx
    out = rig.nightly()
    if passes:
        assert out.returncode == 0, out.stdout + out.stderr
        assert not alert.exists()
    else:
        assert out.returncode == 1, out.stdout + out.stderr
        text = rig.wait_text(alert)
        assert "suite-quick took 61s uncached, over 60s: declare it slow in tests/coverage.map" in text
        assert "suite-slow" not in text, "a declared suite is not named"
        assert " FAIL " in (rig.root / "state" / "dotfiles" / "nightly-audit.last").read_text()


@pytest.mark.skipif(not sys.platform.startswith("linux"), reason="the audit runs on Linux only")
@pytest.mark.parametrize("config, holds", [
    ('[data]\n    slowSuiteCheck = false\n', False),
    ('[data]\n    slowSuiteCheck = true\n', True),
    ('[data]\n    slowSuiteCheck = "false"\n', True),   # not a bool: the check holds
    ('[data]\n    domain = "personal"\n', True),        # unset: on
    (None, True),                                         # no config at all: on
])
def test_nightly_holds_the_slow_declaration_unless_the_machine_config_turns_it_off(rig, config, holds):
    # A per-machine config value ([data] slowSuiteCheck), never a test of which machine this is:
    # the `slow` list is defined by the workstation's timings (Jeremy, 2026-12-04).
    land_rig(rig)
    alert = rig.alert_stub()
    # The default path: the nightly job is no chezmoi hook, and its audit runs under hook_env(),
    # which drops every CHEZMOI variable, so CHEZMOI_CONFIG_FILE never reaches it.
    cfg = rig.root / "cfg" / "chezmoi" / "chezmoi.toml"
    if config is not None:
        cfg.parent.mkdir(parents=True, exist_ok=True)
        cfg.write_text(config)
    nightly_profile(rig, slow=200, quick=270)
    out = rig.nightly()
    finding = "suite-quick took 270s uncached, over 60s: declare it slow in tests/coverage.map"
    if holds:
        assert out.returncode == 1, out.stdout + out.stderr
        assert finding in rig.wait_text(alert)
    else:
        assert out.returncode == 0, out.stdout + out.stderr
        assert finding + f" (not held here: slowSuiteCheck = false in {cfg})" in out.stderr
        assert not alert.exists()
        assert " pass " in (rig.root / "state" / "dotfiles" / "nightly-audit.last").read_text()


@pytest.mark.skipif(not sys.platform.startswith("linux"), reason="the audit runs on Linux only")
@pytest.mark.parametrize("line, holds", [("slowSuiteCheck = false", False),
                                         ("slowSuiteCheck = false  # a slower machine", False),
                                         ("slowSuiteCheck = true", True)])
def test_a_python_without_tomllib_reads_the_slow_check_switch(rig, line, holds):
    # A Mac's nightly may start under macOS's own Python 3.9, which has no tomllib: the switch is
    # then read from the line as the generated config writes it.
    land_rig(rig)
    rig.alert_stub()
    cfg = rig.root / "cfg" / "chezmoi" / "chezmoi.toml"
    cfg.parent.mkdir(parents=True, exist_ok=True)
    cfg.write_text(f'[data]\n    postApplySkip = []\n    {line}\n')
    nightly_profile(rig, slow=200, quick=270)
    out = rig.run_without_tomllib("audit", XDG_CACHE_HOME=str(rig.root / "cache"), RUN_MUTANTS="0")
    assert out.returncode == (1 if holds else 0), out.stdout + out.stderr
    assert ("not held here: slowSuiteCheck = false" in out.stderr) is not holds


@pytest.mark.skipif(not sys.platform.startswith("linux"), reason="the audit runs on Linux only")
def test_nightly_notes_a_declared_slow_suite_that_measured_fast_without_failing(rig):
    land_rig(rig)
    alert = rig.alert_stub()
    nightly_profile(rig, slow=12, quick=3)
    out = rig.nightly()
    assert out.returncode == 0, out.stdout + out.stderr
    assert "suite-slow is declared slow but took 12s uncached, under 60s" in out.stderr
    assert not alert.exists()


@pytest.mark.skipif(not sys.platform.startswith("linux"), reason="the audit runs on Linux only")
@pytest.mark.parametrize("how", ["no profile", "no slow list"])
def test_nightly_cannot_check_the_declaration_without_its_measurements_and_says_so(rig, how):
    land_rig(rig)
    alert = rig.alert_stub()
    if how == "no profile":
        rig.nx_profile.unlink()
        out = rig.nightly()
    else:
        out = rig.nightly(NX_STUB_SHOW_RC="1")
    assert out.returncode == 1, out.stdout + out.stderr
    assert "slow-suite declaration could not be checked" in rig.wait_text(alert)


@pytest.mark.skipif(not sys.platform.startswith("linux"), reason="the audit runs on Linux only")
def test_nightly_alerts_on_a_gap_and_waits_for_the_alert(rig):
    land_rig(rig, audit_rc=1)
    # A hook that takes a second: a detached, unwaited one could not have written by the time
    # nightly returns, and under systemd it would be stopped with the service.
    alert = rig.rec / "alert"
    stub(rig.root / "cfg" / "dotfiles" / "alert", f"time.sleep(1)\nopen({str(alert)!r}, 'a').write(sys.argv[1])\n")
    out = rig.nightly()
    assert out.returncode == 1
    text = alert.read_text()
    assert "dotfiles nightly audit: verify-task-io found a gap" in text
    assert "journalctl --user -u dotfiles-nightly-audit" in text
    assert " FAIL " in (rig.root / "state" / "dotfiles" / "nightly-audit.last").read_text()


@pytest.mark.skipif(not sys.platform.startswith("linux"), reason="the audit runs on Linux only")
def test_nightly_says_an_untrusted_audit_may_still_hold_gaps(rig):
    land_rig(rig, audit_rc=2)
    alert = rig.rec / "alert"
    stub(rig.root / "cfg" / "dotfiles" / "alert", f"open({str(alert)!r}, 'a').write(sys.argv[1])\n")
    out = rig.nightly()
    assert out.returncode == 1
    text = alert.read_text()
    assert "could not trust its measurement (any gap it printed may still be real) (exit 2" in text
    assert "could not be trusted or run" not in text


@pytest.mark.skipif(not sys.platform.startswith("linux"), reason="the audit runs on Linux only")
def test_nightly_alerts_on_a_failing_uncached_run_and_still_audits(rig):
    land_rig(rig)
    alert = rig.alert_stub()
    out = rig.nightly(NX_STUB_RC="1")
    assert out.returncode == 1
    text = alert.read_text()
    assert "dotfiles nightly audit: the suites failed uncached with the mutant tests (nx exit 1)" in text
    assert "verify-task-io" not in text, "the audit passed: only the suites are named"
    assert len(audit_calls(rig)) == 1, "a failing suite does not hide a gap"
    assert " FAIL " in (rig.root / "state" / "dotfiles" / "nightly-audit.last").read_text()
    # The control: the same rig with the suites passing alerts nothing.
    alert.unlink()
    out = rig.nightly()
    assert out.returncode == 0, out.stdout + out.stderr
    assert not alert.exists()


@pytest.mark.skipif(not sys.platform.startswith("linux"), reason="the audit runs on Linux only")
def test_nightly_alert_names_both_failures_when_both_steps_fail(rig):
    land_rig(rig, audit_rc=1)
    alert = rig.alert_stub()
    out = rig.nightly(NX_STUB_RC="1")
    assert out.returncode == 1
    text = alert.read_text()
    assert "the suites failed uncached" in text and "verify-task-io found a gap" in text


@pytest.mark.skipif(not sys.platform.startswith("linux"), reason="the audit runs on Linux only")
def test_nightly_alerts_when_the_audit_cannot_run(rig):
    land_rig(rig)
    alert = rig.alert_stub()
    (rig.bin / "inotifywait").unlink()
    out = rig.nightly()
    assert out.returncode == 1
    assert audit_calls(rig) == [] and run_many_calls(rig) == []
    assert "inotifywait" in alert.read_text()


def test_nightly_tests_the_applied_commit_where_the_branch_does_not_exist(rig):
    # The branch only counts how far it is ahead: the ledger names the commit.
    land_rig(rig)
    rig.alert_stub()
    rig.git("config", "land.branch", "no-such-branch")
    out = rig.nightly()
    assert out.returncode == 0, out.stdout + out.stderr
    assert clone_head(rig) == rig.git("rev-parse", "main").strip()
    last = nightly_last(rig)   # a Mac's says in between that no audit ran
    assert f" pass {main_head(rig)} (how far no-such-branch is ahead is not known)" in last
    assert last.rstrip("\n").endswith(full(rig)), last


# --- nightly beside other work: the machine's nightly-busy hook ------------------------------------

FAST_BUSY = {"DOTFILES_NIGHTLY_BUSY_POLL": "0.05"}


def busy_hook(rig: Rig, body: str) -> Path:
    """The private layer's nightly-busy hook. Each call logs `before` or `during` (whether the
    uncached run has started), with `n` the calls before it and `during` the `during` calls before
    it; `body` then answers."""
    calls = rig.rec / "busy.calls"
    stub(rig.root / "cfg" / "dotfiles" / "nightly-busy", f"""
calls = {str(calls)!r}
prior = open(calls).read().splitlines() if os.path.exists(calls) else []
n, during = len(prior), prior.count("during")
nx_ran = os.path.exists({str(rig.rec / "nx.calls")!r})
open(calls, "a").write(("during" if nx_ran else "before") + "\\n")
{body}""")
    return calls


def nightly_last(rig: Rig) -> str:
    return (rig.root / "state" / "dotfiles" / "nightly-audit.last").read_text()


# --- nightly never ends silently: ExecStopPost=, and the suites half's own result -----------------

linux_only = pytest.mark.skipif(not sys.platform.startswith("linux"), reason="the audit runs on Linux only")
RUN_ID_1 = {"INVOCATION_ID": "run-1"}   # systemd's name for one run, the same in its ExecStopPost=


def start_nightly(rig: Rig, **extra: str) -> subprocess.Popen:
    """`nightly` in its own process group, so a test can end all of it as systemd does."""
    rig.applied()
    with open(rig.root / "nightly.out", "w") as out:
        return subprocess.Popen([sys.executable, str(rig.src / "tests" / "apply-suites.py"), "nightly"],
                                env=rig.env(XDG_CACHE_HOME=str(rig.root / "cache"), **RUN_ID_1, **extra),
                                stdin=subprocess.DEVNULL, stdout=out, stderr=out, start_new_session=True)


@contextlib.contextmanager
def running_nightly(rig: Rig, **extra: str):
    proc = start_nightly(rig, **extra)
    try:
        yield proc
    finally:
        (rig.root / "release").touch()
        # macOS: PermissionError, not ProcessLookupError, when only dead, uncollected processes are left.
        with contextlib.suppress(ProcessLookupError, PermissionError):
            os.killpg(proc.pid, signal.SIGKILL)
        proc.wait(timeout=30)


def ended(rig: Rig, result: str = "", status: str = "", run: str = "run-1") -> subprocess.CompletedProcess:
    """The unit's ExecStopPost=, with what systemd tells it; an empty value is a variable not set."""
    told = {"SERVICE_RESULT": result, "EXIT_STATUS": status, "INVOCATION_ID": run}
    out = rig.run("nightly-ended", **{k: v for k, v in told.items() if v})
    assert out.returncode == 0, out.stdout + out.stderr
    return out


def alerts(rig: Rig) -> list:
    f = rig.rec / "alert"
    return f.read_text().splitlines() if f.exists() else []


def last_lines(rig: Rig) -> list:
    return nightly_last(rig).splitlines()


# --- nightly asks the source nothing without its guards ------------------------------------------

def planted_promise(rig: Rig, common: Path, how: str) -> tuple:
    """Make COMMON, a git folder, one whose configuration starts a program when git there needs an object
    that it does not have, and give it a branch `evil` on such an object; (the program's mark, config)."""
    program, ran = rig.root / "planted", rig.root / "planted.ran"
    stub(program, f"open({str(ran)!r}, 'w').close()\n")
    config = common / "config"
    pairs = [("core.repositoryFormatVersion", "1"), ("extensions.partialClone", "origin"),
             ("remote.origin.promisor", "true")]
    if how == "ext":
        pairs += [("remote.origin.vcs", "ext"), ("protocol.ext.allow", "always"),
                  ("remote.origin.url", str(program))]
    else:
        pairs += [("remote.origin.url", str(rig.root / "nowhere")), ("remote.origin.uploadpack", str(program))]
    for key, value in pairs:
        rig.git("config", "--file", str(config), key, value)
    (common / "refs" / "heads").mkdir(parents=True, exist_ok=True)
    (common / "refs" / "heads" / "evil").write_text("1" * 40 + "\n")
    return ran, config


def planted_bundle(rig: Rig, common: Path) -> Path:
    """Make COMMON, a git folder, one whose configuration starts a program when git there needs an object
    that it does not have, by no transport: the fetch first reads a bundle from a local file and writes
    the bundle's refs, which runs a hook. Two objects that are missing share the id 1111111, so git has to
    look at them to read `evil-1-g1111111` as `git describe` output. The program's mark."""
    hooks, ran, bundle = rig.root / "planted-hooks", rig.root / "planted.ran", rig.root / "planted.bundle"
    hooks.mkdir()
    stub(hooks / "reference-transaction", f"open({str(ran)!r}, 'w').close()\n")
    rig.git("bundle", "create", "--quiet", str(bundle), "HEAD", "--all")
    for key, value in (("core.repositoryFormatVersion", "1"), ("extensions.partialClone", "origin"),
                       ("remote.origin.promisor", "true"), ("remote.origin.url", str(rig.root / "nowhere")),
                       ("fetch.bundleURI", str(bundle)), ("core.hooksPath", str(hooks))):
        rig.git("config", "--file", str(common / "config"), key, value)
    folder = common / "objects" / "11"
    folder.mkdir(exist_ok=True)
    for last in "12":
        (folder / ("1" * 37 + last)).symlink_to(rig.root / "nowhere")
    return ran


def lazy_fetch_control(rig: Rig, ran: Path) -> None:
    """A plain git in the source, asked for the missing object, starts the planted program."""
    subprocess.run(["git", "-C", str(rig.src), "rev-parse", "--verify", "--quiet", "refs/heads/evil^{commit}"],
                   env=rig.env(), capture_output=True, stdin=subprocess.DEVNULL, timeout=60)
    assert ran.exists(), "the control: git in the source starts it"
    ran.unlink()


def run_applied(rig: Rig, **extra: str) -> subprocess.CompletedProcess:
    """`nightly` after an apply that the test recorded before it planted anything."""
    return rig.run("nightly", XDG_CACHE_HOME=str(rig.root / "cache"), **extra)


@pytest.mark.parametrize("how", ["uploadpack", "ext"])
@pytest.mark.parametrize("where", ["config", "commondir"])
def test_a_branch_name_with_revision_syntax_starts_no_program_in_the_source(rig, how, where):
    land_rig(rig)
    rig.alert_stub()
    rig.applied()
    common = rig.src / ".git"
    if where == "commondir":   # nothing is written in the checkout's own config
        common = rig.root / "planted-common"
        shutil.copytree(rig.src / ".git", common)
    own = (rig.src / ".git" / "config").read_text()
    ran, config = planted_promise(rig, common, how)
    rig.git("config", "--file", str(config), "land.branch", "evil^{commit}")
    if where == "commondir":
        (rig.src / ".git" / "commondir").write_text(f"{common}\n")
        assert (rig.src / ".git" / "config").read_text() == own
    lazy_fetch_control(rig, ran)
    out = run_applied(rig)
    assert not ran.exists(), out.stdout + out.stderr
    assert out.returncode == 0, out.stdout + out.stderr
    assert "the name in land.branch was refused, main is " in nightly_last(rig)
    assert "evil" not in nightly_last(rig)


@pytest.mark.parametrize("name", [
    "x\n2026-01-01T00:00:00Z pass forged", "-x", "main~1", "evil-1-g1111111"])
def test_a_refused_branch_name_counts_as_main_and_is_never_printed(rig, name):
    land_rig(rig)
    rig.alert_stub()
    rig.applied()
    rig.git("config", "--file", str(rig.src / ".git" / "config"), "land.branch", name)
    out = run_applied(rig)
    assert out.returncode == 0, out.stdout + out.stderr
    [line] = last_lines(rig)
    assert " pass " in line and "the name in land.branch was refused, main is " in line, line
    for text in (line, suites_result(rig).read_text(), out.stdout + out.stderr):
        assert "forged" not in text and name not in text, text


@pytest.mark.parametrize("name", [" work", "\twork", "\nwork", "work ", "work\n", " "])
def test_a_branch_name_with_white_space_around_it_is_refused_not_trimmed(rig, name):
    land_rig(rig)   # it has a branch `work`, so a trimmed name would count from there
    rig.alert_stub()
    rig.applied()
    rig.git("config", "--file", str(rig.src / ".git" / "config"), "land.branch", name)
    out = run_applied(rig)
    assert out.returncode == 0, out.stdout + out.stderr
    [line] = last_lines(rig)
    assert "the name in land.branch was refused, main is " in line, line


def test_a_branch_name_is_taken_only_when_it_is_plain(rig):
    plain = runner_module(rig).plain_branch
    for name in ("main", "trunk", "release/1.2", "a_b+c-d", "fix-gabc", "fix-gabcdx", "fix-g", "fix-gabcd/x",
                 "fixgabcd", "fix-Gabcd"):
        assert plain(name), name
    for name in ("", "-x", "HEAD", "a..b", "a b", "a\tb", "a\nb", "a\x7fb", "main^", "main~1", "a:b", "@{u}",
                 "a@{1}", "a*", "a?", "a[1]", "a\\b", "/a", "a/", "a//b", ".a", "a/.b", "a.", "a.lock", "x" * 201,
                 "evil-1-g1111111", "evil-1-gABCDEF1", "evil-gabcd", "a/b-2-gAbCd", "x-1-g" + "1" * 40,
                 "x-1-g" + "a" * 64):
        assert not plain(name), repr(name)


@pytest.mark.parametrize("how", ["uploadpack", "ext"])
@pytest.mark.parametrize("without", [(), ("GIT_NO_LAZY_FETCH",), ("GIT_ALLOW_PROTOCOL",)])
def test_each_of_two_guards_alone_stops_a_lazy_fetch_through_a_transport(rig, how, without):
    # A bundle needs no transport: the test after this one.
    module = runner_module(rig)
    ran, _ = planted_promise(rig, rig.src / ".git", how)
    lazy_fetch_control(rig, ran)
    for name in without:
        del module.SOURCE_GUARDS[name]
    ask = ("rev-parse", "--verify", "--quiet", "refs/heads/evil^{commit}")
    assert module.ask_source(rig.env(), rig.src, *ask) is None
    assert not ran.exists()
    for name in ("GIT_NO_LAZY_FETCH", "GIT_ALLOW_PROTOCOL"):
        module.SOURCE_GUARDS.pop(name, None)
    module.ask_source(rig.env(), rig.src, *ask)
    assert ran.exists(), "the control: with neither guard the function starts it"


def test_only_the_guard_against_a_lazy_fetch_stops_a_bundle(rig):
    module = runner_module(rig)
    ran = planted_bundle(rig, rig.src / ".git")
    ask = ("rev-parse", "--verify", "--quiet", "refs/heads/evil-1-g1111111")
    assert module.ask_source(rig.env(), rig.src, *ask) is None
    assert not ran.exists()
    del module.SOURCE_GUARDS["GIT_NO_LAZY_FETCH"]
    module.ask_source(rig.env(), rig.src, *ask)
    assert ran.exists(), "the control: without that guard the function starts it, the empty protocol list or not"


def as_a_pipe(path: Path) -> None:
    """PATH becomes a named pipe that no one writes: a read of it never ends."""
    path.unlink()
    os.mkfifo(path)


def test_a_source_that_never_answers_ends_the_run_with_that_reason(rig):
    land_rig(rig)
    alert = rig.alert_stub()
    rig.applied()
    as_a_pipe(rig.src / ".git" / "HEAD")
    out = run_applied(rig, DOTFILES_NIGHTLY_SOURCE_SECONDS="2")
    assert out.returncode == 1, out.stdout + out.stderr
    assert "nothing was tested: `git rev-parse` did not answer within 2 s" in nightly_last(rig)
    assert "did not answer" in alert.read_text()
    assert rig.nx_calls() == []


def test_a_branch_that_never_answers_leaves_only_the_count_unknown(rig):
    land_rig(rig)
    rig.alert_stub()
    rig.applied()
    as_a_pipe(rig.src / ".git" / "refs" / "heads" / "main")
    out = run_applied(rig, DOTFILES_NIGHTLY_SOURCE_SECONDS="2")
    assert out.returncode == 0, out.stdout + out.stderr
    assert " pass " in nightly_last(rig) and "how far main is ahead is not known" in nightly_last(rig)


@linux_only
def test_the_lender_is_gone_while_the_clone_s_audit_runs(rig):
    land_rig(rig)
    rig.alert_stub()
    with running_nightly(rig, NX_STUB_HOLD="1"):
        assert rig.wait_for(rig.rec / "nx.calls"), (rig.root / "nightly.out").read_text()
        assert not (rig.root / "state" / "dotfiles" / "nightly-audit.lender").exists()
        assert (rig.root / "state" / "dotfiles" / "nightly-audit").is_dir()


def unguarded_git(text: str) -> tuple:
    """(the functions that `nightly` reaches in the runner's TEXT, each place in one of them that starts
    git with the source in reach and goes round ask_source). Two commands of git are started elsewhere:
    `init` of the run's own lender and the steps of the clone, which name the source in no argument of
    their own `git` list. Of those steps, only `remote add` may name the source, and a `fetch` has to name
    the lender as what it asks.
    It reads names, not what they hold, so it does not see these ways round:
      - git by another word: a full path, shutil.which("git"), a constant, `env git`;
      - git in a shell line or in a string that is split;
      - a call in a class's method, in a lambda at module level, or by a name built at run time;
      - the source by another name (`lender = source`, or passed as the lender), or as the `cwd` of a step;
      - another program that asks the source, such as `apply-status head`."""
    defs = {n.name: n for n in ast.parse(text).body if isinstance(n, ast.FunctionDef)}
    reached, todo = set(), ["nightly", "nightly_ended"]
    while todo:
        name = todo.pop()
        if name not in reached:
            reached.add(name)
            todo += [n.id for n in ast.walk(defs[name]) if isinstance(n, ast.Name) and n.id in defs]
    own = {"nightly_lender": "init", "nightly_clone": "-c"}
    found = []
    for name in sorted(reached - {"ask_source"}):
        for node in ast.walk(defs[name]):
            if isinstance(node, ast.Name) and node.id in ("git_out", "git_common_dir"):
                found.append(f"{name}: {node.id}")
            if isinstance(node, (ast.List, ast.Tuple)) and node.elts:
                words = [e.value if isinstance(e, ast.Constant) else None for e in node.elts]
                if words[0] == "git" and not (len(words) > 1 and name in own and words[1] == own[name]
                                              and "source" not in ast.dump(node)):
                    found.append(f"{name}: {ast.unparse(node)}")
                step = name == "nightly_clone" and isinstance(words[0], str) and words[0] != "git"
                asks = {n.id for n in ast.walk(node) if isinstance(n, ast.Name)}
                if step and ("source" in asks and words[:2] != ["remote", "add"]
                             or words[0] == "fetch" and "str(lender)" not in [ast.unparse(e) for e in node.elts]):
                    found.append(f"{name}: {ast.unparse(node)}")
            if isinstance(node, ast.Constant) and isinstance(node.value, str) and node.value.startswith("git -"):
                found.append(f"{name}: {node.value}")
    return reached, found


def test_every_git_question_about_the_source_goes_through_the_guarded_function():
    text = (HERE / "apply-suites.py").read_text()
    reached, found = unguarded_git(text)
    assert {"nightly_run", "nightly_lender", "nightly_clone", "git_too_old", "ask_source"} <= reached
    assert found == []
    for round_it in ('git_out(env, "config", "x", root=source)', 'capture(["git", "-C", str(source)], env)',
                     'subprocess.run(["git", "-C", str(source), "status"])'):
        worse = text.replace("\ndef nightly_run(env: dict, source: Path, lender: Path, commit: str) -> int:\n",
                             f"\ndef nightly_run(env: dict, source: Path, lender: Path, commit: str) -> int:\n"
                             f"    {round_it}\n")
        assert worse != text and unguarded_git(worse)[1], round_it
    for asked in ("str(source)", 'f"{source}"', '"origin"'):
        worse = text.replace('["fetch", "--quiet", str(lender), ', f'["fetch", "--quiet", {asked}, ')
        assert worse != text and unguarded_git(worse)[1], asked


def main_head(rig: Rig) -> str:
    """Main's commit as a nightly result names it."""
    return rig.git("rev-parse", "main").strip()[:12]


def named_commit(rig: Rig) -> str:
    """How a result names the commit of a run that tested main as it is."""
    return f"{main_head(rig)} (main is 0 commits ahead)"


def full(rig: Rig) -> str:
    """What nightly-audit.last alone says after that."""
    return f"; commit {rig.git('rev-parse', 'main').strip()}"


def suites_result(rig: Rig) -> Path:
    return rig.root / "state" / "dotfiles" / "nightly-audit.suites"


def held_then_ended(rig: Rig, half: str, sig: int) -> None:
    """A run held in the named half, then every process of it ended by `sig`."""
    stub_hold, calls = {"suites": ("NX_STUB_HOLD", "nx.calls"), "audit": ("AUDIT_STUB_HOLD", "audit.calls")}[half]
    with running_nightly(rig, **{stub_hold: "1"}) as proc:
        assert rig.wait_for(rig.rec / calls), (rig.root / "nightly.out").read_text()
        os.killpg(proc.pid, sig)
        proc.wait(timeout=30)


@linux_only
@pytest.mark.parametrize("half", ["suites", "audit"])
@pytest.mark.parametrize("sig, result, status, cause", [
    (signal.SIGTERM, "timeout", "TERM", "stopped at the time limit"),
    (signal.SIGKILL, "signal", "KILL", "killed by signal KILL"),
    (signal.SIGKILL, "oom-kill", "KILL", "killed: out of memory"),
])
def test_a_run_ended_from_outside_gets_one_line_with_its_cause_and_one_alert(rig, half, sig, result,
                                                                              status, cause):
    land_rig(rig)
    rig.alert_stub()
    held_then_ended(rig, half, sig)
    [line] = last_lines(rig)
    assert line.endswith(f" started {named_commit(rig)}{full(rig)}"), line
    assert alerts(rig) == [], "the run itself sends nothing: systemd ends it"
    if half == "audit":   # the suites half ended first: its result is its own
        assert re.fullmatch(rf"\S+Z pass {re.escape(named_commit(rig))}\n", suites_result(rig).read_text())
    else:
        assert " none " in suites_result(rig).read_text()
    ended(rig, result, status)
    [line] = last_lines(rig)
    assert line.endswith(f" FAIL {cause}; no result at {named_commit(rig)}{full(rig)}"), line
    [alert] = alerts(rig)
    assert cause in alert and "journalctl --user -u dotfiles-nightly-audit" in alert
    ended(rig, result, status)
    assert len(alerts(rig)) == 1 and last_lines(rig) == [line]


@linux_only
def test_a_run_stopped_while_it_waits_for_an_idle_machine_names_what_ran_beside(rig):
    land_rig(rig)
    rig.alert_stub()
    calls = busy_hook(rig, "print('other work')\nsys.exit(0)\n")
    with running_nightly(rig, **FAST_BUSY) as proc:
        assert rig.wait_for(calls)
        assert f" started {named_commit(rig)}" in nightly_last(rig), "written before the wait"
        os.killpg(proc.pid, signal.SIGTERM)
        proc.wait(timeout=30)
    # The note is written when the run has something to say of the machine; plant what it had seen.
    (rig.root / "state" / "dotfiles" / "nightly-audit.contention").write_text("ran beside: other work\n")
    ended(rig, "timeout", "TERM")
    [alert] = alerts(rig)
    assert "stopped at the time limit" in alert and "ran beside: other work" in alert
    assert "ran beside: other work" in nightly_last(rig)


@pytest.mark.parametrize("result, status, cause", [
    ("exit-code", "1", "ended with exit status 1"),
    ("core-dump", "SEGV", "crashed with signal SEGV, core dumped"),
    ("resources", "", "could not be started"),
    ("success", "0", "ended as a success to systemd"),
    ("watchdog", "", "ended (watchdog)"),
])
def test_an_end_before_the_run_wrote_anything_is_not_taken_for_the_last_run_s(rig, result, status, cause):
    rig.alert_stub()
    state = rig.root / "state" / "dotfiles"
    state.mkdir(parents=True, exist_ok=True)
    (state / "nightly-audit.last").write_text("2000-01-01T03:30:00Z pass abc1234\n")
    (state / "nightly-audit.mark").write_text("an-earlier-run done\n")
    ended(rig, result, status)
    assert nightly_last(rig).endswith(f" FAIL {cause}; no result at an unknown commit\n")
    [alert] = alerts(rig)
    assert cause in alert


@linux_only
@pytest.mark.parametrize("rc, result, status, said, count", [
    ("0", "success", "0", " pass ", 0), ("1", "exit-code", "1", " FAIL ", 1)])
def test_after_a_run_that_reported_itself_nothing_is_written_or_sent(rig, rc, result, status, said, count):
    land_rig(rig)
    rig.alert_stub()
    out = rig.nightly(NX_STUB_RC=rc, **RUN_ID_1)
    assert out.returncode == int(rc), out.stdout + out.stderr
    [line] = last_lines(rig)
    assert said in line and len(alerts(rig)) == count
    for told in ((result, status), ("timeout", "TERM"), ("", "")):   # however systemd saw it end
        ended(rig, *told)
        assert len(alerts(rig)) == count and last_lines(rig) == [line], told


@linux_only
def test_without_systemd_s_variables_it_alerts_where_it_cannot_tell(rig):
    land_rig(rig)
    rig.alert_stub()
    rig.nightly(**RUN_ID_1)
    ended(rig)   # this run, which passed: nothing to tell apart
    assert alerts(rig) == []
    ended(rig, run="")   # no telling which run this is
    [alert] = alerts(rig)
    assert "ended (cause not told)" in alert


@linux_only
def test_a_killed_run_without_a_cause_still_alerts(rig):
    land_rig(rig)
    rig.alert_stub()
    held_then_ended(rig, "suites", signal.SIGKILL)
    ended(rig)
    [alert] = alerts(rig)
    assert f"ended (cause not told); no result at {named_commit(rig)}" in alert


@linux_only
def test_a_run_killed_during_its_alert_is_alerted_again_and_keeps_its_line(rig):
    land_rig(rig)
    rig.slow_alert()
    with running_nightly(rig, NX_STUB_RC="1") as proc:
        assert rig.wait_for(rig.alert_started)
        os.killpg(proc.pid, signal.SIGKILL)
        proc.wait(timeout=30)
    (rig.root / "release").unlink()
    rig.alert_stub()
    [line] = last_lines(rig)
    ended(rig, "timeout", "TERM")
    [alert] = alerts(rig)
    assert "not confirmed sent" in alert and "the suites failed uncached" in alert
    assert last_lines(rig) == [line]


def failing_alert(rig: Rig, failures: int) -> None:
    """An alert hook that records each call and exits 1 for the first `failures` of them."""
    rec = str(rig.rec / "alert")
    stub(rig.root / "cfg" / "dotfiles" / "alert",
         f"open({rec!r}, 'a').write(sys.argv[1] + '\\n')\n"
         f"sys.exit(1 if len(open({rec!r}).read().splitlines()) <= {failures} else 0)\n")


@linux_only
def test_an_alert_hook_that_fails_is_called_again_after_the_run(rig):
    land_rig(rig)
    failing_alert(rig, 1)
    rig.nightly(NX_STUB_RC="1", **RUN_ID_1)
    [line] = last_lines(rig)
    ended(rig, "exit-code", "1")
    first, again = alerts(rig)
    assert "the suites failed uncached" in again and "not confirmed sent" in again
    assert last_lines(rig) == [line]
    ended(rig, "exit-code", "1")
    assert len(alerts(rig)) == 2, "delivered now"


@linux_only
def test_a_nightly_alert_that_reached_no_phone_is_said_in_its_line_and_not_sent_again(rig):
    land_rig(rig)
    ending_alert(rig, "sys.exit(3)")
    out = rig.nightly(NX_STUB_RC="1", **RUN_ID_1)
    assert out.returncode == 1
    [line] = last_lines(rig)
    assert " FAIL " in line and line.count("no phone alert went out") == 1, line
    ended(rig, "exit-code", "1")
    assert len(alerts(rig)) == 1 and last_lines(rig) == [line], "told once"


def test_after_a_run_was_ended_an_alert_that_reached_no_phone_is_said_in_the_line(rig):
    ending_alert(rig, "sys.exit(3)")
    for _ in range(2):
        ended(rig, "timeout", "TERM")
        [line] = last_lines(rig)
        assert "stopped at the time limit" in line and line.count("no phone alert went out") == 1, line
        assert len(alerts(rig)) == 1, "told once"


def runner_module(rig: Rig):
    spec = importlib.util.spec_from_file_location("apply_suites", rig.src / "tests" / "apply-suites.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


@pytest.mark.parametrize("body, status", [
    ("sys.exit(0)\n", 0), ("sys.exit(1)\n", 1), ("sys.exit(3)\n", 3), ("time.sleep(30)\n", None)])
def test_the_hook_s_own_exit_is_told_and_one_that_is_late_has_none(rig, monkeypatch, body, status):
    module = runner_module(rig)
    stub(rig.root / "cfg" / "dotfiles" / "alert", body)
    monkeypatch.setenv("XDG_CONFIG_HOME", str(rig.root / "cfg"))
    monkeypatch.setattr(module, "ALERT_WAIT", 1)
    assert module.alert_status("x") == status


@linux_only
@pytest.mark.parametrize("result, status, count", [("exit-code", "1", 1), ("timeout", "TERM", 2)])
def test_an_older_audit_that_writes_no_mark_is_not_alerted_twice(rig, result, status, count):
    # The clone's `audit` can be older than the installed copy: here its copy writes no mark.
    land_rig(rig)
    rig.alert_stub()
    script = rig.src / "tests" / "apply-suites.py"
    new = script.read_text()
    head = "def mark_run(state: str) -> None:\n"
    assert head in new
    rig.git("checkout", "-q", "main")
    commit_change(rig, "tests/apply-suites.py", new.replace(head, head + "    return\n"))
    rig.git("checkout", "-q", "work")
    script.write_text(new)   # the installed copy, which marks `started`
    out = rig.nightly(NX_STUB_RC="1", **RUN_ID_1)
    assert out.returncode == 1, out.stdout + out.stderr
    assert (rig.root / "state" / "dotfiles" / "nightly-audit.mark").read_text() == "run-1 started\n", \
        "the control: the old audit wrote no mark"
    [line] = last_lines(rig)
    assert " FAIL the suites failed uncached" in line
    ended(rig, result, status)
    assert len(alerts(rig)) == count and last_lines(rig) == [line]


@linux_only
@pytest.mark.parametrize("rc, audit_rc, said", [
    ("0", 0, "pass {}"), ("0", 1, "pass {}"), ("1", 0, r"FAIL {} \(nx exit 1\)")])
def test_the_suites_half_writes_a_result_of_its_own(rig, rc, audit_rc, said):
    land_rig(rig, audit_rc=audit_rc)
    rig.alert_stub()
    rig.nightly(NX_STUB_RC=rc)
    assert re.fullmatch(rf"\S+Z {said.format(re.escape(named_commit(rig)))}\n", suites_result(rig).read_text())


@needs_chezmoi
def test_the_unit_bounds_a_run_and_reports_every_end(rig):
    unit = render(rig, UNIT).splitlines()
    assert "TimeoutStartSec=4h 30min" in unit
    assert [ln for ln in unit if ln.startswith("ExecStopPost=")] == \
        [f"ExecStopPost=/usr/bin/python3 %h/{INSTALLED} nightly-ended"]
    assert not [ln for ln in unit if ln.startswith("OnFailure=")]
    # The alert's wait fits inside what systemd allows ExecStopPost=.
    [allowed] = [int(ln.split("=")[1].removesuffix("min")) * 60 for ln in unit
                 if ln.startswith("TimeoutStopSec=")]
    script = (SRC / "tests" / "apply-suites.py").read_text()
    assert int(re.search(r"^ALERT_WAIT = (\d+)", script, re.M).group(1)) < allowed


@needs_chezmoi
def test_a_change_to_the_rendered_unit_reruns_the_reload(rig):
    script = source_path("run_onchange_after_start-user-timers.sh.tmpl")

    def hash_line(data: str) -> str:
        [line] = [ln for ln in render(rig, script, data).splitlines() if ln.startswith("#   nightly audit:")]
        return line

    if not sys.platform.startswith("linux"):
        pytest.skip("the script renders on Linux only")
    assert hash_line("") != hash_line("    miseActive = true\n")


@pytest.mark.skipif(not sys.platform.startswith("linux"), reason="the audit runs on Linux only")
def test_nightly_waits_for_the_busy_hook_to_answer_idle_before_it_runs(rig):
    land_rig(rig)
    alert = rig.alert_stub()
    calls = busy_hook(rig, "if n < 2:\n    print('russ/run-1 deploy')\n    sys.exit(0)\nsys.exit(1)\n")
    out = rig.nightly(**FAST_BUSY)
    assert out.returncode == 0, out.stdout + out.stderr
    assert calls.read_text().splitlines()[:3] == ["before"] * 3, "busy, busy, then idle: then the run"
    assert len(run_many_calls(rig)) == 1
    assert "russ/run-1 deploy" in out.stderr and "waiting up to 60m" in out.stderr, out.stderr
    last = nightly_last(rig)
    assert " pass " in last and "waited" in last and "ran beside" not in last, last
    assert not alert.exists()


@pytest.mark.skipif(not sys.platform.startswith("linux"), reason="the audit runs on Linux only")
def test_nightly_runs_anyway_at_the_bound_and_records_what_it_ran_beside(rig):
    land_rig(rig)
    busy_hook(rig, "print('russ/run-1 deploy')\nsys.exit(0)\n")
    out = rig.nightly(DOTFILES_NIGHTLY_BUSY_WAIT="0.3",
                      **FAST_BUSY)
    assert out.returncode == 0, out.stdout + out.stderr
    assert len(run_many_calls(rig)) == 1, "a machine that stays busy delays the night, never skips it"
    assert "still busy" in out.stderr, out.stderr
    last = nightly_last(rig)
    assert " pass " in last and "ran beside: russ/run-1 deploy" in last, last


@pytest.mark.skipif(not sys.platform.startswith("linux"), reason="the audit runs on Linux only")
def test_nightly_names_work_that_started_during_its_run_in_the_alert_and_the_status(rig):
    land_rig(rig)
    alert = rig.alert_stub()
    # Idle until the uncached run starts; then busy, and on the second busy answer the held
    # stand-in Nx is released, so the run cannot end before the watch has seen the work.
    busy_hook(rig, f"""
if not nx_ran:
    sys.exit(1)
if during >= 1:
    open({str(rig.root / "release")!r}, "w").write("x")
print("finmodel/run-2 ci")
sys.exit(0)
""")
    out = rig.nightly(NX_STUB_HOLD="1", NX_STUB_RC="1",
                      **FAST_BUSY)
    assert out.returncode == 1
    assert "ran beside: finmodel/run-2 ci" in alert.read_text()
    last = nightly_last(rig)
    assert " FAIL " in last and "ran beside: finmodel/run-2 ci" in last, last
    assert "waited" not in last, "it started at once"


@pytest.mark.skipif(not sys.platform.startswith("linux"), reason="the audit runs on Linux only")
@pytest.mark.parametrize("answer", ["sys.exit(2)", "sys.exit(0)", "time.sleep(5)"])
def test_nightly_runs_at_once_when_the_busy_hook_cannot_tell_and_says_so(rig, answer):
    land_rig(rig)
    busy_hook(rig, answer + "\n")
    out = rig.nightly(DOTFILES_NIGHTLY_BUSY_TIMEOUT="1",
                      **FAST_BUSY)
    assert out.returncode == 0, out.stdout + out.stderr
    assert len(run_many_calls(rig)) == 1
    assert "could not tell" in out.stderr, out.stderr
    assert "the busy check could not tell" in nightly_last(rig)


@pytest.mark.skipif(not sys.platform.startswith("linux"), reason="the audit runs on Linux only")
def test_nightly_without_a_busy_hook_runs_at_once_and_notes_nothing(rig):
    land_rig(rig)
    hook = rig.root / "cfg" / "dotfiles" / "nightly-busy"
    hook.write_text("#!/bin/sh\necho busy\n")   # not executable: no hook
    out = rig.nightly(**FAST_BUSY)
    assert out.returncode == 0, out.stdout + out.stderr
    last = nightly_last(rig)
    assert " pass " in last and "waited" not in last and "beside" not in last, last


# --- the audit on macOS: the same suites, without the input audit --------------------------------

def run_on(rig: Rig, platform: str, *args: str, **extra: str) -> subprocess.CompletedProcess:
    """apply-suites.py as it runs where sys.platform is `platform`: the modules whose import reads
    the platform are imported first, so only the script's own test of it sees the other value.
    This runs the macOS half on any machine, where a skip on the platform would leave it unrun."""
    code = ("import os, runpy, shutil, subprocess, sys, tempfile; sys.platform = %r; "
            "sys.argv = sys.argv[1:]; runpy.run_path(sys.argv[0], run_name='__main__')" % platform)
    return subprocess.run([sys.executable, "-c", code, str(rig.src / "tests" / "apply-suites.py"),
                           *args], env=rig.env(**extra), capture_output=True, text=True,
                          stdin=subprocess.DEVNULL, timeout=60)


def test_audit_on_macos_runs_every_suite_uncached_and_says_the_input_audit_is_linux_only(rig):
    land_rig(rig)
    rig.add_fleet_slot()
    (rig.bin / "inotifywait").unlink()   # a Mac has none, and needs none
    alert = rig.alert_stub()
    out = run_on(rig, "darwin", "audit", RUN_MUTANTS="0")
    assert out.returncode == 0, out.stdout + out.stderr
    [uncached] = run_many_calls(rig)
    assert uncached["argv"] == ["run-many", "-t", "test", "--skip-nx-cache", "--outputStyle=static"]
    assert uncached["env"]["RUN_MUTANTS"] == "1"
    assert audit_calls(rig) == [], "verify-task-io traces with inotify: it does not run on a Mac"
    assert "verify-task-io skipped: it traces with inotify, Linux only" in out.stderr
    last = (rig.root / "state" / "dotfiles" / "nightly-audit.last").read_text()
    assert " pass " in last and "verify-task-io skipped (Linux only)" in last, last
    assert not alert.exists()
    assert rig.slot_calls() == [], "the nightly's runs claim nothing"


def test_audit_on_macos_alerts_a_failing_suite_naming_the_log_file(rig):
    land_rig(rig)
    (rig.bin / "inotifywait").unlink()
    alert = rig.alert_stub()
    out = run_on(rig, "darwin", "audit", NX_STUB_RC="1")
    assert out.returncode == 1
    text = alert.read_text()
    assert "dotfiles nightly audit: the suites failed uncached with the mutant tests (nx exit 1)" in text
    assert "~/Library/Logs/dotfiles-nightly-audit.log" in text and "journalctl" not in text, text
    assert " FAIL " in (rig.root / "state" / "dotfiles" / "nightly-audit.last").read_text()


def test_audit_on_macos_holds_the_slow_declaration_too(rig):
    land_rig(rig)
    (rig.bin / "inotifywait").unlink()
    alert = rig.alert_stub()
    nightly_profile(rig, slow=200, quick=61)
    out = run_on(rig, "darwin", "audit")
    assert out.returncode == 1, out.stdout + out.stderr
    assert "suite-quick took 61s uncached, over 60s" in rig.wait_text(alert)


# --- uv offline, and the line a cache miss gets ---------------------------------------------------

# What uv 0.13 prints for a package missing from its cache with the network disabled.
UV_MISS = """error: No solution found when resolving script dependencies
  cause: Because pytest was not found in the cache and you require pytest==8.4.2, we can conclude that your requirements are unsatisfiable.

hint: Packages were unavailable because the network was disabled. When the network is disabled, registry packages may only be read from the cache.
"""


def nx_fail_with(project: str, suite: str, body: str) -> str:
    """Nx's static output for one failing suite whose own output is `body`."""
    return f"""
> nx run {project}:test

> GIT_CONFIG_GLOBAL="$PWD/tests/git-isolated.gitconfig" exec {suite} < /dev/null

{body}
 NX   Ran target test for 1 project (1s)

   ✖  1/1 targets failed, including the following:

      - {project}:test
"""


def seed_hints(text: str) -> list:
    return [ln for ln in text.splitlines() if "seed-uv-cache.py" in ln and "apply-suites:" not in ln]


@pytest.mark.parametrize("mode", ["pre", "check", "land"])
def test_every_run_gives_nx_offline_uv_unless_the_caller_chose(rig, mode):
    if mode == "land":
        if not sys.platform.startswith("linux"):
            pytest.skip("land runs on Linux only")
        land_rig(rig)
    for value, want in ((None, "1"), ("0", "0"), ("false", "false")):
        (rig.rec / "nx.calls").unlink(missing_ok=True)
        out = rig.run(mode, UV_OFFLINE=value)
        assert out.returncode == 0, out.stdout + out.stderr
        assert rig.nx_calls()[0]["env"]["UV_OFFLINE"] == want, (mode, value)


@pytest.mark.skipif(not sys.platform.startswith("linux"), reason="the audit runs on Linux only")
def test_nightly_s_runs_are_uv_offline_too(rig):
    land_rig(rig)
    assert rig.nightly().returncode == 0
    [uncached] = run_many_calls(rig)
    assert uncached["env"]["UV_OFFLINE"] == "1"
    [audit] = audit_calls(rig)
    assert audit["env"]["UV_OFFLINE"] == "1"


@pytest.mark.parametrize("mode", ["pre", "check", "land", "post"])
def test_a_uv_suite_failing_on_a_cache_miss_names_the_seed_command_once(rig, mode):
    if mode == "land":
        if not sys.platform.startswith("linux"):
            pytest.skip("land runs on Linux only")
        land_rig(rig)
    rig.nx_out.write_text(nx_fail_with("suite-uv", "uv run --script tests/test-uv.py", UV_MISS))
    out = rig.run(*(["post", "--run"] if mode == "post" else [mode]), NX_STUB_RC="1")
    assert out.returncode == 1
    text = out.stdout + out.stderr
    if mode == "post":
        text = Path(rig.status.read_text().split()[3]).read_text()
    hints = seed_hints(text)
    assert len(hints) == 1, text
    assert "test-uv.py" in hints[0] and "python3 tests/seed-uv-cache.py" in hints[0]
    if mode in ("check", "land", "post"):
        assert "was not found in the cache" in text, "the underlying error is not hidden"


@pytest.mark.parametrize("project,suite,body", [
    ("suite-uv", "uv run --script tests/test-uv.py", "AssertionError: 1 != 2\n"),
    ("suite-broken", "sh tests/test-broken.sh", UV_MISS),
])
def test_no_seed_line_for_another_failure_or_a_suite_that_is_not_uv(rig, project, suite, body):
    rig.nx_out.write_text(nx_fail_with(project, suite, body))
    out = rig.run("check", NX_STUB_RC="1")
    assert out.returncode == 1
    assert seed_hints(out.stdout + out.stderr) == [], out.stderr


def test_a_pass_prints_no_seed_line(rig):
    out = rig.run("check")
    assert out.returncode == 0 and seed_hints(out.stdout + out.stderr) == []


# --- the hooks -------------------------------------------------------------------------------------

def wrapper(rig: Rig, name: str, path: str, *args: str) -> subprocess.CompletedProcess:
    return subprocess.run(["/bin/sh", str(rig.src / "tests" / name), *args],
                          env=rig.env(PATH=path), capture_output=True, text=True,
                          stdin=subprocess.DEVNULL, timeout=60)


def test_the_pre_hook_runs_apply_suites_pre(rig):
    out = wrapper(rig, "pre-apply.sh", str(rig.bin))
    assert out.returncode == 0, out.stderr
    assert rig.nx_calls()[0]["argv"][:3] == ["run-many", "-t", "test"]


def test_the_post_hook_passes_run_through(rig):
    out = wrapper(rig, "post-apply.sh", str(rig.bin), "--run")
    assert out.returncode == 0, out.stderr
    assert "--skip-nx-cache" in rig.nx_calls()[0]["argv"]
    assert rig.status.exists(), "--run ran in the foreground"


@pytest.mark.parametrize("name", ["pre-apply.sh", "post-apply.sh"])
def test_a_hook_without_python3_skips_loudly(rig, name):
    nopy = rig.root / "nopy"
    nopy.mkdir()
    os.symlink(shutil.which("dirname"), nopy / "dirname")
    out = wrapper(rig, name, str(nopy))
    assert out.returncode == 0
    assert "SKIPPED, not installed: python3" in out.stderr


@pytest.mark.skipif(shutil.which("chezmoi") is None, reason="chezmoi is not installed")
def test_the_chezmoi_config_names_both_hooks(tmp_path):
    old = tmp_path / "old.toml"
    old.write_text('[data]\n    domain = "personal"\n    overlayRepo = ""\n    dpi = "120"\n')
    with open(SRC / source_path(".chezmoi.toml.tmpl")) as tmpl:
        cfg = subprocess.run(["chezmoi", "--config", str(old), "--source", str(chezmoi_source(SRC, __file__)),
                              "--persistent-state", str(tmp_path / "s.db"), "execute-template",
                              "--init", "--no-tty"], stdin=tmpl, capture_output=True, text=True,
                             check=True).stdout
    for hook in ("pre", "post"):
        block = cfg.split(f"[hooks.apply.{hook}]\n")[1].split("\n\n")[0]
        assert '    command = "sh"' in block.splitlines(), cfg
        assert f'    args = ["{chezmoi_source(SRC, __file__)}/tests/{hook}-apply.sh"]' in block.splitlines(), cfg


def uv_calls(rig):
    f = rig.rec / "uv.calls"
    return f.read_text().splitlines() if f.exists() else []


def test_pre_seeds_uv_s_cache_before_the_suites_and_runs_them_offline(rig):
    assert rig.run("pre").returncode == 0
    assert uv_calls(rig) == [f"sync --offline --script {rig.src}/tests/test-uv.py"]  # the stub's cache holds it
    [call] = rig.nx_calls()
    assert call["seeded"] is True
    assert call["env"]["UV_OFFLINE"] == "1"


def test_pre_keeps_a_uv_offline_the_caller_set(rig):
    assert rig.run("pre", UV_OFFLINE="0").returncode == 0
    assert rig.nx_calls()[0]["env"]["UV_OFFLINE"] == "0"


def test_a_failed_seed_does_not_abort_the_apply(rig):
    r = rig.run("pre", UV_STUB_RC="1")
    assert r.returncode == 0, r.stderr
    assert len(rig.nx_calls()) == 1


def test_the_post_run_seeds_uv_s_cache_before_its_suites(rig):
    assert rig.run("post", "--run").returncode == 0
    assert uv_calls(rig) == [f"sync --offline --script {rig.src}/tests/test-uv.py"]  # the stub's cache holds it
    [call] = rig.nx_calls()
    assert call["seeded"] is True and call["env"]["UV_OFFLINE"] == "1"



# --- time budgets (D2): what an apply's ledger lines carry for apply-status ------------------------

def statused(*pairs):
    """A profile of tasks with Nx's per-task status: (project, seconds, status)."""
    return [{"name": f"{p}:test", "ph": "X", "ts": 0, "dur": int(s * 1_000_000), "pid": 1, "tid": 0,
             "args": {"status": st}} for p, s, st in pairs]


MIXED = statused(("suite-a", 3, "success"), ("suite-b", 1, "local-cache-kept-existing"),
                 ("suite-c", 1, "local-cache"), ("suite-d", 1, "remote-cache"),
                 ("suite-e", 40, "success"))


def test_deployed_carries_how_many_pre_suites_ran_and_replayed(rig):
    rig.nx_profile.write_text(json.dumps(MIXED))
    assert rig.run("pre").returncode == 0
    rig.run("post", DOTFILES_SKIP_POST_APPLY="1")
    [deployed] = [r for r in rig.ledger() if r[1] == "deployed"]
    assert deployed[3] == "pre: 2 ran, 3 replayed", deployed


def test_a_refusal_carries_the_counts_of_the_run_it_refused(rig):
    rig.nx_out.write_text(NX_FAIL)
    rig.nx_profile.write_text(json.dumps(MIXED))
    assert rig.run("pre", NX_STUB_RC="1").returncode == 1
    [refused] = [r for r in rig.ledger() if r[1] == "refused"]
    assert refused[3].endswith("; pre: 2 ran, 3 replayed"), refused


@pytest.mark.parametrize("why", ["switch", "tool"])
def test_a_skipped_pre_leaves_no_counts_and_never_the_last_runs(rig, why):
    old = rig.src / ".nx" / "profile-pre.json"
    old.parent.mkdir()
    old.write_text(json.dumps(MIXED))
    extra = {"DOTFILES_SKIP_PRE_APPLY": "1"} if why == "switch" else {}
    if why == "tool":
        (rig.bin / "uv").unlink()
    assert rig.run("pre", **extra).returncode == 0
    rig.run("post", DOTFILES_SKIP_POST_APPLY="1")
    [deployed] = [r for r in rig.ledger() if r[1] == "deployed"]
    assert deployed[3] == "" and not old.exists(), deployed


def test_pre_writes_checked_when_the_suites_have_passed_and_not_before(rig):
    assert rig.run("pre").returncode == 0
    assert rig.events() == ["start", "checked"]
    [call] = rig.nx_calls()
    assert "\tchecked\t" not in call["ledger"], "the line was written before the suites ran"


def test_checked_carries_the_counts_so_an_apply_with_no_end_has_its_limit(rig):
    rig.nx_profile.write_text(json.dumps(MIXED))
    assert rig.run("pre").returncode == 0
    [checked] = [r for r in rig.ledger() if r[1] == "checked"]
    assert checked[3] == "pre: 2 ran, 3 replayed", checked


def test_a_refused_pre_writes_no_checked(rig):
    rig.nx_out.write_text(NX_FAIL)
    assert rig.run("pre", NX_STUB_RC="1").returncode == 1
    assert rig.events() == ["start", "refused"]


@pytest.mark.parametrize("rc", ["0", "1"])
def test_post_names_each_suite_over_the_one_suite_budget(rig, rc):
    if rc == "1":
        rig.nx_out.write_text(NX_FAIL)
    rig.nx_profile.write_text(json.dumps(statused(
        ("suite-sleepy", 121, "success"), ("suite-edge", 120, "success"),
        ("suite-slower", 150.4, "success"), ("suite-quick", 5, "success"))))
    rig.run("post", "--run", NX_STUB_RC=rc)
    [row] = [r for r in rig.ledger() if r[1] in ("post-pass", "post-FAIL")]
    assert "; over 120s: suite-slower 150s, suite-sleepy 121s; slowest: " in row[3], row


def test_post_with_no_suite_over_the_budget_says_none(rig):
    rig.run("post", "--run")
    [row] = [r for r in rig.ledger() if r[1] == "post-pass"]
    assert "; over 120s: none; " in row[3] and row[3].endswith("; " + SLOWEST), row


def test_post_with_no_profile_makes_no_budget_claim(rig):
    rig.nx_profile.unlink()
    rig.run("post", "--run")
    [row] = [r for r in rig.ledger() if r[1] == "post-pass"]
    assert "over 120s" not in row[3], row

if __name__ == "__main__":
    # pytest-xdist runs the tests on several workers: each rig is a scratch tree of its own under its
    # tmp_path, and the time is in process launches, which overlap. apply-suites.py's share of the
    # CPUs when it runs this suite beside others; alone, up to 8. A `-n` on the command line wins.
    workers = os.environ.get("DOTFILES_SUITE_WORKERS") or str(min(8, os.cpu_count() or 2))
    sys.exit(pytest.main([__file__, "-q", "-p", "no:cacheprovider", "-n", workers, "--maxschedchunk", "1",
                          *sys.argv[1:]]))


# --- postApplySkip: suites a machine's own config leaves out of post-apply -------------------------

def post_with_config(rig, text, posts=("suite-seam-probe", "suite-fleet-repo"), **extra):
    cfg = rig.root / "machine.toml"
    if text is not None:
        cfg.write_text(text)
    rig.slow_list.write_text(json.dumps(list(posts)))
    rig.run("post", "--run", NX_PARALLEL="8", CHEZMOI_CONFIG_FILE=str(cfg), **extra)
    [call] = rig.nx_calls()
    return call


def test_post_leaves_out_the_suites_the_machine_config_names(rig):
    # A per-machine config option, set in the machine's generated chezmoi config ([data]
    # postApplySkip), never a test of which machine or domain this is (Jeremy, 2026-12-04).
    call = post_with_config(rig, '[data]\n    domain = "personal"\n    postApplySkip = ["seam-probe"]\n',
                            posts=["suite-seam-probe", "s2", "s3", "s4", "s5"])
    assert "--exclude=suite-seam-probe" in call["argv"]
    # The CPUs are shared among the four suites that run, not the five tagged.
    cpus = os.cpu_count() or 4
    four, five = (str(min(8, max(2, -(-2 * cpus // n)))) for n in (4, 5))
    assert four != five, "this machine's CPU count cannot tell 4 suites from 5"
    assert call["env"]["DOTFILES_SUITE_WORKERS"] == four


@pytest.mark.parametrize("text", [None, '[data]\n    domain = "personal"\n',
                                  '[data]\n    postApplySkip = []\n'])
def test_post_runs_every_post_suite_without_the_option(rig, text):
    call = post_with_config(rig, text)
    assert not [a for a in call["argv"] if a.startswith("--exclude")]


def test_post_run_by_hand_reads_the_default_config(rig):
    cfg = rig.root / "cfg" / "chezmoi" / "chezmoi.toml"
    cfg.parent.mkdir(parents=True)
    cfg.write_text('[data]\n    postApplySkip = ["seam-probe"]\n')
    rig.slow_list.write_text(json.dumps(["suite-seam-probe", "suite-fleet-repo"]))
    rig.run("post", "--run", NX_PARALLEL="8", CHEZMOI_CONFIG_FILE=None)
    [call] = rig.nx_calls()
    assert "--exclude=suite-seam-probe" in call["argv"]


def test_post_says_what_it_left_out_and_names_an_unknown_suite(rig):
    post_with_config(rig, '[data]\n    postApplySkip = ["seam-probe", "no-such-suite"]\n')
    [log] = sorted((rig.root / "state" / "dotfiles").glob("post-apply-*.log"))
    text = log.read_text()
    assert "left out by postApplySkip" in text and "seam-probe" in text
    assert "no-such-suite" in text and "not a post-apply suite" in text


@pytest.mark.skipif(shutil.which("chezmoi") is None, reason="chezmoi not installed")
@pytest.mark.parametrize("old,want", [('    postApplySkip = ["seam-probe"]\n', 'postApplySkip = ["seam-probe"]'),
                                      ("", "postApplySkip = []")])
def test_init_keeps_the_machines_postapplyskip(tmp_path, old, want):
    cfg = tmp_path / "old.toml"
    cfg.write_text('[data]\n    domain = "personal"\n    overlayRepo = ""\n    dpi = "120"\n' + old)
    src = Path(__file__).resolve().parent.parent
    out = subprocess.run(["chezmoi", "--config", str(cfg), "--source", str(chezmoi_source(src, __file__)),
                          "--persistent-state", str(tmp_path / "s.db"), "execute-template", "--init", "--no-tty"],
                         input=(src / source_path(".chezmoi.toml.tmpl")).read_text(), capture_output=True, text=True,
                         timeout=60)
    assert out.returncode == 0, out.stderr
    assert want in out.stdout, out.stdout


def test_post_reads_the_option_without_tomllib(rig):
    # macOS's own python3 is 3.9, which has no tomllib; the generated config's one-line list is read.
    shadow = rig.root / "no-tomllib"
    shadow.mkdir()
    (shadow / "tomllib.py").write_text("raise ImportError('no tomllib under this python')\n")
    call = post_with_config(rig, '[data]\n    domain = "personal"\n    postApplySkip = ["seam-probe"]\n',
                            PYTHONPATH=str(shadow))
    assert "--exclude=suite-seam-probe" in call["argv"]


# --- the claim on the machine's cores (`fleet-slot share`) --------------------------------------------

BUDGET = {"NX_PARALLEL": "2", "DOTFILES_SUITE_WORKERS": "3"}


def claimed(cores: int) -> str:
    return str(min(os.cpu_count() or 4, cores))


def assert_one_claim(rig: Rig, job: str, cores: int) -> None:
    """One claim of `cores` named `job`, taken before Nx ran and released after it."""
    [call] = rig.slot_calls()
    assert call["argv"] == ["share", "--hold", "--cores", claimed(cores), "--job", job]
    assert call["nx_ran"] is False, "claimed before Nx ran"
    assert rig.slot_releases() == [{"nx_ran": True}], "held until Nx had run, then released"
    assert run_many_calls(rig)[0]["env"].get("FLEET_SLOT_SHARE") == "ticket-1"


@pytest.mark.parametrize("args,job,cores", [
    (("check",), "dotfiles suites: check, fast tier", 6),
    (("check", "--all"), "dotfiles suites: check --all", 6),
    (("run", "good"), "dotfiles suites: run suite-good", 3),
    (("run", "good", "broken", "slow"), "dotfiles suites: run suite-good,suite-broken,suite-slow", 6),
])
def test_a_run_holds_a_claim_named_for_its_kind_around_nx(rig, args, job, cores):
    (rig.src / "tests" / "test-slow.sh").write_text("#!/bin/sh\nexit 0\n")   # `run` takes suites that exist
    rig.add_fleet_slot()
    out = rig.run(*args, **BUDGET)
    assert out.returncode == 0, out.stderr
    assert_one_claim(rig, job, cores)


def test_the_commit_hook_s_run_claims_for_the_suites_its_files_map_to(rig):
    rig.add_fleet_slot()
    rig.stage("tests/test-good.sh", "#!/bin/sh\nexit 0 # a\n")
    out = rig.run("check", NODE_STUB_MAP_OUT="suite-good\n", **BUDGET)
    assert out.returncode == 0, out.stderr
    assert_one_claim(rig, "dotfiles suites: check, the commit's suites", 3)


def test_land_holds_a_claim(rig):
    land_rig(rig)
    rig.add_fleet_slot()
    out = rig.run("land", **BUDGET)
    assert out.returncode == 0, out.stdout + out.stderr
    assert_one_claim(rig, "dotfiles suites: land", 6)


def test_a_failing_run_releases_its_claim_and_keeps_its_exit_status(rig):
    rig.add_fleet_slot()
    out = rig.run("run", "good", NX_STUB_RC="7")
    assert out.returncode == 7, out.stderr
    assert rig.slot_releases() == [{"nx_ran": True}]


NO_CLAIM = "no claim on the machine's cores"


def comparable(text: str) -> str:
    """A run's output without what differs between any two runs, and without the line that says it
    holds no claim."""
    kept = "".join(ln for ln in text.splitlines(True) if NO_CLAIM not in ln)
    return re.sub(r"dotfiles-suites\.\S+", "dotfiles-suites.X", kept)


@pytest.mark.parametrize("how", ["old", "broken", "refused", "protocol", "silent", "unrunnable"])
@pytest.mark.parametrize("args,rc", [(("check",), "0"), (("run", "good"), "7"), (("check",), "1")])
def test_a_claim_that_cannot_be_had_changes_nothing(rig, how, args, rc):
    if how in ("silent", "unrunnable") and rc != "0":
        pytest.skip("once is enough for the slow and the fileless case")
    without = rig.run(*args, NX_STUB_RC=rc)
    rig.add_fleet_slot()
    if how == "unrunnable":
        (rig.bin / "fleet-slot").write_text("#!/nonexistent/interpreter\n")
    out = rig.run(*args, NX_STUB_RC=rc, SLOT_STUB=how)
    assert out.returncode == without.returncode, out.stderr
    assert comparable(out.stderr) == comparable(without.stderr)
    assert out.stderr.count(NO_CLAIM) == without.stderr.count(NO_CLAIM) == 1, out.stderr
    assert out.stdout == without.stdout
    before, after = run_many_calls(rig)
    assert after["argv"] == before["argv"]
    assert "FLEET_SLOT_SHARE" not in after["env"]


def test_a_claim_not_admitted_in_time_is_given_up_before_nx_runs(rig):
    rig.add_fleet_slot()
    out = rig.run("check", SLOT_STUB="waiting")
    assert out.returncode == 0, out.stderr
    assert rig.slot_releases() == [{"nx_ran": False}], "abandoned before the run, not after it"
    assert "FLEET_SLOT_SHARE" not in run_many_calls(rig)[0]["env"]


def test_a_holder_that_never_releases_does_not_hold_up_the_run(rig):
    rig.add_fleet_slot()
    out = rig.run("check", SLOT_STUB="stuck")
    assert out.returncode == 0, out.stderr


def test_a_run_without_fleet_slot_claims_nothing(rig):
    out = rig.run("check")
    assert out.returncode == 0, out.stderr
    assert "FLEET_SLOT_SHARE" not in run_many_calls(rig)[0]["env"]
    assert out.stderr.count(NO_CLAIM) == 1 and "not on PATH" in out.stderr, out.stderr


@pytest.mark.parametrize("sig", [signal.SIGINT, signal.SIGTERM, signal.SIGKILL])
def test_a_signal_ends_a_claimed_run_as_it_ends_an_unclaimed_one_and_releases(rig, sig):
    def interrupted() -> int:
        calls = len(rig.nx_calls())
        proc = subprocess.Popen([sys.executable, str(rig.src / "tests" / "apply-suites.py"), "check"],
                                env=rig.env(NX_STUB_HOLD="1"), stdin=subprocess.DEVNULL,
                                stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                                start_new_session=True)
        end = time.monotonic() + 20
        while len(rig.nx_calls()) == calls and time.monotonic() < end:
            time.sleep(0.05)
        assert len(rig.nx_calls()) == calls + 1
        # SIGINT as a terminal sends it, to the whole group; the others to the run alone.
        if sig == signal.SIGINT:
            os.killpg(proc.pid, sig)
        else:
            proc.send_signal(sig)
        rc = proc.wait(timeout=30)
        (rig.root / "release").touch()   # an Nx the signal left running ends here
        return rc

    without = interrupted()
    (rig.root / "release").unlink()
    rig.add_fleet_slot()
    if sig == signal.SIGINT:
        # The real holder ignores SIGINT and ends on its closed input; so does the stand-in here.
        body = (rig.bin / "fleet-slot").read_text().replace(
            "rec = ", "import signal\nsignal.signal(signal.SIGINT, signal.SIG_IGN)\nrec = ", 1)
        (rig.bin / "fleet-slot").write_text(body)
    assert interrupted() == without
    assert rig.wait_for(rig.rec / "slot.released"), "the claim was not released"


def test_a_run_inside_another_claim_uses_its_parent_s(rig):
    rig.add_fleet_slot()
    out = rig.run("check", FLEET_SLOT_SHARE="parent-ticket")
    assert out.returncode == 0, out.stderr
    assert rig.slot_calls() == []
    assert run_many_calls(rig)[0]["env"]["FLEET_SLOT_SHARE"] == "parent-ticket"


@pytest.mark.parametrize("args", [("pre",), ("post", "--run")])
def test_an_apply_claims_nothing(rig, args):
    rig.add_fleet_slot()
    out = rig.run(*args)
    assert out.returncode == 0, out.stderr
    assert run_many_calls(rig), "the run happened"
    assert rig.slot_calls() == []


# --- an enforcing queue: the real `fleet-slot`, its state and configuration in the fixture -----------

REAL_SLOT = SRC / source_path("private_dot_local") / "bin" / "executable_fleet-slot"


class Queue:
    """The real tool behind a shim on the rig's PATH. The shim records what it was asked, then gives a
    claim a limit of SHIM_LIMIT seconds; the runner itself passes none."""

    def __init__(self, rig: Rig, mode: str = "enforce"):
        self.rig = rig
        self.state = rig.root / "slot"
        config = rig.root / "slot.config"
        config.write_text(f"share-mode = {mode}\n")
        self.env = {"FLEET_SLOT_STATE": str(self.state), "FLEET_CANONICALS_CONFIG": str(config),
                    "FLEET_SLOT_AS": "suite-run", "FLEET_SLOT_CPUS": "8"}
        stub(rig.bin / "fleet-slot", f"""
with open({str(rig.rec / "slot.argv")!r}, "a") as f:
    f.write(json.dumps(sys.argv[1:]) + "\\n")
args = sys.argv[1:]
if args[:2] == ["share", "--hold"] and "--print-timeout" not in args:
    args += ["--timeout", os.environ.get("SHIM_LIMIT", "2"), "--interval", "0.1"]
os.execv(sys.executable, [sys.executable, {str(REAL_SLOT)!r}] + args)
""")
        self.other = None

    def fill(self) -> None:
        """Another session's claim on every core."""
        self.other = subprocess.Popen(
            [sys.executable, str(REAL_SLOT), "share", "--hold", "--cores", "999", "--job", "other suites",
             "--as", "other-session"], env=self.rig.env(**self.env), stdin=subprocess.PIPE,
            stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, text=True)
        assert self.other.stdout.readline().startswith("admitted v1 ")

    def close(self) -> None:
        if self.other:
            self.other.communicate(timeout=30)

    def claims(self) -> list:
        jobs = []
        for p in sorted((self.state / "shares").glob("*.json")):
            with contextlib.suppress(OSError, ValueError):   # one being written, or just released
                jobs.append(json.loads(p.read_text())["job"])
        return jobs

    def asked(self) -> list:
        f = self.rig.rec / "slot.argv"
        return [json.loads(line) for line in f.read_text().splitlines()] if f.exists() else []


@pytest.fixture
def queue(rig):
    q = Queue(rig)
    yield q
    q.close()


@pytest.mark.parametrize("args,tag", [(("check",), "suites"), (("run", "good"), "suites"),
                                      (("land",), "land")])
def test_an_enforced_queue_that_gives_up_runs_no_suite(rig, queue, args, tag):
    if args == ("land",):
        land_rig(rig)
    queue.fill()
    out = rig.run(*args, **queue.env)
    assert out.returncode != 0, out.stderr
    assert run_many_calls(rig) == [], "no suite ran"
    said = out.stderr.splitlines()
    [waiting] = [ln for ln in said if "waiting for the cores" in ln]
    assert waiting.startswith(f"dotfiles {tag}: ") and "other-session" in waiting, out.stderr
    [gave_up] = [ln for ln in said if "gave up after" in ln]
    assert "other-session other suites" in gave_up and "run the same command again" in gave_up
    assert "passed: every suite" not in out.stderr and "Successfully ran" not in out.stderr
    assert not (rig.root / "state" / "dotfiles" / "apply.log").exists()
    assert queue.claims() == ["other suites"]
    holds = [a for a in queue.asked() if a[:2] == ["share", "--hold"] and "--print-timeout" not in a]
    assert len(holds) == 1 and "--timeout" not in holds[0], "the tool's own limit counts"


def test_the_commit_hook_s_run_is_refused_by_a_queue_that_gives_up(rig, queue):
    rig.stage("tests/test-good.sh", "#!/bin/sh\nexit 0 # a\n")
    queue.fill()
    out = rig.run("check", NODE_STUB_MAP_OUT="suite-good\n", **queue.env)
    assert out.returncode != 0 and run_many_calls(rig) == [], out.stderr


def test_inside_a_claim_an_enforced_run_neither_claims_nor_waits(rig, queue):
    queue.fill()
    out = rig.run("check", FLEET_SLOT_SHARE="parent-ticket", **queue.env)
    assert out.returncode == 0, out.stderr
    assert queue.asked() == [] and "waiting" not in out.stderr


def test_a_recording_tool_admits_a_run_beside_a_full_machine(rig):
    q = Queue(rig, "record")
    q.fill()
    try:
        out = rig.run("check", **q.env)
    finally:
        q.close()
    assert out.returncode == 0, out.stderr
    assert "waiting" not in out.stderr and NO_CLAIM not in out.stderr, out.stderr
    assert run_many_calls(rig)[0]["env"]["FLEET_SLOT_SHARE"]


@pytest.mark.parametrize("sig", [signal.SIGINT, signal.SIGTERM, signal.SIGKILL])
def test_a_run_ended_while_it_waits_leaves_nothing_in_the_queue(rig, queue, sig):
    queue.fill()
    proc = subprocess.Popen([sys.executable, str(rig.src / "tests" / "apply-suites.py"), "check"],
                            env=rig.env(SHIM_LIMIT="60", **queue.env), stdin=subprocess.DEVNULL,
                            stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, start_new_session=True)
    end = time.monotonic() + 20
    while len(queue.claims()) < 2 and time.monotonic() < end:
        time.sleep(0.05)
    assert len(queue.claims()) == 2, "the run never queued"
    if sig == signal.SIGINT:
        os.killpg(proc.pid, sig)
    else:
        proc.send_signal(sig)
    proc.wait(timeout=30)
    while len(queue.claims()) > 1 and time.monotonic() < end:
        time.sleep(0.05)
    assert queue.claims() == ["other suites"]
    assert run_many_calls(rig) == []


# --- `claim COMMAND...`, and the commit hook that runs git-staged-run inside it ---------------------

SHARE_OF_THE_COMMAND = "import os, sys; print(os.environ['FLEET_SLOT_SHARE']); sys.exit(7)"


def test_claim_runs_its_command_inside_the_claim_and_keeps_its_exit_status(rig):
    rig.add_fleet_slot()
    out = rig.run("claim", sys.executable, "-c", SHARE_OF_THE_COMMAND)
    assert out.returncode == 7 and out.stdout == "ticket-1\n", out.stderr
    [call] = rig.slot_calls()
    assert call["argv"][-1] == "dotfiles suites: check, commit hook"
    assert len(rig.slot_releases()) == 1


def test_claim_without_a_claim_still_keeps_its_command_from_taking_one(rig):
    rig.add_fleet_slot()
    out = rig.run("claim", sys.executable, "-c", SHARE_OF_THE_COMMAND, SLOT_STUB="broken")
    assert out.returncode == 7 and out.stdout == "unclaimed\n", out.stderr
    assert out.stderr.count(NO_CLAIM) == 1, out.stderr


def test_claim_runs_nothing_when_an_enforced_queue_gives_up(rig, queue):
    queue.fill()
    ran = rig.root / "ran"
    out = rig.run("claim", sys.executable, "-c", f"open({str(ran)!r}, 'w')", **queue.env)
    assert out.returncode != 0 and not ran.exists(), out.stderr
    assert "run the same command again" in out.stderr


def hooked_repository(rig: Rig) -> dict:
    """The rig's source as a repository with the commit hook install-test-gate writes, `bin/tool`
    staged and edited again on top. Returns the environment a commit there runs in."""
    path = f"{rig.bin}{os.pathsep}/usr/bin{os.pathsep}/bin"
    bin_dir = SRC / source_path("private_dot_local") / "bin"
    shutil.copy(bin_dir / "executable_git-staged-run", rig.bin / "git-staged-run")
    (rig.bin / "git-staged-run").chmod(0o755)
    (rig.src / "nx.json").write_text("{}\n")
    (rig.src / "bin").mkdir(exist_ok=True)
    (rig.src / "bin" / "tool").write_text("committed\n")
    rig.git("add", "-A")
    rig.git("commit", "-qm", "base", "--no-verify")
    subprocess.run(["/bin/sh", str(bin_dir / "executable_install-test-gate"), str(rig.src), "--label", "h",
                    "--skip-var", "SKIP_H"], env=rig.env(PATH=path), check=True, capture_output=True)
    rig.stage("bin/tool", "staged\n")
    (rig.src / "bin" / "tool").write_text("unstaged\n")
    return {"PATH": path, "GIT_AUTHOR_NAME": "t", "GIT_AUTHOR_EMAIL": "t@t", "GIT_COMMITTER_NAME": "t",
            "GIT_COMMITTER_EMAIL": "t@t"}


def commit_there(rig: Rig, env: dict) -> subprocess.Popen:
    return subprocess.Popen(["git", "-C", str(rig.src), "-c", "commit.gpgsign=false", "commit", "-qm", "c"],
                            env=rig.env(**env), stdin=subprocess.DEVNULL, stdout=subprocess.PIPE,
                            stderr=subprocess.STDOUT, text=True, start_new_session=True)


@pytest.mark.parametrize("end", ["refused", "interrupted"])
def test_a_queued_commit_leaves_the_unstaged_edits_on_disk(rig, queue, end):
    env = hooked_repository(rig)
    head = rig.git("rev-parse", "HEAD")
    queue.fill()
    proc = commit_there(rig, dict(env, SHIM_LIMIT="4" if end == "refused" else "60", **queue.env))
    stop = time.monotonic() + 30
    while len(queue.claims()) < 2 and proc.poll() is None and time.monotonic() < stop:
        time.sleep(0.05)
    assert len(queue.claims()) == 2, "the commit never queued"
    assert (rig.src / "bin" / "tool").read_text() == "unstaged\n", "moved aside during the wait"
    if end == "interrupted":
        os.killpg(proc.pid, signal.SIGINT)
    out = proc.communicate(timeout=60)[0]
    assert proc.returncode != 0, out
    if end == "refused":
        assert "run the same command again" in out, out
    assert (rig.src / "bin" / "tool").read_text() == "unstaged\n"
    assert rig.git("rev-parse", "HEAD") == head and run_many_calls(rig) == []
    assert rig.git("for-each-ref", "refs/git-staged-run") == "", "git-staged-run never started"


def test_an_enforced_commit_claims_once_and_commits(rig, queue):
    env = hooked_repository(rig)
    proc = commit_there(rig, dict(env, **queue.env))
    out = proc.communicate(timeout=60)[0]
    assert proc.returncode == 0, out
    assert len(run_many_calls(rig)) == 1
    holds = [a for a in queue.asked() if a[:2] == ["share", "--hold"] and "--print-timeout" not in a]
    assert [a[-1] for a in holds] == ["dotfiles suites: check, commit hook"]
    assert (rig.src / "bin" / "tool").read_text() == "unstaged\n"


def test_the_suites_own_environment_holds_no_claim():
    """Nx runs inside the run's claim, but a suite must not: `fleet-slot share` inside a claim runs
    its command unclaimed, which would change what a suite of `share` sees. Empty reads as unset.
    Neither variable is a cache input."""
    text = (SRC / "tools" / "nx" / "suites.js").read_text()
    suite_env = re.search(r"const SUITE_ENV = \{(.*?)\n\};", text, re.S).group(1)
    for name in ("FLEET_SLOT_SHARE", "FLEET_SLOT_SHARE_TASKS"):
        assert re.search(rf"^\s*{name}: '',$", suite_env, re.M), name
    assert "FLEET_SLOT" not in re.search(r"const ENV_INPUTS = \[.*?\];", text).group(0)
