#!/usr/bin/env -S uv run --script
# /// script
# requires-python = ">=3.15"
# dependencies = ["pytest==8.4.2"]
# ///
"""Tests for launch-count, which counts the process launches a command causes and splits them into
the tool under test and its harness.

The parser is tested on synthetic strace logs written to a temp dir and read through `--log`, so a
case states exactly which lines strace wrote and in what order. The run form is tested for its exit
statuses and, where strace works, with one live run: a tiny Python tool that spawns two children
through `subprocess` (posix_spawn or vfork), whose children must count as tool. launch-count runs as
a subprocess, the way a user meets it."""
import json
import os
import shutil
import subprocess
import sys
from pathlib import Path

import pytest
from source_dir import source_path  # noqa: E402

HERE = Path(__file__).resolve().parent
TOOL = HERE.parent / source_path("private_dot_local") / "bin" / "executable_launch-count"

ARGV = "0x7ffd /* 3 vars */"


def ex(pid, path, name=None, ok=True):
    """A one-line execve record, as strace writes it when nothing interleaves."""
    res = "0" if ok else "-1 ENOENT (No such file or directory)"
    return f'{pid}  execve("{path}", ["{name or os.path.basename(path)}"], {ARGV}) = {res}'


def clone(parent, child, flags="CLONE_CHILD_CLEARTID|CLONE_CHILD_SETTID|SIGCHLD"):
    return f"{parent}  clone(child_stack=NULL, flags={flags}, child_tidptr=0x1) = {child}"


THREAD = "CLONE_VM|CLONE_FS|CLONE_FILES|CLONE_SIGHAND|CLONE_THREAD|CLONE_SYSVSEM"


@pytest.fixture
def env(tmp_path):
    tools = tmp_path / "tools"
    tools.mkdir()
    (tools / "mytool").write_text("#!/bin/sh\n")
    (tools / "executable_srctool").write_text("#!/bin/sh\n")

    def count(lines, *extra):
        log = tmp_path / "strace.log"
        log.write_text("\n".join(lines) + "\n")
        p = subprocess.run([sys.executable, str(TOOL), "--tools", str(tools), "--json", *extra,
                            "--log", str(log)], capture_output=True, text=True)
        assert p.returncode == 0, p.stderr
        return json.loads(p.stdout)

    count.tools = tools
    count.tmp = tmp_path
    return count


def test_vfork_child_exec_before_parent_return_is_tool(env):
    """posix_spawn/vfork: the child's execve is logged before the parent's return line names it."""
    r = env([
        ex(10, "/t/mytool"),
        "10  vfork( <unfinished ...>",
        ex(11, "/usr/bin/true"),
        "10  <... vfork resumed>)              = 11",
        "10  vfork( <unfinished ...>",
        ex(12, "/bin/echo"),
        "10  <... vfork resumed>)              = 12",
    ])
    assert r["execs"]["tool"] == 3 and r["execs"]["harness"] == 0
    assert r["forks"] == {"total": 2, "tool": 2, "harness": 0}
    assert r["tool_execs_by_tool"] == [["mytool", 3]]


def test_same_shape_under_a_harness_parent_stays_harness(env):
    """The control for the case above: nothing marks the parent, so the child is harness."""
    r = env([
        ex(10, "/bin/sh"),
        "10  vfork( <unfinished ...>",
        ex(11, "/usr/bin/true"),
        "10  <... vfork resumed>)              = 11",
    ])
    assert r["execs"]["tool"] == 0 and r["execs"]["harness"] == 2
    assert r["forks"]["harness"] == 1 and r["forks"]["tool"] == 0


def test_unfinished_and_resumed_pairs(env):
    r = env([
        ex(10, "/t/mytool"),
        "10  clone(child_stack=NULL, flags=CLONE_CHILD_CLEARTID|SIGCHLD <unfinished ...>",
        '11  execve("/usr/bin/a", ["a"], 0x1 /* 2 vars */ <unfinished ...>',
        "10  <... clone resumed>, child_tidptr=0x1) = 11",
        "11  <... execve resumed>)             = 0",
        '10  execve("/usr/bin/b", ["b"], 0x1 /* 2 vars */ <unfinished ...>',
        "10  <... execve resumed>)             = 0",
    ])
    assert r["execs"]["total"] == 3 and r["execs"]["tool"] == 3
    assert r["forks"]["total"] == 1
    assert dict(map(tuple, r["top_exec_names"]["tool"]))["a"] == 1


def test_failed_exec_is_counted_apart(env):
    r = env([
        ex(10, "/bin/sh"),
        clone(10, 11),
        ex(11, "/usr/local/bin/grep", ok=False),
        ex(11, "/usr/bin/grep"),
    ])
    assert r["execs"]["total"] == 2 and r["execs"]["failed"] == 1
    assert r["execs"]["failed_harness"] == 1
    assert dict(map(tuple, r["top_exec_names"]["harness"])) == {"sh": 1, "grep": 1}


def test_failed_exec_of_a_tool_name_does_not_mark(env):
    r = env([ex(10, "/bin/sh"), clone(10, 11), ex(11, "/nowhere/mytool", ok=False), ex(11, "/usr/bin/a")])
    assert r["execs"]["tool"] == 0 and r["execs"]["harness"] == 2


def test_thread_clones_are_not_launches_but_carry_ancestry(env):
    r = env([
        ex(10, "/t/mytool"),
        clone(10, 12, THREAD),
        clone(10, 13, THREAD),
        clone(12, 14),          # a process forked from a thread of the tool
        ex(14, "/usr/bin/a"),
    ])
    assert r["thread_clones"] == 2
    assert r["forks"] == {"total": 1, "tool": 1, "harness": 0}
    assert r["execs"]["tool"] == 2


@pytest.mark.parametrize("program,argv", [
    ("/bin/sh", ["sh", "/t/mytool"]),
    ("/usr/bin/python3", ["python3", "-u", "/t/mytool"]),
    ("/usr/bin/env", ["env", "python3", "/t/mytool"]),
    ("/usr/bin/bash", ["bash", "/t/executable_srctool"]),
])
def test_interpreter_script_marks_its_children(env, program, argv):
    q = ", ".join('"%s"' % a for a in argv)
    r = env([
        ex(9, "/bin/sh"),
        clone(9, 10),
        f'10  execve("{program}", [{q}], {ARGV}) = 0',
        clone(10, 11),
        ex(11, "/usr/bin/a"),
    ])
    assert r["execs"] == {"total": 3, "tool": 2, "harness": 1, "failed": 0, "failed_tool": 0, "failed_harness": 0}
    assert r["forks"] == {"total": 2, "tool": 1, "harness": 1}


def test_a_non_interpreter_naming_a_tool_does_not_mark(env):
    r = env([ex(9, "/bin/sh"), clone(9, 10), '10  execve("/usr/bin/cat", ["cat", "/t/mytool"], 0x1) = 0',
             clone(10, 11), ex(11, "/usr/bin/a")])
    assert r["execs"]["tool"] == 0 and r["forks"]["tool"] == 0


def test_executable_prefix_is_removed_from_a_tool_name(env):
    r = env([ex(10, "/home/u/.local/bin/srctool")])
    assert r["execs"]["tool"] == 1 and r["tool_execs_by_tool"] == [["srctool", 1]]


def test_pid_reuse_is_attributed_per_generation(env):
    """Pid 20 is a tool's child, then (after it exits) a harness process's child."""
    r = env([
        ex(5, "/bin/sh"),
        clone(5, 10),
        ex(10, "/t/mytool"),
        clone(10, 20),
        ex(20, "/usr/bin/a"),
        clone(5, 20),
        ex(20, "/usr/bin/b"),
    ])
    sides = {k: dict(map(tuple, v)) for k, v in r["top_exec_names"].items()}
    assert sides["tool"] == {"mytool": 1, "a": 1}
    assert sides["harness"] == {"sh": 1, "b": 1}
    assert r["forks"] == {"total": 3, "tool": 1, "harness": 2}
    assert r["pids_reused"] == 1


def test_a_process_whose_launch_is_missing_is_an_orphan(env):
    r = env([ex(10, "/bin/sh"), ex(77, "/usr/bin/a")])
    assert r["orphan_processes"] == 1 and r["execs"]["harness"] == 2


def test_text_report_names_every_figure(env):
    log = env.tmp / "t.log"
    log.write_text("\n".join([ex(10, "/t/mytool"), clone(10, 11), ex(11, "/usr/bin/a", ok=False)]) + "\n")
    p = subprocess.run([sys.executable, str(TOOL), "--tools", str(env.tools), "--log", str(log)],
                       capture_output=True, text=True)
    assert p.returncode == 0
    for needle in ("successful execs: 1 total, 1 tool, 0 harness", "failed execs:     1",
                   "process forks:    1 total, 1 tool", "thread clones:", "tool top:", "harness top:",
                   "tool execs by tool: mytool 1"):
        assert needle in p.stdout, needle


def test_top_list_is_capped_at_twelve(env):
    lines = [ex(10, "/bin/sh")] + [ex(10, "/usr/bin/c%02d" % i) for i in range(20)]
    assert len(env(lines)["top_exec_names"]["harness"]) == 12


def run(*args, path=None):
    e = dict(os.environ)
    if path is not None:
        e["PATH"] = path
    return subprocess.run([sys.executable, str(TOOL), *args], capture_output=True, text=True, env=e)


def strace_usable():
    if not sys.platform.startswith("linux") or shutil.which("strace") is None:
        return "strace is not on PATH or this is not Linux"
    p = subprocess.run(["strace", "-f", "-qq", "-o", os.devnull, "-e", "trace=execve", "true"],
                       capture_output=True, text=True)
    return "" if p.returncode == 0 else "strace cannot trace here: " + p.stderr.strip()[:100]


NO_STRACE = strace_usable()
needs_strace = pytest.mark.skipif(bool(NO_STRACE), reason=NO_STRACE or "")


def test_exit_status_is_the_commands_own(tmp_path):
    if NO_STRACE:
        pytest.skip(NO_STRACE)
    for code in (0, 3, 42):
        p = run("--tools", str(tmp_path), "--", "sh", "-c", f"exit {code}")
        assert p.returncode == code, p.stderr
        assert "successful execs:" in p.stdout


def test_a_signal_death_maps_to_128_plus_n(tmp_path):
    if NO_STRACE:
        pytest.skip(NO_STRACE)
    p = run("--tools", str(tmp_path), "--", "sh", "-c", "kill -TERM $$")
    assert p.returncode == 128 + 15, p.stderr


def test_own_failures_exit_125_with_one_line(tmp_path):
    empty = tmp_path / "empty.log"
    empty.write_text("")
    cases = [
        (("--tools", str(tmp_path), "--log", str(empty)), None, "no execve"),
        (("--tools", str(tmp_path), "--log", str(tmp_path / "missing.log")), None, "cannot read log"),
        (("--tools", str(tmp_path / "nope"), "--log", str(empty)), None, "tools directory"),
        (("--tools", str(tmp_path)), None, "either"),
        (("--tools", str(tmp_path), "--log", str(empty), "--", "true"), None, "either"),
        (("--tools", str(tmp_path), "--bogus"), None, "unknown argument"),
    ]
    # A command to run meets the machine first: macOS has no strace, so there it is refused as such
    # before the command is looked up.
    run_needle = "unavailable on macOS" if sys.platform == "darwin" else "not found"
    cases.append((("--tools", str(tmp_path), "--", "no-such-command-xyz"), None, run_needle))
    if sys.platform.startswith("linux"):
        # PATH holds an empty directory: python3 is run by absolute path, strace is not found.
        d = tmp_path / "emptybin"
        d.mkdir()
        cases.append((("--tools", str(tmp_path), "--", "true"), str(d), "strace"))
    for args, path, needle in cases:
        p = run(*args, path=path)
        assert p.returncode == 125, (args, p.stdout, p.stderr)
        assert needle in p.stderr, (args, p.stderr)
        assert len(p.stderr.strip().splitlines()) == 1, p.stderr


def test_keep_log_keeps_the_raw_log(tmp_path):
    if NO_STRACE:
        pytest.skip(NO_STRACE)
    kept = tmp_path / "kept.log"
    p = run("--tools", str(tmp_path), "--keep-log", str(kept), "--", "sh", "-c", "true")
    assert p.returncode == 0, p.stderr
    assert "execve(" in kept.read_text()
    again = run("--tools", str(tmp_path), "--json", "--log", str(kept))
    assert json.loads(again.stdout)["execs"]["total"] >= 1


@needs_strace
def test_live_python_tool_children_count_as_tool(tmp_path):
    """A Python tool's subprocess children (posix_spawn or vfork) belong to the tool."""
    tools = tmp_path / "tools"
    tools.mkdir()
    tool = tools / "spawner"
    tool.write_text(f"#!{sys.executable}\nimport subprocess\n"
                    "subprocess.run(['/bin/true'])\nsubprocess.run(['/bin/echo', 'x'], capture_output=True)\n")
    tool.chmod(0o755)
    # The harness is the shell that starts the tool; the two children are the tool's.
    p = run("--tools", str(tools), "--json", "--", "sh", "-c", f'"{tool}"')
    assert p.returncode == 0, p.stderr
    r = json.loads(p.stdout.strip().splitlines()[-1])
    names = dict(map(tuple, r["top_exec_names"]["tool"]))
    assert names.get("true") == 1 and names.get("echo") == 1, r
    assert r["execs"]["harness"] == 1 and set(dict(map(tuple, r["top_exec_names"]["harness"]))) == {"sh"}, r
    assert r["forks"]["tool"] >= 2, r


if __name__ == "__main__":
    sys.exit(pytest.main([__file__, "-q", "-p", "no:cacheprovider", *sys.argv[1:]]))


# --- --cost: what one launch costs, on any machine (no strace) ------------------------------------

def fake_python(tmp_path, body):
    """A `python3` that runs body (sh), for the tool's SYSTEM_PYTHON."""
    d = tmp_path / "fakebin"
    d.mkdir()
    f = d / "python3"
    f.write_text("#!/bin/sh\n" + body + "\n")
    f.chmod(0o755)
    return str(f)


def naming(tmp_path, python):
    """A copy of the tool that takes PYTHON for /usr/bin/python3, which no PATH chooses."""
    text = TOOL.read_text()
    line = 'SYSTEM_PYTHON = "/usr/bin/python3"\n'
    assert text.count(line) == 1
    copy = tmp_path / "launch-count"
    copy.write_text(text.replace(line, f"SYSTEM_PYTHON = {python!r}\n"))
    return copy


def cost_run(tmp_path, python, *args):
    return subprocess.run([sys.executable, str(naming(tmp_path, python)), "--cost", *args],
                          capture_output=True, text=True)


def cost_json(tmp_path, python, *args):
    p = cost_run(tmp_path, python, "--json", *args)
    assert p.returncode == 0, p.stderr
    return {r["kind"]: r for r in json.loads(p.stdout)["launches"]}


def test_cost_reports_both_launches_per_launch_with_waiting_the_rest(tmp_path):
    rows = cost_json(tmp_path, fake_python(tmp_path, "exit 0"), "--n", "20")
    assert set(rows) == {"true", "python3 -I -S -c pass"}, rows
    assert rows["true"]["n"] == 20 and rows["python3 -I -S -c pass"]["n"] == 5, "python3: n/25, at least 5"
    for r in rows.values():
        parts = r["user_ms"] + r["system_ms"] + r["own_ms"] + r["waiting_ms"]
        assert r["wall_ms"] > 0 and all(r[k] >= 0 for k in ("user_ms", "system_ms", "own_ms", "waiting_ms")), r
        assert abs(parts - r["wall_ms"]) < 0.01 or r["waiting_ms"] == 0, r


def test_cost_counts_a_held_launch_as_waiting(tmp_path):
    # A launch that sleeps uses no CPU: the time is waiting, as an exec held by an approving agent is.
    r = cost_json(tmp_path, fake_python(tmp_path, shutil.which("sleep") + " 0.1"), "--n", "5")["python3 -I -S -c pass"]
    assert r["wall_ms"] >= 100 and r["waiting_ms"] >= 80, r


def test_cost_counts_a_busy_launch_as_its_cpu_not_waiting(tmp_path):
    # The CPU is spent in the fake's own child, which it waits for, so it is the launch's.
    burn = shutil.which("perl") + """ -e '$i = 0; $i++ while $i < 3e6'"""
    r = cost_json(tmp_path, fake_python(tmp_path, burn), "--n", "5")["python3 -I -S -c pass"]
    # Its CPU must be booked as CPU; how much of the wall is waiting depends on the machine's load
    # (a Mac's pre-apply under 120 suites read 35 ms of CPU against 145 ms waiting), so it is not
    # compared. A launch whose CPU were booked as waiting would read about 0 here, as the held one does.
    assert r["user_ms"] >= 20, r


def test_cost_text_names_every_column_and_the_programs(tmp_path):
    p = cost_run(tmp_path, fake_python(tmp_path, "exit 0"), "--n", "10")
    assert p.returncode == 0, p.stderr
    lines = p.stdout.splitlines()
    assert lines[0].startswith("launch-count --cost: per launch, in milliseconds (") and "load" in lines[0]
    assert lines[1].split() == ["launch", "wall", "user", "system", "own", "waiting", "n"], lines[1]
    assert lines[2].split()[0] == "true" and lines[2].split()[-1] == "10", lines[2]
    assert lines[3].split()[-1] == "5", lines[3]
    assert any(ln.startswith("  programs: true = ") for ln in lines), p.stdout


def test_cost_without_the_system_python_reports_true_alone(tmp_path):
    p = cost_run(tmp_path, str(tmp_path / "no-python3"), "--n", "5")
    assert p.returncode == 0, p.stderr
    assert "no /usr/bin/python3" in p.stdout and "python3 -I -S -c pass " not in p.stdout, p.stdout


@pytest.mark.parametrize("args,needle", [
    (("--n", "0"), "--n needs a positive whole number"),
    (("--n",), "--n needs a positive whole number"),
    (("--n", "x"), "--n needs a positive whole number"),
    (("--bogus",), "unknown argument"),
])
def test_cost_bad_usage_exits_125_with_one_line(args, needle):
    p = run("--cost", *args)
    assert p.returncode == 125 and needle in p.stderr and len(p.stderr.strip().splitlines()) == 1, p.stderr


def test_cost_a_launch_that_fails_stops_the_timing(tmp_path):
    p = cost_run(tmp_path, fake_python(tmp_path, "exit 3"), "--n", "5")
    assert p.returncode == 125 and "exited with status 3 during the timing" in p.stderr, p.stderr
