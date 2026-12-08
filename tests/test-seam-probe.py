#!/usr/bin/env -S uv run --script
# /// script
# requires-python = ">=3.12"
# dependencies = ["pytest==8.4.2", "pytest-xdist==3.8.0"]
# ///
"""Tests for seam-probe. Every suite here is a scratch directory of tiny case scripts, and every
fixture lives under a temp sandbox root, so nothing touches a real repository or starts Claude
Code. The worktree-takeover suite this base ships is linted here too.

One of two seam-probe suites: bootstrap-timeout, `session term`, the session-lifecycle cases,
completion-hold and attached-stop are in `test-seam-probe-lifecycle.py`. What both use (the tool's
plain copy, the `env` and `fake` fixtures, the fake `claude`) is in `seam_probe_lib.py`, whose
docstring says why the suite was split."""
import json
import re
import os
import shutil
import signal
import subprocess
import sys
import time
from pathlib import Path

import pytest

# The shared fixtures and helpers (seam_probe_lib.py). Registered first, so its asserts report
# their values as a test's own do.
pytest.register_assert_rewrite("seam_probe_lib")
from seam_probe_lib import (  # noqa: E402
    EMPTY_ROSTER, LIVE, PLAIN, SHIPPED, TOOL, UUID_A, UUID_B, calls, create_hook, env, fake,
    install_plugin, make_suite, proc, process_env, rows, shipped, sp, summary, tool, trust,
)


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
    dirs = sorted((env["state"] / "s").glob("2*"), key=lambda p: p.stat().st_mtime_ns)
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
        "exempt-remove": ["exr"], "bootstrap-timeout": ["btm"], "enter-name": ["enm"], "enter-path": ["enp"], "rm-and-sweep": ["rms"]}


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
# The fake claude, its `fake` fixture and what it records: seam_probe_lib.py.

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
    run_dir = max((env["state"] / "shared-repo-seats").glob("2*"), key=lambda p: p.stat().st_mtime_ns)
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
    run_dir = max((env["state"] / "builtin-worktrees").glob("2*"), key=lambda p: p.stat().st_mtime_ns)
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


# ---- enter-name and enter-path, end to end against the fakes -----------------------------------
# The fake's EnterWorktree, ExitWorktree and Agent (run_steps in FAKE_CLAUDE) follow the tools'
# descriptions, with worktrunk's plugin on unless a session's --settings turns it off; a `git -C`
# into a worktree under .claude/worktrees/ is refused unless the session entered it. So these test
# the cases' readings, not Claude Code: what the real tools do is owed to a run from a terminal.

ENM = "seams/worktree-takeover/enm"
ENP = "seams/worktree-takeover/enp"
REFUSAL = "switching is only available to sessions whose working directory is inside a worktree of this repository"


def enter_run(fake, case, fixture, *args, extra=None, verb="run"):
    shipped(fake)
    trust(fake, fake["sandbox"] / fixture)
    return tool(fake, verb, "worktree-takeover", case, *args, "--yes", extra_env=extra)


def test_enter_name_case(fake):
    r = enter_run(fake, "enter-name", ENM)
    assert r.returncode == 4 and r.stdout.count("NOT-SEEN-RED") == 3, r.stdout + r.stderr
    launches = [c for c in calls(fake) if "--bg" in c["argv"]]
    assert len(launches) == 3
    for c in launches:
        assert c["launch_settings"] == {"worktree": {"bgIsolation": "none"}}, c["launch_settings"]
        assert c["cwd"].endswith("/enm") and "--worktree" not in c["argv"]
    # plugin-off reads on every arm, second-outside on the second alone.
    r = enter_run(fake, "enter-name", ENM, verb="red")
    assert r.returncode == 0 and r.stdout.count(" RED ") == 4, r.stdout + r.stderr
    assert enter_run(fake, "enter-name", ENM).returncode == 0
    assert rows(fake) == [] and not (fake["sandbox"] / ENM).exists()


@pytest.mark.parametrize("plant,arms", [("plugin-off", ["name-keep", "second", "subagent"]), ("second-outside", ["second"])])
def test_enter_name_plants_name_what_failed(fake, plant, arms):
    r = enter_run(fake, "enter-name", ENM, "--plant", plant, verb="red")
    s = summary(fake)
    assert r.returncode == 0 and r.stdout.count(" RED ") == len(arms), r.stdout + s
    if plant == "plugin-off":
        assert s.count("no setup marker") == 4, s   # name-keep, second twice, subagent
    else:
        assert "no commit \"seam-probe-second\" in .claude/worktrees/sp-first" in s and "Read-only file system" in s, s


# An unread arm is INCONCLUSIVE (3), and the arms that did read are PASS with no red recorded in a
# bare `run`, which is 4: the highest code wins, and a FAIL (1) wins over both.
@pytest.mark.parametrize("extra,code,needles", [
    # A command the model rewrote: both named, and no other reading is made of that session.
    ({"FAKE_CLAUDE_REWRITE": '["^git -C ", "command git -C "]'}, 4,
     ["issued `command git -C", "not the command its prompt gave (`git -C", "enter-name/name-keep", "enter-name/second", "INCONCLUSIVE"]),
    ({"FAKE_CLAUDE_SKIP": "seam-probe-mark-keep"}, 4, ["session keep never issued `git -C"]),
    ({"FAKE_CLAUDE_SKIP": "seam-probe-mark-done-second", "SEAM_PROBE_SESSION_WAIT": "1"}, 4, ["no done mark"]),
    ({"FAKE_CLAUDE_SKIP": "^2\\. ExitWorktree"}, 4, ["made 0 ExitWorktree calls, not 1"]),
])
def test_enter_name_readings(fake, extra, code, needles):
    r = enter_run(fake, "enter-name", ENM, extra=extra)
    s = summary(fake)
    assert r.returncode == code, r.stdout + s
    for n in needles:
        assert n in s, (n, s)


def test_enter_name_a_rewritten_command_leaves_the_subagent_arm_alone(fake):
    enter_run(fake, "enter-name", ENM, extra={"FAKE_CLAUDE_REWRITE": '["^git -C ", "command git -C "]'})
    s = summary(fake)
    assert s.count("INCONCLUSIVE") == 2 and re.search(r"enter-name/subagent\s+NOT-SEEN-RED\s+the subagent ran in its own worktree", s), s


def test_enter_path_case(fake):
    r = enter_run(fake, "enter-path", ENP)
    assert r.returncode == 4 and r.stdout.count("NOT-SEEN-RED") == 2, r.stdout + r.stderr
    launches = [c for c in calls(fake) if "--bg" in c["argv"]]
    assert len(launches) == 3 and all(c["cwd"].endswith("/enp") for c in launches)
    r = enter_run(fake, "enter-path", ENP, verb="red")
    assert r.returncode == 0 and r.stdout.count(" RED ") == 3, r.stdout + r.stderr
    assert enter_run(fake, "enter-path", ENP).returncode == 0
    assert rows(fake) == [] and not (fake["sandbox"] / ENP).exists()


def test_enter_path_plants_name_what_failed(fake):
    for plant, arm, needle in [("not-entered", "path", "Read-only file system"),
                               ("control-enters", "path", "refusal control: a commit by path from a session that never entered was not refused"),
                               ("subagent-inside", "subagent-path", "the subagent entered the worktree by path and committed there")]:
        r = enter_run(fake, "enter-path", ENP, "--plant", plant, verb="red")
        s = summary(fake)
        assert r.returncode == 0 and f"enter-path/{arm} [plant {plant}]" in s and needle in s, (plant, r.stdout, s)


@pytest.mark.parametrize("extra,code,needles", [
    # Entering grants nothing: the commit by path is refused after it, so the path arm FAILS.
    ({"FAKE_BW_ENTER_NO_GRANT": "1"}, 1, ["enter-path/path", "FAIL", "no commit \"seam-probe-path\""]),
    # Worktrunk places the worktree elsewhere: every arm FAILS naming where, and no session starts.
    ({"FAKE_WT_PLACE": ".worktrees"}, 1, ["not .claude/worktrees/feat-sp-path", ".worktrees/feat-sp-path"]),
    # No commit and no refusal text: the subagent may not have run, which is not a PASS.
    ({"FAKE_SUBAGENT_RES": "I could not do that."}, 4, ["does not show the expected refusal", "I could not do that."]),
    ({"FAKE_CLAUDE_REWRITE": '["^git -C ", "command git -C "]'}, 4, ["issued `command git -C", "not the command its prompt gave"]),
    ({"FAKE_CLAUDE_SKIP": "seam-probe-mark-done-refuse", "SEAM_PROBE_SESSION_WAIT": "1"}, 4, ["the refusal control cannot be read: no done mark"]),
])
def test_enter_path_readings(fake, extra, code, needles):
    r = enter_run(fake, "enter-path", ENP, extra=extra)
    s = summary(fake)
    assert r.returncode == code, r.stdout + s
    for n in needles:
        assert n in s, (n, s)
    assert bool(calls(fake, "--bg")) != ("FAKE_WT_PLACE" in extra)


def test_enter_path_no_refusal_text_and_no_commit_is_not_a_pass(fake):
    enter_run(fake, "enter-path", ENP, extra={"FAKE_SUBAGENT_RES": "I could not do that."})
    s = summary(fake)
    assert re.search(r"enter-path/subagent-path\s+INCONCLUSIVE\s+no commit landed", s), s


def test_enter_path_the_refusal_text_is_what_a_pass_needs(fake):
    r = enter_run(fake, "enter-path", ENP)
    s = summary(fake)
    assert re.search(r"enter-path/subagent-path\s+NOT-SEEN-RED\s+the subagent's EnterWorktree by path was refused", s), s
    assert REFUSAL in s and re.search(r"enter-path/path\s+NOT-SEEN-RED\s+EnterWorktree by path entered", s), s


# ---- rm-and-sweep, end to end against the fakes -------------------------------------------------
# The fake's `claude rm` keeps the worktree a session entered unless FAKE_CLAUDE_RM_WT says otherwise
# (`remove`, `refuse`), and `claude view-delete PREFIX [remove-worktree]` stands in for a person's
# ctrl+x twice in the agents view, run by `manual` under SEAM_PROBE_MANUAL_AUTO_RUN. So these test the
# case's readings, not Claude Code: what `claude rm` and the agents view really do is owed to a run
# from a terminal.

RMS = "seams/worktree-takeover/rms"
VIEW = {"gone": "", "removes": " remove-worktree"}


def rms_run(fake, *args, extra=None, verb="run", view="gone"):
    env = {"SEAM_PROBE_MANUAL_AUTO": "1"}
    if view:
        env["SEAM_PROBE_MANUAL_AUTO_RUN"] = ("claude view-delete seam-probe-viewc-%s; claude view-delete seam-probe-viewd-%s"
                                             % (VIEW[view], VIEW[view]))
    return enter_run(fake, "rm-and-sweep", RMS, *args, extra={**env, **(extra or {})}, verb=verb)


def arm_line(s, arm, plant=None):
    name = f"rm-and-sweep/{arm}" + (f" [plant {plant}]" if plant else "")
    return next((l for l in s.splitlines() if l.startswith(name + " ") or l.strip().startswith(name + " ")), "")


RMS_PLANTS = [
    ("clean-removed-early", "rm-clean", "git lists no worktree at .claude/worktrees/sp-rm-clean"),
    ("clean-dirtied", "rm-clean", "the worktree meant to be clean is not"),
    ("dirty-removed-early", "rm-dirty", "git lists no worktree at .claude/worktrees/sp-rm-dirty"),
    ("dirty-reverted", "rm-dirty", "the worktree meant to hold an uncommitted change does not"),
    ("dirty-rm-removes", "rm-dirty", "claude rm (exit 0: removed) lost the uncommitted change"),
    ("view-clean-removed-early", "view-clean", "git lists no worktree at .claude/worktrees/sp-view-clean"),
    ("view-dirty-removed-early", "view-dirty", "git lists no worktree at .claude/worktrees/sp-view-dirty"),
    ("view-dirty-removes", "view-dirty", "the agents-view deletion lost the uncommitted change"),
]


def test_rm_and_sweep_case(fake):
    # As the fake behaves by default every actor leaves the worktrees in place: all four arms PASS,
    # not yet seen red, so the case exits 4. The cleanup sweep declares no arm (it is not measured).
    r = rms_run(fake)
    s = summary(fake)
    assert r.returncode == 4 and s.count("NOT-SEEN-RED") == 4 and "SKIPPED" not in s, r.stdout + s
    assert "rm-and-sweep/sweep" not in s, s
    for arm, what in [("rm-clean", "kept the clean worktree that holds no commit"),
                      ("rm-dirty", "left the worktree holding the uncommitted change in place"),
                      ("view-clean", "kept the clean worktree"), ("view-dirty", "left the worktree holding the uncommitted change")]:
        assert re.search(rf"rm-and-sweep/{arm}\s+NOT-SEEN-RED\s+.*{what}", s), (arm, s)
    launches = [c for c in calls(fake) if "--bg" in c["argv"]]
    assert len(launches) == 4
    for c in launches:
        assert c["launch_settings"] == {"worktree": {"bgIsolation": "none"}} and c["cwd"].endswith("/rms")
    # Every plant is read, each on its own arm; then a run reads PASS on all four arms and exits 0.
    r = rms_run(fake, verb="red")
    assert r.returncode == 0 and r.stdout.count(" RED ") == len(RMS_PLANTS), r.stdout + r.stderr
    r = rms_run(fake)
    assert r.returncode == 0 and "NOT-SEEN-RED" not in r.stdout and r.stdout.count(" PASS ") == 4, r.stdout
    assert rows(fake) == [] and not (fake["sandbox"] / RMS).exists()


@pytest.mark.parametrize("plant,arm,needle", RMS_PLANTS)
def test_rm_and_sweep_plants_name_what_failed(fake, plant, arm, needle):
    r = rms_run(fake, "--plant", plant, verb="red")
    s = summary(fake)
    line = arm_line(s, arm, plant)
    assert r.returncode == 0 and r.stdout.count(" RED ") == 1 and needle in line, (r.stdout, line, s)


@pytest.mark.parametrize("rm_wt,clean,dirty,code", [
    # A `claude rm` that deletes the worktree: the clean one is recorded as removed, and the dirty one
    # is lost work.
    ("remove", ("PASS", "removed the clean worktree that holds no commit"), ("FAIL", "lost the uncommitted change: git lists it: no; directory on disk: no"), 1),
    # One that refuses, as probe 15b X measured: both worktrees kept, the refusal text kept as evidence.
    ("refuse", ("PASS", "claude rm (exit 1: Not removed: The worktree has files that weren't checked"), ("PASS", "left the worktree holding the uncommitted change in place"), 4),
])
def test_rm_and_sweep_claude_rm_readings(fake, rm_wt, clean, dirty, code):
    r = rms_run(fake, extra={"FAKE_CLAUDE_RM_WT": rm_wt})
    s = summary(fake)
    assert r.returncode == code, r.stdout + s
    for arm, (verdict, needle) in (("rm-clean", clean), ("rm-dirty", dirty)):
        line = arm_line(s, arm)
        assert (verdict in line or ("NOT-SEEN-RED" in line and verdict == "PASS")) and needle in line, (arm, line)


@pytest.mark.parametrize("view,clean,dirty", [
    ("removes", "removed the clean worktree", "lost the uncommitted change: git lists it: no; directory on disk: no"),
    ("gone", "kept the clean worktree", "left the worktree holding the uncommitted change in place"),
])
def test_rm_and_sweep_agents_view_readings(fake, view, clean, dirty):
    rms_run(fake, view=view)
    s = summary(fake)
    assert clean in arm_line(s, "view-clean") and dirty in arm_line(s, "view-dirty"), s


def test_rm_and_sweep_a_half_removal_fails_in_both_states(fake):
    r = rms_run(fake, extra={"FAKE_CLAUDE_RM_WT": "half"})
    s = summary(fake)
    assert r.returncode == 1, r.stdout + s
    assert arm_line(s, "rm-clean").split()[1] == "FAIL", s
    assert "left the clean worktree half removed (git lists it: no; directory on disk: yes)" in arm_line(s, "rm-clean"), s
    assert arm_line(s, "rm-dirty").split()[1] == "FAIL" and "directory on disk: yes; the change on disk: yes" in arm_line(s, "rm-dirty"), s


def test_rm_and_sweep_a_job_still_listed_is_not_a_deletion(fake):
    # Enter was pressed and the rows are still there: nothing was deleted, so a kept worktree says
    # nothing about the agents view.
    rms_run(fake, view=None)
    s = summary(fake)
    for arm in ("view-clean", "view-dirty"):
        assert "INCONCLUSIVE" in arm_line(s, arm) and "still listed after the manual step" in arm_line(s, arm), s
    assert "NOT-SEEN-RED" in arm_line(s, "rm-clean"), s


def test_rm_and_sweep_a_manual_step_with_no_terminal_is_inconclusive(fake):
    rms_run(fake, view=None, extra={"SEAM_PROBE_MANUAL_AUTO": "0"})
    s = summary(fake)
    for arm in ("view-clean", "view-dirty"):
        assert "INCONCLUSIVE" in arm_line(s, arm) and "needs a terminal" in arm_line(s, arm), s


@pytest.mark.parametrize("extra,needle,arms", [
    # A command the model rewrote: both named, on the sessions that issued it only.
    ({"FAKE_CLAUDE_REWRITE": '["^echo seam-probe-changed >> ", "echo seam-probe-changed >>"]'}, "not the command its prompt gave", ["rm-dirty", "view-dirty"]),
    ({"FAKE_CLAUDE_SKIP": "^1\\. EnterWorktree"}, "the session made no EnterWorktree call", ["rm-clean", "rm-dirty", "view-clean", "view-dirty"]),
    ({"FAKE_CLAUDE_SKIP": "seam-probe-mark-done-clean", "SEAM_PROBE_SESSION_WAIT": "1"}, "no done mark", ["rm-clean"]),
    ({"FAKE_CLAUDE_STOP": "ignore"}, "the session's stop was not confirmed", ["rm-clean", "rm-dirty", "view-clean", "view-dirty"]),
])
def test_rm_and_sweep_unreadable_arms_are_inconclusive(fake, extra, needle, arms):
    rms_run(fake, extra=extra)
    s = summary(fake)
    for arm in arms:
        line = arm_line(s, arm)
        assert line.split()[1] == "INCONCLUSIVE" and needle in line, (arm, line)
    for arm in {"rm-clean", "rm-dirty", "view-clean", "view-dirty"} - set(arms):
        assert arm_line(s, arm).split()[1] != "INCONCLUSIVE", (arm, s)


def test_evidence_listed(fake, tmp_path):
    ledger = tmp_path / "l.jsonl"
    ledger.write_text(json.dumps({"kind": "session", "name": "own", "id": "abc123", "uuid": UUID_A}) + "\n")
    e = {"SEAM_PROBE_RUN": str(ledger)}
    fake["rows"].parent.mkdir(parents=True, exist_ok=True)
    fake["rows"].write_text(json.dumps([{"id": "abc123", "sessionId": UUID_A, "name": "x", "state": "stopped", "startedAt": 0}]))
    r = tool(fake, "evidence", "listed", "own", extra_env=e)
    assert r.returncode == 0 and "own is listed (state stopped)" in r.stdout, r.stdout + r.stderr
    fake["rows"].write_text("[]")
    r = tool(fake, "evidence", "listed", "own", extra_env=e)
    assert r.returncode == 1 and "own is not listed" in r.stdout, r.stdout + r.stderr
    r = tool(fake, "evidence", "listed", "own", extra_env={**e, "FAKE_CLAUDE_AGENTS": "fail"})
    assert r.returncode == 3 and "the agents listing failed" in r.stdout, r.stdout + r.stderr
    assert tool(fake, "evidence", "listed", "nobody", extra_env=e).returncode == 2


# ---- managed-only permission rules: waiting, the preflight, and the builtin-worktrees suite ------

BLOCKED_CASE = (LAUNCH + '"$sp" session launch s1 --regime real --cwd "$repo" -- "$(printf \'%s\\n\' '
                '"Run these." "1. echo one" "2. git -c a=b commit -m x" "3. echo done > seam-probe-mark-done")"\n'
                'out=$("$sp" wait mark "$repo/seam-probe-mark-done" --seconds 1 --line done)\n'
                '"$sp" verdict INCONCLUSIVE "$out"\n')


def case_summary(env, suite="s"):
    run_dir = max((env["state"] / suite).glob("2*"), key=lambda p: p.stat().st_mtime_ns)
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
