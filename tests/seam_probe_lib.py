"""What the seam-probe suites share: the tool loaded and started (a plain, precompiled copy), the
case-directory fixture `env`, the fake `claude` with its fixture `fake`, and the few helpers more than one uses.

The seam-probe tests were one suite until it ran over the apply's one-suite budget of 120 s
(`docs/reference/decisions.md`), measured on the workstation 2026-12-05 at 83 to 131 s with the
same cases. They are now two suites, which Nx runs in parallel lanes: `test-seam-probe.py` (the
declarations, verdicts, sessions, the worktree and grant cases) and `test-seam-probe-lifecycle.py`
(bootstrap-timeout, session term, the session-lifecycle cases, completion-hold and attached-stop).
On 2026-12-08 the first was over the budget again on the home Mac's 3 workers (115 s wall against
335 s of summed test time), and its enter-name, enter-path and rm-and-sweep cases became a third,
`test-seam-probe-takeover.py`. This file holds no tests; each suite imports what it uses by name,
so a reader sees where each name comes from. All three suites' lines in `tests/coverage.map` claim it.
"""
import atexit
import importlib.machinery
import importlib.util
import json
import marshal
import os
import re
import shutil
import signal
import subprocess
import sys
import tempfile
import textwrap
import time
from pathlib import Path

import pytest

import small_env
from own_process import command_of, signal_if_ours
from source_dir import source_path  # noqa: E402


HERE = Path(__file__).resolve().parent
TOOL = HERE.parent / source_path("private_dot_local") / "bin" / "executable_seam-probe"
SHIPPED = HERE.parent / source_path("private_dot_local") / "share" / "seam-probe" / "suites"


def _load():
    loader = importlib.machinery.SourceFileLoader("seam_probe", str(TOOL))
    spec = importlib.util.spec_from_loader("seam_probe", loader)
    mod = importlib.util.module_from_spec(spec)
    sys.modules["seam_probe"] = mod
    loader.exec_module(mod)
    return mod


sp = _load()


def _plain_copy():
    """The tool, as a copy whose first line (the shebang) names the Python this suite runs on, not
    the system's. The tool needs only the standard library, so it runs. Only line 1 differs, so behavior and line numbers are the tool's own; the tool
    never reads its own path except to hand it to a case script as $SEAM_PROBE, and a case script
    then starts the copy too. `test_the_real_shebang_runs_the_tool` is the one test that starts the
    tool through its own shebang, so that entry stays covered. Each pytest-xdist worker makes its own.

    The copy runs the tool's code compiled once here, not its source: a script run by path is
    compiled again at every start (Python caches bytecode only for an imported module), and the tool
    is over 2,000 lines, so a start cost about 14 ms of 52 ms, and a builtin-worktrees case makes 75
    starts (measured 2026-12-01). The code is compiled under the tool's own path from the tool's own
    lines, so a traceback names the tool's file and line; it runs in the copy's own `__main__`
    namespace, as the source would, by the interpreter that compiled it. It starts with `-S` (QUICK,
    below)."""
    head, body = TOOL.read_text().split("\n", 1)
    assert head.startswith("#!"), "the tool's first line is its shebang"
    d = Path(tempfile.mkdtemp(prefix="seam-probe-plain-"))
    atexit.register(shutil.rmtree, d, ignore_errors=True)
    code = d / "seam-probe.code"
    code.write_bytes(marshal.dumps(compile("\n" + body, str(TOOL), "exec")))
    exe = d / "seam-probe"
    exe.write_text(f"#!{QUICK}\nimport marshal\nwith open({str(code)!r}, 'rb') as f:\n"
                   "    exec(marshal.load(f))\n")
    exe.chmod(0o755)
    return exe


# The interpreter line of everything this suite starts thousands of times (PLAIN and the fakes),
# which need only the standard library: `-S` skips importing `site`, about a quarter of a bare
# start's CPU (2026-12-05: 19 ms against 26). `test_the_real_shebang_runs_the_tool` still starts
# the tool as a machine does.
QUICK = f"{sys.executable} -S"
PLAIN = _plain_copy()


def python_shebang(script):
    """SCRIPT, a fake written as `#!/usr/bin/env python3`, started by this suite's own Python instead.
    Through env a start is two launches (env, then python3) plus a failed exec for each PATH entry
    ahead of python3's, and the fake claude and the fake clock are started thousands of times a run
    (launch-count, 2026-12-04: 3,648 and 1,492 starts). The text keeps the env line, so a fake read on
    its own still says what it needs; only the copy written to disk names this interpreter."""
    head, body = script.split("\n", 1)
    assert head == "#!/usr/bin/env python3", head
    return f"#!{QUICK}\n{body}"


FAKES_COMPILED = Path(tempfile.mkdtemp(prefix="seam-probe-fakes-"))
atexit.register(shutil.rmtree, FAKES_COMPILED, ignore_errors=True)


def compiled_fake(script, name):
    """python_shebang's launcher, running SCRIPT compiled once per worker, as PLAIN runs the tool: the
    fake claude is over 600 lines, compiled again at each of its 3,500 starts a run (2026-12-05: 8 ms
    of a 70 ms start). The code is compiled under NAME, so a traceback still names the fake."""
    head, body = script.split("\n", 1)
    assert head == "#!/usr/bin/env python3", head
    code = FAKES_COMPILED / f"{name}.code"
    if not code.exists():
        tmp = code.with_suffix(f".{os.getpid()}")
        tmp.write_bytes(marshal.dumps(compile("\n" + body, name, "exec")))
        tmp.replace(code)
    return f"#!{QUICK}\nimport marshal\nwith open({str(code)!r}, 'rb') as f:\n    exec(marshal.load(f))\n"

CASE = """\
[[case]]
id = "{id}"
question = "q"
relies = "r"
bears-on = "b"
regimes = [{regimes}]
script = "{id}.sh"
plants = [{{ id = "p1", expect = "FAIL" }}]
minutes = 1
"""


@pytest.fixture
def env(tmp_path, monkeypatch):
    suites, sandbox, state = tmp_path / "suites", tmp_path / "sandbox", tmp_path / "state"
    for d in (suites, sandbox, state):
        d.mkdir()
    # Never the machine's real timing slot: a heavy case skips while another session holds it or a
    # grant is pending, so a suite that read the live slot failed whenever any seat held it
    # (measured 2026-11-21: four bootstrap-timeout tests failed under a held slot and passed with
    # an empty slot state). A test that needs a held slot stubs fleet-slot on PATH instead.
    # Never the machine's own git configuration either: a user's global `hook.<name>.command`
    # entries (config-based hooks, which `core.hooksPath` does not switch off) run their commit
    # gates, a secret scan and spelling and leak checks among them, on every commit a fixture makes,
    # and a case run makes dozens. A case sets its own identity in each fixture repository (the
    # tool's `fixture repo`), so nothing here reads one from the user.
    # It is not quite empty: git's automatic maintenance is off. A commit, fetch or push runs
    # `git maintenance run --auto` as a child of its own, which found nothing to do in a fixture's
    # handful of objects and was still about 380 of the suite's launches (launch-count, 2026-12-04).
    empty_git = tmp_path / "empty-gitconfig"
    empty_git.write_text("[maintenance]\n\tauto = false\n[gc]\n\tauto = 0\n")
    # The small environment every suite runs in, built again for the tool and its cases: a run by hand
    # of one of these files has the whole environment of whoever runs it.
    home = tmp_path / "home"
    home.mkdir()
    e = small_env.build(os.environ, home)
    e.update(SEAM_PROBE_SUITES=str(suites), SEAM_PROBE_SANDBOX=str(sandbox),
             SEAM_PROBE_STATE=str(state),
             FLEET_SLOT_STATE=str(tmp_path / "fleet-slot"),
             GIT_CONFIG_GLOBAL=str(empty_git), GIT_CONFIG_NOSYSTEM="1",
             # Never the machine's own managed settings: the preflight reads them, and a test must
             # not pass or fail by what the host's /etc/claude-code holds. A directory that is not
             # there has none; a test that needs some writes them under it.
             SEAM_PROBE_MANAGED_SETTINGS_DIR=str(tmp_path / "managed"))
    return {"suites": suites, "sandbox": sandbox, "state": state, "env": e, "tmp": tmp_path}


def make_suite(env, cases, name="s", extra=""):
    """cases: {id: (bash body, regimes string)}"""
    d = env["suites"] / name
    d.mkdir()
    toml = f'suite = "{name}"\n{extra}\n'
    for cid, (body, regimes) in cases.items():
        toml += CASE.format(id=cid, regimes=regimes)
        # The repositories its body builds by name: `fixture repo` makes no other.
        built = sorted(set(re.findall(r"fixture repo ([a-z0-9-]+)", body)))
        if built:
            toml += f"fixtures = {json.dumps(built)}\n"
        (d / f"{cid}.sh").write_text("set -u\nsp=$SEAM_PROBE\n" + textwrap.dedent(body))
    (d / "suite.toml").write_text(toml)
    return d


def tool(env, *args, extra_env=None, cwd=None, timeout=300):
    e = dict(env["env"], **(extra_env or {}))
    return subprocess.run([str(PLAIN), *args], capture_output=True, text=True, env=e, cwd=cwd, timeout=timeout)


# The fake records every call (argv, directory, stdin, the project settings file it found) and keeps
# an agents listing in a state directory. As a `--bg` session it creates the --worktree (where a
# worktrunk worktree-path in its environment or --settings puts it, as the plugin would, and the
# setup marker unless --settings disables the plugin), runs each numbered command of its prompt
# from there, and fakes the sandbox's refusal for a `git -C` outside its directory and its
# --add-dir grants. As `-p` it replies with every codeword in the CLAUDE.md and CLAUDE.local.md
# files from its directory up.

FAKE_CLAUDE = r"""#!/usr/bin/env python3
import json, os, re, sys, time
from pathlib import Path
class Later:
    # A module imported at its first use. Most of the fake's starts are an `agents --json` read that
    # needs none of these, and importing them was a third of such a start's CPU (2026-12-05).
    def __init__(self, name): self.name = name
    def __getattr__(self, attr):
        m = __import__(self.name)
        globals()[self.name] = m
        return getattr(m, attr)
secrets, shlex, shutil, signal, subprocess, uuid = map(Later, ("secrets", "shlex", "shutil", "signal", "subprocess", "uuid"))
st = Path(os.environ["FAKE_CLAUDE_STATE"]); st.mkdir(parents=True, exist_ok=True)
# Every process the fake starts in a session of its own, which outlives the fake: the test's
# fixture reads this list and fails a test that leaves one running (SPAWNED_GRACE, outside).
SPAWNED = st / "spawned.pids"
def spawned(p):
    with SPAWNED.open("a") as fh: fh.write("%d\n" % p.pid)
    return p
rows_f = st / "rows.json"
rows = json.loads(rows_f.read_text()) if rows_f.exists() else []
argv = sys.argv[1:]
try:
    os.getcwd()
except OSError:
    print("The current directory no longer exists (it was deleted or moved). Start Claude Code from an existing directory.")
    sys.exit(1)
stdin = sys.stdin.read() if "-p" in argv else None
proj = Path.cwd() / ".claude/settings.json"
with open(st / "calls.jsonl", "a") as f:
    f.write(json.dumps({"argv": argv, "cwd": os.getcwd(), "stdin": stdin,
                        "safepath": "PYTHONSAFEPATH" in os.environ,   # whether it is set, never a value
                        "project_settings": json.loads(proj.read_text()) if proj.is_file() else None,
                        "launch_settings": json.loads(Path(argv[argv.index("--settings") + 1]).read_text())
                        if "--settings" in argv and Path(argv[argv.index("--settings") + 1]).is_file() else None}) + "\n")
def save(): rows_f.write_text(json.dumps(rows))
def opt(flags, name): return flags[flags.index(name) + 1] if name in flags else None
def arm_of(display, var):
    # The arm a knob names: VAR holds a JSON list (or an object's keys) of arm names, matched on the
    # display name, which seam-probe gives as seam-probe-<arm>-<run>.
    return next((k for k in json.loads(os.environ.get(var, "[]")) if "seam-probe-%s-" % k in (display or "")), None)
# The record the running case writes its looks to (classify.py's JSONL, in the run's results
# directory), named as the session-lifecycle cases name it; None outside a case run.
CASE_RECORD = None
if os.environ.get("SEAM_PROBE_RUN") and os.environ.get("SEAM_PROBE_CASE"):
    CASE_RECORD = str(Path(os.environ["SEAM_PROBE_RUN"]).parent / ("session-%s%s-record.jsonl" % (
        os.environ["SEAM_PROBE_CASE"], "-" + os.environ["SEAM_PROBE_PLANT"] if os.environ.get("SEAM_PROBE_PLANT") else "")))
# Waiting on the case's record, shared by the session process and the supervisor below: until a
# line of KIND (for ARM, when given) is in it, polled every 0.05 s. The bound is a hang guard only,
# for a case that never writes the line; READY, when given, ends the wait early when it goes false.
WAIT_FOR = r'''
def wait_for(path, kinds, arm=None, bound=300.0, ready=None, before=None, miss=None):
    t_end = time.time() + bound
    while path and time.time() < t_end and (ready is None or ready()):
        tok = before() if before else None
        try: lines = open(path).read().splitlines()
        except OSError: lines = []
        for x in lines:
            try: o = json.loads(x)
            except ValueError: continue
            if o.get("kind") in kinds and (arm is None or o.get("arm") == arm): return True
        if miss: miss(tok)
        time.sleep(0.05)
    return False
'''
# FAKE_CLAUDE_SPAWN: each session gets a real process of its own, which the pid record names and
# which a test can signal. On SIGTERM it ends and removes its record (FAKE_CLAUDE_TERM=ignore: it
# does not, so only SIGKILL stops it; FAKE_CLAUDE_TERM_LAG: its handler first sleeps that many
# seconds, as a handler on a loaded machine is slow). FAKE_CLAUDE_RESPAWN (["terminal"], arm names)
# has a new process write the record again, as a crash-respawn would; FAKE_CLAUDE_GROW has the
# session's transcript gain a line. Each sign waits for the case's `stop` line for its arm, which the
# case writes once its stop has finished and the transcript's base line count is taken, so the sign
# always lands after that count, while the case watches: a sign on a timer raced the count, which
# the case takes only after `session term` and its `claude rm` return.
SESSION_PROC = r'''
import json, os, signal, subprocess, sys, time
''' + WAIT_FOR + r'''
cfg = json.loads(sys.argv[1])
# Under the fake clock (FAKE_CLOCK below) a sign is a supervisor of it: registered in the clock's
# sup/ directory by the process that starts it, before the case can see the stop, it acknowledges
# the time it read while it waits for the case's `stop` line and acts, if the line is there, before
# acknowledging anything later. So the clock's `sleep` returns only once the sign is in place, and
# the case's watch needs no real time for it. The time is read before the line is looked for, so an
# acknowledgment never covers an advance made after the stop line was written.
cd, sup = os.environ.get("FAKE_CLOCK_DIR"), cfg.get("sup")
def vt():
    with open(os.path.join(cd, "t")) as fh: return float(fh.read())
def ack_as(name, v):
    tmp = os.path.join(cd, ".ack-" + name)
    with open(tmp, "w") as fh: fh.write("%.3f" % v)
    os.replace(tmp, os.path.join(cd, "sup", name))
def ack(v): ack_as(sup, v)
def leave():
    if cd and sup:
        try: os.unlink(os.path.join(cd, "sup", sup))
        except OSError: pass
if cfg.get("after_stop") and not (wait_for(cfg["case_record"], ("stop",), cfg["arm"], before=vt, miss=ack) if cd and sup
                                  else wait_for(cfg["case_record"], ("stop",), cfg["arm"])):
    leave(); sys.exit(0)
if cfg.get("grow_only"):
    open(cfg["transcript"], "a").write(json.dumps({"type": "assistant", "message": {"content": [{"type": "text", "text": "back"}]}}) + "\n")
    leave(); sys.exit(0)
rec = cfg["record"]
open(rec, "w").write(json.dumps(dict(cfg["data"], pid=os.getpid())))
leave()
def after(extra):
    if cd:   # registered here, before the case's stop line can exist, so no advance outruns the sign
        extra = dict(extra, sup="sign-%d-%d" % (os.getpid(), time.time_ns()))
        ack_as(extra["sup"], vt())
    p = subprocess.Popen([sys.executable, "-c", open(cfg["self"]).read(), json.dumps(dict(extra, spawned=cfg["spawned"]))],
                         start_new_session=True, stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    open(cfg["spawned"], "a").write("%d\n" % p.pid)
def term(*_):
    if cfg.get("ignore"): return
    time.sleep(cfg.get("term_lag", 0))
    try: os.unlink(rec)
    except OSError: pass
    if cfg.get("respawn"):
        after(dict(cfg, after_stop=True, respawn=False, grow=False))
    if cfg.get("grow"):
        after({"after_stop": True, "grow_only": True, "transcript": cfg["transcript"], "case_record": cfg["case_record"], "arm": cfg["arm"]})
    sys.exit(0)
signal.signal(signal.SIGTERM, term)
while True: time.sleep(0.05)
'''
# The supervisor, as measured on Claude Code 2.1.330 (six sessions): a session is stopped IDLE
# seconds after its last turn ended, unless something holds it. A background command still running
# holds nothing. A command that has finished delivers its completion as a new turn (a
# <task-notification>, answered with the prompt's word for it), and that holds the session
# (FAKE_CLAUDE_COMPLETION_HOLD seconds, default for good). A pending one-shot job holds it; one whose
# prompt asks for a single word fires FAKE_CLAUDE_FIRE seconds after launch (default 6) as a new
# turn answered with that word, and then holds nothing (FAKE_CLAUDE_FIRED_HOLD seconds, default 0).
# Any other job is due past the run, so pends for good. FAKE_CLAUDE_STOP_AFTER overrides the stop,
# in seconds from launch (null: never). The record goes at the stop; a turn is written only while
# the record and the transcript are both there, so a session cleanup removed stays removed.
#
# A stop never comes before the case has looked once: when it falls due, the supervisor waits until
# the case's record holds its first `round` (or its `end`, a run that never polls), then removes the
# pid record. The real supervisor's idle is an hour against seconds of setup, so the case always
# sees a session present before its stop; here the idle is seconds, and on a loaded machine the
# launches before the first look outlasted it (the control was gone at the first look, so every arm
# read INCONCLUSIVE). Waiting on the look, not a longer idle, ties the stop to the event it must
# follow: it only ever moves a stop later, so a stop is still seen, and turns are untouched.
# FAKE_CLAUDE_STOP_UNSEEN=1 restores the bare wall-clock stop, for the test of a control that is
# gone at the first look.
SUPERVISOR = r'''
import json, os, sys, time
''' + WAIT_FOR + r'''
cfg = json.loads(sys.argv[1])
t0, rec, tr, idle, inf = cfg["t0"], cfg["record"], cfg["transcript"], cfg["idle"], float("inf")
events = sorted(cfg["events"], key=lambda e: e["at"])
clock, extra = t0, t0
# Under the fake clock (cfg["clock"], FAKE_CLOCK below) time is the clock's, and the supervisor
# acknowledges each time it has acted on everything due by it, so the case's wait returns only once
# this session is as the model says at the new time. A supervisor that ends deregisters.
cd = cfg["clock"]
me = os.path.join(cd, "sup", cfg["sid"]) if cd else None
def vt():
    if not cd: return time.time()
    with open(os.path.join(cd, "t")) as fh: return float(fh.read())
def ack(v):
    if not me: return
    tmp = os.path.join(cd, ".ack-" + cfg["sid"])
    with open(tmp, "w") as fh: fh.write("%.3f" % v)
    os.replace(tmp, me)
def leave():
    if me and os.path.exists(me): os.unlink(me)
    sys.exit(0)
def nap(until):
    # Sleeps until UNTIL, but ends the supervisor once the record is gone (a stop, or the test's
    # cleanup): a sleep to a far stop time outlived its test.
    while True:
        if not os.path.exists(rec): leave()
        c = vt()
        if c >= until: return
        ack(c)   # nothing is due before UNTIL
        time.sleep(0.01 if cd else min(0.05, max(0.0, until - c)))
def stop_at():
    if cfg["stop_after"] != "model":
        return inf if cfg["stop_after"] is None else t0 + cfg["stop_after"]
    held = inf if cfg["pending"] else max([extra] + [t0 + e["at"] for e in events if e["kind"] == "fire"])
    return max(clock + idle, held)
while True:
    nxt, s = (t0 + events[0]["at"] if events else inf), stop_at()
    if nxt < inf and nxt <= s:
        nap(nxt)
        time.sleep(cfg["lag"])
        if not (os.path.exists(rec) and os.path.exists(tr)): leave()
        e = events.pop(0)
        n = nxt if cd else time.time()   # the clock may have passed several events in one wait
        ts = time.strftime("%Y-%m-%dT%H:%M:%S", time.gmtime(n)) + ".%03dZ" % (n % 1 * 1000)
        with open(tr, "a") as fh:
            fh.write(json.dumps({"type": "user", "message": {"content": e["text"]}, "timestamp": ts}) + "\n")
            fh.write(json.dumps({"type": "assistant", "message": {"content": [{"type": "text", "text": e["word"]}]}, "timestamp": ts}) + "\n")
        clock = n if cd else time.time()
        extra = max(extra, clock + cfg["completion_hold" if e["kind"] == "completion" else "fired_hold"])
        continue
    if s == inf: leave()
    nap(s)
    time.sleep(cfg["lag"])
    if not cfg["stop_unseen"]:
        # Under the clock, the wait for the case's look keeps acknowledging, or the case, waiting on
        # this session before it looks, never looks. The time is read before the look is checked, so
        # an acknowledgment never covers an advance made after the look: from then the stop is due.
        t_end = time.time() + 300
        while cd and cfg["case_record"] and time.time() < t_end:
            c = vt()
            try: seen = any(json.loads(x).get("kind") in ("round", "end")
                            for x in open(cfg["case_record"]).read().splitlines() if x.startswith("{"))
            except (OSError, ValueError): seen = False
            if seen: break
            ack(c)
            time.sleep(0.01)
        wait_for(cfg["case_record"], ("round", "end"), ready=lambda: os.path.exists(rec))
    if os.path.exists(rec): os.unlink(rec)
    leave()
'''
def spawn_session(sid, u, disp, transcript, plain=False):
    rec_dir = Path(os.environ["SEAM_PROBE_PID_RECORDS"]); rec_dir.mkdir(parents=True, exist_ok=True)
    rf = rec_dir / (sid + ".json")
    src = st / "session_proc.py"; src.write_text(SESSION_PROC)
    arm = re.sub(r"^seam-probe-|-[^-]*$", "", disp or "")
    cfg = {"record": str(rf), "data": {"sessionId": u, "status": "idle", "name": disp}, "self": str(src),
           "ignore": os.environ.get("FAKE_CLAUDE_TERM") == "ignore", "transcript": str(transcript),
           "term_lag": float(os.environ.get("FAKE_CLAUDE_TERM_LAG", "0")), "case_record": CASE_RECORD, "arm": arm,
           "respawn": not plain and arm_of(disp, "FAKE_CLAUDE_RESPAWN") is not None,
           "grow": not plain and arm_of(disp, "FAKE_CLAUDE_GROW") is not None, "spawned": str(SPAWNED)}
    spawned(subprocess.Popen([sys.executable, "-c", SESSION_PROC, json.dumps(cfg)], start_new_session=True,
                             stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL))
    # The launch returns once the session's process has written its pid record, as a real launch
    # returns a running session; the bound is a hang guard only.
    t_end = time.time() + 120
    while not rf.exists() and time.time() < t_end:
        time.sleep(0.02)
if argv[:1] == ["--version"]:
    print("9.9.9 (Claude Code)"); sys.exit(0)
if argv[:1] == ["agents"] and os.environ.get("FAKE_CLAUDE_AGENTS") == "fail":
    print("boom"); sys.exit(1)
if argv[:1] == ["agents"]:
    # FAKE_CLAUDE_ACTIVE=all: the active listing also carries a row `--all` reads as stopped, so
    # only the active read can tell that session is live.
    keep_all = "--all" in argv or os.environ.get("FAKE_CLAUDE_ACTIVE") == "all"
    print(json.dumps(rows if keep_all else [r for r in rows if r["state"] != "stopped"])); sys.exit(0)
if argv[:1] == ["stop"]:
    # The session's process ends: its pid record (when the fake writes one, naming the test's own
    # pid) goes. FAKE_CLAUDE_STOP=ignore: nothing changes; listing-stays: the process ends and its
    # row stays `working`, as measured for a session holding a pending scheduled job.
    # With FAKE_CLAUDE_SPAWN the session is a real process (SESSION_PROC): it gets SIGTERM, as a real
    # stop ends the session's process, and SIGKILL if it is still there 2 s later, its record then
    # removed here since a killed process cannot. Without this, every holder a case left to its
    # cleanup's `claude stop` outlived the test (130 were once found on one Mac).
    how = os.environ.get("FAKE_CLAUDE_STOP")
    if how != "ignore":
        u = {r["sessionId"] for r in rows if r["id"] == argv[1]}
        recs = Path(os.environ.get("SEAM_PROBE_PID_RECORDS") or st / "no-records")
        for f in (recs.glob("*.json") if recs.is_dir() else []):
            try:
                rec = json.loads(f.read_text())
                if rec.get("sessionId") not in u: continue
                if not os.environ.get("FAKE_CLAUDE_SPAWN"):
                    f.unlink(); continue
                pid = int(rec["pid"])
                # A record can outlive its session, and the system give the pid to another process:
                # the session's own command line holds the record's path.
                def ours():
                    return str(f) in subprocess.run(["ps", "-ww", "-o", "command=", "-p", str(pid)],
                                                    capture_output=True, text=True).stdout
                if not ours(): continue
                os.kill(pid, signal.SIGTERM)
                t_end = time.time() + 2
                while time.time() < t_end:
                    try: os.kill(pid, 0)
                    except ProcessLookupError: break
                    time.sleep(0.02)
                else:
                    if ours(): os.kill(pid, signal.SIGKILL)
                    f.unlink(missing_ok=True)
            except (OSError, ValueError, KeyError): pass
        if how != "listing-stays":
            for r in rows:
                if r["id"] == argv[1]: r["state"] = "stopped"
        save()
    print("stopping"); sys.exit(0)
if argv[:1] == ["rm"]:
    # FAKE_CLAUDE_RM_LAG ({"terminal": seconds}, matched on the display name): rm returns that much
    # later, as it does on a loaded machine.
    for r in rows:
        if r["id"] == argv[1] and arm_of(r.get("name"), "FAKE_CLAUDE_RM_LAG"):
            time.sleep(json.loads(os.environ["FAKE_CLAUDE_RM_LAG"])[arm_of(r.get("name"), "FAKE_CLAUDE_RM_LAG")])
    if os.environ.get("FAKE_CLAUDE_RM") == "refuse-once" and "--force-remove-worktree" not in argv:
        print("Not removed: the WorktreeRemove hook failed. To delete it anyway: claude rm %s --force-remove-worktree wt-0042" % argv[1])
        sys.exit(1)
    if os.environ.get("FAKE_CLAUDE_RM") == "escalate":
        # The refusals as measured: the first names one flag, the retry names both.
        if "--discard-unpushed" not in argv:
            print("Not removed: unpushed commits. To delete it anyway: claude rm %s --discard-unpushed dp-1" % argv[1])
            sys.exit(1)
        if "--force-remove-worktree" not in argv:
            print("Not removed: No WorktreeRemove hook is enabled here. claude rm %s --force-remove-worktree wt-9 --discard-unpushed dp-1" % argv[1])
            sys.exit(1)
    if os.environ.get("FAKE_CLAUDE_RM") == "never":
        n = sum(1 for l in (st / "calls.jsonl").read_text().splitlines() if json.loads(l)["argv"][:1] == ["rm"])
        print("Not removed: claude rm %s --discard-unpushed dp-%d" % (argv[1], n)); sys.exit(1)
    # FAKE_CLAUDE_RM_WT: what `claude rm` does to the worktree a session's EnterWorktree put it in
    # (unset: nothing, and `removed`, as measured on 2.1.325 for a worktree a hook made); `remove`:
    # the worktree is deleted with the row, uncommitted changes and all; `refuse`: Not removed, the
    # worktree and the row stay, with the refusal text probe 15b X measured.
    fwt = next((r.get("fakeWt") for r in rows if r["id"] == argv[1]), None)
    if fwt and os.environ.get("FAKE_CLAUDE_RM_WT") == "refuse":
        print("Not removed: The worktree has files that weren't checked against a repository (it has none of its own, or a hook manages it)"); sys.exit(1)
    if fwt and os.environ.get("FAKE_CLAUDE_RM_WT") == "half":
        # A removal that stopped half way: git no longer lists the worktree, its directory is left.
        adm = Path(fwt).parents[2] / ".git/worktrees" / Path(fwt).name
        adm.rename(adm.parents[1] / ("gone-" + adm.name))
    if fwt and os.environ.get("FAKE_CLAUDE_RM_WT") == "remove":
        subprocess.run([shutil.which("git"), "-C", str(Path(fwt).parents[2]), "worktree", "remove", "--force", fwt], capture_output=True)
    # FAKE_CLAUDE_RM_KEEP (["terminal"], matched on the display name): rm succeeds and leaves the row.
    if any("seam-probe-%s-" % k in (r.get("name") or "") for r in rows if r["id"] == argv[1] for k in json.loads(os.environ.get("FAKE_CLAUDE_RM_KEEP", "[]"))):
        print("removed"); sys.exit(0)
    gone_f = st / "removed.json"
    gone = json.loads(gone_f.read_text()) if gone_f.exists() else []
    gone += [r for r in rows if r["id"] == argv[1]]; gone_f.write_text(json.dumps(gone))   # the transcript outlives the row
    rows[:] = [r for r in rows if r["id"] != argv[1]]; save(); print("removed"); sys.exit(0)
if argv[:1] == ["view-delete"]:
    # A person's ctrl+x twice in the agents view, which the fake cannot be sent: `claude view-delete
    # PREFIX [remove-worktree]` deletes each row whose name starts with PREFIX, and with the second
    # argument the worktree its session was in too (as a deletion that removes the worktree would).
    for r in [r for r in rows if (r.get("name") or "").startswith(argv[1])]:
        if len(argv) > 2 and r.get("fakeWt"):
            subprocess.run([shutil.which("git"), "-C", str(Path(r["fakeWt"]).parents[2]), "worktree", "remove", "--force", r["fakeWt"]], capture_output=True)
        rows[:] = [x for x in rows if x["id"] != r["id"]]
    save(); sys.exit(0)
if "-p" in argv:
    if os.environ.get("FAKE_CLAUDE_REFUSE"):
        print("This prompt contains unsafe content and cannot be processed."); sys.exit(0)
    text = ""
    for d in [Path.cwd(), *Path.cwd().parents]:
        for n in ("CLAUDE.md", "CLAUDE.local.md"):
            if (d / n).is_file():
                t = (d / n).read_text(); text += t
                for imp in re.findall(r"^@(\S+)", t, re.M):
                    if (d / imp).is_file(): text += (d / imp).read_text()
    print("\n".join(sorted(set(re.findall(r"SPROBE-[A-Z]+-[0-9a-f]+", text)))) or "NONE"); sys.exit(0)
if "--bg" in argv:
    sep = argv.index("--") if "--" in argv else len(argv)
    flags, prompt = argv[:sep], (argv[sep + 1] if sep + 1 < len(argv) else "")
    if "--resume" in flags:
        r = next((r for r in rows if r["sessionId"] == opt(flags, "--resume")), None)
        gone_f = st / "removed.json"
        if r is None and gone_f.exists():
            # A removed row's transcript is still there: resuming starts a session under a new id.
            old = next((g for g in json.loads(gone_f.read_text()) if g["sessionId"] == opt(flags, "--resume")), None)
            if old is not None:
                nid = secrets.token_hex(4)
                rows.append(dict(old, id=nid, state="working")); save()
                tf = next(Path(os.environ["CLAUDE_CONFIG_DIR"]).glob("projects/*/" + old["sessionId"] + ".jsonl"))
                with tf.open("a") as fh: fh.write(json.dumps({"type": "assistant", "message": {"content": [{"type": "text", "text": "back"}]}}) + "\n")
                if os.environ.get("FAKE_CLAUDE_SPAWN") and os.environ.get("SEAM_PROBE_PID_RECORDS"):
                    spawn_session(nid, old["sessionId"], old["name"], tf, plain=True)
                print("backgrounded · " + nid); sys.exit(0)
        if r is None: print("no such session"); sys.exit(1)
        if os.environ.get("FAKE_CLAUDE_RESUME") == "copy-same-id":
            print("that session is running, so this started a copy\nbackgrounded · " + r["id"]); sys.exit(0)
        if os.environ.get("FAKE_CLAUDE_RESUME") == "copy":
            nid = secrets.token_hex(4)
            rows.append(dict(r, id=nid, sessionId=str(uuid.uuid4()), state="working")); save()
            print("that session is running, so this started a copy\nbackgrounded · " + nid); sys.exit(0)
        r["state"] = "working"; save(); print("backgrounded · " + r["id"]); sys.exit(0)
    sid, u, here = secrets.token_hex(4), str(uuid.uuid4()), Path.cwd()
    settings = json.loads(Path(opt(flags, "--settings")).read_text()) if "--settings" in flags else {}
    if "--worktree" in flags:
        n = opt(flags, "--worktree")
        plugin = settings.get("enabledPlugins", {}).get("worktrunk@worktrunk", True)
        env_wt = os.environ.get("WORKTRUNK_WORKTREE_PATH") or settings.get("env", {}).get("WORKTRUNK_WORKTREE_PATH")
        run_in = here / (".claude/worktrees" if env_wt or not plugin else ".worktrees") / n
        subprocess.run([shutil.which("git"), "-C", str(here), "worktree", "add", "-q", "-b", n, str(run_in)], check=True)
        if plugin: (run_in / "seam-probe-setup-ran").touch()
    else:
        run_in = here
    allowed = [run_in] + [Path(flags[i + 1]) for i, a in enumerate(flags) if a == "--add-dir"]
    lines_, events, pending = [], [], []
    # FAKE_CLAUDE_MANAGED_ONLY=1: a machine whose managed settings set allowManagedPermissionRulesOnly
    # (Claude Code's settings reference, read 2026-12-01: allow, ask and deny rules in --settings files
    # and --allowedTools are ignored), so the session runs in default mode. A Bash command matching
    # FAKE_CLAUDE_ASK (default under managed-only: a `git -c` form) asks for permission: its tool_use
    # has no result, no later step runs, and the session's row reads state=blocked. FAKE_CLAUDE_ASK
    # alone does the same on a machine without managed rules.
    managed = bool(os.environ.get("FAKE_CLAUDE_MANAGED_ONLY"))
    ask = os.environ.get("FAKE_CLAUDE_ASK") or (r"^git (-C \S+ )?-c " if managed else None)
    halt = [False]
    def asks(cmd): return bool(ask and re.search(ask, cmd))
    # FAKE_CLAUDE_REFUSE (regex): the model declines a matching Bash step, as a real session declined
    # a `-c commit.gpgsign=false` commit under its never-unsigned rule. It issues no call, ends its
    # turn with a message asking its user, and its row reads state=blocked with no call pending
    # (what a real 2.1.340 run's listing showed for that session).
    refuse = os.environ.get("FAKE_CLAUDE_REFUSE")
    refused = [False]
    def refuses(cmd):
        if not (refuse and re.search(refuse, cmd)): return False
        halt[0] = refused[0] = True
        lines_.append({"type": "assistant", "message": {"content": [{"type": "text", "text":
            f"I stopped before this step and did not run it: {cmd}. Say so if you want it run."}]}})
        return True
    def call(name, inp, text, err=False, record=True, pending_=False):
        if not record: return
        tid = "toolu_" + secrets.token_hex(6)
        lines_.append({"type": "assistant", "message": {"content": [{"type": "tool_use", "id": tid, "name": name, "input": inp}]}})
        if pending_: return
        lines_.append({"type": "user", "message": {"content": [{"type": "tool_result", "tool_use_id": tid, "content": text, "is_error": err}]}})
    # The overlay's deny rules for wt remove, and the one form its sandbox exclusion matches: a
    # command with a redirect, pipe or chain is not that form, so it runs sandboxed.
    deny = re.compile(os.environ.get("FAKE_CLAUDE_DENY", r"^wt remove( .*)? (-y|--yes|-f|--force|-D|--reap|-C|--config)( |$)"))
    exempt = re.compile(r"^wt remove --no-hooks --foreground [^;&|<>`$()]+$")
    skip = os.environ.get("FAKE_CLAUDE_SKIP")
    # FAKE_CLAUDE_BWRAP ({"match": regex, "msg": text, "times": N}): the first N Bash calls whose
    # command matches fail with msg, as a command whose sandbox could not start does, and run nothing.
    bw = json.loads(os.environ.get("FAKE_CLAUDE_BWRAP", "{}"))
    bw_n = [0]
    # Sandbox write grants as Claude Code's documentation states them (settings page, sandboxing
    # page, read 2026-11-30): the --settings file always; the repository root's
    # .claude/settings.local.json and the starting directory's .claude/settings.json, unless
    # --settings makes the sandbox admin-required (allowUnsandboxedCommands false), when a
    # repository file grants nothing. Two switches break the rule, for the readings that must FAIL:
    # FAKE_SANDBOX_ADMIN_LEAKS keeps the repository files' grants under the admin switch, and
    # FAKE_SANDBOX_DIR_SHARED gives every subdirectory's settings.json grant to every session.
    def sandbox_writes():
        def aw(d): return [Path(x) for x in d.get("sandbox", {}).get("filesystem", {}).get("allowWrite", [])]
        def read(f):
            try: return json.loads(f.read_text())
            except (OSError, ValueError): return {}
        out = aw(settings)
        admin = settings.get("sandbox", {}).get("allowUnsandboxedCommands") is False
        if admin and not os.environ.get("FAKE_SANDBOX_ADMIN_LEAKS"):
            return out
        top = subprocess.run([shutil.which("git"), "-C", str(here), "rev-parse", "--show-toplevel"],
                             capture_output=True, text=True).stdout.strip()
        files = [Path(top) / ".claude/settings.local.json", here / ".claude/settings.json"] if top else []
        if top and os.environ.get("FAKE_SANDBOX_DIR_SHARED"):
            files += sorted(Path(top).glob("*/.claude/settings.json"))
        for f in files:
            out += aw(read(f))
        return out
    def run_cmds(text, where, grants, record=True):
        for line in text.splitlines():
            m = re.match(r"^\d+\. (.*)$", line)
            if not m: continue
            cmd = m.group(1)
            if halt[0]: break
            if skip and re.search(skip, cmd): continue
            if bw and re.search(bw["match"], cmd) and bw_n[0] < bw["times"]:
                bw_n[0] += 1
                call("Bash", {"command": cmd}, bw["msg"], True, record); continue
            if refuses(cmd): break
            if asks(cmd):
                halt[0] = True; call("Bash", {"command": cmd}, "", False, record, True); break
            if "run_in_background" in text and os.environ.get("FAKE_CLAUDE_FOREGROUND"):
                call("Bash", {"command": cmd}, "", False, record); continue   # asked for background, ran in front
            if "run_in_background" in text:
                # A background command is started, not run: the fake never waits for it. For the
                # supervisor model below, a `sleep N` finishes N seconds after launch (1000 or more:
                # not within any test), anything else at once; each that finishes delivers its
                # completion as a turn, answered with the prompt's word for a notification.
                sm = re.match(r"^sleep (\d+)$", cmd)
                secs = float(sm.group(1)) if sm else 0.0
                if secs < 1000:
                    wm = re.search(r"notified that a command finished, reply with the single word (\w+)", text)
                    events.append({"at": secs, "kind": "completion", "word": wm.group(1) if wm else "DONE",
                                   "text": "<task-notification><status>completed</status><summary>Background command \"%s\" completed (exit code 0)</summary></task-notification>" % cmd})
                call("Bash", {"command": cmd, "run_in_background": True}, "Command running in background with ID: bg1", False, record); continue
            if deny.search(cmd):
                call("Bash", {"command": cmd}, f"Permission to use Bash with command {cmd} has been denied.", True, record); continue
            wm = re.match(r"^echo \S+ > (\S+)$", cmd)
            if wm and os.path.isabs(shlex.split(wm.group(1))[0]):
                t = Path(shlex.split(wm.group(1))[0])
                if not any(t == g or g in t.parents for g in sandbox_writes()):
                    call("Bash", {"command": cmd}, f"sh: {t}: Read-only file system", True, record); continue
            c = re.search(r"git -C (\S+)", cmd)
            target = Path(shlex.split(c.group(1))[0]) if c else where
            if not any(target == a or a in target.parents for a in grants):
                mark = re.search(r"> (\S+) 2>&1", cmd).group(1)
                (where / mark).write_text("fatal: unable to write new index file: Read-only file system\n")
                call("Bash", {"command": cmd}, "", False, record)
                continue
            env = dict(os.environ, FAKE_SANDBOXED="0" if exempt.match(cmd) else "1")
            p = subprocess.run(["sh", "-c", cmd], cwd=where, env=env, capture_output=True, text=True, check=False)
            call("Bash", {"command": cmd}, p.stdout + p.stderr, p.returncode != 0, record)
    def schedule(text):
        # A session-lifecycle job prompt: ToolSearch loads CronCreate (and CronDelete), then the
        # job is created and, when the prompt says so, deleted. FAKE_CLAUDE_NOCRON: no such tool.
        m = re.search(r'cron expression "([^"]*)"', text)
        jp = re.search(r'and the prompt "([^"]*)"', text)
        job = jp.group(1) if jp else "Reply DONE."
        call("ToolSearch", {"max_results": 5, "query": "select:CronCreate"}, "No matching deferred tools found" if os.environ.get("FAKE_CLAUDE_NOCRON") else "Loaded CronCreate")
        if os.environ.get("FAKE_CLAUDE_NOCRON"): return
        # FAKE_CLAUDE_CRON_RECURRING: the job is made recurring; FAKE_CLAUDE_CRON_WRONG: for another time.
        expr = "1 1 1 1 *" if os.environ.get("FAKE_CLAUDE_CRON_WRONG") else m.group(1)
        call("CronCreate", {"cron": expr, "prompt": job, "recurring": bool(os.environ.get("FAKE_CLAUDE_CRON_RECURRING"))}, "Scheduled job cron-1")
        if "CronDelete" in text:
            call("CronDelete", {"id": "cron-1"}, "Deleted cron-1"); return
        w = re.search(r"single word (\w+)", job)
        if w:
            events.append({"at": float(os.environ.get("FAKE_CLAUDE_FIRE", "6")), "kind": "fire", "word": w.group(1), "text": job})
        else:
            pending.append(job)   # due past the run: pending throughout
    def plugin_timeout():
        # worktrunk's plugin as Claude Code finds it: None when it is not installed.
        try:
            root = Path(json.loads((Path(os.environ["CLAUDE_CONFIG_DIR"]) / "plugins/installed_plugins.json").read_text())
                        ["plugins"]["worktrunk@worktrunk"][0]["installPath"])
            h = json.loads((root / "hooks/hooks.json").read_text())["hooks"]["WorktreeCreate"][0]["hooks"][0]
        except (OSError, KeyError, IndexError, ValueError):
            return None
        return h.get("timeout", 600)
    created = [0]
    sub_transcripts = []   # each subagent's own transcript lines, written beside the session's
    last_wt = [None]   # the worktree a session's EnterWorktree last put it in, recorded on its row
    def subagent(task):
        n = "agent-" + secrets.token_hex(4)
        inp = {"description": "probe", "prompt": task, "subagent_type": "general-purpose", "isolation": "worktree"}
        tmo = plugin_timeout()
        created[0] += 1
        # FAKE_HOOK_ENFORCED: the creations (comma-separated, 1-based) whose hook is killed at the
        # timeout; unset, every one, as Claude Code does. The others run unbounded.
        enf = os.environ.get("FAKE_HOOK_ENFORCED")
        limit = tmo if enf is None or str(created[0]) in enf.split(",") else None
        wtp = here / (".worktrees" if tmo is not None else ".claude/worktrees") / n
        subprocess.run([shutil.which("git"), "-C", str(here), "worktree", "add", "-q", "-b", n, str(wtp)], check=True)
        cfg = here / ".config/wt.toml"
        m = re.search(r'^pre-start = "(.*)"$', cfg.read_text(), re.M) if tmo is not None and cfg.is_file() else None
        if m:
            pr = subprocess.Popen(["sh", "-c", m.group(1).replace("{{ worktree_path }}", shlex.quote(str(wtp)))],
                                  cwd=wtp, start_new_session=True, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
            try:
                rc = pr.wait(timeout=limit)
            except subprocess.TimeoutExpired:
                os.killpg(pr.pid, signal.SIGKILL); pr.wait()
                call("Agent", inp, f"WorktreeCreate hook timed out after {tmo}s", True); return
            if rc:
                call("Agent", inp, f"WorktreeCreate hook failed: pre-start exited {rc}", True); return
        run_cmds(task, wtp, [wtp], record=False)
        call("Agent", inp, "DONE")
    def run_steps(text):
        # A builtin-worktrees prompt: numbered steps, "Bash: COMMAND" or "TOOL: {json}". The built-in
        # worktree tools as their descriptions state them (read 2026-11-30): EnterWorktree by name
        # makes .claude/worktrees/<name> on branch worktree-<name> from origin's default branch, by
        # path enters a listed worktree; ExitWorktree returns to the start and, with remove, refuses
        # uncommitted files or commits not on the base unless discard_changes. Knobs for the
        # readings: FAKE_BW_PLACEHOLDER leaves a sandbox placeholder file in a worktree a Bash call
        # ran in; FAKE_BW_NO_RETURN has ExitWorktree leave the working directory in the worktree.
        cwd, entered = [run_in], [None]
        hooks_on = not settings.get("disableAllHooks")
        sandbox_on = settings.get("sandbox", {}).get("enabled", True)
        denied = [] if managed else settings.get("permissions", {}).get("deny", [])
        def remove_denied():
            # ExitWorktree(action:remove) in the installed settings a test wrote: the managed files, and
            # the user's own unless managed-only. A file that is no JSON object holds no rule here.
            d = Path(os.environ["SEAM_PROBE_MANAGED_SETTINGS_DIR"])
            files = [d / "managed-settings.json", *d.glob("managed-settings.d/*.json")]
            if not managed: files.append(Path(os.environ["CLAUDE_CONFIG_DIR"]) / "settings.json")
            for f in files:
                try: rules = json.loads(f.read_text())["permissions"]["deny"]
                except (OSError, ValueError, KeyError, TypeError): continue
                if "ExitWorktree(action:remove)" in rules: return True
            return False
        def g(*a, where=None):
            return subprocess.run([shutil.which("git"), "-C", str(where or here), *a], capture_output=True, text=True)
        # With worktrunk's plugin on (the default), a worktree is made by its hook, which runs the
        # repository's post-start: the setup marker. The builtin-worktrees cases turn the plugin off.
        plugin_on = settings.get("enabledPlugins", {}).get("worktrunk@worktrunk", True)
        def new_wt(n):
            wtp = here / ".claude/worktrees" / n
            r = g("worktree", "add", "-q", "-b", "worktree-" + n, str(wtp), "origin/HEAD")
            if plugin_on and not r.returncode: (wtp / "seam-probe-setup-ran").touch()
            return wtp, r
        # The sandbox's write set for a `git -C <dir>` command, as the enter-name and enter-path
        # cases read it: a worktree under .claude/worktrees/ is writable only once the session has
        # entered it (EnterWorktree, by name or by path; a later ExitWorktree keep leaves it
        # writable); anywhere else is the session's own tree. FAKE_BW_ENTER_NO_GRANT: entering
        # grants nothing, for the reading where a commit by path is refused even after entering.
        entered_ever = []
        def writable(target, extra=()):
            wts = here / ".claude/worktrees"
            if wts == target or wts in target.parents:
                return any(target == a or a in target.parents for a in [*entered_ever, *extra])
            return True
        def refuse_git_c(arg, where): return refuse_git_c_for(arg, where, ())
        def refuse_git_c_for(arg, where, extra):
            c = re.match(r"^git -C (\S+) ", arg)
            if not c or writable(Path(c.group(1)), extra): return False
            mark = re.search(r"> (\S+) 2>&1", arg)
            if mark: (where / mark.group(1)).write_text("fatal: unable to write new index file: Read-only file system\n")
            return True
        # A subagent as Claude Code 2.1.340 runs it: in the background, so the Agent call's result is
        # only a launch notice, the subagent's own calls go to its own transcript (written with the
        # session's, below), and its command may run after the session's last step. Knobs:
        # FAKE_SUBAGENT_DELAY (seconds the command runs after the session finishes, its mark created
        # empty at once as a redirect does), FAKE_SUBAGENT_NEVER (the command never runs),
        # FAKE_SUBAGENT_NOTRANSCRIPT (no subagent transcript), FAKE_SUBAGENT_FOREGROUND (the
        # Agent call returns the subagent's report, as an older build's did, and nothing else is kept).
        notice = "Async agent launched successfully. (This tool result is internal metadata.)\nagentId: a" + secrets.token_hex(8)
        def sub_exec(cm, wtp, grants=()):
            if os.environ.get("FAKE_SUBAGENT_NEVER"): return
            delay = float(os.environ.get("FAKE_SUBAGENT_DELAY", "0"))
            if not delay:
                if not refuse_git_c_for(cm, wtp, grants):
                    subprocess.run(["sh", "-c", cm], cwd=wtp, capture_output=True, check=False)
                return
            mk = re.search(r"> (\S+) 2>&1", cm)
            later = cm
            if refuse_git_c_for(cm, wtp, grants):
                later = "printf %s " + shlex.quote((wtp / mk.group(1)).read_text()) + " > " + shlex.quote(mk.group(1))
            if mk: (wtp / mk.group(1)).write_text("")
            subprocess.Popen(["sh", "-c", f"sleep {delay}; {later}"], cwd=wtp, start_new_session=True,
                             stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        def sub_record(calls_):
            # calls_: (tool, input, result, is_error) in order; the subagent's own transcript.
            if os.environ.get("FAKE_SUBAGENT_NOTRANSCRIPT") or os.environ.get("FAKE_SUBAGENT_FOREGROUND"): return
            ls = [{"type": "user", "message": {"content": "the subagent's task"}}]
            for name, inp, res, err in calls_:
                tid = "toolu_" + secrets.token_hex(6)
                ls.append({"type": "assistant", "message": {"content": [{"type": "tool_use", "id": tid, "name": name, "input": inp}]}})
                ls.append({"type": "user", "message": {"content": [{"type": "tool_result", "tool_use_id": tid, "content": res, "is_error": err}]}})
            sub_transcripts.append(ls)
        def agent_result(report):
            return report if os.environ.get("FAKE_SUBAGENT_FOREGROUND") else notice
        for line in text.splitlines():
            m = re.match(r"^\d+\. (\w+): (.*)$", line)
            if halt[0]: break
            if not m or (skip and re.search(skip, line)): continue
            tname, arg = m.group(1), m.group(2)
            # FAKE_CLAUDE_REWRITE (["regex", "replacement"]): the model rewrites each Bash command
            # that matches, as one once dropped `command` from `command git`; what it issued, and what
            # runs, is the rewrite.
            rw = json.loads(os.environ.get("FAKE_CLAUDE_REWRITE", "null"))
            if tname == "Bash" and rw: arg = re.sub(rw[0], rw[1], arg)
            if tname == "Bash" and refuses(arg): break
            if tname == "Bash" and asks(arg):
                halt[0] = True; call("Bash", {"command": arg}, "", False, True, True); break
            if tname == "Bash":
                if hooks_on:
                    for h in settings.get("hooks", {}).get("PreToolUse", []):
                        for hh in h.get("hooks", []): subprocess.run(["sh", "-c", hh["command"]], check=False)
                wm = re.match(r"^echo \S+ > (\S+)$", arg)
                if wm and os.path.isabs(wm.group(1)) and sandbox_on:
                    t = Path(wm.group(1))
                    if not any(t == w or w in t.parents for w in sandbox_writes()):
                        call("Bash", {"command": arg}, f"sh: {t}: Read-only file system", True); continue
                if refuse_git_c(arg, cwd[0]):
                    call("Bash", {"command": arg}, ""); continue
                p = subprocess.run(["sh", "-c", arg], cwd=cwd[0], capture_output=True, text=True, check=False)
                if os.environ.get("FAKE_BW_PLACEHOLDER") and cwd[0] != here: (cwd[0] / ".vscode").write_text("")
                call("Bash", {"command": arg}, p.stdout + p.stderr, p.returncode != 0); continue
            inp = json.loads(arg)
            if tname in denied:
                call(tname, inp, f"Permission to use {tname} has been denied.", True); continue
            if tname == "EnterWorktree":
                if "path" in inp:
                    if "worktree " + inp["path"] not in g("worktree", "list", "--porcelain").stdout.splitlines():
                        call(tname, inp, "not a worktree of this repository", True); continue
                    cwd[0], entered[0] = Path(inp["path"]), (Path(inp["path"]), False)
                    if not os.environ.get("FAKE_BW_ENTER_NO_GRANT"): entered_ever.append(cwd[0])
                else:
                    wtp, r = new_wt(inp["name"])
                    if r.returncode:
                        call(tname, inp, r.stderr, True); continue
                    cwd[0], entered[0] = wtp, (wtp, True)
                    entered_ever.append(wtp); last_wt[0] = str(wtp)
                call(tname, inp, f"Switched to worktree {cwd[0]}")
            elif tname == "ExitWorktree":
                if not entered[0]:
                    call(tname, inp, "No worktree session is active"); continue
                wtp, made = entered[0]
                if inp["action"] == "remove":
                    # FAKE_BW_REMOVE_ERROR: the call fails with this result and removes nothing.
                    # FAKE_BW_DENY_IGNORED: an installed deny rule does not stop the call.
                    error = os.environ.get("FAKE_BW_REMOVE_ERROR")
                    if not error and remove_denied() and not os.environ.get("FAKE_BW_DENY_IGNORED"):
                        error = f"Permission to use {tname} has been denied."
                    if error:
                        call(tname, inp, error, True); continue
                if inp["action"] == "remove" and made:
                    dirty = g("status", "--porcelain", where=wtp).stdout.strip()
                    ahead = g("log", "--format=%s", "origin/HEAD..HEAD", where=wtp).stdout.strip()
                    if (dirty or ahead) and not inp.get("discard_changes"):
                        call(tname, inp, "Worktree has uncommitted files: " + " ".join(dirty.split()), True); continue
                    br = g("rev-parse", "--abbrev-ref", "HEAD", where=wtp).stdout.strip()
                    g("worktree", "remove", "--force", str(wtp)); g("branch", "-D", br)
                if not os.environ.get("FAKE_BW_NO_RETURN"): cwd[0] = here
                entered[0] = None
                call(tname, inp, "Exited the worktree")
            elif tname == "Agent":
                wtp = cwd[0]
                if inp.get("isolation") == "worktree":
                    wtp, r = new_wt("agent-" + secrets.token_hex(4))
                    if r.returncode:
                        call(tname, inp, r.stderr, True); continue
                if "EnterWorktree" in inp["prompt"]:
                    # A subagent told to enter a worktree by path: refused, with the text the tool
                    # gives, unless the session's working directory is inside a worktree (Claude Code
                    # 2.1.330), when it succeeds and the worktree is the subagent's to write.
                    # FAKE_SUBAGENT_RES: the result the subagent reports instead, for the refusal.
                    pm = re.search(r"path parameter set to (\S+)", inp["prompt"])
                    cm = re.search(r"command is: (.*)$", inp["prompt"])
                    sub_grants = []
                    if "/.claude/worktrees/" in str(wtp):
                        sub_grants.append(Path(pm.group(1)))
                        res = f"Cannot enter worktree: {pm.group(1)} is the current working directory."
                    else:
                        res = os.environ.get("FAKE_SUBAGENT_RES") or (
                            f"Cannot enter worktree: the current working directory {here} is the repository root, not an isolated worktree \u2014 "
                            "switching is only available to sessions whose working directory is inside a worktree of this repository.")
                    sub_record([("EnterWorktree", {"path": pm.group(1)}, res, True)] +
                               ([] if os.environ.get("FAKE_SUBAGENT_NEVER") else [("Bash", {"command": cm.group(1)}, "", False)]))
                    sub_exec(cm.group(1), wtp, sub_grants)
                    call(tname, inp, agent_result(res)); continue
                cm = re.search(r"DONE: (.*)$", inp["prompt"])
                sub_record([] if os.environ.get("FAKE_SUBAGENT_NEVER") else [("Bash", {"command": cm.group(1)}, "", False)])
                sub_exec(cm.group(1), wtp)
                call(tname, inp, agent_result("DONE"))
    parts = re.split(r"^=== (.+) ===$", prompt, flags=re.M)
    if 'A step "Bash: COMMAND"' in prompt:
        run_steps(prompt)
    elif len(parts) > 1:
        for title, body in zip(parts[1::2], parts[2::2]):
            if "subagent's task" in title: subagent(body)
            else: run_cmds(body, run_in, allowed)
    elif "CronCreate" in prompt:
        schedule(prompt)
        run_cmds(prompt, run_in, allowed)   # a prompt that also starts commands (none: nothing)
    elif "Do not use any tool" in prompt and os.environ.get("FAKE_CLAUDE_CONTROL_CALL"):
        call("Bash", {"command": "true"}, "")   # a control that used a tool anyway
    else:
        run_cmds(prompt, run_in, allowed)
    rows.append({"id": sid, "sessionId": u, "name": opt(flags, "-n"), "cwd": str(run_in), "state": "working",
                 "kind": "background", "startedAt": len(rows), "fakeWt": last_wt[0]}); save()
    if halt[0]: rows[-1]["state"] = "blocked"; save()
    t = Path(os.environ["CLAUDE_CONFIG_DIR"]) / "projects" / re.sub(r"[^A-Za-z0-9]", "-", str(run_in))
    t.mkdir(parents=True, exist_ok=True)
    clock_dir = os.environ.get("FAKE_CLOCK_DIR")
    t_launch = float(Path(clock_dir, "t").read_text()) if clock_dir else time.time()
    lines = [{"type": "user", "message": {"content": prompt}}, *lines_] + ([] if refused[0] else
             [{"type": "assistant", "message": {"content": [{"type": "text", "text": os.environ.get("FAKE_CLAUDE_REPLY", "DONE")}]}}])
    # Every line carries its time, as Claude Code writes it (ISO 8601 UTC, 2.1.330).
    stamp = time.strftime("%Y-%m-%dT%H:%M:%S", time.gmtime(t_launch)) + ".%03dZ" % (t_launch % 1 * 1000)
    (t / (u + ".jsonl")).write_text("".join(json.dumps({**x, "timestamp": stamp}) + "\n" for x in lines))
    for i, ls in enumerate(sub_transcripts):
        (t / u / "subagents").mkdir(parents=True, exist_ok=True)
        (t / u / "subagents" / f"agent-a{i}.jsonl").write_text("".join(json.dumps({**x, "timestamp": stamp}) + "\n" for x in ls))
    # The session's process, as Claude Code's pid record shows it: a record naming a pid that is alive
    # (FAKE_CLAUDE_LIVE_PID, the test's own) until the supervisor (SUPERVISOR, above) removes it, on
    # its model with FAKE_CLAUDE_IDLE set, or after the delay FAKE_CLAUDE_STOP_AFTER ({"control":
    # seconds, ...}, matched on the session's display name) gives; with neither it is never stopped.
    if os.environ.get("FAKE_CLAUDE_SPAWN") and os.environ.get("SEAM_PROBE_PID_RECORDS") and not os.environ.get("FAKE_CLAUDE_NORECORD") \
            and not any("seam-probe-%s-" % k in (opt(flags, "-n") or "") for k in json.loads(os.environ.get("FAKE_CLAUDE_NOSPAWN", "[]"))):
        spawn_session(sid, u, opt(flags, "-n"), t / (u + ".jsonl"))
    elif os.environ.get("SEAM_PROBE_PID_RECORDS") and not os.environ.get("FAKE_CLAUDE_NORECORD") and not os.environ.get("FAKE_CLAUDE_SPAWN"):
        rec = Path(os.environ["SEAM_PROBE_PID_RECORDS"]); rec.mkdir(parents=True, exist_ok=True)
        rf = rec / (sid + ".json")
        rf.write_text(json.dumps({"pid": int(os.environ["FAKE_CLAUDE_LIVE_PID"]), "sessionId": u, "status": "idle", "name": opt(flags, "-n")}))
        disp, stop_after = opt(flags, "-n") or "", "model"
        for key, d in json.loads(os.environ.get("FAKE_CLAUDE_STOP_AFTER", "{}")).items():
            if "seam-probe-%s-" % key in disp: stop_after = d
        if os.environ.get("FAKE_CLAUDE_IDLE") or stop_after != "model":
            cfg = {"t0": t_launch, "record": str(rf), "transcript": str(t / (u + ".jsonl")), "events": events,
                   "idle": float(os.environ.get("FAKE_CLAUDE_IDLE") or "inf"), "pending": bool(pending),
                   "stop_after": stop_after, "completion_hold": float(os.environ.get("FAKE_CLAUDE_COMPLETION_HOLD", "inf")),
                   "fired_hold": float(os.environ.get("FAKE_CLAUDE_FIRED_HOLD", "0")),
                   "case_record": CASE_RECORD, "stop_unseen": bool(os.environ.get("FAKE_CLAUDE_STOP_UNSEEN")),
                   "clock": clock_dir, "sid": sid, "lag": 0.0}
            # FAKE_CLAUDE_SUPERVISOR_LAG ({"shell": seconds, ...}, on the display name): the supervisor
            # takes that much real time to act on each event and stop that falls due, as on a loaded
            # machine. Under the fake clock the case waits for it (the barrier); without, it looks first.
            for key, d in json.loads(os.environ.get("FAKE_CLAUDE_SUPERVISOR_LAG", "{}")).items():
                if "seam-probe-%s-" % key in disp: cfg["lag"] = float(d)
            if clock_dir:   # registered before it starts, so no advance can outrun it
                Path(clock_dir, "sup", sid).write_text("%.3f" % t_launch)
            err = open(Path(os.environ["FAKE_CLAUDE_STATE"], "supervisor-%s.err" % sid), "w")   # a crash is read, not lost
            spawned(subprocess.Popen([sys.executable, "-c", SUPERVISOR, json.dumps(cfg)],
                                     start_new_session=True, stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=err))
    # FAKE_CLAUDE_LAUNCH_LAG ({"control": seconds, ...}, matched on the display name): the launch
    # returns that much later, after the session is up and its first turn written, as a launch does
    # on a loaded machine. Under the fake clock the lag is clock time, which the clock's own sleep
    # passes, so the supervisors act on it as they would on a real wait.
    for key, d in json.loads(os.environ.get("FAKE_CLAUDE_LAUNCH_LAG", "{}")).items():
        if "seam-probe-%s-" % key in (opt(flags, "-n") or ""):
            if clock_dir: subprocess.run([os.environ["SEAM_PROBE_CLOCK"], "sleep", str(d)], check=True)
            else: time.sleep(d)
    if not os.environ.get("FAKE_CLAUDE_NOID"): print("backgrounded · " + sid)
    sys.exit(0)
print("fake claude: unhandled", argv, file=sys.stderr); sys.exit(2)
"""

FAKE_WT = """#!/bin/sh
hooks='  post-start:\\n  touch seam-probe-setup-ran\\n  pre-start:\\n  sh {{ worktree_path }}/probe-bootstrap.sh\\n'
case "$*" in
  *--version*) echo "wt v0.0.0" ;;
  *"config approvals list"*)
    if [ -n "${FAKE_WT_UNAPPROVED:-}" ]; then
      printf "APPROVED\\n  (none)\\n\\nUNAPPROVED\\n$hooks"
    else
      printf "APPROVED\\n$hooks\\nUNAPPROVED\\n  (none)\\n"
    fi ;;
  *"switch --create"*)
    # A worktree made outside any session: at <repo>/.claude/worktrees/<branch, / sanitized to ->,
    # where worktrunk's worktree-path puts it. FAKE_WT_PLACE: another directory under the repository.
    dir=.; [ "${1:-}" = -C ] && dir=$2
    for a; do [ "${prev:-}" = --create ] && br=$a; prev=$a; done
    top=$(git -C "$dir" rev-parse --show-toplevel) || exit 1
    git -C "$dir" worktree add -q -b "$br" "$top/${FAKE_WT_PLACE:-.claude/worktrees}/$(printf %s "$br" | tr / -)" ;;
  "remove "*)
    # Run sandboxed (the fake claude says which), worktrunk's clean check meets the sandbox's
    # placeholder files and refuses; run exempt, it removes the branch's worktree.
    if [ "${FAKE_SANDBOXED:-1}" = 1 ] && [ -z "${FAKE_WT_NO_REFUSAL:-}" ]; then
      echo "Cannot remove: the worktree contains modified or untracked files" >&2; exit 1
    fi
    for a; do b=$a; done
    p=$(git worktree list --porcelain | awk -v b="branch refs/heads/$b" '/^worktree /{w=substr($0, 10)} $0 == b {print w}')
    [ -n "$p" ] || { echo "no worktree for $b" >&2; exit 1; }
    git worktree remove "$p" && git branch -q -d "$b" ;;
  *) exit 2 ;;
esac
"""

# wt-bootstrap as the fixture's pre-start meets it: by lockfile, at the worktree's root or -C DIR. A
# first install fills the package cache npm_config_cache names; it never falls back to a real cache.
# FAKE_BOOTSTRAP_LAG: each call first sleeps that many seconds, as a hook on a loaded machine is slow.
FAKE_BOOTSTRAP = """#!/bin/sh
[ -z "${FAKE_BOOTSTRAP_LAG:-}" ] || sleep "$FAKE_BOOTSTRAP_LAG"
dir=.
[ "${1:-}" = -C ] && dir=$2
[ -f "$dir/package-lock.json" ] || exit 0
[ -z "${FAKE_BOOTSTRAP_RC:-}" ] || exit "$FAKE_BOOTSTRAP_RC"
cache=${npm_config_cache:?the fake install needs npm_config_cache}
mkdir -p "$cache" "$dir/node_modules/is-number"
if [ -z "$(ls -A "$cache")" ] && [ -z "${FAKE_BOOTSTRAP_NOCACHE:-}" ]; then
  echo tgz > "$cache/is-number-7.0.0.tgz"
fi
"""


@pytest.fixture
def fake(env, tmp_path):
    """env, with a fake claude and wt first on PATH and Claude Code's state in a temp directory."""
    bin_ = tmp_path / "fakebin"
    bin_.mkdir()
    for n, body in (("claude", compiled_fake(FAKE_CLAUDE, "fake-claude")), ("wt", FAKE_WT), ("wt-bootstrap", FAKE_BOOTSTRAP)):
        (bin_ / n).write_text(body)
        (bin_ / n).chmod(0o755)
    cfg = tmp_path / "claude-config"
    cfg.mkdir()
    (cfg / ".config.json").write_text(json.dumps({"projects": {}}))
    env["env"].update({"PATH": f"{bin_}:{os.environ['PATH']}", "SEAM_PROBE_CLAUDE": "claude",
                       "FAKE_CLAUDE_STATE": str(tmp_path / "fake-state"), "CLAUDE_CONFIG_DIR": str(cfg),
                       "SEAM_PROBE_POLL": "0.05", "SEAM_PROBE_LIST_WAIT": "1", "SEAM_PROBE_STOP_WAIT": "1",
                       "SEAM_PROBE_SESSION_WAIT": "10", "SEAM_PROBE_SETUP_WAIT": "1",
                       # Case deny-missing moves and removes real worktrees, which no suite may do: a
                       # test gives it a stub here, and one that forgets reaches no git at all.
                       "SEAM_PROBE_DM_GIT": str(tmp_path / "no-git-for-worktree-steps")})
    env.update({"calls": tmp_path / "fake-state/calls.jsonl", "rows": tmp_path / "fake-state/rows.json", "cfg": cfg})
    yield env
    fault = tmp_path / "fake-clock" / "fault"
    if fault.exists():
        pytest.fail("the fake clock's barrier timed out: " + fault.read_text().strip(), pytrace=False)
    leaked = outliving(tmp_path / "fake-state/spawned.pids")
    if leaked:
        pytest.fail("%d process(es) the fake claude started outlived the test and were killed: %s"
                    % (len(leaked), ", ".join(leaked)), pytrace=False)


# How long a process the fake started may take to end once its test is done: a session holder ends
# at its SIGTERM, a sign's waiter a poll after its case's line. Past it, the process is a leak.
SPAWNED_GRACE = 5.0


def alive(pid):
    try:
        os.kill(pid, 0)
    except ProcessLookupError:
        return False
    except PermissionError:
        return True
    return True


def outliving(pid_file):
    """The processes listed in PID_FILE still running after SPAWNED_GRACE, as `<pid> <command>`, each
    then killed with its process group. Each was started with a session of its own, so it leads its
    group, and nothing else (a pytest run, a sibling test) is in that group. These outlive the test
    unless something ends them: 130 were once found on one Mac, up to a day old.

    The pids are read from a file, so one may be another process's by now. Every process the fake
    starts carries the test's directory (PID_FILE's parent's parent) in its command line, and only
    such a process is killed."""
    try:
        pids = [int(x) for x in pid_file.read_text().split()]
    except (OSError, ValueError):
        return []
    t_end = time.time() + SPAWNED_GRACE
    while any(alive(p) for p in pids) and time.time() < t_end:
        time.sleep(0.05)
    mark = str(pid_file.parent.parent) + os.sep
    leaked = []
    for p in pids:
        if not alive(p):
            continue
        what = command_of(p)
        if what and mark not in what:
            continue   # another process has the pid now
        kind = ("a session holder" if "signal.signal(signal.SIGTERM, term)" in what
                else "a supervisor" if "def stop_at" in what else "a process")
        if not signal_if_ours(p, mark, signal.SIGKILL, os.killpg):
            kind += ", not signaled: ps cannot say what it is, or it has just ended"
        leaked.append("%d (%s)" % (p, kind))
    return leaked


def calls(env, first=None):
    if not env["calls"].exists():
        return []
    out = [json.loads(x) for x in env["calls"].read_text().splitlines()]
    return [c for c in out if first is None or c["argv"][:1] == [first]]


def rows(env):
    return json.loads(env["rows"].read_text()) if env["rows"].exists() else []


def trust(env, *repos):
    (env["cfg"] / ".config.json").write_text(json.dumps(
        {"projects": {str(r): {"hasTrustDialogAccepted": True} for r in repos}}))


def shipped(env):
    env["env"]["SEAM_PROBE_SUITES"] = str(SHIPPED)
    return env


def summary(env):
    run_dir = max((env["state"] / "worktree-takeover").glob("2*"), key=lambda p: p.stat().st_mtime_ns)
    return (run_dir / "summary.txt").read_text()


UUID_A = "aaaaaaaa-1111-2222-3333-444444444444"
UUID_B = "bbbbbbbb-1111-2222-3333-444444444444"


def process_env(fake, tmp_path, records=None, roster="absent", uuid=UUID_A):
    """A ledger naming session `own`, a pid record directory holding RECORDS (name -> dict, or a raw
    string for a file that is not JSON) and a daemon roster ('absent', raw text, or a dict)."""
    ledger = tmp_path / "l.jsonl"
    ledger.write_text(json.dumps({"kind": "session", "name": "own", "id": "abc123", "uuid": uuid}) + "\n")
    rec = tmp_path / "pidrecs"
    rec.mkdir()
    for n, d in (records or {}).items():
        (rec / n).write_text(d if isinstance(d, str) else json.dumps(d))
    ros = tmp_path / "roster.json"
    if roster != "absent":
        ros.write_text(roster if isinstance(roster, str) else json.dumps(roster))
    return {"SEAM_PROBE_RUN": str(ledger), "SEAM_PROBE_PID_RECORDS": str(rec), "SEAM_PROBE_DAEMON_ROSTER": str(ros)}


def own_row(fake, ledger, uuid=UUID_A):
    """The listing row of this run's session `own` (id abc123), under suite `s`'s fixture root, and
    the environment that names that root: a session verb acts on no other row."""
    root = fake["sandbox"] / "seams/s"
    (root / "own").mkdir(parents=True, exist_ok=True)
    fake["rows"].parent.mkdir(parents=True, exist_ok=True)
    fake["rows"].write_text(json.dumps([{"id": "abc123", "sessionId": uuid, "name": sp.run_display("own", ledger),
                                         "cwd": str(root / "own"), "state": "idle"}]))
    fake["env"]["SEAM_PROBE_FIXTURES"] = str(root)


# A python3 as old as macOS's: this suite's interpreter, saying that it is 3.9 and holding no tomllib.
OLD_PYTHON = """\
import json, runpy, sys
argv = sys.argv[1:]
with open({log!r}, "a") as f:
    f.write(json.dumps(argv) + "\\n")
sys.modules["tomllib"] = None
sys.version_info = (3, 9, 6, "final", 0)
sys.version = "3.9.6 (stand-in)"
while argv and argv[0] == "-I":
    argv.pop(0)
if argv[0] == "-c":
    sys.argv = ["-c", *argv[2:]]
    exec(argv[1])
else:
    sys.argv = argv
    runpy.run_path(argv[0], run_name="__main__")
"""


def python3_on_path(fake, tmp_path, body):
    """Put a python3 with this shell BODY first on the PATH of the runs."""
    folder = tmp_path / "other-python"
    folder.mkdir()
    (folder / "python3").write_text("#!/bin/sh\n" + body + "\n")
    (folder / "python3").chmod(0o755)
    fake["env"]["PATH"] = f"{folder}:{fake['env']['PATH']}"


def old_python(fake, tmp_path):
    """Give the runs only a python3 of 3.9. Returns the calls it got, read when asked."""
    log, body = tmp_path / "old-python.log", tmp_path / "old_python.py"
    log.touch()
    body.write_text(OLD_PYTHON.format(log=str(log)))
    python3_on_path(fake, tmp_path, f'exec "{sys.executable}" "{body}" "$@"')
    return lambda: [json.loads(line) for line in log.read_text().splitlines()]


def proc(fake, e):
    return tool(fake, "session", "process", "own", extra_env=e)


EMPTY_ROSTER = {"workers": {}}
LIVE = os.getpid()   # a pid that is alive on Linux and macOS; no procStart, so existence decides


def install_plugin(env, hooks, manifest=None):
    """A worktrunk plugin as Claude Code records an install: installed_plugins.json naming its
    directory, whose hooks/hooks.json holds HOOKS (a WorktreeCreate timeout, or none)."""
    root = env["cfg"] / "plugins/cache/worktrunk/worktrunk/abc123"
    (root / "hooks").mkdir(parents=True, exist_ok=True)
    (root / ".claude-plugin").mkdir(exist_ok=True)
    (root / "hooks/hooks.json").write_text(json.dumps({"hooks": hooks}))
    (root / ".claude-plugin/plugin.json").write_text(json.dumps(manifest or {"name": "worktrunk"}))
    (env["cfg"] / "plugins/installed_plugins.json").write_text(json.dumps(
        {"version": 2, "plugins": {"worktrunk@worktrunk": [{"scope": "user", "installPath": str(root), "version": "abc123"}]}}))
    return root


def create_hook(timeout=None):
    h = {"type": "command", "command": "bash -c 'wt switch --create x'"}
    if timeout is not None:
        h["timeout"] = timeout
    return {"WorktreeCreate": [{"hooks": [h]}]}
