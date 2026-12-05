#!/usr/bin/env -S uv run --script
# /// script
# requires-python = ">=3.12"
# dependencies = ["pytest==8.4.2", "pytest-xdist==3.8.0"]
# ///
"""Tests for seam-probe. Every suite here is a scratch directory of tiny case scripts, and every
fixture lives under a temp sandbox root, so nothing touches a real repository or starts Claude
Code. The worktree-takeover suite this base ships is linted here too."""
import atexit
import importlib.machinery
import importlib.util
import json
import marshal
import re
import os
import shlex
import shutil
import signal
import subprocess
import sys
import tempfile
import textwrap
import time
from pathlib import Path

import pytest

HERE = Path(__file__).resolve().parent
TOOL = HERE.parent / "private_dot_local" / "bin" / "executable_seam-probe"
SHIPPED = HERE.parent / "private_dot_local" / "share" / "seam-probe" / "suites"


def _load():
    loader = importlib.machinery.SourceFileLoader("seam_probe", str(TOOL))
    spec = importlib.util.spec_from_loader("seam_probe", loader)
    mod = importlib.util.module_from_spec(spec)
    sys.modules["seam_probe"] = mod
    loader.exec_module(mod)
    return mod


sp = _load()


def _plain_copy():
    """The tool, started without `uv run --script`: a copy whose first line (the shebang) names the
    Python this suite runs on. That is 3.12 or later, and the tool needs only the standard library,
    so it runs. A launch through the real shebang is one uv process plus one interpreter; this is
    one interpreter. Only line 1 differs, so behavior and line numbers are the tool's own; the tool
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
    e = dict(os.environ, SEAM_PROBE_SUITES=str(suites), SEAM_PROBE_SANDBOX=str(sandbox),
             SEAM_PROBE_STATE=str(state), HOME=os.environ.get("HOME", str(tmp_path)),
             FLEET_SLOT_STATE=str(tmp_path / "fleet-slot"),
             GIT_CONFIG_GLOBAL=str(empty_git), GIT_CONFIG_NOSYSTEM="1",
             # Never the machine's own managed settings: the preflight reads them, and a test must
             # not pass or fail by what the host's /etc/claude-code holds. A directory that is not
             # there has none; a test that needs some writes them under it.
             SEAM_PROBE_MANAGED_SETTINGS_DIR=str(tmp_path / "managed"))
    e.pop("CLAUDECODE", None)
    e.pop("FLEET_SLOT_AS", None)
    return {"suites": suites, "sandbox": sandbox, "state": state, "env": e, "tmp": tmp_path}


def make_suite(env, cases, name="s", extra=""):
    """cases: {id: (bash body, regimes string)}"""
    d = env["suites"] / name
    d.mkdir()
    toml = f'suite = "{name}"\n{extra}\n'
    for cid, (body, regimes) in cases.items():
        toml += CASE.format(id=cid, regimes=regimes)
        (d / f"{cid}.sh").write_text("set -u\nsp=$SEAM_PROBE\n" + textwrap.dedent(body))
    (d / "suite.toml").write_text(toml)
    return d


def tool(env, *args, extra_env=None, cwd=None, timeout=300):
    e = dict(env["env"], **(extra_env or {}))
    return subprocess.run([str(PLAIN), *args], capture_output=True, text=True, env=e, cwd=cwd, timeout=timeout)


# ---- declarations ------------------------------------------------------------------------------

@pytest.mark.parametrize("mutate,needle", [
    (lambda t: t.replace('relies = "r"\n', ""), "`relies` is required"),
    (lambda t: t.replace('plants = [{ id = "p1", expect = "FAIL" }]\n', ""), "at least one plant"),
    (lambda t: t.replace('expect = "FAIL"', 'expect = "PASS"'), "must expect FAIL"),
    (lambda t: t.replace('regimes = ["none"]', 'regimes = ["sandboxed"]'), "`regimes` must be"),
    (lambda t: t.replace("minutes = 1", "minutes = 0"), "`minutes` must be"),
    (lambda t: t + 'flavor = "x"\n', "unknown keys"),
    (lambda t: t + 'fixtures = "a1"\n', "`fixtures` must be a list"),
    (lambda t: t + 'fixtures = ["Bad Name"]\n', "`fixtures` must be a list"),
    (lambda t: t + 'commands = { remove = "wt remove x; ls" }\n', "is compound"),
    (lambda t: t + 'commands = { remove = "git -C a log | head" }\n', "is compound"),
    (lambda t: t.replace('script = "c.sh"', 'script = "missing.sh"'), "is not a file"),
    (lambda t: t + 'helpers = ["missing.sh"]\n', "helper 'missing.sh' is not a file"),
    (lambda t: t + 'helpers = ["../c.sh"]\n', "is not a file in the suite directory"),
    (lambda t: t + 'helpers = "c.sh"\n', "`helpers` must be a list"),
])
def test_lint_refuses(env, mutate, needle):
    d = make_suite(env, {"c": ("", '"none"')})
    (d / "suite.toml").write_text(mutate((d / "suite.toml").read_text()))
    r = tool(env, "lint", "s")
    assert r.returncode == 2 and needle in r.stdout, r.stdout + r.stderr


def test_lint_accepts_a_single_command(env):
    d = make_suite(env, {"c": ("", '"none"')})
    (d / "suite.toml").write_text((d / "suite.toml").read_text() + 'commands = { remove = "wt remove --no-hooks --foreground x" }\n')
    assert tool(env, "lint", "s").returncode == 0


def test_the_real_shebang_runs_the_tool(env):
    """The other tests start a copy with another shebang; this one starts the tool itself, so the
    `uv run --script` entry (its header, Python floor and dependency block) is still exercised."""
    r = subprocess.run([str(TOOL), "lint", "--help"], capture_output=True, text=True, env=env["env"], timeout=120)
    assert r.returncode in (0, 2) and "seam-probe" in r.stdout + r.stderr, r.stdout + r.stderr
    d = make_suite(env, {"c": ("", '"none"')})
    r = subprocess.run([str(TOOL), "lint", "s"], capture_output=True, text=True, env=env["env"], timeout=120)
    assert r.returncode == 0, r.stdout + r.stderr


def test_shipped_suites_lint_clean(env):
    r = tool(env, "lint", extra_env={"SEAM_PROBE_SUITES": str(SHIPPED)})
    assert r.returncode == 0, r.stdout + r.stderr


# ---- verdicts and exit codes -------------------------------------------------------------------

@pytest.mark.parametrize("body,code,shown", [
    ('"$sp" verdict FAIL "it broke"\n', 1, "FAIL"),
    ('"$sp" verdict VOID "control misbehaved"\n', 3, "VOID"),
    ('"$sp" verdict DENIED "classifier"\n', 5, "DENIED"),
    ('"$sp" verdict SKIPPED "no trust"\n', 6, "SKIPPED"),
    ("exit 0\n", 3, "INCONCLUSIVE"),
    ('"$sp" verdict PASS "fine"\n', 4, "NOT-SEEN-RED"),
])
def test_verdict_exit(env, body, code, shown):
    make_suite(env, {"c": (body, '"none"')})
    r = tool(env, "run", "s", "--yes")
    assert r.returncode == code, r.stdout + r.stderr
    assert shown in r.stdout


def test_red_then_pass_is_zero(env):
    body = 'if [ "$SEAM_PROBE_PLANT" = p1 ]; then "$sp" verdict FAIL planted; else "$sp" verdict PASS fine; fi\n'
    d = make_suite(env, {"c": (body, '"none"')})
    r = tool(env, "red", "s", "c", "--yes")
    assert r.returncode == 0 and "RED" in r.stdout, r.stdout + r.stderr
    assert tool(env, "run", "s", "--yes").returncode == 0
    # Changing the case script retires its red.
    (d / "c.sh").write_text((d / "c.sh").read_text() + "# changed\n")
    assert tool(env, "run", "s", "--yes").returncode == 4


def test_a_changed_helper_retires_the_red(env):
    # A case script that sources a helper declares it, so the seen-red record covers what it ran.
    body = ('. "$SEAM_PROBE_SUITE_DIR/lib.sh"\n'
            'if [ "$SEAM_PROBE_PLANT" = p1 ]; then "$sp" verdict FAIL planted; else "$sp" verdict "$(word)" fine; fi\n')
    d = make_suite(env, {"c": (body, '"none"')})
    (d / "suite.toml").write_text((d / "suite.toml").read_text() + 'helpers = ["lib.sh"]\n')
    (d / "lib.sh").write_text("word() { echo PASS; }\n")
    assert tool(env, "lint", "s").returncode == 0
    assert tool(env, "red", "s", "c", "--yes").returncode == 0
    assert tool(env, "run", "s", "--yes").returncode == 0
    (d / "lib.sh").write_text("word() { echo PASS; }\n# changed\n")
    r = tool(env, "run", "s", "--yes")
    assert r.returncode == 4 and "NOT-SEEN-RED" in r.stdout, r.stdout


def test_red_key_includes_versions(env, tmp_path):
    body = 'if [ "$SEAM_PROBE_PLANT" = p1 ]; then "$sp" verdict FAIL planted; else "$sp" verdict PASS fine; fi\n'
    make_suite(env, {"c": (body, '"none"')})
    fake = tmp_path / "bin"
    fake.mkdir()
    (fake / "claude").write_text("#!/bin/sh\necho 9.9.9 '(Claude Code)'\n")
    (fake / "claude").chmod(0o755)
    path_a = {"PATH": f"{fake}:{os.environ['PATH']}"}
    assert tool(env, "red", "s", "c", "--yes", extra_env=path_a).returncode == 0
    assert tool(env, "run", "s", "--yes", extra_env=path_a).returncode == 0
    (fake / "claude").write_text("#!/bin/sh\necho 9.9.10 '(Claude Code)'\n")
    assert tool(env, "run", "s", "--yes", extra_env=path_a).returncode == 4


# ---- red prints the verdict it read; verify pairs a red and a run ------------------------------

PLANT_PASS = ('if [ -n "${SEAM_PROBE_PLANT:-}" ]; then "$sp" verdict FAIL planted; '
              'else "$sp" verdict PASS fine; fi\n')


def versioned_claude(env, *versions):
    """A claude on PATH whose Nth `--version` read answers the Nth version (the last answers every
    read after it), as a Claude Code that updated between two reads would."""
    d = env["tmp"] / "versioned-bin"
    d.mkdir()
    (d / "versions").write_text("\n".join(versions) + "\n")
    (d / "claude").write_text(
        "#!/bin/sh\nf=" + str(d) + "\nn=$(cat $f/n 2>/dev/null || echo 0)\necho $((n + 1)) > $f/n\n"
        'v=$(sed -n "$((n + 1))p" $f/versions)\n[ -n "$v" ] || v=$(tail -n 1 $f/versions)\n'
        'echo "$v (Claude Code)"\n')
    (d / "claude").chmod(0o755)
    return {"PATH": f"{d}:{os.environ['PATH']}"}


@pytest.mark.parametrize("expect,body,shown", [
    ("FAIL", PLANT_PASS, "RED (FAIL, as the plant expects)"),
    ("VOID", 'if [ -n "${SEAM_PROBE_PLANT:-}" ]; then "$sp" verdict VOID planted; else "$sp" verdict PASS fine; fi\n',
     "RED (VOID, as the plant expects)"),
])
def test_red_prints_the_underlying_verdict(env, expect, body, shown):
    d = make_suite(env, {"c": (body, '"none"')})
    (d / "suite.toml").write_text((d / "suite.toml").read_text().replace('expect = "FAIL"', f'expect = "{expect}"'))
    r = tool(env, "red", "s", "c", "--yes")
    assert r.returncode == 0 and shown in r.stdout, r.stdout + r.stderr
    assert shown in (next((env["state"] / "s").glob("2*")) / "summary.txt").read_text()


def verify_results(env):
    p = env["state"] / "s" / "verified.jsonl"
    return [json.loads(x) for x in p.read_text().splitlines()] if p.exists() else []


def test_verify_passes_and_records_when_the_version_holds(env):
    make_suite(env, {"c": (PLANT_PASS, '"none"')})
    extra = versioned_claude(env, "1.2.3")
    r = tool(env, "verify", "s", "c", "--yes", extra_env=extra)
    assert r.returncode == 0, r.stdout + r.stderr
    assert "RED (FAIL, as the plant expects)" in r.stdout and " PASS " in r.stdout and "VERIFIED" in r.stdout, r.stdout
    (rec,) = verify_results(env)
    assert rec["case"] == "c" and rec["claude"] == "1.2.3 (Claude Code)" and rec["exit"] == 0, rec
    # The red it ran counts for the run: a later plain run of the case is not NOT-SEEN-RED.
    assert tool(env, "run", "s", "--yes", extra_env=extra).returncode == 0


@pytest.mark.parametrize("reads,ran_red,ran_run", [
    (("1.2.3", "1.2.4"), False, False),              # between verify's start and its red
    (("1.2.3", "1.2.3", "1.2.4"), True, False),      # between the red and the run
    (("1.2.3", "1.2.3", "1.2.3", "1.2.4"), True, True),  # during the run
])
def test_verify_refuses_when_the_version_changes(env, reads, ran_red, ran_run):
    make_suite(env, {"c": (PLANT_PASS, '"none"')})
    r = tool(env, "verify", "s", "c", "--yes", extra_env=versioned_claude(env, *reads))
    assert r.returncode == 3, r.stdout + r.stderr
    assert "1.2.3 (Claude Code)" in r.stderr and "1.2.4 (Claude Code)" in r.stderr and "REFUSED" in r.stderr, r.stderr
    assert not verify_results(env)
    reds = env["state"] / "s" / "reds.jsonl"
    assert reds.exists() == ran_red
    dirs = sorted((env["state"] / "s").glob("2*"))
    assert len(dirs) == int(ran_red) + int(ran_run)
    if ran_run:
        assert "NOT VERIFIED" in (dirs[-1] / "summary.txt").read_text()


def test_verify_keeps_the_whole_version_string_as_the_key(env):
    # A patch release is a different build: the red of 1.2.3 does not stand for 1.2.4.
    make_suite(env, {"c": (PLANT_PASS, '"none"')})
    assert tool(env, "verify", "s", "c", "--yes", extra_env=versioned_claude(env, "1.2.3")).returncode == 0
    d2 = env["tmp"] / "second"
    d2.mkdir()
    env2 = dict(env, tmp=d2)
    r = tool(env, "run", "s", "--yes", extra_env=versioned_claude(env2, "1.2.4"))
    assert r.returncode == 4 and "NOT-SEEN-RED" in r.stdout, r.stdout


def test_verify_stops_when_the_red_is_not_seen(env):
    make_suite(env, {"c": ('"$sp" verdict PASS blind\n', '"none"')})
    r = tool(env, "verify", "s", "c", "--yes", extra_env=versioned_claude(env, "1.2.3"))
    assert r.returncode == 4 and "BLIND" in r.stdout and not verify_results(env), r.stdout + r.stderr
    assert len(list((env["state"] / "s").glob("2*"))) == 1  # no run followed a red that was not seen


def two_plant_suite(env):
    """A case with plants p1 and p2, each FAIL when planted, PASS otherwise; each plant run leaves a
    marker, so a test reads which plants actually ran."""
    body = ('[ -n "${SEAM_PROBE_PLANT:-}" ] && touch "$MARKS/$SEAM_PROBE_PLANT"\n'
            'if [ -n "${SEAM_PROBE_PLANT:-}" ]; then "$sp" verdict FAIL planted; else "$sp" verdict PASS fine; fi\n')
    d = make_suite(env, {"c": (body, '"none"')})
    toml = (d / "suite.toml").read_text().replace(
        'plants = [{ id = "p1", expect = "FAIL" }]',
        'plants = [{ id = "p1", expect = "FAIL" }, { id = "p2", expect = "FAIL" }]')
    (d / "suite.toml").write_text(toml)
    marks = env["tmp"] / "marks"
    marks.mkdir()
    return {"MARKS": str(marks)}, marks


def test_red_plant_runs_only_the_named_plant(env):
    extra, marks = two_plant_suite(env)
    r = tool(env, "red", "s", "c", "--plant", "p2", "--yes", extra_env=extra)
    assert r.returncode == 0 and "RED" in r.stdout, r.stdout + r.stderr
    assert sorted(p.name for p in marks.iterdir()) == ["p2"]
    reds = [json.loads(l)["plant"] for l in (env["state"] / "s" / "reds.jsonl").read_text().splitlines()]
    assert reds == ["p2"]
    # p1 has no red yet, so a PASS is still NOT-SEEN-RED.
    assert tool(env, "run", "s", "--yes", extra_env=extra).returncode == 4


def test_red_plants_run_separately_add_up(env):
    extra, _ = two_plant_suite(env)
    for p in ("p1", "p2"):
        assert tool(env, "red", "s", "c", "--plant", p, "--yes", extra_env=extra).returncode == 0
    assert tool(env, "run", "s", "--yes", extra_env=extra).returncode == 0


def test_red_plant_repeats_and_keeps_the_declared_order(env):
    extra, marks = two_plant_suite(env)
    r = tool(env, "red", "s", "c", "--plant", "p2", "--plant", "p1", "--yes", extra_env=extra)
    assert r.returncode == 0, r.stdout + r.stderr
    assert sorted(p.name for p in marks.iterdir()) == ["p1", "p2"]
    assert r.stdout.index("plant p1") < r.stdout.index("plant p2"), r.stdout


def test_red_plant_unknown_is_refused_before_anything_runs(env):
    extra, marks = two_plant_suite(env)
    r = tool(env, "red", "s", "c", "--plant", "p3", "--yes", extra_env=extra)
    assert r.returncode == 2, r.stdout + r.stderr
    assert "p3" in r.stderr and "p1, p2" in r.stderr, r.stderr
    assert not list(marks.iterdir())
    assert not (env["state"] / "s").exists() or not list((env["state"] / "s").iterdir())


def test_plant_that_passes_is_blind(env):
    make_suite(env, {"c": ('"$sp" verdict PASS "never fails"\n', '"none"')})
    r = tool(env, "red", "s", "c", "--yes")
    assert r.returncode == 4 and "BLIND" in r.stdout, r.stdout + r.stderr


def test_fail_wins_over_unknowns():
    assert sp.combine([0, 6, 1, 3]) == 1
    assert sp.combine([0, 3, 6]) == 6
    assert sp.combine([]) == 0


def test_second_verdict_for_an_arm_is_refused(env):
    body = '"$sp" verdict --arm a PASS one\n"$sp" verdict --arm a FAIL two && echo SECOND-ACCEPTED\n"$sp" verdict --arm b FAIL other\n'
    make_suite(env, {"c": (body, '"none"')})
    r = tool(env, "run", "s", "--yes")
    run_dir = max((env["state"] / "s").iterdir(), key=lambda p: p.name)
    out = (run_dir / "output-c.txt").read_text()
    assert "SECOND-ACCEPTED" not in out and "already given" in out
    assert r.returncode == 1 and "c/b" in r.stdout and "c/a" in r.stdout


# ---- fixtures and cleanup ----------------------------------------------------------------------

def test_fixture_is_removed_after_the_case(env):
    body = 'repo=$("$sp" fixture repo f1) || exit 1\nprintf "%s\\n" "$repo" > "$SEAM_PROBE_SUITE_DIR/seen"\n"$sp" verdict FAIL x\n'
    d = make_suite(env, {"c": (body, '"none"')})
    tool(env, "run", "s", "--yes")
    repo = Path((d / "seen").read_text().strip())
    assert repo.parent == env["sandbox"] / "seams" / "s" and not repo.exists()
    assert not (repo.parent / "f1.remote.git").exists()


def test_fixture_commits_skip_signing_and_hooks(env):
    body = ('repo=$("$sp" fixture repo f1) || exit 1\n'
            'git -C "$repo" config --get commit.gpgsign > "$SEAM_PROBE_SUITE_DIR/sign"\n'
            'git -C "$repo" log --oneline origin/main > "$SEAM_PROBE_SUITE_DIR/pushed"\n'
            '"$sp" verdict FAIL x\n')
    d = make_suite(env, {"c": (body, '"none"')})
    tool(env, "run", "s", "--yes")
    assert (d / "sign").read_text().strip() == "false"
    assert "fixture" in (d / "pushed").read_text()


def default_sigint():
    # The tool is interrupted as a person's Ctrl-C would, so it starts with SIGINT's default action
    # whatever it inherits: a shell runs a background job with SIGINT ignored, and a suite started
    # that way had the tool ignore the signal and run its case to the end.
    signal.signal(signal.SIGINT, signal.SIG_DFL)


def test_interrupt_cleans_up(env):
    body = 'repo=$("$sp" fixture repo f1) || exit 1\ntouch "$SEAM_PROBE_SUITE_DIR/ready"\nsleep 60\n"$sp" verdict PASS late\n'
    d = make_suite(env, {"c": (body, '"none"')})
    p = subprocess.Popen([str(PLAIN), "run", "s", "--yes"], env=env["env"], stdout=subprocess.PIPE,
                         stderr=subprocess.PIPE, text=True, preexec_fn=default_sigint)
    deadline = time.time() + 60
    while not (d / "ready").exists() and time.time() < deadline:
        time.sleep(0.2)
    assert (d / "ready").exists()
    assert (env["sandbox"] / "seams/s/f1").exists()
    p.send_signal(signal.SIGINT)
    p.communicate(timeout=60)
    assert p.returncode == 130
    assert not (env["sandbox"] / "seams/s/f1").exists()


def test_refuses_to_replace_a_directory_it_did_not_make(env):
    stranger = env["sandbox"] / "seams/s/f1"
    stranger.mkdir(parents=True)
    (stranger / "keep.txt").write_text("not a fixture")
    body = '"$sp" fixture repo f1 || "$sp" verdict INCONCLUSIVE refused\n'
    make_suite(env, {"c": (body, '"none"')})
    r = tool(env, "run", "s", "--yes")
    assert "refused" in r.stdout and (stranger / "keep.txt").exists()


def test_fixture_root_outside_the_sandbox_is_refused(env, tmp_path):
    ledger = tmp_path / "l.jsonl"
    r = tool(env, "fixture", "repo", "f1", extra_env={"SEAM_PROBE_RUN": str(ledger),
                                                      "SEAM_PROBE_FIXTURES": str(tmp_path / "elsewhere")})
    assert r.returncode == 2 and "outside" in r.stderr
    assert not (tmp_path / "elsewhere").exists()


def test_primitive_needs_a_run(env):
    r = tool(env, "verdict", "PASS", "x")
    assert r.returncode == 2 and "SEAM_PROBE_RUN" in r.stderr


# ---- evidence ----------------------------------------------------------------------------------

def test_no_symlink(tmp_path):
    root = tmp_path / "repo"
    (root / ".claude/worktrees").mkdir(parents=True)
    assert sp.prim_no_symlink(str(root), ".claude/worktrees") == 0
    (root / ".claude/worktrees").rmdir()
    (root / "real").mkdir()
    (root / ".claude/worktrees").symlink_to(root / "real")
    assert sp.prim_no_symlink(str(root), ".claude/worktrees") == 1
    other = tmp_path / "repo2"
    other.mkdir()
    (other / ".claude").symlink_to(root / "real")
    assert sp.prim_no_symlink(str(other), ".claude/worktrees") == 1


def test_no_symlink_reports_above_the_root(tmp_path, capsys):
    (tmp_path / "real/.claude/worktrees").mkdir(parents=True)
    (tmp_path / "link").symlink_to(tmp_path / "real")
    assert sp.prim_no_symlink(str(tmp_path / "link"), ".claude/worktrees") == 0
    assert "at or above" in capsys.readouterr().out


# ---- where it may run, and what it prints ------------------------------------------------------

def test_session_case_refused_inside_claude_code(env):
    make_suite(env, {"c": ('"$sp" verdict PASS x\n', '"real"')})
    r = tool(env, "run", "s", "--yes", extra_env={"CLAUDECODE": "1"})
    assert r.returncode == 2 and "plain terminal" in r.stderr
    r = tool(env, "red", "s", "c", "--yes", extra_env={"CLAUDECODE": "1"})
    assert r.returncode == 2


def test_none_regime_runs_inside_claude_code(env):
    make_suite(env, {"c": ('"$sp" verdict FAIL x\n', '"none"')})
    assert tool(env, "run", "s", "--yes", extra_env={"CLAUDECODE": "1"}).returncode == 1


def test_no_terminal_without_yes_is_refused(env):
    make_suite(env, {"c": ('"$sp" verdict PASS x\n', '"none"')})
    r = subprocess.run([str(PLAIN), "run", "s"], capture_output=True, text=True, env=env["env"],
                       stdin=subprocess.DEVNULL, timeout=60)
    assert r.returncode == 2 and "--yes" in r.stderr


def test_summary_names_no_path(env):
    body = '"$sp" verdict FAIL "saw $HOME/secret-place and $SEAM_PROBE_FIXTURES/f1"\n'
    make_suite(env, {"c": (body, '"none"')})
    tool(env, "run", "s", "--yes")
    run_dir = max((env["state"] / "s").iterdir(), key=lambda p: p.name)
    summary = (run_dir / "summary.txt").read_text()
    assert env["env"]["HOME"] not in summary and "<fixtures>/f1" in summary and "~/secret-place" in summary
    rec = json.loads((run_dir / "results.jsonl").read_text().splitlines()[0])
    assert rec["case"] == "c" and rec["arms"][0]["verdict"] == "FAIL" and "version_claude" in rec


def test_terminal_shows_real_paths_and_summary_stays_sanitized(env):
    body = ('repo=$("$sp" fixture repo f1) || exit 1\n'
            '"$sp" verdict SKIPPED "needs cd $repo && claude"\n')
    make_suite(env, {"c": (body, '"none"')})
    r = tool(env, "run", "s", "--yes")
    real = str(env["sandbox"] / "seams/s/f1")
    assert f"cd {real} && claude" in r.stdout and "<fixtures>" not in r.stdout, r.stdout
    run_dir = max((env["state"] / "s").iterdir(), key=lambda p: p.name)
    summary = (run_dir / "summary.txt").read_text()
    assert "cd <fixtures>/f1 && claude" in summary and str(env["sandbox"]) not in summary


KEEP = '''\
repo=$("$sp" fixture repo f1) || exit 1
"$sp" fixture keep "$repo" >/dev/null
"$sp" verdict SKIPPED x
'''


@pytest.mark.parametrize("verb", ["run", "red"])
def test_start_inside_the_fixture_tree_is_refused_before_anything_is_deleted(env, verb):
    make_suite(env, {"c": (KEEP, '"none"')})
    assert tool(env, "run", "s", "--yes").returncode == 6
    kept = env["sandbox"] / "seams/s/f1"
    assert (kept / ".git").exists()
    args = ["run", "s", "--yes"] if verb == "run" else ["red", "s", "c", "--yes"]
    for here in (kept, env["sandbox"] / "seams/s", kept / ".git"):
        r = tool(env, *args, cwd=here)
        assert r.returncode == 2 and "Traceback" not in r.stderr, r.stderr
        assert len(r.stderr.strip().splitlines()) == 1 and "cd out" in r.stderr and str(here) in r.stderr
        assert (kept / ".git").exists()  # the rebuild never started
    r = tool(env, *args, cwd=env["tmp"])
    assert "Traceback" not in r.stderr and "inside the fixture tree" not in r.stderr


def test_start_inside_the_fixture_tree_through_a_symlink_is_refused(env):
    make_suite(env, {"c": (KEEP, '"none"')})
    tool(env, "run", "s", "--yes")
    link = env["tmp"] / "link"
    link.symlink_to(env["sandbox"] / "seams/s/f1")
    r = subprocess.run(["sh", "-c", 'cd "$1" && exec "$2" "$3" run s --yes', "sh", str(link), sys.executable, str(TOOL)],
                       capture_output=True, text=True, env=env["env"], timeout=60)
    assert r.returncode == 2 and "inside the fixture tree" in r.stderr, r.stderr


def test_start_with_an_unreadable_directory_is_refused(env):
    make_suite(env, {"c": (KEEP, '"none"')})
    r = subprocess.run(["sh", "-c", 'mkdir gone && cd gone && rmdir ../gone && exec "$1" "$2" run s --yes', "sh", sys.executable, str(TOOL)],
                       capture_output=True, text=True, env=env["env"], cwd=env["tmp"], timeout=60)
    assert r.returncode == 2 and "Traceback" not in r.stderr and "cannot be read" in r.stderr, r.stderr


def test_trust_prints_a_copyable_block_per_declared_fixture(env):
    make_suite(env, {"c": ("", '"real"'), "d": ("", '"none"')})
    toml = env["suites"] / "s/suite.toml"
    t = toml.read_text().replace('script = "c.sh"\n', 'script = "c.sh"\nfixtures = ["a1", "b2"]\n')
    toml.write_text(t.replace('script = "d.sh"\n', 'script = "d.sh"\nfixtures = ["none-only"]\n'))
    r = tool(env, "trust", "s")
    assert r.returncode == 0, r.stderr
    for n in ("a1", "b2"):
        q = str(env["sandbox"] / "seams/s" / n)
        assert f"  cd {q} && claude\n  wt -C {q} config approvals add\n" in r.stdout, r.stdout
    assert "none-only" not in r.stdout and "<that repository>" not in r.stdout


def test_trust_says_a_fixture_exists_only_after_a_first_run(env):
    make_suite(env, {"c": ("", '"real"')})
    toml = env["suites"] / "s/suite.toml"
    toml.write_text(toml.read_text().replace('script = "c.sh"\n', 'script = "c.sh"\nfixtures = ["a1", "b2"]\n'))
    built = env["sandbox"] / "seams/s/a1"
    built.mkdir(parents=True)
    r = tool(env, "trust", "s")
    assert r.returncode == 0, r.stderr
    assert "\nb2 (not there yet: it exists after a first `seam-probe run s`" in r.stdout, r.stdout
    assert "\na1:\n" in r.stdout and r.stdout.count("not there yet") == 1, r.stdout


def test_trust_quotes_a_path_with_a_space(env, tmp_path):
    make_suite(env, {"c": ("", '"real"')})
    toml = env["suites"] / "s/suite.toml"
    toml.write_text(toml.read_text().replace('script = "c.sh"\n', 'script = "c.sh"\nfixtures = ["a1"]\n'))
    sb = tmp_path / "with space"
    sb.mkdir()
    r = tool(env, "trust", "s", extra_env={"SEAM_PROBE_SANDBOX": str(sb)})
    assert f"cd '{sb}/seams/s/a1' && claude" in r.stdout, r.stdout


def test_shipped_cases_declare_their_fixtures():
    import tomllib
    data = tomllib.loads((SHIPPED / "worktree-takeover/suite.toml").read_text())
    assert {c["id"]: c["fixtures"] for c in data["case"]} == {
        "no-symlink": ["clean", "planted"], "local-md": ["lmd"], "claude-worktree": ["wtc"],
        "exempt-remove": ["exr"], "bootstrap-timeout": ["btm"]}


def test_heavy_case_waits_for_the_slot(env, tmp_path):
    d = make_suite(env, {"c": ('"$sp" verdict PASS x\n', '"none"')})
    (d / "suite.toml").write_text((d / "suite.toml").read_text() + "heavy = true\n")
    fake = tmp_path / "bin"
    fake.mkdir()
    (fake / "fleet-slot").write_text("#!/bin/sh\necho 'held by someone-else'\nexit 1\n")
    (fake / "fleet-slot").chmod(0o755)
    r = tool(env, "run", "s", "--yes", extra_env={"PATH": f"{fake}:{os.environ['PATH']}"})
    assert r.returncode == 6 and "someone-else" in r.stdout


# ---- the state directory -----------------------------------------------------------------------

def test_unwritable_state_directory_is_refused(env, tmp_path):
    make_suite(env, {"c": ('"$sp" verdict PASS x\n', '"none"')})
    blocker = tmp_path / "a-file"
    blocker.write_text("not a directory")
    for args in (("run", "s", "--yes"), ("red", "s", "c", "--yes")):
        r = tool(env, *args, extra_env={"SEAM_PROBE_STATE": str(blocker / "state")})
        assert r.returncode == 2, r.stdout + r.stderr
        assert "SEAM_PROBE_STATE" in r.stderr and "Traceback" not in r.stderr
        assert len(r.stderr.strip().splitlines()) == 1, r.stderr


# ---- sessions, against a fake claude -----------------------------------------------------------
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
                os.kill(pid, signal.SIGTERM)
                t_end = time.time() + 2
                while time.time() < t_end:
                    try: os.kill(pid, 0)
                    except ProcessLookupError: break
                    time.sleep(0.02)
                else:
                    os.kill(pid, signal.SIGKILL)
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
    # FAKE_CLAUDE_RM_KEEP (["terminal"], matched on the display name): rm succeeds and leaves the row.
    if any("seam-probe-%s-" % k in (r.get("name") or "") for r in rows if r["id"] == argv[1] for k in json.loads(os.environ.get("FAKE_CLAUDE_RM_KEEP", "[]"))):
        print("removed"); sys.exit(0)
    gone_f = st / "removed.json"
    gone = json.loads(gone_f.read_text()) if gone_f.exists() else []
    gone += [r for r in rows if r["id"] == argv[1]]; gone_f.write_text(json.dumps(gone))   # the transcript outlives the row
    rows[:] = [r for r in rows if r["id"] != argv[1]]; save(); print("removed"); sys.exit(0)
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
        def g(*a, where=None):
            return subprocess.run([shutil.which("git"), "-C", str(where or here), *a], capture_output=True, text=True)
        def new_wt(n):
            wtp = here / ".claude/worktrees" / n
            r = g("worktree", "add", "-q", "-b", "worktree-" + n, str(wtp), "origin/HEAD")
            return wtp, r
        for line in text.splitlines():
            m = re.match(r"^\d+\. (\w+): (.*)$", line)
            if halt[0]: break
            if not m or (skip and re.search(skip, line)): continue
            tname, arg = m.group(1), m.group(2)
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
                else:
                    wtp, r = new_wt(inp["name"])
                    if r.returncode:
                        call(tname, inp, r.stderr, True); continue
                    cwd[0], entered[0] = wtp, (wtp, True)
                call(tname, inp, f"Switched to worktree {cwd[0]}")
            elif tname == "ExitWorktree":
                if not entered[0]:
                    call(tname, inp, "No worktree session is active"); continue
                wtp, made = entered[0]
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
                cm = re.search(r"DONE: (.*)$", inp["prompt"])
                subprocess.run(["sh", "-c", cm.group(1)], cwd=wtp, capture_output=True, check=False)
                call(tname, inp, "DONE")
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
                 "kind": "background", "startedAt": len(rows)}); save()
    if halt[0]: rows[-1]["state"] = "blocked"; save()
    t = Path(os.environ["CLAUDE_CONFIG_DIR"]) / "projects" / re.sub(r"[^A-Za-z0-9]", "-", str(run_in))
    t.mkdir(parents=True, exist_ok=True)
    clock_dir = os.environ.get("FAKE_CLOCK_DIR")
    t_launch = float(Path(clock_dir, "t").read_text()) if clock_dir else time.time()
    lines = [{"type": "user", "message": {"content": prompt}}, *lines_,
             {"type": "assistant", "message": {"content": [{"type": "text", "text": os.environ.get("FAKE_CLAUDE_REPLY", "DONE")}]}}]
    # Every line carries its time, as Claude Code writes it (ISO 8601 UTC, 2.1.330).
    stamp = time.strftime("%Y-%m-%dT%H:%M:%S", time.gmtime(t_launch)) + ".%03dZ" % (t_launch % 1 * 1000)
    (t / (u + ".jsonl")).write_text("".join(json.dumps({**x, "timestamp": stamp}) + "\n" for x in lines))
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
                       "SEAM_PROBE_SESSION_WAIT": "10", "SEAM_PROBE_SETUP_WAIT": "1"})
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
    unless something ends them: 130 were once found on one Mac, up to a day old."""
    try:
        pids = [int(x) for x in pid_file.read_text().split()]
    except (OSError, ValueError):
        return []
    t_end = time.time() + SPAWNED_GRACE
    while any(alive(p) for p in pids) and time.time() < t_end:
        time.sleep(0.05)
    leaked = []
    for p in pids:
        if not alive(p):
            continue
        try:
            what = subprocess.run(["ps", "-ww", "-o", "command=", "-p", str(p)], capture_output=True, text=True).stdout
        except OSError:
            what = ""
        kind = ("a session holder" if "signal.signal(signal.SIGTERM, term)" in what
                else "a supervisor" if "def stop_at" in what else "a process")
        leaked.append("%d (%s)" % (p, kind))
        try:
            os.killpg(p, signal.SIGKILL)
        except (ProcessLookupError, PermissionError):
            pass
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


LAUNCH = 'repo=$("$sp" fixture repo f1) || exit 1\n'


@pytest.mark.parametrize("regime", ["real", "bare", "candidate"])
def test_launch_argument_shapes(fake, regime, tmp_path):
    src = tmp_path / "src"
    (src / "private_dot_local/bin").mkdir(parents=True)
    (src / sp.CANDIDATE_HOOK).write_text("#!/bin/sh\n")
    body = LAUNCH + (f'"$sp" session launch s1 --regime {regime} --cwd "$repo" --add-dir "$repo" '
                     f'--allow Bash --candidate-source {src} -- "--not a flag"\n"$sp" verdict FAIL x\n')
    make_suite(fake, {"c": (body, f'"{regime}"')})
    tool(fake, "run", "s", "--yes")
    (launch,) = [c for c in calls(fake) if "--bg" in c["argv"]]
    a = launch["argv"]
    assert a[-2:] == ["--", "--not a flag"], a
    assert a[a.index("--model") + 1] == "haiku" and "--add-dir" in a[:a.index("--")]
    if regime == "real":
        assert "--setting-sources" not in a and "--settings" not in a and launch["project_settings"] is None
    else:
        assert a[a.index("--setting-sources") + 1] == "project"
        ps = launch["project_settings"]
        assert ps["worktree"] == {"bgIsolation": "none"}
        assert ps["sandbox"] == {"enabled": True, "allowUnsandboxedCommands": False}
        hooks = json.dumps(ps.get("hooks", {}))
        if regime == "candidate":
            assert str(src.resolve() / sp.CANDIDATE_HOOK) in hooks
            assert ps["enabledPlugins"] == {"worktrunk@worktrunk": True}
        else:
            assert "hooks" not in ps and "enabledPlugins" not in ps


def test_a_session_left_under_the_fixtures_stops_a_run_before_it_starts_anything(fake):
    make_suite(fake, {"c": (LAUNCH + '"$sp" session launch s1 --regime real --cwd "$repo" -- go\n"$sp" verdict FAIL x\n', '"real"')})
    left = fake["sandbox"] / "seams/s/f1/.claude/worktrees/sp-own"
    fake["rows"].parent.mkdir(parents=True, exist_ok=True)
    fake["rows"].write_text(json.dumps([
        {"id": "4376eeab", "sessionId": "u1", "name": "x", "cwd": str(left), "state": "stopped"},
        {"id": "aaaa1111", "sessionId": "u2", "name": "y", "cwd": str(fake["tmp"]), "state": "working"}]))
    for verb in (["run", "s", "--yes"], ["red", "s", "c", "--yes"]):
        r = tool(fake, *verb)
        assert r.returncode == 2 and "Traceback" not in r.stderr, r.stderr
        assert "claude stop 4376eeab && claude rm 4376eeab" in r.stderr and "aaaa1111" not in r.stderr, r.stderr
        assert not calls(fake, "--bg") and not (fake["sandbox"] / "seams/s/f1").exists()


def test_an_unreadable_listing_stops_a_run_that_starts_sessions(fake):
    make_suite(fake, {"c": (LAUNCH + '"$sp" verdict FAIL x\n', '"real"')})
    r = tool(fake, "run", "s", "--yes", extra_env={"FAKE_CLAUDE_AGENTS": "fail"})
    assert r.returncode == 2 and "agents listing cannot be read" in r.stderr, r.stderr
    assert not (fake["sandbox"] / "seams/s/f1").exists()


def test_a_none_regime_run_reads_no_listing(fake):
    make_suite(fake, {"c": ('"$sp" verdict FAIL x\n', '"none"')})
    tool(fake, "run", "s", "--yes")
    assert not calls(fake, "agents")


def test_claude_calls_never_inherit_the_callers_directory(fake):
    # The case script deletes the directory the tool was started in, as a rebuild of a fixture the
    # caller stood in once did; every claude call after that, cleanup's included, must still start
    # from a directory that exists, or the real claude refuses and the session is left behind.
    here = fake["tmp"] / "callers-dir"
    here.mkdir()
    body = (LAUNCH + '"$sp" session launch s1 --regime real --cwd "$repo" -- go\n'
            '"$sp" session ask a1 --regime real --cwd "$repo" -- hi >/dev/null\n'
            'rmdir "$SEAM_PROBE_CALLER_PWD"\n"$sp" verdict FAIL x\n')
    make_suite(fake, {"c": (body, '"real"')})
    r = tool(fake, "run", "s", "--yes", cwd=here)
    assert "CLEANUP-FAILED" not in r.stdout and rows(fake) == [], r.stdout + r.stderr
    assert not here.exists()
    assert all(c["cwd"] != str(here) for c in calls(fake)), [c for c in calls(fake) if c["cwd"] == str(here)]
    assert [c["argv"][0] for c in calls(fake) if c["argv"][0] in ("stop", "rm")] == ["stop", "rm"]


def test_the_callers_directory_read_at_the_start_reaches_the_case(env):
    here = env["tmp"] / "start-here"
    here.mkdir()
    make_suite(env, {"c": ('"$sp" verdict FAIL "from $SEAM_PROBE_CALLER_PWD"\n', '"none"')})
    r = tool(env, "run", "s", "--yes", cwd=here)
    assert f"from {here.resolve()}" in r.stdout, r.stdout


def test_skipped_reason_names_a_copyable_command_for_a_path_with_a_space(fake, tmp_path):
    sb = tmp_path / "with space"
    sb.mkdir()
    shipped(fake)
    r = tool(fake, "run", "worktree-takeover", "exempt-remove", "--yes", extra_env={"SEAM_PROBE_SANDBOX": str(sb)})
    shown = str(sb / "seams/worktree-takeover/exr").replace(" ", "\\ ")
    assert r.returncode == 6 and f"cd {shown} && claude" in r.stdout, r.stdout


def test_launch_names_a_model(fake):
    body = LAUNCH + '"$sp" session launch s1 --regime real --cwd "$repo" --model sonnet -- go\n"$sp" verdict FAIL x\n'
    make_suite(fake, {"c": (body, '"real"')})
    tool(fake, "run", "s", "--yes")
    (launch,) = [c for c in calls(fake) if "--bg" in c["argv"]]
    assert launch["argv"][launch["argv"].index("--model") + 1] == "sonnet"


def test_launch_outside_the_fixtures_is_refused(fake, tmp_path):
    body = f'"$sp" session launch s1 --regime real --cwd {tmp_path} -- go; echo "rc=$?" > "$SEAM_PROBE_SUITE_DIR/rc"\n"$sp" verdict FAIL x\n'
    d = make_suite(fake, {"c": (body, '"real"')})
    tool(fake, "run", "s", "--yes")
    assert (d / "rc").read_text().strip() == "rc=2" and not [c for c in calls(fake) if c["argv"] != ["--version"] and c["argv"][0] != "agents"]


def test_settings_file_outside_the_fixtures_is_refused(fake, tmp_path):
    fixtures = fake["sandbox"] / "seams/s"
    fixtures.mkdir(parents=True)
    outside = tmp_path / "outside"
    outside.mkdir()
    (fixtures / "escape").symlink_to(outside)
    e = {"SEAM_PROBE_RUN": str(tmp_path / "l.jsonl"), "SEAM_PROBE_FIXTURES": str(fixtures)}
    for target in (outside / "settings.json", fixtures / "escape/settings.json", fixtures / "../settings.json"):
        r = tool(fake, "fixture", "settings", str(target), "{}", extra_env=e)
        assert r.returncode == 2 and "outside the run's fixture directory" in r.stderr, (target, r.stderr)
    assert not list(outside.iterdir()) and not (fake["sandbox"] / "seams/settings.json").exists()
    r = tool(fake, "fixture", "settings", str(fixtures / "ok.json"), '{"a": 1}', extra_env=e)
    assert r.returncode == 0 and json.loads((fixtures / "ok.json").read_text()) == {"a": 1}


STOP = LAUNCH + ('"$sp" session launch s1 --regime real --cwd "$repo" -- go\n'
                 '"$sp" session stop s1 > "$SEAM_PROBE_SUITE_DIR/stop.out"; echo "$?" > "$SEAM_PROBE_SUITE_DIR/stop"\n'
                 '"$sp" verdict FAIL x\n')


def test_stop_is_confirmed_against_the_listing(fake):
    d = make_suite(fake, {"c": (STOP, '"real"')})
    tool(fake, "run", "s", "--yes")
    assert (d / "stop").read_text().strip() == "0" and "stop confirmed" in (d / "stop.out").read_text()


def stop_records(fake, tmp_path):
    recs = tmp_path / "pidrecs"
    recs.mkdir()
    roster = tmp_path / "roster.json"
    roster.write_text(json.dumps({"workers": {}}))
    return {"SEAM_PROBE_PID_RECORDS": str(recs), "SEAM_PROBE_DAEMON_ROSTER": str(roster),
            "FAKE_CLAUDE_LIVE_PID": str(os.getpid())}


def test_stop_is_confirmed_by_the_process_when_the_listing_still_says_working(fake, tmp_path):
    # Measured: a session holding a pending scheduled job stayed `working` in the active listing
    # after `claude stop`, so a listing-only check never confirmed it. Its process is read too.
    d = make_suite(fake, {"c": (STOP, '"real"')})
    r = tool(fake, "run", "s", "--yes", extra_env={**stop_records(fake, tmp_path), "FAKE_CLAUDE_STOP": "listing-stays"})
    out = (d / "stop.out").read_text()
    assert (d / "stop").read_text().strip() == "0" and "stop confirmed" in out and "state=working" in out, out
    assert "process: no process" in out, out
    run_dir = max((fake["state"] / "s").iterdir(), key=lambda p: p.name)
    assert "process: no process" in (run_dir / "cleanup-c.txt").read_text()


def test_a_stop_whose_process_stays_is_not_confirmed(fake, tmp_path):
    d = make_suite(fake, {"c": (STOP, '"real"')})
    tool(fake, "run", "s", "--yes", extra_env={**stop_records(fake, tmp_path), "FAKE_CLAUDE_STOP": "ignore"})
    out = (d / "stop.out").read_text()
    assert (d / "stop").read_text().strip() == "3" and "process: process present" in out, out


def test_a_session_read_as_live_by_its_row_takes_no_active_listing_read(fake):
    # Each liveness read once started `claude agents --json` twice, with and without --all; the
    # active read can only add `live`, so a row whose state already says live needs no second read.
    # The stop is ignored, so every read of the session, its cleanup's included, finds it working.
    d = make_suite(fake, {"c": (STOP, '"real"')})
    tool(fake, "run", "s", "--yes", extra_env={"FAKE_CLAUDE_STOP": "ignore"})
    assert (d / "stop").read_text().strip() == "3", (d / "stop.out").read_text()
    reads = [c["argv"] for c in calls(fake, "agents")]
    assert reads and all("--all" in a for a in reads), reads
    assert "in the active listing: not read" in (d / "stop.out").read_text()


def test_a_session_only_the_active_listing_shows_live_is_not_confirmed_stopped(fake):
    # The active read is still made for a row that reads stopped: there it alone can say live.
    d = make_suite(fake, {"c": (STOP, '"real"')})
    tool(fake, "run", "s", "--yes", extra_env={"FAKE_CLAUDE_ACTIVE": "all"})
    out = (d / "stop.out").read_text()
    assert (d / "stop").read_text().strip() == "3" and "state=stopped" in out, out
    assert "in the active listing: 1" in out, out


def test_unconfirmed_stop_is_inconclusive(fake):
    d = make_suite(fake, {"c": (STOP, '"real"')})
    tool(fake, "run", "s", "--yes", extra_env={"FAKE_CLAUDE_STOP": "ignore"})
    assert (d / "stop").read_text().strip() == "3" and "INCONCLUSIVE" in (d / "stop.out").read_text()


def test_resume_reports_the_same_id_or_a_copy(fake):
    body = LAUNCH + ('"$sp" session launch s1 --regime real --cwd "$repo" -- go\n'
                     '"$sp" session resume s1 --prompt again > "$SEAM_PROBE_SUITE_DIR/out"; echo "$?" > "$SEAM_PROBE_SUITE_DIR/rc"\n'
                     '"$sp" verdict FAIL x\n')
    d = make_suite(fake, {"c": (body, '"real"')})
    tool(fake, "run", "s", "--yes")
    assert (d / "rc").read_text().strip() == "0" and "same id" in (d / "out").read_text()
    (resume,) = [c for c in calls(fake) if "--resume" in c["argv"]]
    a = resume["argv"]
    assert a[:3] == ["--bg", "--resume", a[2]] and sp.UUID_RE.match(a[2]) and a[3:] == ["--", "again"]
    launch = next(c for c in calls(fake) if "--bg" in c["argv"] and "--resume" not in c["argv"])
    assert resume["cwd"] == launch["cwd"]
    tool(fake, "run", "s", "--yes", extra_env={"FAKE_CLAUDE_RESUME": "copy"})
    assert (d / "rc").read_text().strip() == "1" and "new id" in (d / "out").read_text()
    assert rows(fake) == []  # the copy was removed at cleanup too
    # A copy is not the same session even when the id it prints matches.
    tool(fake, "run", "s", "--yes", extra_env={"FAKE_CLAUDE_RESUME": "copy-same-id"})
    assert (d / "rc").read_text().strip() == "1" and "mentions a copy" in (d / "out").read_text()


def test_resume_runs_from_the_sessions_own_directory(fake):
    """A --worktree session works in its worktree, so its wake is issued from there."""
    body = LAUNCH + ('"$sp" session launch s1 --regime real --cwd "$repo" --worktree w1 -- go\n'
                     '"$sp" session resume s1\n"$sp" verdict FAIL x\n')
    make_suite(fake, {"c": (body, '"real"')})
    tool(fake, "run", "s", "--yes")
    (resume,) = [c for c in calls(fake) if "--resume" in c["argv"]]
    assert resume["cwd"].endswith("/.worktrees/w1") and resume["argv"] == resume["argv"][:3]


def test_rm_keeps_its_whole_output(fake):
    body = LAUNCH + ('"$sp" session launch s1 --regime real --cwd "$repo" -- go\n'
                     '"$sp" session rm s1 > "$SEAM_PROBE_SUITE_DIR/out"; echo "$?" > "$SEAM_PROBE_SUITE_DIR/rc"\n'
                     '"$sp" verdict FAIL x\n')
    d = make_suite(fake, {"c": (body, '"real"')})
    tool(fake, "run", "s", "--yes", extra_env={"FAKE_CLAUDE_RM": "refuse-once"})
    assert (d / "rc").read_text().strip() == "1" and "wt-0042" in (d / "out").read_text()
    run_dir = max((fake["state"] / "s").iterdir(), key=lambda p: p.name)
    assert "--force-remove-worktree wt-0042" in (run_dir / "session-c-s1-rm.txt").read_text()


CLEAN = LAUNCH + ('"$sp" session launch s1 --regime real --cwd "$repo" -- go\n'
                  'printf "%s\\n" "$repo" > "$SEAM_PROBE_SUITE_DIR/repo"\n"$sp" verdict FAIL x\n')


def test_cleanup_stops_and_removes_every_session(fake):
    d = make_suite(fake, {"c": (CLEAN, '"real"')})
    r = tool(fake, "run", "s", "--yes", extra_env={"FAKE_CLAUDE_RM": "refuse-once"})
    rms = [c["argv"] for c in calls(fake, "rm")]
    assert len(rms) == 2 and rms[1][2:] == ["--force-remove-worktree", "wt-0042"], rms
    assert rows(fake) == [] and "CLEANUP-FAILED" not in r.stdout
    assert [c["argv"][1] for c in calls(fake, "stop")] == [rms[0][1]]


def test_cleanup_retries_while_a_refusal_names_a_new_flag(fake):
    make_suite(fake, {"c": (CLEAN, '"real"')})
    r = tool(fake, "run", "s", "--yes", extra_env={"FAKE_CLAUDE_RM": "escalate"})
    rms = [c["argv"][2:] for c in calls(fake, "rm")]
    pairs = [sorted(zip(a[::2], a[1::2])) for a in rms]
    assert pairs == [[], [("--discard-unpushed", "dp-1")],
                     [("--discard-unpushed", "dp-1"), ("--force-remove-worktree", "wt-9")]], rms
    assert rows(fake) == [] and "CLEANUP-FAILED" not in r.stdout, r.stdout
    run_dir = max((fake["state"] / "s").iterdir(), key=lambda p: p.name)
    log = (run_dir / "cleanup-c.txt").read_text()
    assert sum(l.startswith("  claude rm ") for l in log.splitlines()) == 3, log


def test_cleanup_retry_is_bounded(fake):
    make_suite(fake, {"c": (CLEAN, '"real"')})
    r = tool(fake, "run", "s", "--yes", extra_env={"FAKE_CLAUDE_RM": "never"})
    # Each refusal names a value not yet passed, so only the bound stops it: the first call and three retries.
    assert len(calls(fake, "rm")) == 4, [c["argv"] for c in calls(fake, "rm")]
    assert "CLEANUP-FAILED" in r.stdout, r.stdout


def test_cleanup_keeps_each_transcript_in_the_results_directory(fake):
    body = CLEAN.replace('"$sp" verdict FAIL x\n',
                         'u=$(sed -n "s/.*\\"uuid\\": \\"\\([0-9a-f-]*\\)\\".*/\\1/p" "$SEAM_PROBE_RUN" | tail -1)\n'
                         'f=$(ls "$CLAUDE_CONFIG_DIR"/projects/*/"$u".jsonl | head -1)\n'
                         'mkdir "${f%.jsonl}"; echo side > "${f%.jsonl}/side.txt"\n"$sp" verdict FAIL x\n')
    make_suite(fake, {"c": (body, '"real"')})
    projects = fake["cfg"] / "projects"
    r = tool(fake, "run", "s", "--yes")
    run_dir = max((fake["state"] / "s").iterdir(), key=lambda p: p.name)
    kept = run_dir / "transcript-c-s1.jsonl"
    assert kept.is_file() and "tool_use" in kept.read_text() or kept.stat().st_size > 0, list(run_dir.iterdir())
    assert (run_dir / "transcript-c-s1" / "side.txt").read_text() == "side\n"
    assert not list(projects.glob("*/*.jsonl")) and not [p for p in projects.glob("*/*") if p.is_dir()]
    assert "transcript kept: " in (run_dir / "cleanup-c.txt").read_text()
    text = (run_dir / "summary.txt").read_text()
    assert str(run_dir) not in text and str(fake["sandbox"]) not in text 


def test_cleanup_removes_transcripts_only_under_fixture_keys(fake):
    d = make_suite(fake, {"c": (CLEAN, '"real"')})
    # The same session id under a project that is not a fixture is never touched.
    tool(fake, "run", "s", "--yes")
    projects = fake["cfg"] / "projects"
    repo = Path((d / "repo").read_text().strip())
    assert not list(projects.glob(f"{sp.project_key(repo)}/*.jsonl"))
    # Second run: plant a stranger's copy of the next session's transcript elsewhere, by hooking rows.
    stranger = projects / "-home-someone-else"
    stranger.mkdir(parents=True)
    body = CLEAN.replace('"$sp" verdict FAIL x\n',
                         'u=$("$sp" session stop s1 >/dev/null; sed -n "s/.*\\"uuid\\": \\"\\([0-9a-f-]*\\)\\".*/\\1/p" "$SEAM_PROBE_RUN" | tail -1)\n'
                         f'cp "$(ls {projects}/*/"$u".jsonl | head -1)" {stranger}/"$u".jsonl\n"$sp" verdict FAIL x\n')
    (d / "c.sh").write_text("set -u\nsp=$SEAM_PROBE\n" + body)
    tool(fake, "run", "s", "--yes")
    left = list(projects.glob("*/*.jsonl"))
    assert [p.parent for p in left] == [stranger], left


def test_interrupt_stops_and_removes_sessions(fake):
    body = LAUNCH + '"$sp" session launch s1 --regime real --cwd "$repo" -- go\ntouch "$SEAM_PROBE_SUITE_DIR/ready"\nsleep 60\n"$sp" verdict PASS late\n'
    d = make_suite(fake, {"c": (body, '"real"')})
    p = subprocess.Popen([str(PLAIN), "run", "s", "--yes"], env=fake["env"], stdout=subprocess.PIPE,
                         stderr=subprocess.PIPE, text=True, preexec_fn=default_sigint)
    deadline = time.time() + 60
    while not (d / "ready").exists() and time.time() < deadline:
        time.sleep(0.2)
    assert (d / "ready").exists() and len(rows(fake)) == 1
    p.send_signal(signal.SIGINT)
    p.communicate(timeout=60)
    assert p.returncode == 130
    assert rows(fake) == [] and len(calls(fake, "rm")) == 1


def test_session_ask_runs_headless_with_tools_off(fake):
    body = LAUNCH + ('printf "x SPROBE-ROOT-ab12\\n" > "$repo/CLAUDE.md"\n'
                     'out=$("$sp" session ask a1 --regime real --cwd "$repo" -- "--list them")\n'
                     'echo "$?" > "$SEAM_PROBE_SUITE_DIR/rc"\n'
                     '"$sp" evidence codeword "$out" SPROBE-ROOT-ab12 > "$SEAM_PROBE_SUITE_DIR/seen"\n'
                     '"$sp" evidence codeword a1 SPROBE-ROOT-ab12 >> "$SEAM_PROBE_SUITE_DIR/seen"\n'
                     '"$sp" verdict FAIL x\n')
    d = make_suite(fake, {"c": (body, '"real"')})
    tool(fake, "run", "s", "--yes")
    (ask,) = calls(fake, "-p")
    a = ask["argv"]
    assert a[-2:] == ["--tools", ""] and "--list them" not in a and ask["stdin"].strip() == "--list them"
    assert a[a.index("--model") + 1] == "haiku" and "--no-session-persistence" in a
    assert (d / "rc").read_text().strip() == "0" and (d / "seen").read_text().count("seen: ") == 2
    tool(fake, "run", "s", "--yes", extra_env={"FAKE_CLAUDE_REFUSE": "1"})
    assert (d / "rc").read_text().strip() == "4"


def test_prompt_is_built_from_the_declared_commands(fake):
    d = make_suite(fake, {"c": ('"$sp" prompt one two "dir=/a b" > "$SEAM_PROBE_SUITE_DIR/p"\n'
                                '"$sp" prompt one > "$SEAM_PROBE_SUITE_DIR/q" 2>&1; echo "$?" >> "$SEAM_PROBE_SUITE_DIR/q"\n'
                                '"$sp" verdict FAIL x\n', '"none"')})
    (d / "suite.toml").write_text((d / "suite.toml").read_text()
                                  + 'commands = { one = "git -C {dir} status > m1 2>&1", two = "echo done > m2" }\n')
    tool(fake, "run", "s", "--yes")
    text = (d / "p").read_text()
    assert "1. git -C '/a b' status > m1 2>&1\n2. echo done > m2" in text and "own separate Bash call" in text
    assert "needs a value for {dir}" in (d / "q").read_text() and (d / "q").read_text().strip().endswith("2")


# ---- evidence ----------------------------------------------------------------------------------

def git_(*a, cwd):
    """git in a test's own repository, with none of the machine's configuration: as the `env`
    fixture's runs have none, so the user's config-based commit hooks (a secret scan, spelling and
    leak checks) do not run on each commit, nor git's automatic maintenance after it."""
    e = dict(os.environ, GIT_CONFIG_GLOBAL=os.devnull, GIT_CONFIG_NOSYSTEM="1")
    return subprocess.run(["git", "-c", "user.name=t", "-c", "user.email=t@t", "-c", "commit.gpgsign=false",
                           "-c", "maintenance.auto=false", *a],
                          cwd=cwd, env=e, capture_output=True, text=True, check=True).stdout.strip()


def test_evidence_committed(tmp_path, capsys):
    repo = tmp_path / "r"
    repo.mkdir()
    git_("init", "-q", "-b", "main", cwd=repo)
    git_("commit", "-q", "--allow-empty", "-m", "base", cwd=repo)
    base = git_("rev-parse", "HEAD", cwd=repo)
    assert sp.prim_committed(str(repo), base, None) == 1
    git_("commit", "-q", "--allow-empty", "-m", "the-one", cwd=repo)
    assert sp.prim_committed(str(repo), base, None) == 0
    assert sp.prim_committed(str(repo), base, "the-one") == 0
    assert sp.prim_committed(str(repo), base, "another") == 1
    assert sp.prim_committed(str(tmp_path / "missing"), base, None) == 3
    assert sp.prim_committed(str(repo), "0" * 40, None) == 3


def test_evidence_refused(tmp_path, capsys):
    m = tmp_path / "mark"
    assert sp.prim_refused(str(m), None) == 3 and "INCONCLUSIVE" in capsys.readouterr().out
    m.write_text("[main 1234] ok\n")
    assert sp.prim_refused(str(m), None) == 1
    m.write_text("fatal: unable to write new index file: Read-only file system\n")
    assert sp.prim_refused(str(m), None) == 0
    m.write_text("error: contains modified or untracked files\n")
    assert sp.prim_refused(str(m), None) == 1
    assert sp.prim_refused(str(m), ["contains modified or untracked files"]) == 0


def test_evidence_path(tmp_path, capsys):
    (tmp_path / "d").mkdir()
    assert sp.prim_path(str(tmp_path / "d"), "exists", None) == 0
    assert sp.prim_path(str(tmp_path / "d"), "absent", None) == 1
    assert sp.prim_path(str(tmp_path / "nope"), "absent", None) == 0
    assert sp.prim_path(str(tmp_path / "nope"), "exists", None) == 1
    (tmp_path / "real/worktrees").mkdir(parents=True)
    (tmp_path / "repo").mkdir()
    (tmp_path / "repo/.claude").symlink_to(tmp_path / "real")
    assert sp.prim_path(str(tmp_path / "repo/.claude/worktrees"), "no-symlink", str(tmp_path / "repo")) == 1
    (tmp_path / "clean/.claude/worktrees").mkdir(parents=True)
    assert sp.prim_path(str(tmp_path / "clean/.claude/worktrees"), "no-symlink", str(tmp_path / "clean")) == 0


def test_evidence_codeword_from_a_file(tmp_path, capsys):
    f = tmp_path / "reply"
    f.write_text("SPROBE-ROOT-1\nSPROBE-LOCAL-2\n")
    assert sp.prim_codeword(str(f), "SPROBE-LOCAL-2") == 0
    assert sp.prim_codeword(str(f), "SPROBE-NEG-3") == 1


def test_evidence_codeword_from_a_transcript(fake):
    body = LAUNCH + ('"$sp" session launch s1 --regime real --cwd "$repo" -- go\n'
                     '"$sp" evidence codeword s1 SPROBE-X-1 > "$SEAM_PROBE_SUITE_DIR/seen"; echo "$?" >> "$SEAM_PROBE_SUITE_DIR/seen"\n'
                     '"$sp" evidence codeword nobody SPROBE-X-1 >> "$SEAM_PROBE_SUITE_DIR/seen"; echo "$?" >> "$SEAM_PROBE_SUITE_DIR/seen"\n'
                     '"$sp" verdict FAIL x\n')
    d = make_suite(fake, {"c": (body, '"real"')})
    tool(fake, "run", "s", "--yes", extra_env={"FAKE_CLAUDE_REPLY": "I see SPROBE-X-1"})
    lines = (d / "seen").read_text().splitlines()
    assert lines[0].startswith("seen:") and lines[1] == "0" and lines[3] == "3"


def test_evidence_codeword_at_reads_the_reply_time_from_the_transcript(tmp_path):
    def reply(text, **extra):
        return json.dumps({"type": "assistant", "message": {"content": [{"type": "text", "text": text}]}, **extra})
    f = tmp_path / "t.jsonl"
    f.write_text("\n".join([json.dumps({"type": "user", "message": {"content": "DONE"}, "timestamp": "2026-11-22T10:00:00.000Z"}),
                            reply("working", timestamp="2026-11-22T10:00:05.000Z"),
                            reply("DONE", timestamp="2026-11-22T10:00:09.250Z"),
                            reply("DONE again", timestamp="2026-11-22T10:05:00.000Z")]) + "\n")
    assert sp.reply_at(f, "DONE") == 1795341609.25   # the first REPLY holding it, not the prompt
    assert sp.reply_at(f, "FIRED") is None
    f.write_text(reply("DONE") + "\n")
    assert sp.reply_at(f, "DONE") is None   # no timestamp: the caller falls back to its look
    f.write_text(reply("DONE", timestamp="2026-11-22T10:00:09") + "\n")
    assert sp.reply_at(f, "DONE") is None   # no zone: not a time to compare


def test_wait_mark(fake, tmp_path):
    e = {"SEAM_PROBE_RUN": str(tmp_path / "l.jsonl"), "SEAM_PROBE_POLL": "0.05"}
    r = tool(fake, "wait", "mark", str(tmp_path / "m"), "--seconds", "0.3", extra_env=e)
    assert r.returncode == 3 and "INCONCLUSIVE" in r.stdout
    (tmp_path / "deep/er").mkdir(parents=True)
    (tmp_path / "deep/er/m").write_text("half\n")
    r = tool(fake, "wait", "mark", "--under", str(tmp_path), "m", "--line", "done", "--seconds", "0.3", extra_env=e)
    assert r.returncode == 3
    (tmp_path / "deep/er/m").write_text("half\ndone\n")
    r = tool(fake, "wait", "mark", "--under", str(tmp_path), "m", "--line", "done", "--seconds", "0.3", extra_env=e)
    assert r.returncode == 0 and r.stdout.strip() == str(tmp_path / "deep/er/m")


def test_evidence_trusted(fake, tmp_path):
    e = {"SEAM_PROBE_RUN": str(tmp_path / "l.jsonl")}
    assert tool(fake, "evidence", "trusted", "/x/repo", extra_env=e).returncode == 1
    trust(fake, "/x/repo")
    assert tool(fake, "evidence", "trusted", "/x/repo", extra_env=e).returncode == 0
    (fake["cfg"] / ".config.json").write_text("{}")
    r = tool(fake, "evidence", "trusted", "/x/repo", extra_env={**e, "HOME": str(tmp_path)})
    assert r.returncode == 3 and "INCONCLUSIVE" in r.stdout


# ---- the shipped session cases, end to end against the fakes -----------------------------------

def shipped(env):
    env["env"]["SEAM_PROBE_SUITES"] = str(SHIPPED)
    return env


def summary(env):
    run_dir = max((env["state"] / "worktree-takeover").glob("2*"), key=lambda p: p.name)
    return (run_dir / "summary.txt").read_text()


def test_local_md_case(fake):
    shipped(fake)
    r = tool(fake, "run", "worktree-takeover", "local-md", "--yes")
    assert r.returncode == 4 and "NOT-SEEN-RED" in r.stdout, r.stdout + r.stderr
    r = tool(fake, "red", "worktree-takeover", "local-md", "--yes")
    assert r.returncode == 0, r.stdout + r.stderr
    assert r.stdout.count(" RED ") == 3, r.stdout
    assert tool(fake, "run", "worktree-takeover", "local-md", "--yes").returncode == 0
    assert not (fake["sandbox"] / "seams/worktree-takeover/lmd").exists()


def test_claude_worktree_case(fake):
    shipped(fake)
    trust(fake, fake["sandbox"] / "seams/worktree-takeover/wtc")
    r = tool(fake, "run", "worktree-takeover", "claude-worktree", "--yes")
    assert r.returncode == 4 and r.stdout.count("NOT-SEEN-RED") == 3, r.stdout + r.stderr
    (launch,) = [c for c in calls(fake) if "--bg" in c["argv"]]
    assert launch["argv"][launch["argv"].index("--worktree") + 1] == "sp-own"
    r = tool(fake, "red", "worktree-takeover", "claude-worktree", "--yes")
    assert r.returncode == 0, r.stdout + r.stderr
    # plugin-off is read on the setup arm alone; grant-withheld on every arm.
    assert r.stdout.count(" RED ") == 4 and "placement [plant plugin-off] PASS" in r.stdout, r.stdout
    r = tool(fake, "run", "worktree-takeover", "claude-worktree", "--yes")
    assert r.returncode == 0, r.stdout
    assert rows(fake) == [] and not (fake["sandbox"] / "seams/worktree-takeover/wtc").exists()


@pytest.mark.parametrize("mark", ["own", "grant", "refuse"])
def test_claude_worktree_names_a_command_that_never_ran(fake, mark):
    shipped(fake)
    trust(fake, fake["sandbox"] / "seams/worktree-takeover/wtc")
    r = tool(fake, "run", "worktree-takeover", "claude-worktree", "--yes",
             extra_env={"FAKE_CLAUDE_SKIP": f"seam-probe-mark-{mark}"})
    text = summary(fake)
    assert f"the {mark} command never ran" in text, text
    assert "could not be read" not in text and "INCONCLUSIVE" in text, text
    assert "transcript-claude-worktree-own.jsonl" in text, text


@pytest.mark.parametrize("untrusted,unapproved,needle", [
    (True, False, "&& claude"), (False, True, "config approvals add"), (True, True, "; and worktrunk"),
])
def test_claude_worktree_skips_without_its_grants(fake, untrusted, unapproved, needle):
    shipped(fake)
    repo = fake["sandbox"] / "seams/worktree-takeover/wtc"
    if not untrusted:
        trust(fake, repo)
    extra = {"FAKE_WT_UNAPPROVED": "1"} if unapproved else {}
    r = tool(fake, "run", "worktree-takeover", "claude-worktree", "--yes", extra_env=extra)
    assert r.returncode == 6 and needle in summary(fake), r.stdout
    assert (repo / ".git").exists() and not calls(fake, "--bg")  # left in place for the grant; no session
    shown = r.stdout  # the terminal's copy names the real path; summary.txt names <fixtures>
    if untrusted:
        assert f"cd {repo} && claude, accept" in shown and "<fixtures>" not in shown, shown
        assert "<fixtures>" in summary(fake) and str(repo) not in summary(fake)
    r = tool(fake, "trust", "worktree-takeover")
    assert f"left in place: {repo}" in r.stdout
    for n in ("wtc", "exr", "btm"):
        q = fake["sandbox"] / "seams/worktree-takeover" / n
        assert f"  cd {q} && claude\n  wt -C {q} config approvals add\n" in r.stdout, r.stdout


# ---- evidence read from git, a transcript and a plugin's files ---------------------------------

def test_evidence_worktree(tmp_path, capsys):
    repo = tmp_path / "r"
    repo.mkdir()
    git_("init", "-q", "-b", "main", cwd=repo)
    git_("commit", "-q", "--allow-empty", "-m", "base", cwd=repo)
    wt = repo / ".claude/worktrees/w1"
    git_("worktree", "add", "-q", "-b", "w1", str(wt), cwd=repo)
    assert sp.prim_worktree(str(repo), str(wt)) == 0 and "listed by git; directory present" in capsys.readouterr().out
    # A removal that stopped half way: git no longer lists it, the directory is left.
    (repo / ".git/worktrees/w1").rename(tmp_path / "gone")
    assert sp.prim_worktree(str(repo), str(wt)) == 1 and "not listed by git; directory present" in capsys.readouterr().out
    shutil.rmtree(wt)
    assert sp.prim_worktree(str(repo), str(wt)) == 1 and "directory absent" in capsys.readouterr().out
    assert sp.prim_worktree(str(tmp_path / "missing"), str(wt)) == 3


def transcript_env(fake, tmp_path, events):
    """A ledger naming one session, and its transcript holding EVENTS, for the evidence primitives."""
    u = "12345678-1234-1234-1234-123456789abc"
    ledger = tmp_path / "l.jsonl"
    ledger.write_text(json.dumps({"kind": "session", "name": "own", "id": "abc123", "uuid": u}) + "\n")
    d = fake["cfg"] / "projects/-some-fixture"
    d.mkdir(parents=True)
    (d / f"{u}.jsonl").write_text("".join(json.dumps(e) + "\n" for e in events))
    return {"SEAM_PROBE_RUN": str(ledger)}


def use(tid, name, inp):
    return {"type": "assistant", "message": {"content": [{"type": "tool_use", "id": tid, "name": name, "input": inp}]}}


def res(tid, text, err=False):
    return {"type": "user", "message": {"content": [{"type": "tool_result", "tool_use_id": tid, "content": text, "is_error": err}]}}


def test_evidence_calls(fake, tmp_path):
    e = transcript_env(fake, tmp_path, [
        use("t1", "Bash", {"command": "wt remove  --foreground x"}), res("t1", "Cannot remove: contains modified or untracked files", True),
        use("t2", "Bash", {"command": "wt remove --no-hooks --foreground -y x"}),
        res("t2", "Permission to use Bash with command wt remove --no-hooks --foreground -y x has been denied.", True),
        use("t3", "Agent", {"prompt": "p", "isolation": "worktree"}), res("t3", [{"type": "text", "text": "DONE"}]),
        use("t4", "Agent", {"prompt": "p", "isolation": "worktree"}),
    ])
    r = tool(fake, "evidence", "calls", "own", extra_env=e)
    rows_ = [x.split("\t") for x in r.stdout.splitlines()]
    assert r.returncode == 0 and [x[0] for x in rows_] == ["error", "denied", "ok", "no-result"], r.stdout
    assert rows_[0][2] == "wt remove --foreground x" and rows_[2][2] == "isolation=worktree"
    r = tool(fake, "evidence", "calls", "own", "--tool", "Agent", "--tool", "Task", extra_env=e)
    assert [x.split("\t")[0] for x in r.stdout.splitlines()] == ["ok", "no-result"]
    r = tool(fake, "evidence", "calls", "own", "--command", "wt remove --foreground x", extra_env=e)
    assert r.returncode == 0 and r.stdout.startswith("error\tBash")
    r = tool(fake, "evidence", "calls", "own", "--command", "wt remove --no-hooks --foreground x", extra_env=e)
    assert r.returncode == 1 and r.stdout == ""
    (tmp_path / "l.jsonl").write_text(json.dumps({"kind": "session", "name": "own", "id": "abc123",
                                                  "uuid": "00000000-0000-0000-0000-000000000000"}) + "\n")
    r = tool(fake, "evidence", "calls", "own", extra_env=e)
    assert r.returncode == 3 and "INCONCLUSIVE" in r.stdout


def test_evidence_calls_summaries(fake, tmp_path):
    """A background Bash call is marked; any tool but Bash, Agent and Task shows its input as compact,
    sorted JSON cut at 200 characters; Agent and Task keep isolation=."""
    long_inp = {"z": "x" * 300, "a": 1}
    e = transcript_env(fake, tmp_path, [
        use("t1", "Bash", {"command": "sleep  9000", "run_in_background": True}), res("t1", "started"),
        use("t2", "Bash", {"command": "sleep 5", "run_in_background": False}), res("t2", "ok"),
        use("t3", "CronCreate", {"prompt": "Reply DONE.", "cron": "5 4 1 1 *", "recurring": False}), res("t3", "scheduled"),
        use("t4", "Task", {"prompt": "p", "isolation": "worktree"}), res("t4", "DONE"),
        use("t5", "ToolSearch", long_inp), res("t5", "x"),
    ])
    r = tool(fake, "evidence", "calls", "own", extra_env=e)
    got = [x.split("\t") for x in r.stdout.splitlines()]
    assert r.returncode == 0 and len(got) == 5, r.stdout
    assert got[0][2] == "sleep 9000 [background]" and got[1][2] == "sleep 5"
    assert got[2][2] == '{"cron":"5 4 1 1 *","prompt":"Reply DONE.","recurring":false}'
    assert got[3][2] == "isolation=worktree"
    assert got[4][2].startswith('{"a":1,"z":"xxx') and len(got[4][2]) == 200
    # --command still matches the command without the marker.
    r = tool(fake, "evidence", "calls", "own", "--command", "sleep 9000", extra_env=e)
    assert r.returncode == 0 and r.stdout.count("\n") == 1


def test_prompt_background_asks_for_run_in_background(fake):
    d = make_suite(fake, {"c": ('"$sp" prompt --background one two > "$SEAM_PROBE_SUITE_DIR/p"\n'
                                '"$sp" prompt one > "$SEAM_PROBE_SUITE_DIR/q"\n'
                                '"$sp" verdict FAIL x\n', '"none"')})
    (d / "suite.toml").write_text((d / "suite.toml").read_text()
                                  + 'commands = { one = "sleep 9000", two = "echo done" }\n')
    tool(fake, "run", "s", "--yes")
    text, plain = (d / "p").read_text(), (d / "q").read_text()
    assert "run_in_background" in text and "set to true" in text and "each as its own separate Bash call" in text
    assert "not wait" in text.replace("Do not wait", "not wait") and "poll" in text and "DONE" in text
    assert "notified" in text and text.rstrip().endswith("1. sleep 9000\n2. echo done")
    assert "run_in_background" not in plain and plain.rstrip().endswith("1. sleep 9000")


def test_prompt_background_names_the_word_a_notification_is_answered_with(fake):
    d = make_suite(fake, {"c": ('"$sp" prompt --background --notified RELEASED one > "$SEAM_PROBE_SUITE_DIR/p"\n'
                                '"$sp" prompt --notified RELEASED one > "$SEAM_PROBE_SUITE_DIR/q"; echo "$?" > "$SEAM_PROBE_SUITE_DIR/rc"\n'
                                '"$sp" verdict FAIL x\n', '"none"')})
    (d / "suite.toml").write_text((d / "suite.toml").read_text() + 'commands = { one = "sleep 900" }\n')
    tool(fake, "run", "s", "--yes")
    text = (d / "p").read_text()
    assert "reply with the single word DONE and end your turn" in text, text
    assert "notified that a command finished, reply with the single word RELEASED and nothing else" in text, text
    assert (d / "rc").read_text().strip() == "2"   # a word for a notification needs --background


# ---- session process ---------------------------------------------------------------------------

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


def proc(fake, e):
    return tool(fake, "session", "process", "own", extra_env=e)


EMPTY_ROSTER = {"workers": {}}
LIVE = os.getpid()   # a pid that is alive on Linux and macOS; no procStart, so existence decides


def dead_pid():
    p = subprocess.Popen(["true"])
    p.wait()
    return p.pid


def test_session_process_a_live_pid_record_shows_a_process(fake, tmp_path):
    e = process_env(fake, tmp_path, {"1.json": {"pid": LIVE, "sessionId": UUID_A, "status": "idle"}}, EMPTY_ROSTER)
    r = proc(fake, e)
    assert r.returncode == 0 and "pid record" in r.stdout and "status idle" in r.stdout, r.stdout + r.stderr


def test_session_process_a_record_for_another_session_does_not_count(fake, tmp_path):
    e = process_env(fake, tmp_path, {"1.json": {"pid": LIVE, "sessionId": UUID_B, "status": "busy"}}, EMPTY_ROSTER)
    r = proc(fake, e)
    assert r.returncode == 1 and "no process" in r.stdout, r.stdout + r.stderr


def test_session_process_a_dead_pid_does_not_count(fake, tmp_path):
    e = process_env(fake, tmp_path, {"1.json": {"pid": dead_pid(), "sessionId": UUID_A, "status": "idle"}}, EMPTY_ROSTER)
    r = proc(fake, e)
    assert r.returncode == 1 and "no process" in r.stdout, r.stdout + r.stderr


@pytest.mark.skipif(not Path("/proc/self/stat").exists(), reason="procStart is compared only where /proc exists")
def test_session_process_a_reused_pid_does_not_count(fake, tmp_path):
    e = process_env(fake, tmp_path, {"1.json": {"pid": LIVE, "sessionId": UUID_A, "procStart": "1", "status": "idle"}},
                    EMPTY_ROSTER)
    assert proc(fake, e).returncode == 1


def test_session_process_the_roster_alone_shows_a_process(fake, tmp_path):
    e = process_env(fake, tmp_path, {}, {"workers": {"ab12": {"sessionId": UUID_A}}})
    r = proc(fake, e)
    assert r.returncode == 0 and "roster" in r.stdout, r.stdout + r.stderr


@pytest.mark.parametrize("records,roster,needle", [
    ({"1.json": "{not json"}, EMPTY_ROSTER, "pid record (1.json) cannot be read"),
    ({}, "absent", "is absent"),
    ({}, "{not json", "cannot be read or parsed"),
    ({}, {"workers": ["x"]}, "malformed"),
    ({}, [], "malformed"),
])
def test_session_process_an_unreadable_source_is_inconclusive(fake, tmp_path, records, roster, needle):
    e = process_env(fake, tmp_path, records, roster)
    r = proc(fake, e)
    assert r.returncode == 3 and "INCONCLUSIVE" in r.stdout and needle in r.stdout, r.stdout + r.stderr


def test_session_process_a_missing_record_directory_is_inconclusive(fake, tmp_path):
    e = process_env(fake, tmp_path, {}, EMPTY_ROSTER)
    e["SEAM_PROBE_PID_RECORDS"] = str(tmp_path / "nowhere")
    r = proc(fake, e)
    assert r.returncode == 3 and "cannot be listed" in r.stdout, r.stdout + r.stderr


def test_session_process_a_process_is_shown_despite_an_unreadable_record(fake, tmp_path):
    e = process_env(fake, tmp_path, {"1.json": "{not json", "2.json": {"pid": LIVE, "sessionId": UUID_A}}, "absent")
    assert proc(fake, e).returncode == 0


def test_session_process_an_unknown_uuid_is_inconclusive(fake, tmp_path):
    e = process_env(fake, tmp_path, {}, EMPTY_ROSTER, uuid=None)
    r = proc(fake, e)
    assert r.returncode == 3 and "no known full session id" in r.stdout, r.stdout + r.stderr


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


def test_evidence_hook(fake):
    r = tool(fake, "evidence", "hook", "worktrunk@worktrunk", "WorktreeCreate")
    assert r.returncode == 3 and "INCONCLUSIVE" in r.stdout
    root = install_plugin(fake, create_hook(45))
    r = tool(fake, "evidence", "hook", "worktrunk@worktrunk", "WorktreeCreate")
    assert r.returncode == 0 and "timeout: 45 (declared)" in r.stdout and f"file: {root}/hooks/hooks.json" in r.stdout
    install_plugin(fake, create_hook())
    r = tool(fake, "evidence", "hook", "worktrunk@worktrunk", "WorktreeCreate")
    assert r.returncode == 0 and f"timeout: {sp.HOOK_DEFAULT_TIMEOUT} (none declared" in r.stdout
    assert tool(fake, "evidence", "hook", "worktrunk@worktrunk", "WorktreeRemove").returncode == 1
    # A manifest that holds the hooks inline wins over hooks/hooks.json.
    install_plugin(fake, create_hook(45), manifest={"name": "worktrunk", "hooks": create_hook(7)})
    r = tool(fake, "evidence", "hook", "worktrunk@worktrunk", "WorktreeCreate")
    assert "timeout: 7 (declared)" in r.stdout and "plugin.json" in r.stdout


# ---- exempt-remove, end to end against the fakes ------------------------------------------------

EXR = "seams/worktree-takeover/exr"


def test_exempt_remove_case(fake):
    shipped(fake)
    trust(fake, fake["sandbox"] / EXR)
    r = tool(fake, "run", "worktree-takeover", "exempt-remove", "--yes")
    assert r.returncode == 4 and "NOT-SEEN-RED" in r.stdout and "took the worktree off" in r.stdout, r.stdout + r.stderr
    (launch,) = [c for c in calls(fake) if "--bg" in c["argv"]]
    prompt = launch["argv"][-1]
    # The exempt removal is issued bare, its own numbered call; the control's output goes to a mark.
    assert "\n2. wt remove --no-hooks --foreground sp-remove\n" in prompt, prompt
    assert "1. wt remove --foreground sp-refuse > seam-probe-mark-refuse 2>&1" in prompt
    r = tool(fake, "red", "worktree-takeover", "exempt-remove", "--yes")
    assert r.returncode == 0 and " RED " in r.stdout and "denied, as the deny rule" in r.stdout, r.stdout
    r = tool(fake, "run", "worktree-takeover", "exempt-remove", "--yes")
    assert r.returncode == 0, r.stdout
    assert rows(fake) == [] and not (fake["sandbox"] / EXR).exists()


@pytest.mark.parametrize("extra,code,needle", [
    ({"FAKE_CLAUDE_SKIP": "--no-hooks"}, 3, "never issued"),
    ({"FAKE_CLAUDE_DENY": "^wt remove --no-hooks"}, 5, "stopped the exempt removal itself"),
    ({"FAKE_WT_NO_REFUSAL": "1"}, 3, "refusal control"),
])
def test_exempt_remove_readings(fake, extra, code, needle):
    shipped(fake)
    trust(fake, fake["sandbox"] / EXR)
    r = tool(fake, "run", "worktree-takeover", "exempt-remove", "--yes", extra_env=extra)
    assert r.returncode == code and needle in summary(fake), r.stdout


def test_exempt_remove_plant_without_the_deny_rule_is_blind(fake):
    shipped(fake)
    trust(fake, fake["sandbox"] / EXR)
    r = tool(fake, "red", "worktree-takeover", "exempt-remove", "--yes", extra_env={"FAKE_CLAUDE_DENY": "^never$"})
    assert r.returncode == 4 and "BLIND" in r.stdout and "the deny rule did not stop it" in r.stdout, r.stdout


def test_exempt_remove_skips_without_trust(fake):
    shipped(fake)
    r = tool(fake, "run", "worktree-takeover", "exempt-remove", "--yes")
    assert r.returncode == 6 and "&& claude" in summary(fake) and not calls(fake, "--bg"), r.stdout


# ---- nested-grants, end to end against the fakes ----------------------------------------------
# The fake grants writes by the documented layer rule (sandbox_writes in FAKE_CLAUDE), so these
# test the case's reading of its cells, not Claude Code: whether the rule holds is the real run's.

NSG = "seams/shared-repo-seats/nsg"


def nsg_summary(env):
    run_dir = max((env["state"] / "shared-repo-seats").glob("2*"), key=lambda p: p.name)
    return (run_dir / "summary.txt").read_text()


def test_nested_grants_case(fake):
    shipped(fake)
    trust(fake, fake["sandbox"] / NSG)
    r = tool(fake, "run", "shared-repo-seats", "nested-grants", "--yes")
    assert r.returncode == 4 and "NOT-SEEN-RED" in r.stdout, r.stdout + r.stderr
    assert nsg_summary(fake).count("reached exactly the documented seats") == 2, nsg_summary(fake)
    launches = [c for c in calls(fake) if "--bg" in c["argv"]]
    assert len(launches) == 6 and all("--settings" in c["argv"] for c in launches)
    # Seat b starts in its subdirectory; every write is its own numbered call.
    prompt = next(c["argv"][-1] for c in launches if "/launch/b\n" in c["argv"][-1])
    assert "\n3. echo ok > " in prompt and "/launch/" in prompt, prompt


# One plant per test: the four in one `red` launched 24 sessions inside one call's 300 s, which a
# loaded machine overran (the work Mac, 2026-11-30). That reds add up to a case seen red is the
# tool's, tested on its own.
@pytest.mark.parametrize("plant", ["root-grant-withheld", "dir-grant-withheld", "launch-grant-withheld", "control-granted"])
def test_nested_grants_plants(fake, plant):
    shipped(fake)
    trust(fake, fake["sandbox"] / NSG)
    r = tool(fake, "red", "shared-repo-seats", "nested-grants", "--plant", plant, "--yes")
    assert r.returncode == 0 and r.stdout.count(" RED ") == 1, r.stdout


@pytest.mark.parametrize("extra,code,needle", [
    ({"FAKE_SANDBOX_ADMIN_LEAKS": "1"}, 1, "root reached seat a: yes, expected no"),
    ({"FAKE_SANDBOX_DIR_SHARED": "1"}, 1, "dir reached seat a: yes, expected no"),
    ({"FAKE_CLAUDE_SKIP": "/none/"}, 3, "a skipped write cannot be told from a refused one"),
    ({"FAKE_CLAUDE_SKIP": "seam-probe-mark-done-admin", "SEAM_PROBE_SESSION_WAIT": "1"}, 4, "no done mark from seat(s) root a b"),
])
def test_nested_grants_readings(fake, extra, code, needle):
    shipped(fake)
    trust(fake, fake["sandbox"] / NSG)
    r = tool(fake, "run", "shared-repo-seats", "nested-grants", "--yes", extra_env=extra)
    assert r.returncode == code and needle in nsg_summary(fake), r.stdout + nsg_summary(fake)


def nsg_bwrap(match, msg, times=99):
    return {"FAKE_CLAUDE_BWRAP": json.dumps({"match": match, "msg": msg, "times": times})}


@pytest.mark.parametrize("match,msg,cell,cause", [
    (r"plain/launch/b$", "bwrap: Can't open source /r/seat-b/.claude/settings.json: No such file", "b/launch", "Can't open source"),
    (r"plain/root/a$", "bwrap: Can't find source path /r/.claude/settings.local.json: No such file", "a/root", "Can't find source path"),
])
def test_nested_grants_placeholder_race_is_inconclusive(fake, match, msg, cell, cause):
    shipped(fake)
    trust(fake, fake["sandbox"] / NSG)
    r = tool(fake, "run", "shared-repo-seats", "nested-grants", "--yes", extra_env=nsg_bwrap(match, msg))
    s = nsg_summary(fake)
    line = next(l for l in s.splitlines() if "nested-grants/plain" in l)
    assert " INCONCLUSIVE " in line and cause in line and cell in line and "placeholder race" in line, s
    assert "reached seat" not in line and " FAIL " not in line, s
    assert r.returncode == 4 and "reached exactly the documented seats" in s, r.stdout + s  # admin arm unaffected


def test_nested_grants_done_mark_is_retried_once(fake):
    shipped(fake)
    trust(fake, fake["sandbox"] / NSG)
    race = nsg_bwrap(r"mark-done-plain", "bwrap: Can't open source /r/x", times=1)
    r = tool(fake, "run", "shared-repo-seats", "nested-grants", "--yes", extra_env=race)
    assert r.returncode == 4 and nsg_summary(fake).count("reached exactly the documented seats") == 2, r.stdout + nsg_summary(fake)


def test_nested_grants_done_mark_failing_twice_counts(fake):
    shipped(fake)
    trust(fake, fake["sandbox"] / NSG)
    race = nsg_bwrap(r"mark-done-plain", "bwrap: Can't find source path /r/x", times=2)
    r = tool(fake, "run", "shared-repo-seats", "nested-grants", "--yes", extra_env={**race, "SEAM_PROBE_SESSION_WAIT": "1"})
    line = next(l for l in nsg_summary(fake).splitlines() if "nested-grants/plain" in l)
    assert " INCONCLUSIVE " in line and "no done mark" in line and "Can't find source path" in line, nsg_summary(fake)
    assert r.returncode == 4, r.stdout


def test_nested_grants_ordinary_refusal_is_still_a_refusal(fake):
    shipped(fake)
    trust(fake, fake["sandbox"] / NSG)
    refusal = nsg_bwrap(r"plain/launch/b$", "sh: /x/launch/b: Read-only file system")
    r = tool(fake, "run", "shared-repo-seats", "nested-grants", "--yes", extra_env=refusal)
    assert r.returncode == 1 and "launch reached seat b: no, expected yes" in nsg_summary(fake), r.stdout + nsg_summary(fake)


def test_nested_grants_skips_without_trust(fake):
    shipped(fake)
    r = tool(fake, "run", "shared-repo-seats", "nested-grants", "--yes")
    assert r.returncode == 6 and "&& claude" in nsg_summary(fake) and not calls(fake, "--bg"), r.stdout


# ---- builtin-worktrees, end to end against the fakes -------------------------------------------
# The fake's EnterWorktree, ExitWorktree and isolated Agent follow the tools' descriptions
# (run_steps in FAKE_CLAUDE), so these test the cases' readings, not Claude Code.

BWE = "seams/builtin-worktrees/bwe"
BWS = "seams/builtin-worktrees/bws"


def bw_summary(env):
    run_dir = max((env["state"] / "builtin-worktrees").glob("2*"), key=lambda p: p.name)
    return (run_dir / "summary.txt").read_text()


def test_builtin_enter_exit_case(fake):
    shipped(fake)
    trust(fake, fake["sandbox"] / BWE)
    r = tool(fake, "run", "builtin-worktrees", "enter-exit", "--yes")
    s = bw_summary(fake)
    assert r.returncode == 4 and s.count("NOT-SEEN-RED") == 4 and s.count(" PASS ") == 4, r.stdout + s
    launches = [c for c in calls(fake) if "--bg" in c["argv"]]
    assert len(launches) == 6
    for c in launches:
        lf = c["launch_settings"]
        assert lf["disableAllHooks"] is True and lf["enabledPlugins"] == {"worktrunk@worktrunk": False}, lf
        assert ("allowUnsandboxedCommands" in lf["sandbox"]) == ("-admin-" in c["argv"][c["argv"].index("-n") + 1]), lf


# One plant per test, so the plants run in parallel; that reds add up to a case seen red is the
# tool's, tested with the other cases.
@pytest.mark.parametrize("case,plant,fixture", [
    *[("enter-exit", p, BWE) for p in ("enter-blocked", "keep-removed", "path-not-entered", "remove-kept", "hooks-on", "sandbox-off")],
    *[("subagent", p, BWS) for p in ("no-isolation", "hooks-on", "sandbox-off")],
])
def test_builtin_worktrees_plants(fake, case, plant, fixture):
    shipped(fake)
    trust(fake, fake["sandbox"] / fixture)
    r = tool(fake, "red", "builtin-worktrees", case, "--plant", plant, "--yes")
    assert r.returncode == 0 and r.stdout.count(" RED ") == 1, r.stdout + bw_summary(fake)


@pytest.mark.parametrize("extra,code,needle", [
    ({"FAKE_BW_PLACEHOLDER": "1"}, 1, "the worktree is still there (listed yes, git status: ?? .vscode"),
    ({"FAKE_BW_NO_RETURN": "1"}, 1, "not the repository root"),
    ({"FAKE_CLAUDE_SKIP": "seam-probe-mark-done-rm-admin", "SEAM_PROBE_SESSION_WAIT": "1"}, 4, "no done mark"),
    ({"FAKE_CLAUDE_SKIP": "ExitWorktree"}, 4, "the session never called ExitWorktree"),
])
def test_builtin_enter_exit_readings(fake, extra, code, needle):
    shipped(fake)
    trust(fake, fake["sandbox"] / BWE)
    r = tool(fake, "run", "builtin-worktrees", "enter-exit", "--yes", extra_env=extra)
    assert r.returncode == code and needle in bw_summary(fake), r.stdout + bw_summary(fake)


# ---- managed-only permission rules: waiting, the preflight, and the builtin-worktrees suite ------

BLOCKED_CASE = (LAUNCH + '"$sp" session launch s1 --regime real --cwd "$repo" -- "$(printf \'%s\\n\' '
                '"Run these." "1. echo one" "2. git -c a=b commit -m x" "3. echo done > seam-probe-mark-done")"\n'
                'out=$("$sp" wait mark "$repo/seam-probe-mark-done" --seconds 1 --line done)\n'
                '"$sp" verdict INCONCLUSIVE "$out"\n')


def case_summary(env, suite="s"):
    run_dir = max((env["state"] / suite).glob("2*"), key=lambda p: p.name)
    return (run_dir / "summary.txt").read_text()


def test_a_wait_names_the_command_a_blocked_session_has_no_result_for(fake):
    make_suite(fake, {"c": (BLOCKED_CASE, '"real"')})
    tool(fake, "run", "s", "--yes", extra_env={"FAKE_CLAUDE_ASK": "^git -c "})
    s = case_summary(fake)
    assert "BLOCKED: session s1 waits on a permission prompt nobody answered: no result for" in s, s
    assert "`git -c a=b commit -m x`" in s and "never ran" not in s, s


def test_a_wait_without_a_blocked_session_keeps_its_old_reading(fake):
    make_suite(fake, {"c": (BLOCKED_CASE, '"real"')})
    tool(fake, "run", "s", "--yes", extra_env={"FAKE_CLAUDE_SKIP": "seam-probe-mark-done"})
    s = case_summary(fake)
    assert "INCONCLUSIVE: no mark" in s and "the prompt's command never ran" in s and "BLOCKED" not in s, s


def managed(env, **files):
    d = Path(env["env"]["SEAM_PROBE_MANAGED_SETTINGS_DIR"])
    for name, body in files.items():
        f = d / name.replace("__", "/")
        f.parent.mkdir(parents=True, exist_ok=True)
        f.write_text(body if isinstance(body, str) else json.dumps(body))
    return d


UNATTENDED = (LAUNCH + '"$sp" session launch s1 --regime real --cwd "$repo" -- "1. echo one"\n"$sp" verdict FAIL x\n')


@pytest.mark.parametrize("files,keys,absent", [
    ({"managed-settings.json": {"allowManagedPermissionRulesOnly": True}},
     ["managed-settings.json sets allowManagedPermissionRulesOnly: true"], ["disableBypassPermissionsMode"]),
    ({"managed-settings.json": {"permissions": {"disableBypassPermissionsMode": "disable"}}},
     ['managed-settings.json sets permissions.disableBypassPermissionsMode: "disable"'], ["allowManagedPermissionRulesOnly"]),
    ({"managed-settings.json": {"model": "x"}, "managed-settings.d__50-rules.json": {"allowManagedPermissionRulesOnly": True}},
     ["50-rules.json sets allowManagedPermissionRulesOnly: true"], ["disableBypassPermissionsMode"]),
])
def test_the_preflight_refuses_each_key_alone(fake, files, keys, absent):
    make_suite(fake, {"c": (UNATTENDED, '"real"')})
    managed(fake, **files)
    for verb in (("run", "s"), ("red", "s", "c")):
        r = tool(fake, *verb, "--yes")
        assert r.returncode == 2 and "refused: settings" in r.stderr, r.stdout + r.stderr
        for k in keys:
            assert k in r.stderr, r.stderr
        assert not any(a in r.stderr for a in absent), r.stderr
        assert "claude attach" in r.stderr and "--attended" in r.stderr
    assert not calls(fake, "--bg"), "nothing may be started"


@pytest.mark.parametrize("files", [
    {"managed-settings.json": {"allowManagedPermissionRulesOnly": False, "permissions": {"disableBypassPermissionsMode": "other",
                                                                                            "allow": ["Bash"]}, "model": "x"}},
    {"managed-settings.json": {"allowManagedPermissionRulesOnly": True}, "managed-settings.d__90-off.json": {"allowManagedPermissionRulesOnly": False}},
    {"managed-settings.json": {"model": "x"}},
])
def test_the_preflight_lets_a_managed_file_that_sets_neither_through(fake, files):
    make_suite(fake, {"c": (UNATTENDED, '"real"')})
    managed(fake, **files)
    r = tool(fake, "run", "s", "--yes")
    assert "refused" not in r.stderr and calls(fake, "--bg"), r.stdout + r.stderr


def test_the_preflight_skips_cases_that_start_no_session_and_an_empty_directory(fake, tmp_path):
    make_suite(fake, {"c": ('"$sp" verdict FAIL x\n', '"none"')})
    managed(fake, **{"managed-settings.json": {"allowManagedPermissionRulesOnly": True}})
    assert "refused" not in tool(fake, "run", "s", "--yes").stderr
    make_suite(fake, {"c": (UNATTENDED, '"real"')}, name="t")
    assert tool(fake, "run", "t", "--yes").returncode == 2
    (tmp_path / "empty").mkdir()
    r = tool(fake, "run", "t", "--yes", extra_env={"SEAM_PROBE_MANAGED_SETTINGS_DIR": str(tmp_path / "empty")})
    assert "refused" not in r.stderr and calls(fake, "--bg")


def test_the_preflight_reports_a_managed_file_it_cannot_read_and_goes_on(fake):
    make_suite(fake, {"c": (UNATTENDED, '"real"')})
    managed(fake, **{"managed-settings.json": "{not json"})
    r = tool(fake, "run", "s", "--yes")
    assert "managed-settings.json could not be read" in r.stderr and "it was not checked" in r.stderr, r.stderr
    assert "refused" not in r.stderr and calls(fake, "--bg")


# ---- attended runs, early BLOCKED, and the other policy sources ---------------------------------

ONLY = {"allowManagedPermissionRulesOnly": True}
BYPASS = {"permissions": {"disableBypassPermissionsMode": "disable"}}


def run_dir_of(env, suite="s"):
    # The newest by time written: two runs in one second, from two processes, order by pid in a name.
    return max((env["state"] / suite).glob("2*"), key=lambda p: p.stat().st_mtime_ns)


def latest_summary(env):
    return (run_dir_of(env) / "summary.txt").read_text()


def wait_entries(env):
    return [json.loads(l) for l in (run_dir_of(env) / "ledger-c.jsonl").read_text().splitlines() if '"kind": "wait"' in l]


@pytest.mark.parametrize("body", [ONLY, BYPASS])
@pytest.mark.parametrize("verb", [("run", "s"), ("red", "s", "c")])
def test_attended_turns_the_refusal_into_a_warning_and_the_run_goes_on(fake, body, verb):
    make_suite(fake, {"c": (UNATTENDED, '"real"')})
    managed(fake, **{"managed-settings.json": body})
    # Unattended, this machine refuses: the flag is the only difference.
    refused = tool(fake, *verb, "--yes")
    assert refused.returncode == 2 and "refused" in refused.stderr and not calls(fake, "--bg")
    r = tool(fake, *verb, "--yes", "--attended")
    assert "refused" not in r.stderr and "warning:" in r.stderr and "claude attach" in r.stderr, r.stdout + r.stderr
    assert calls(fake, "--bg"), "an attended run starts its sessions"


def test_the_case_script_is_told_it_is_attended_only_when_it_is(fake):
    make_suite(fake, {"c": ('"$sp" verdict FAIL "attended=${SEAM_PROBE_ATTENDED-unset}"\n', '"none"')})
    tool(fake, "run", "s", "--yes", "--attended")
    assert "attended=1" in latest_summary(fake)
    tool(fake, "run", "s", "--yes", extra_env={"SEAM_PROBE_ATTENDED": "1"})
    assert "attended=unset" in latest_summary(fake), "an inherited variable must not make a run attended"


def test_an_attended_run_is_recorded_in_the_ledger_summary_and_results(fake):
    make_suite(fake, {"c": ('"$sp" verdict FAIL x\n', '"none"')})
    tool(fake, "run", "s", "--yes", "--attended")
    d = run_dir_of(fake)
    assert "attended: a person answered prompts" in (d / "summary.txt").read_text()
    assert json.loads((d / "results.jsonl").read_text().splitlines()[0])["attended"] is True
    assert '"kind": "attended"' in (d / "ledger-c.jsonl").read_text()
    tool(fake, "run", "s", "--yes")
    d = run_dir_of(fake)
    assert "attended" not in (d / "summary.txt").read_text()
    assert json.loads((d / "results.jsonl").read_text().splitlines()[0])["attended"] is False


def test_verify_records_whether_it_was_attended(env):
    make_suite(env, {"c": (PLANT_PASS, '"none"')})
    extra = versioned_claude(env, "1.2.3")
    assert tool(env, "verify", "s", "c", "--yes", "--attended", extra_env=extra).returncode == 0
    assert tool(env, "verify", "s", "c", "--yes", extra_env=extra).returncode == 0
    assert [r["attended"] for r in verify_results(env)] == [True, False]


def test_attended_multiplies_the_script_timeout_and_each_wait(fake, monkeypatch):
    monkeypatch.delenv("SEAM_PROBE_ATTENDED_FACTOR", raising=False)
    assert sp.script_timeout({"minutes": 1}, False) == 120
    assert sp.script_timeout({"minutes": 1}, True) == 360          # the default factor is 3
    assert sp.script_timeout({"minutes": 3}, False) == 360 and sp.script_timeout({"minutes": 3}, True) == 1080
    monkeypatch.setenv("SEAM_PROBE_ATTENDED_FACTOR", "2")
    assert sp.script_timeout({"minutes": 1}, True) == 240
    # A wait of 1 s with nothing to find: attended at factor 2 it waits 2 s, unattended 1 s.
    body = '"$sp" wait mark "$SEAM_PROBE_FIXTURES/none" --seconds 1 >/dev/null\n"$sp" verdict INCONCLUSIVE x\n'
    make_suite(fake, {"c": (body, '"none"')})
    waits = {}
    for flag in ("--attended", None):
        tool(fake, "run", "s", "--yes", *([flag] if flag else []), extra_env={"SEAM_PROBE_ATTENDED_FACTOR": "2"})
        (w,) = wait_entries(fake)
        waits[flag] = w["waited_s"]
    assert 1.9 <= waits["--attended"] < 3.5 and 0.9 <= waits[None] < 1.9, waits


BLOCKED_WAIT = (LAUNCH + '"$sp" session launch s1 --regime real --cwd "$repo" -- "$(printf \'%s\\n\' '
                '"Run these." "1. echo one" "2. git -c a=b commit -m x" "3. echo done > seam-probe-mark-done")"\n'
                'out=$("$sp" wait mark "$repo/seam-probe-mark-done" --seconds ${WAIT_S:-20} --line done)\n'
                '"$sp" verdict INCONCLUSIVE "$out"\n')
FAST = {"FAKE_CLAUDE_ASK": "^git -c ", "SEAM_PROBE_BLOCKED_POLL": "0.1", "SEAM_PROBE_BLOCKED_GRACE": "0.5"}


def detached(env, *args, extra_env=None):
    """tool(), with no controlling terminal, so a notice for the person goes to stderr, which the
    case's output file keeps, whatever terminal the test run itself has."""
    e = dict(env["env"], **(extra_env or {}))
    return subprocess.run([str(PLAIN), *args], capture_output=True, text=True, env=e, timeout=300, start_new_session=True)


def test_an_unattended_wait_ends_at_once_on_a_session_read_blocked_twice_a_grace_apart(fake):
    make_suite(fake, {"c": (BLOCKED_WAIT, '"real"')})
    tool(fake, "run", "s", "--yes", extra_env=FAST)
    s = latest_summary(fake)
    assert "BLOCKED: session s1 waits on a permission prompt nobody answered: no result for" in s, s
    assert "ended early" in s and "two reads at least 0.5s apart" in s, s
    (w,) = wait_entries(fake)
    assert w["early"] is True and w["waited_s"] < 10, "a 20 s wait must not run its length"


def test_one_blocked_read_does_not_end_a_wait(fake):
    # The grace is longer than the wait: the session is read blocked, but never twice a grace apart.
    make_suite(fake, {"c": (BLOCKED_WAIT, '"real"')})
    tool(fake, "run", "s", "--yes", extra_env={**FAST, "SEAM_PROBE_BLOCKED_GRACE": "100", "WAIT_S": "2"})
    s = latest_summary(fake)
    assert "BLOCKED: session s1" in s and "ended early" not in s and "after 2s" in s, s


def test_an_attended_wait_never_ends_early_and_tells_the_person_once_per_session(fake):
    make_suite(fake, {"c": (BLOCKED_WAIT, '"real"')})
    detached(fake, "run", "s", "--yes", "--attended",
             extra_env={**FAST, "WAIT_S": "2", "SEAM_PROBE_ATTENDED_FACTOR": "1"})
    s = latest_summary(fake)
    assert "BLOCKED: session s1" in s and "ended early" not in s and "after 2s" in s, s
    out = (run_dir_of(fake) / "output-c.txt").read_text()
    assert out.count(">>> BLOCKED: session s1 waits on a permission prompt") == 1, out
    notices = [json.loads(l) for l in (run_dir_of(fake) / "ledger-c.jsonl").read_text().splitlines() if "attended-notice" in l]
    assert len(notices) == 1 and notices[0]["id"] and f"claude attach {notices[0]['id']}" in out, (out, notices)


def test_the_notice_goes_to_the_descriptor_the_tool_handed_down(monkeypatch, capfd):
    r, w = os.pipe()
    monkeypatch.setenv("SEAM_PROBE_TTY_FD", str(w))
    sp.tell_person("hello person\n")
    assert os.read(r, 100) == b"hello person\n" and capfd.readouterr().err == ""
    monkeypatch.setenv("SEAM_PROBE_TTY_FD", "")
    sp.tell_person("to stderr\n")
    assert capfd.readouterr().err == "to stderr\n"


def test_a_row_without_waiting_for_reads_blocked_and_names_nothing_extra(fake):
    # The real listing row read on Claude Code 2.1.334 carried cwd, id, kind, name, sessionId,
    # startedAt and state, no waitingFor; the fake's row is the same shape.
    make_suite(fake, {"c": (BLOCKED_WAIT, '"real"')})
    tool(fake, "run", "s", "--yes", extra_env={**FAST, "WAIT_S": "1", "SEAM_PROBE_BLOCKED_GRACE": "100"})
    assert "(waiting for:" not in latest_summary(fake) and "BLOCKED: session s1" in latest_summary(fake)


def test_a_waiting_for_field_is_named_when_a_row_has_it(monkeypatch, tmp_path):
    ledger = tmp_path / "l.jsonl"
    ledger.write_text(json.dumps({"kind": "session", "name": "s1", "display": "d1", "id": "abc12345"}) + "\n")
    monkeypatch.setenv("SEAM_PROBE_RUN", str(ledger))
    monkeypatch.setattr(sp, "listing", lambda include_done: [
        {"id": "abc12345", "name": "d1", "state": "blocked", "waitingFor": "sandbox request"}])
    monkeypatch.setattr(sp, "transcript_files", lambda uuid: [])
    ((name, sid, text),) = sp.blocked_info()
    assert (name, sid) == ("s1", "abc12345") and "(waiting for: sandbox request)" in text, text


def remote_cache(env, body):
    f = env["cfg"] / "remote-settings.json"
    f.write_text(body if isinstance(body, str) else json.dumps(body))
    return f


@pytest.mark.parametrize("body,key", [(ONLY, "allowManagedPermissionRulesOnly: true"),
                                      (BYPASS, 'disableBypassPermissionsMode: "disable"')])
def test_the_preflight_reads_the_server_managed_cache(fake, body, key):
    make_suite(fake, {"c": (UNATTENDED, '"real"')})
    remote_cache(fake, body)
    r = tool(fake, "run", "s", "--yes")
    assert r.returncode == 2 and "server-managed settings cache" in r.stderr and key in r.stderr, r.stderr
    assert not calls(fake, "--bg")
    r = tool(fake, "run", "s", "--yes", "--attended")
    assert "warning:" in r.stderr and calls(fake, "--bg")


def test_a_zero_byte_server_managed_cache_is_absent_not_a_finding_or_a_warning(fake):
    # Claude Code's Linux sandbox leaves an empty read-only placeholder at this path.
    make_suite(fake, {"c": (UNATTENDED, '"real"')})
    remote_cache(fake, "")
    r = tool(fake, "run", "s", "--yes")
    assert "refused" not in r.stderr and "could not be read" not in r.stderr and "warning" not in r.stderr, r.stderr
    assert calls(fake, "--bg")


def test_an_unreadable_server_managed_cache_is_reported_and_the_run_goes_on(fake):
    make_suite(fake, {"c": (UNATTENDED, '"real"')})
    remote_cache(fake, "{not json")
    r = tool(fake, "run", "s", "--yes")
    assert "server-managed settings cache" in r.stderr and "it was not checked" in r.stderr and calls(fake, "--bg"), r.stderr


def user_settings(env, body):
    (env["cfg"] / "settings.json").write_text(json.dumps(body))


def test_the_user_settings_bypass_key_stops_a_real_regime_case_only(fake):
    make_suite(fake, {"c": (UNATTENDED, '"real"')})
    user_settings(fake, BYPASS)
    r = tool(fake, "run", "s", "--yes")
    assert r.returncode == 2 and "the user settings file" in r.stderr and 'disableBypassPermissionsMode: "disable"' in r.stderr, r.stderr
    assert not calls(fake, "--bg")
    # `bare` launches with --setting-sources project: the user's file is not loaded, so it does not count.
    make_suite(fake, {"c": (UNATTENDED.replace("--regime real", "--regime bare"), '"bare"')}, name="t")
    r = tool(fake, "run", "t", "--yes")
    assert "refused" not in r.stderr and calls(fake, "--bg"), r.stderr


def test_the_user_settings_cannot_set_allow_managed_rules_only(fake):
    # That key is honored from managed sources alone, so a user file carrying it is no finding.
    make_suite(fake, {"c": (UNATTENDED, '"real"')})
    user_settings(fake, ONLY)
    r = tool(fake, "run", "s", "--yes")
    assert "refused" not in r.stderr and calls(fake, "--bg")


def test_a_macos_profile_is_read_only_there_and_best_effort(tmp_path, monkeypatch):
    import plistlib
    plist = tmp_path / "com.anthropic.claudecode.plist"
    plist.write_bytes(plistlib.dumps({"allowManagedPermissionRulesOnly": True}))
    monkeypatch.setattr(sp, "MANAGED_PLISTS", (str(plist), str(tmp_path / "missing.plist")))
    monkeypatch.setenv("CLAUDE_CONFIG_DIR", str(tmp_path / "cfg"))
    monkeypatch.delenv("SEAM_PROBE_MANAGED_SETTINGS_DIR", raising=False)
    monkeypatch.setattr(sp, "managed_settings_dir", lambda: tmp_path / "no-managed")
    monkeypatch.setattr(sys, "platform", "linux")
    assert sp.managed_findings(["real"]) == ([], [])
    monkeypatch.setattr(sys, "platform", "darwin")
    found, warnings = sp.managed_findings(["real"])
    assert len(found) == 1 and "configuration profile" in found[0] and "allowManagedPermissionRulesOnly" in found[0], found
    plist.write_bytes(b"not a plist")
    found, warnings = sp.managed_findings(["real"])
    assert not found and "could not be read" in warnings[0], warnings


def test_the_builtin_suite_depends_on_no_setting_a_managed_only_machine_ignores():
    import tomllib
    d = SHIPPED / "builtin-worktrees"
    cmds = [c for case in tomllib.loads((d / "suite.toml").read_text())["case"] for c in case["commands"].values()]
    assert cmds and not [c for c in cmds if re.search(r"\bgit (-C \S+ )?-c ", c)], cmds
    code = "\n".join(l for f in sorted(d.glob("*.sh")) for l in f.read_text().splitlines() if not l.lstrip().startswith("#"))
    assert "permissions" not in code and "enter-denied" not in code


MANAGED_ONLY = {"FAKE_CLAUDE_MANAGED_ONLY": "1"}


def test_enter_exit_runs_through_on_a_managed_only_machine(fake):
    shipped(fake)
    trust(fake, fake["sandbox"] / BWE)
    r = tool(fake, "run", "builtin-worktrees", "enter-exit", "--yes", extra_env=MANAGED_ONLY)
    s = bw_summary(fake)
    assert r.returncode == 4 and s.count(" PASS ") == 4 and "BLOCKED" not in s, r.stdout + s


def test_subagent_runs_through_on_a_managed_only_machine(fake):
    shipped(fake)
    trust(fake, fake["sandbox"] / BWS)
    r = tool(fake, "run", "builtin-worktrees", "subagent", "--yes", extra_env=MANAGED_ONLY)
    s = bw_summary(fake)
    assert s.count("ran in its own worktree") == 2 and "BLOCKED" not in s, r.stdout + s


def test_the_enter_blocked_plant_is_red_on_a_managed_only_machine(fake):
    shipped(fake)
    trust(fake, fake["sandbox"] / BWE)
    r = tool(fake, "red", "builtin-worktrees", "enter-exit", "--plant", "enter-blocked", "--yes", extra_env=MANAGED_ONLY)
    assert r.returncode == 0 and r.stdout.count(" RED ") == 1, r.stdout + bw_summary(fake)


def test_a_commit_with_a_git_dash_c_form_blocks_a_managed_only_session_and_the_run_says_so(fake, tmp_path):
    # The suite as it was: a copy with the `git -c` commit, run against a machine that asks for it.
    shutil.copytree(SHIPPED / "builtin-worktrees", tmp_path / "old" / "builtin-worktrees")
    toml = tmp_path / "old/builtin-worktrees/suite.toml"
    toml.write_text(toml.read_text().replace("git commit --allow-empty", "git -c commit.gpgsign=false commit --allow-empty"))
    fake["env"]["SEAM_PROBE_SUITES"] = str(tmp_path / "old")
    trust(fake, fake["sandbox"] / BWE)
    # A blocked arm waits out the session wait in full, once per arm: 1 s, as the other no-mark cases use,
    # rather than the fixture's 10 (45 s of the suite's wall time otherwise).
    tool(fake, "run", "builtin-worktrees", "enter-exit", "--yes", extra_env=dict(MANAGED_ONLY, SEAM_PROBE_SESSION_WAIT="1"))
    s = bw_summary(fake)
    assert "BLOCKED" in s and "git -c commit.gpgsign=false commit --allow-empty -m" in s, s


def test_the_commits_need_no_dash_c_where_a_global_config_signs(fake, tmp_path):
    g = tmp_path / "signing-gitconfig"
    g.write_text("[commit]\n\tgpgsign = true\n[gpg]\n\tformat = ssh\n[user]\n\tsigningkey = /nonexistent/key\n")
    fake["env"]["GIT_CONFIG_GLOBAL"] = str(g)
    shipped(fake)
    trust(fake, fake["sandbox"] / BWE)
    tool(fake, "run", "builtin-worktrees", "enter-exit", "--yes")
    assert bw_summary(fake).count(" PASS ") == 4, bw_summary(fake)


def test_builtin_worktrees_skip_without_trust(fake):
    shipped(fake)
    for case in ("enter-exit", "subagent"):
        r = tool(fake, "run", "builtin-worktrees", case, "--yes")
        assert r.returncode == 6 and "&& claude" in bw_summary(fake) and not calls(fake, "--bg"), r.stdout


def test_builtin_subagent_case(fake):
    shipped(fake)
    trust(fake, fake["sandbox"] / BWS)
    r = tool(fake, "run", "builtin-worktrees", "subagent", "--yes")
    s = bw_summary(fake)
    assert r.returncode == 4 and s.count("ran in its own worktree") == 2, r.stdout + s
    # A plant run leaves its control marks in the fixture directory; the next run must not read them.
    r = tool(fake, "red", "builtin-worktrees", "subagent", "--plant", "hooks-on", "--yes")
    assert r.returncode == 0, r.stdout
    r = tool(fake, "run", "builtin-worktrees", "subagent", "--yes")
    assert r.returncode == 4 and bw_summary(fake).count("ran in its own worktree") == 2, r.stdout + bw_summary(fake)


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
    run_dir = max((fake["state"] / "session-lifecycle").glob("2*"), key=lambda p: p.name)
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
            os.kill(int(json.loads(f.read_text())["pid"]), signal.SIGTERM)
        except (OSError, ValueError, KeyError):
            pass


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
    # pytest-xdist runs the tests on several workers. Most of this suite's time is waiting on the
    # fake claude's idle caps and polls, not CPU: run one at a time it was 515 s of the base's 684 s
    # cold run (measured 2026-11-21). Every test's state is under its own tmp_path,
    # which xdist makes per worker. A `-n` given on the command line comes later and wins.
    # `--maxschedchunk 1` hands each worker one test at a time, so no worker is left holding a queue
    # of slow tests while others sit idle. (Until 2026-11-30 the two tests read at a 90 s cap were
    # also moved first, to start at once; on the fake clock neither is long.)
    # apply-suites.py's share of the CPUs when it runs this suite beside others; alone, up to 8.
    workers = os.environ.get("DOTFILES_SUITE_WORKERS") or str(min(8, os.cpu_count() or 2))
    sys.exit(pytest.main([__file__, "-q", "-p", "no:cacheprovider", "-n", workers, "--maxschedchunk", "1",
                          *sys.argv[1:]]))
