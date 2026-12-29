#!/usr/bin/env -S uv run --script
# /// script
# requires-python = ">=3.15"
# dependencies = ["pytest==8.4.2"]
# ///
"""Tests for apply-status, the tool that owns the apply ledger (apply.log).

Run: python3 tests/apply-suites.py run suite-apply-status
 or: uv run --script tests/test-apply-status.py [-k <pattern>]

What is held: `append` writes one tab-separated line (time, host, instance, event, source head with
`-dirty` or `unknown`, source dir, detail, and on `start` and `deployed` the full id of the commit whose
files are on disk), keeps
the file to its newest 1000 lines, and never exits non-zero for a write problem (a usage error is
exit 2). `applied` prints the full id of the commit last applied from a checkout, or says why the
ledger cannot give one. `status` shows each instance's latest apply
and flags a start with no end as incomplete, and a source ahead of what was deployed. `wait` polls
the local ledger, prints events and polls, and exits 0 (both instances deployed), 1 (refused) or 3
(timeout).

Everything runs against a scratch state directory (XDG_STATE_HOME) and scratch git repositories;
APPLY_STATUS_NOW fixes the tool's clock where an age is asserted.
"""
import hashlib
import json
import os
import re
import shlex
import shutil
import socket
import struct
import subprocess
import sys
import time
import zlib
from pathlib import Path

import pytest
from source_dir import source_path  # noqa: E402

HERE = Path(__file__).resolve().parent
TOOL = HERE.parent / source_path("private_dot_local") / "bin" / "executable_apply-status"
HOST = socket.gethostname().split(".")[0]
TIME = re.compile(r"^\d{4}-\d\d-\d\dT\d\d:\d\d:\d\dZ$")


class Env:
    def __init__(self, tmp: Path):
        self.tmp = tmp
        self.state = tmp / "state"
        self.ledger = self.state / "dotfiles" / "apply.log"
        # A fake `uname` first on PATH, so the status view's macOS-only agents line is decided by
        # FAKE_UNAME (default Linux) and not by the machine running the suite.
        self.fakebin = tmp / "fakebin"
        self.fakebin.mkdir()
        self.tool("uname", '#!/bin/sh\nprintf "%s\\n" "${FAKE_UNAME:-Linux}"\n')

    def tool(self, name, body):
        p = self.fakebin / name
        p.write_text(body)
        p.chmod(0o755)

    def env(self, **extra):
        env = dict(os.environ)
        env.update({"XDG_STATE_HOME": str(self.state), "GIT_CONFIG_GLOBAL": os.devnull,
                    "GIT_CONFIG_NOSYSTEM": "1",
                    "PATH": str(self.fakebin) + os.pathsep + os.environ["PATH"]})
        env.pop("APPLY_STATUS_NOW", None)
        env.pop("APPLY_STATUS_AGENTS_TIMEOUT", None)
        for k in [k for k in env if k.startswith("CHEZMOI")]:
            del env[k]
        env.update(extra)
        return env

    def run(self, *args, timeout=60, **extra):
        return subprocess.run([sys.executable, str(TOOL), *args], env=self.env(**extra),
                              capture_output=True, text=True, stdin=subprocess.DEVNULL,
                              timeout=timeout)

    def repo(self, name="src") -> Path:
        d = self.tmp / name
        d.mkdir(exist_ok=True)
        (d / "f").write_text("one\n")
        # No automatic maintenance or gc in it: a commit starts that in the background, and its lock file
        # can vanish while a case copies the repository.
        for cmd in (["init", "-q"], ["config", "maintenance.auto", "false"], ["config", "gc.auto", "0"],
                    ["add", "-A"],
                    ["-c", "user.name=t", "-c", "user.email=t@t", "-c", "commit.gpgsign=false",
                     "commit", "-q", "-m", "one"]):
            subprocess.run(["git", "-C", str(d), *cmd], env=self.env(), check=True,
                           capture_output=True)
        return d

    def commit(self, d: Path, text: str) -> None:
        (d / "f").write_text(text)
        subprocess.run(["git", "-C", str(d), "-c", "user.name=t", "-c", "user.email=t@t",
                        "-c", "commit.gpgsign=false", "commit", "-q", "-am", text],
                       env=self.env(), check=True, capture_output=True)

    def head(self, d: Path) -> str:
        return subprocess.run(["git", "-C", str(d), "rev-parse", "--short", "HEAD"],
                              env=self.env(), check=True, capture_output=True,
                              text=True).stdout.strip()

    def lines(self):
        return self.ledger.read_text().splitlines() if self.ledger.exists() else []

    def plant(self, *rows):
        """Write ledger lines directly: (time, instance, event, head, detail)."""
        self.ledger.parent.mkdir(parents=True, exist_ok=True)
        with open(self.ledger, "a") as f:
            for t, inst, ev, head, detail in rows:
                f.write("\t".join([t, HOST, inst, ev, head, str(self.tmp / "src"), detail]) + "\n")


class Apply:
    """One `chezmoi apply` as its hooks see it: a process of that name that runs each of them. The real
    one is never started. It is bash under a link named chezmoi, which runs what it reads."""

    def __init__(self, e):
        link = e.tmp / "stand-in" / "chezmoi"
        if not link.is_symlink():
            link.parent.mkdir()
            link.symlink_to("/bin/bash")
        self.proc = subprocess.Popen(
            [str(link), "--norc", "-c", 'while IFS= read -r line; do eval "$line" 2>&1; echo "rc=$?"; done; exit 0'],
            env=e.env(), stdin=subprocess.PIPE, stdout=subprocess.PIPE, text=True)

    def hook(self, src, event, args="chezmoi apply", instance="base", **extra):
        given = {"CHEZMOI": "1", "CHEZMOI_ARGS": args, **extra}
        words = ["env", *(f"{k}={v}" for k, v in given.items()), sys.executable, str(TOOL), "append", "--source",
                 str(src), "--hook", instance, event]
        self.proc.stdin.write(shlex.join(words) + "\n")
        self.proc.stdin.flush()
        said = []
        while not (line := self.proc.stdout.readline()).startswith("rc="):
            assert line, said
            said.append(line)
        assert (line, said) == ("rc=0\n", [])

    def end(self):
        self.proc.stdin.close()
        self.proc.stdout.close()
        self.proc.wait(timeout=30)


@pytest.fixture
def e(tmp_path):
    env = Env(tmp_path)
    env.applies = []
    yield env
    for apply in env.applies:
        apply.end()


def new_apply(e) -> Apply:
    e.applies.append(Apply(e))
    return e.applies[-1]


def iso(epoch: float) -> str:
    return time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime(epoch))


# --- append ----------------------------------------------------------------------------------------

def test_append_writes_one_tab_separated_line(e):
    src = e.repo()
    out = e.run("append", "--source", str(src), "base", "post-pass")
    assert (out.returncode, out.stdout, out.stderr) == (0, "", "")
    [line] = e.lines()
    cols = line.split("\t")
    assert len(cols) == 7, line
    assert TIME.match(cols[0])
    assert cols[1:4] == [HOST, "base", "post-pass"]
    assert cols[4] == e.head(src)
    assert cols[5] == str(src)
    assert cols[6] == ""


def test_append_creates_the_directory_and_appends(e):
    src = e.repo()
    e.run("append", "--source", str(src), "base", "start")
    e.run("append", "--source", str(src), "overlay", "deployed", "ok")
    assert [ln.split("\t")[2:4] for ln in e.lines()] == [["base", "start"], ["overlay", "deployed"]]
    assert e.lines()[1].split("\t")[6] == "ok"


def test_append_marks_a_dirty_tree(e):
    src = e.repo()
    (src / "f").write_text("changed\n")
    e.run("append", "--source", str(src), "base", "start")
    assert e.lines()[0].split("\t")[4] == e.head(src) + "-dirty"


def empty_read_only(path: Path) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text("")
    path.chmod(0o444)


def test_untracked_sandbox_placeholders_do_not_mark_a_tree_dirty(e):
    """A Claude Code sandbox masks protected names with empty files that have no write bit, at
    the root and in untracked directories. They hold no work, so the head stays clean, as `land`
    and `worktree-removable` read the same tree."""
    src = e.repo()
    for name in (".bashrc", ".bash_profile", ".gitconfig", ".claude/settings.json", "sub/.profile"):
        empty_read_only(src / name)
    assert e.run("head", str(src)).stdout.strip() == e.head(src)
    e.run("append", "--source", str(src), "base", "start")
    assert e.lines()[0].split("\t")[4] == e.head(src)


@pytest.mark.parametrize("name,content,mode", [
    (".bashrc", "", 0o644),             # writable: a real file someone may still write
    (".zshrc", "export X=1\n", 0o444),  # not empty: it holds content
    ("notes.txt", "", 0o444),           # empty and read-only, but not a masked name
    ("x.bashrc", "", 0o444),            # a masked name only as a suffix of the file name
    ("sub/new.txt", "x\n", 0o644),      # a real untracked file in an untracked directory
])
def test_an_untracked_file_that_is_not_a_placeholder_still_marks_it_dirty(e, name, content, mode):
    """An apply deploys untracked files too, so any one that holds work keeps the mark."""
    src = e.repo()
    empty_read_only(src / ".gitconfig")
    (src / name).parent.mkdir(parents=True, exist_ok=True)
    (src / name).write_text(content)
    (src / name).chmod(mode)
    assert e.run("head", str(src)).stdout.strip() == e.head(src) + "-dirty"


# The names a Claude Code sandbox masks, in the order the rule lists them. Written out here, not
# imported; test_masked_names_are_the_tools_placeholder_names holds this tuple equal to the tool's,
# so a name added to the rule without being added here fails that test.
MASKED_NAMES = (".bashrc", ".bash_profile", ".zshrc", ".zprofile", ".profile", ".gitconfig",
                ".gitmodules", ".ripgreprc", ".mcp.json", ".claude/settings.json",
                ".claude/settings.local.json", ".idea", ".vscode",
                ".claude/agents", ".claude/commands", ".claude/hooks", ".claude/launch.json",
                ".claude/loop.md", ".claude/output-styles", ".claude/routines",
                ".claude/scheduled_tasks.json", ".claude/skills", ".claude/workflows")
assert len(MASKED_NAMES) == 23


def test_every_masked_name_as_an_empty_read_only_file_does_not_mark_a_tree_dirty(e):
    """All 23 names the rule lists, each an empty file of mode 444, leave the head clean."""
    src = e.repo()
    for name in MASKED_NAMES:
        empty_read_only(src / name)
    assert e.run("head", str(src)).stdout.strip() == e.head(src)


@pytest.mark.parametrize("name,content,mode", [
    (".claude/workflows", "x", 0o444),    # a listed name holding one byte
    (".claude/skills", "", 0o644),        # a listed name, empty, with a write bit
    (".claude/unlisted.json", "", 0o444), # empty and mode 444, but a name the rule does not list
    ("x.bashrc", "", 0o444),              # near miss: a listed name as a suffix with no "/" before it
    (".claude/skills.json", "", 0o444),   # near miss: a listed name as a prefix of another name
    ("f", "edited\n", 0o644),             # a tracked file with an edit
])
def test_a_real_change_beside_every_masked_name_still_marks_it_dirty(e, name, content, mode):
    """apply-status records only that the head is dirty, not which path made it so, and a case here
    alone cannot tell a change from a rule that passes everything. Its proof is the clean-case test
    above, which puts the same 22 other names beside the case and reads clean, plus a run with
    placeholder() broken to return True for any untracked file, in which every untracked case
    here fails. The tracked edit is proved by a rule that ignores tracked changes."""
    src = e.repo()
    for n in MASKED_NAMES:
        if n != name:
            empty_read_only(src / n)
    (src / name).parent.mkdir(parents=True, exist_ok=True)
    (src / name).write_text(content)
    (src / name).chmod(mode)
    assert e.run("head", str(src)).stdout.strip() == e.head(src) + "-dirty"


def test_masked_names_are_the_tools_placeholder_names():
    assert MASKED_NAMES == load(TOOL, "apply_status_masked").PLACEHOLDER_NAMES


def test_the_editor_folders_a_sandbox_masks_are_placeholders_too(e):
    """A sandbox masks .idea and .vscode as well: empty and unwritable they pass, holding content
    they keep the mark."""
    src = e.repo()
    for name in (".idea", ".vscode", "sub/.idea"):
        empty_read_only(src / name)
    assert e.run("head", str(src)).stdout.strip() == e.head(src)
    (src / ".idea").chmod(0o644)
    (src / ".idea").write_text("<project/>\n")
    (src / ".idea").chmod(0o444)
    assert e.run("head", str(src)).stdout.strip() == e.head(src) + "-dirty"


def test_a_tracked_change_beside_placeholders_still_marks_it_dirty(e):
    src = e.repo()
    empty_read_only(src / ".bashrc")
    (src / "f").write_text("changed\n")
    assert e.run("head", str(src)).stdout.strip() == e.head(src) + "-dirty"


def load(path: Path, name: str):
    import importlib.machinery
    import importlib.util
    loader = importlib.machinery.SourceFileLoader(name, str(path))
    mod = importlib.util.module_from_spec(importlib.util.spec_from_loader(loader.name, loader))
    loader.exec_module(mod)
    return mod


def test_an_untracked_device_file_does_not_mark_a_tree_dirty(e, monkeypatch):
    """The other form a placeholder takes: a character device (/dev/null) of any name. A test
    cannot make one, so os.lstat reports an empty file as one, in-process."""
    import stat
    src = e.repo()
    (src / "anything").write_text("")
    devices = {str(src / "anything")}
    real = os.lstat

    def lstat(path, *a, **k):
        st = real(path, *a, **k)
        if os.fspath(path) in devices:
            return os.stat_result((stat.S_IFCHR | 0o666, *tuple(st)[1:]))
        return st

    mod = load(TOOL, "apply_status_device")
    assert mod.git_head(str(src)) == e.head(src) + "-dirty"
    monkeypatch.setattr(os, "lstat", lstat)
    assert mod.git_head(str(src)) == e.head(src)


def test_the_placeholder_names_are_lands():
    """apply-status applies land's rule, so the two lists must not drift apart."""
    land = load(HERE.parent / source_path("private_dot_local") / "bin" / "executable_land", "land_names")
    assert load(TOOL, "apply_status_names").PLACEHOLDER_NAMES == land.PLACEHOLDER_NAMES


def test_append_marks_a_source_that_is_not_a_repository_unknown(e):
    plain = e.tmp / "plain"
    plain.mkdir()
    out = e.run("append", "--source", str(plain), "base", "start")
    assert out.returncode == 0
    assert e.lines()[0].split("\t")[4] == "unknown"


def test_append_flattens_tabs_and_newlines_in_the_detail(e):
    src = e.repo()
    e.run("append", "--source", str(src), "base", "refused", "a\tb\nc\r\nd")
    [line] = e.lines()
    assert len(line.split("\t")) == 7
    assert line.split("\t")[6] == "a b c  d"


def test_append_keeps_the_newest_thousand_lines(e):
    src = e.repo()
    e.ledger.parent.mkdir(parents=True)
    e.ledger.write_text("".join(f"old{i}\n" for i in range(1005)))
    e.run("append", "--source", str(src), "base", "start")
    lines = e.lines()
    assert len(lines) == 1000
    assert lines[0] == "old6"
    assert lines[-1].split("\t")[3] == "start"


@pytest.mark.parametrize("args", [
    ["append", "base", "start"],
    ["append", "--source", "X", "nobody", "start"],
    ["append", "--source", "X", "base", "exploded"],
    ["append", "--source", "X", "base"],
    ["nonsense"],
])
def test_a_usage_error_is_exit_2_and_writes_nothing(e, args):
    args = [str(e.tmp) if a == "X" else a for a in args]
    out = e.run(*args)
    assert out.returncode == 2, out.stderr
    assert e.lines() == []


def test_a_write_problem_is_loud_and_exit_0(e):
    src = e.repo()
    e.state.write_text("a file where the state directory must go\n")
    out = e.run("append", "--source", str(src), "base", "start")
    assert out.returncode == 0
    assert out.stderr.count("\n") == 1
    assert "apply-status" in out.stderr and "ledger" in out.stderr


def test_a_directory_in_place_of_the_ledger_is_loud_and_exit_0(e):
    src = e.repo()
    e.ledger.mkdir(parents=True)
    out = e.run("append", "--source", str(src), "base", "start")
    assert out.returncode == 0
    assert "apply-status" in out.stderr


# --- status ----------------------------------------------------------------------------------------

def status(e, *args, **extra):
    out = e.run("--json", *args, **extra)
    assert out.returncode == 0, out.stderr
    return json.loads(out.stdout)


def test_status_with_no_ledger_says_no_apply_was_recorded(e):
    out = e.run()
    assert out.returncode == 0
    assert "no apply recorded" in out.stdout
    data = status(e)
    assert data["instances"]["base"]["state"] == "none"
    assert data["instances"]["overlay"]["state"] == "none"


def test_status_shows_a_deployed_apply_and_its_post_result(e):
    src = e.repo()
    h = e.head(src)
    e.plant(("2026-11-15T10:00:00Z", "base", "start", h, ""),
            ("2026-11-15T10:01:00Z", "base", "deployed", h, ""),
            ("2026-11-15T10:09:00Z", "base", "post-pass", h, "log: /x"))
    b = status(e)["instances"]["base"]
    assert b["state"] == "deployed"
    assert b["deployed_head"] == h
    assert b["source_ahead"] is False
    assert b["post"]["event"] == "post-pass"
    assert [ev["event"] for ev in b["events"]] == ["start", "deployed", "post-pass"]
    assert status(e)["instances"]["overlay"]["state"] == "none"
    human = e.run().stdout
    assert "base" in human and "deployed" in human and "post-pass" in human


def test_status_says_when_the_source_is_ahead_of_what_is_deployed(e):
    src = e.repo()
    h = e.head(src)
    e.plant(("2026-11-15T10:00:00Z", "base", "start", h, ""),
            ("2026-11-15T10:01:00Z", "base", "deployed", h, ""))
    e.commit(src, "two")
    b = status(e)["instances"]["base"]
    assert b["source_ahead"] is True
    assert b["source_head"] == e.head(src)
    assert "ahead of what is deployed" in e.run().stdout


def test_status_shows_a_refusal_with_its_detail(e):
    src = e.repo()
    e.plant(("2026-11-15T10:00:00Z", "base", "start", e.head(src), ""),
            ("2026-11-15T10:00:30Z", "base", "refused", e.head(src), "suites: test-x.sh; report: /r"))
    b = status(e)["instances"]["base"]
    assert b["state"] == "refused"
    assert "test-x.sh" in e.run().stdout


# --- a post-apply run's start ----------------------------------------------------------------------

T0 = 1_800_000_000


def planted_post(e, *tail):
    src = e.repo()
    h = e.head(src)
    e.plant((iso(T0), "base", "start", h, ""), (iso(T0 + 30), "base", "deployed", h, ""),
            (iso(T0 + 60), "base", "post-start", h, ""), *[(iso(t), "base", ev, h, d) for t, ev, d in tail])


def test_status_shows_an_alert_that_reached_no_phone_beside_the_refusal(e):
    src = e.repo()
    h = e.head(src)
    e.plant((iso(T0), "base", "start", h, ""), (iso(T0 + 30), "base", "refused", h, "test-x.sh"))
    out = e.run("append", "--source", str(src), "base", "no-phone-alert", "no phone alert went out: x")
    assert (out.returncode, out.stderr) == (0, "")
    said = e.run().stdout
    assert "refused > no-phone-alert" in said and "no-phone-alert: no phone alert went out: x" in said, said
    assert status(e)["instances"]["base"]["state"] == "refused"


def test_append_accepts_a_post_start_event(e):
    src = e.repo()
    out = e.run("append", "--source", str(src), "base", "post-start")
    assert (out.returncode, out.stderr) == (0, "")
    assert e.lines()[0].split("\t")[3] == "post-start"


def test_a_post_apply_run_in_progress_is_shown_with_its_age(e):
    planted_post(e)
    now = T0 + 60 + 7 * 60 + 20
    b = status(e, APPLY_STATUS_NOW=str(now))["instances"]["base"]
    assert b["post_run"] == {"state": "running", "since": iso(T0 + 60), "age_seconds": 440, "minutes": 7}
    human = e.run(APPLY_STATUS_NOW=str(now)).stdout
    assert "post-apply running since %s (7 min)" % iso(T0 + 60) in human


def test_a_finished_post_apply_replaces_the_running_line(e):
    planted_post(e, (T0 + 600, "post-pass", "log: /x"))
    b = status(e, APPLY_STATUS_NOW=str(T0 + 900))["instances"]["base"]
    assert b["post_run"] is None
    assert b["post"]["event"] == "post-pass"
    human = e.run(APPLY_STATUS_NOW=str(T0 + 900)).stdout
    assert "post-apply running" not in human and "did not finish" not in human
    assert "latest post result: post-pass" in human


def test_a_failed_post_apply_is_not_running_either(e):
    planted_post(e, (T0 + 600, "post-FAIL", "suites: test-x.sh; log: /x"))
    assert status(e, APPLY_STATUS_NOW=str(T0 + 900))["instances"]["base"]["post_run"] is None


def test_a_post_apply_overtaken_by_a_new_apply_did_not_finish(e):
    planted_post(e, (T0 + 3600, "start", ""))
    now = T0 + 3700
    b = status(e, APPLY_STATUS_NOW=str(now))["instances"]["base"]
    assert b["post_run"]["state"] == "unfinished"
    assert b["post_run"]["since"] == iso(T0 + 60)
    human = e.run(APPLY_STATUS_NOW=str(now)).stdout
    assert "post-apply did not finish (started %s)" % iso(T0 + 60) in human
    assert "post-apply running" not in human


def test_a_second_post_apply_run_is_the_one_that_counts(e):
    planted_post(e, (T0 + 100, "post-start", ""), (T0 + 400, "post-pass", "log: /x"))
    assert status(e, APPLY_STATUS_NOW=str(T0 + 500))["instances"]["base"]["post_run"] is None


def test_a_ledger_without_post_start_renders_as_before(e):
    src = e.repo()
    h = e.head(src)
    e.plant((iso(T0), "base", "start", h, ""), (iso(T0 + 30), "base", "deployed", h, ""))
    b = status(e, APPLY_STATUS_NOW=str(T0 + 5000))["instances"]["base"]
    assert b["post_run"] is None
    human = e.run(APPLY_STATUS_NOW=str(T0 + 5000)).stdout
    assert "post-apply" not in human


def test_wait_tolerates_a_post_start_line(e):
    src = e.repo()
    h = e.head(src)
    e.plant(("2026-11-15T10:00:00Z", "base", "start", h, ""),
            ("2026-11-15T10:00:30Z", "base", "deployed", h, ""),
            ("2026-11-15T10:00:31Z", "base", "post-start", h, ""))
    out = e.run("wait", "--since", "2026-11-15T09:00:00Z", "--instances", "base", "--timeout", "5s",
                "--interval", "1s")
    assert out.returncode == 0, out.stdout + out.stderr
    assert "post-start" in out.stdout


def test_a_start_with_no_end_is_incomplete_with_its_age(e):
    src = e.repo()
    t0 = 1_800_000_000
    e.plant((iso(t0), "base", "start", e.head(src), ""))
    b = status(e, APPLY_STATUS_NOW=str(t0 + 125))["instances"]["base"]
    assert b["state"] == "incomplete"
    assert b["age_seconds"] == 125
    assert "incomplete" in e.run(APPLY_STATUS_NOW=str(t0 + 125)).stdout


def test_status_reads_only_the_events_since_the_last_start(e):
    src = e.repo()
    h = e.head(src)
    e.plant(("2026-11-15T09:00:00Z", "base", "start", h, ""),
            ("2026-11-15T09:00:30Z", "base", "refused", h, "old"),
            ("2026-11-15T10:00:00Z", "base", "start", h, ""),
            ("2026-11-15T10:01:00Z", "base", "deployed", h, ""))
    b = status(e)["instances"]["base"]
    assert b["state"] == "deployed"
    assert [ev["event"] for ev in b["events"]] == ["start", "deployed"]


def test_status_with_the_explicit_subcommand_matches_the_bare_one(e):
    assert e.run("status").stdout == e.run().stdout


# --- wait ------------------------------------------------------------------------------------------

def test_wait_exits_0_once_both_instances_deployed_after_since(e):
    src = e.repo()
    h = e.head(src)
    now = int(time.time())
    e.plant((iso(now - 10), "base", "start", h, ""), (iso(now - 9), "base", "deployed", h, ""),
            (iso(now - 8), "overlay", "start", h, ""), (iso(now - 7), "overlay", "deployed", h, ""))
    out = e.run("wait", "--since", str(now - 60), "--timeout", "10s", "--interval", "1s")
    assert out.returncode == 0, out.stdout
    assert "base" in out.stdout and "overlay" in out.stdout


def test_wait_accepts_an_iso_since(e):
    src = e.repo()
    h = e.head(src)
    now = int(time.time())
    e.plant((iso(now), "base", "deployed", h, ""), (iso(now), "overlay", "deployed", h, ""))
    out = e.run("wait", "--since", iso(now - 5), "--timeout", "10s", "--interval", "1s")
    assert out.returncode == 0, out.stdout


def test_wait_ignores_events_before_since(e):
    src = e.repo()
    h = e.head(src)
    now = int(time.time())
    e.plant((iso(now - 500), "base", "deployed", h, ""), (iso(now - 500), "overlay", "deployed", h, ""),
            (iso(now - 500), "base", "refused", h, "old"))
    out = e.run("wait", "--since", str(now - 10), "--timeout", "0.5s", "--interval", "0.1s")
    assert out.returncode == 3, out.stdout


def test_wait_exits_1_at_a_refusal(e):
    src = e.repo()
    now = int(time.time())
    e.plant((iso(now), "base", "start", e.head(src), ""),
            (iso(now), "base", "refused", e.head(src), "suites: test-x.sh; report: /r"))
    out = e.run("wait", "--since", str(now - 5), "--timeout", "10s", "--interval", "1s")
    assert out.returncode == 1
    assert "refused" in out.stdout and "test-x.sh" in out.stdout


def test_wait_times_out_with_exit_3_and_says_what_it_saw(e):
    src = e.repo()
    now = int(time.time())
    e.plant((iso(now), "base", "deployed", e.head(src), ""))
    out = e.run("wait", "--since", str(now - 5), "--timeout", "0.5s", "--interval", "0.1s")
    assert out.returncode == 3
    assert "timed out" in out.stdout
    assert "overlay" in out.stdout


def test_wait_prints_a_poll_line_every_interval(e):
    now = int(time.time())
    out = e.run("wait", "--since", str(now), "--timeout", "0.5s", "--interval", "0.1s")
    assert out.returncode == 3
    polls = [ln for ln in out.stdout.splitlines() if "waiting" in ln]
    assert len(polls) >= 2, out.stdout


def test_wait_prints_events_that_land_while_it_runs(e):
    src = e.repo()
    now = int(time.time())
    proc = subprocess.Popen([sys.executable, str(TOOL), "wait", "--since", str(now - 5),
                             "--timeout", "30s", "--interval", "0.1s"], env=e.env(),
                            stdout=subprocess.PIPE, text=True, stdin=subprocess.DEVNULL)
    try:
        first = proc.stdout.readline()
        assert first, "the wait printed nothing at once"
        for inst in ("base", "overlay"):
            e.run("append", "--source", str(src), inst, "deployed")
        out = first + proc.communicate(timeout=30)[0]
    finally:
        proc.kill()
    assert proc.returncode == 0, out
    assert out.count("deployed") >= 2


@pytest.mark.parametrize("args", [
    ["wait"],
    ["wait", "--since", "yesterday-ish"],
    ["wait", "--since", "0", "--timeout", "soon"],
])
def test_wait_usage_errors_are_exit_2(e, args):
    assert e.run(*args).returncode == 2


# --- review fixes -----------------------------------------------------------------------------------

def test_a_refusal_that_a_later_start_superseded_does_not_fail_the_wait(e):
    h = "abc1234"
    now = int(time.time())
    e.plant((iso(now - 50), "base", "start", h, ""), (iso(now - 49), "base", "refused", h, "x"),
            (iso(now - 20), "base", "start", h, ""), (iso(now - 19), "base", "deployed", h, ""),
            (iso(now - 18), "overlay", "start", h, ""), (iso(now - 17), "overlay", "deployed", h, ""))
    out = e.run("wait", "--since", str(now - 60), "--timeout", "10s", "--interval", "1s")
    assert out.returncode == 0, out.stdout


def test_a_refusal_after_the_latest_start_still_fails_the_wait(e):
    h = "abc1234"
    now = int(time.time())
    e.plant((iso(now - 20), "base", "start", h, ""), (iso(now - 19), "base", "deployed", h, ""),
            (iso(now - 10), "base", "start", h, ""), (iso(now - 9), "base", "refused", h, "x"))
    out = e.run("wait", "--since", str(now - 60), "--timeout", "10s", "--interval", "1s")
    assert out.returncode == 1, out.stdout


# A fixed zone five hours behind UTC, in the POSIX form both Linux and macOS read, with no daylight saving.
FIXED_ZONE = "UTC+05"


def test_a_since_with_no_zone_is_read_in_the_machines_zone(e):
    h = "abc1234"
    now = int(time.time())
    e.plant((iso(now), "base", "deployed", h, ""), (iso(now), "overlay", "deployed", h, ""))
    earlier = time.strftime("%Y-%m-%d %H:%M", time.gmtime(now - 60 - 5 * 3600))
    later = time.strftime("%Y-%m-%dT%H:%M:%S", time.gmtime(now + 100 - 5 * 3600))
    out = e.run("wait", "--since", earlier, "--timeout", "5s", "--interval", "1s", TZ=FIXED_ZONE)
    assert out.returncode == 0, (out.stdout, out.stderr)
    out = e.run("wait", "--since", later, "--timeout", "0.5s", "--interval", "0.1s", TZ=FIXED_ZONE)
    assert out.returncode == 3, (out.stdout, out.stderr)


def test_a_since_with_a_zone_is_read_in_that_zone_whatever_the_machines(e):
    h = "abc1234"
    now = int(time.time())
    e.plant((iso(now), "base", "deployed", h, ""), (iso(now), "overlay", "deployed", h, ""))
    later = iso(now + 100)
    assert e.run("wait", "--since", iso(now - 5), "--timeout", "5s", "--interval", "1s",
                 TZ=FIXED_ZONE).returncode == 0
    assert e.run("wait", "--since", later, "--timeout", "0.5s", "--interval", "0.1s",
                 TZ=FIXED_ZONE).returncode == 3


def test_a_since_that_is_no_time_is_refused_naming_the_fix(e):
    out = e.run("wait", "--since", "yesterday", "--timeout", "1s")
    assert out.returncode == 2
    assert "is not a time" in out.stderr, out.stderr
    assert "date -u +%Y-%m-%dT%H:%M:%SZ" in out.stderr and "epoch" in out.stderr


@pytest.mark.parametrize("since", ["2026-11-15 10:09:00Z", "2026-11-15T10:09Z", "2026-11-15T10:09:00+0000",
                                   "2026-11-15T10:09:00.5Z", "2026-13-15T10:09:00Z", "yesterday",
                                   "2026-11-15T10:09:00", "2026-11-15 10:09", "2026-11-15T25:09"])
def test_only_z_an_hh_mm_offset_no_zone_or_epoch_is_a_time(e, since):
    ok = since in ("2026-11-15T10:09Z", "2026-11-15T10:09:00.5Z", "2026-11-15 10:09:00Z", "2026-11-15T10:09:00",
                   "2026-11-15 10:09")
    out = e.run("wait", "--since", since, "--timeout", "0.5s", "--interval", "0.1s")
    assert (out.returncode == 3) if ok else (out.returncode == 2), (since, out.stdout, out.stderr)


def test_an_offset_since_means_the_same_instant_as_z(e):
    h = "abc1234"
    now = int(time.time())
    e.plant((iso(now), "base", "deployed", h, ""), (iso(now), "overlay", "deployed", h, ""))
    earlier = time.strftime("%Y-%m-%dT%H:%M:%S-05:00", time.gmtime(now - 5 - 5 * 3600))
    later = time.strftime("%Y-%m-%dT%H:%M:%S-05:00", time.gmtime(now + 100 - 5 * 3600))
    assert e.run("wait", "--since", earlier, "--timeout", "5s", "--interval", "1s").returncode == 0
    assert e.run("wait", "--since", later, "--timeout", "0.5s", "--interval", "0.1s").returncode == 3


def test_wait_for_a_base_only_machine(e):
    h = "abc1234"
    now = int(time.time())
    e.plant((iso(now), "base", "deployed", h, ""))
    out = e.run("wait", "--since", str(now - 5), "--instances", "base", "--timeout", "5s", "--interval", "1s")
    assert out.returncode == 0, out.stdout
    assert e.run("wait", "--since", str(now - 5), "--timeout", "0.5s", "--interval", "0.1s").returncode == 3


def test_wait_rejects_an_unknown_instance(e):
    assert e.run("wait", "--since", "0", "--instances", "base,nobody").returncode == 2


def test_the_ledger_survives_concurrent_appends_and_trims(e):
    src = e.repo()
    e.ledger.parent.mkdir(parents=True)
    e.ledger.write_text("".join(f"old{i}\n" for i in range(990)))
    procs = [subprocess.Popen(
        ["sh", "-c", f'for i in $(seq 25); do {sys.executable} {TOOL} append --source {src} base start; done'],
        env=e.env(), stdin=subprocess.DEVNULL) for _ in range(4)]
    for p in procs:
        assert p.wait(timeout=120) == 0
    lines = e.lines()
    assert len(lines) == 1000
    assert sum(1 for ln in lines if ln.split("\t")[3:4] == ["start"]) == 100


@pytest.mark.parametrize("args,event", [
    (None, "by-hand"),
    ("chezmoi apply", "start"),
    ("chezmoi --config /x/c.toml --source /x/s apply -v", "start"),
    ("chezmoi apply --dry-run", "dry-run"),
    ("chezmoi apply -n", "dry-run"),
    ("chezmoi apply -vn", "dry-run"),
    ("chezmoi apply --dry-run=true", "dry-run"),
    ("chezmoi apply --dry-run=false", "start"),
    ("chezmoi apply --exclude=externals", "start"),
    ("chezmoi apply -- -n", "targeted"),
    # A target on the command line: only those files are applied, so the line is not a full apply.
    # Shapes measured from chezmoi 2.74's CHEZMOI_ARGS, 2026-11-17.
    ("chezmoi apply --no-tty /home/u/.claude/settings.json", "targeted"),
    ("chezmoi -S /s -D /d apply --force -- /d/.b", "targeted"),
    ("chezmoi apply -n /home/u/.zshrc", "dry-run"),
    # Option values are not targets, whether before or after the verb, long or short, joined or not.
    ("chezmoi --config /x/c.toml --source /x/s --persistent-state /x/p --cache /x/k apply", "start"),
    ("chezmoi apply --config-format toml", "start"),
    ("chezmoi apply -x scripts", "start"),
    ("chezmoi apply -vx scripts", "start"),
    ("chezmoi apply -Sdir", "start"),
    ("chezmoi apply --color auto --mode file -W /w -o /o", "start"),
])
def test_a_hook_append_records_what_chezmoi_context_says(e, args, event):
    src = e.repo()
    extra = {} if args is None else {"CHEZMOI": "1", "CHEZMOI_ARGS": args}
    out = e.run("append", "--source", str(src), "--hook", "base", "start", "why", **extra)
    assert out.returncode == 0, out.stderr
    cols = e.lines()[0].split("\t")
    assert cols[3] == event
    assert cols[6] == ("why" if event == "start" else "start: why")


def test_a_targeted_apply_inside_an_apply_does_not_overtake_its_post_run(e):
    # The private layer's onchange settings merge runs `chezmoi apply <one file>` of the base while
    # the overlay applies, which fires the base's hooks. Measured on both machines 2026-11-17: its
    # `start` landed after the base's `post-start`, and status said the post-apply run "did not
    # finish" while it was still running.
    src = e.repo()
    full = {"CHEZMOI": "1", "CHEZMOI_ARGS": "chezmoi apply"}
    nested = {"CHEZMOI": "1", "CHEZMOI_ARGS": "chezmoi apply --no-tty /home/u/.claude/settings.json"}
    for event, env in (("start", full), ("deployed", full), ("post-start", {}), ("start", nested),
                       ("deployed", nested)):
        args = ["append", "--source", str(src)] + (["--hook"] if env else []) + ["base", event]
        assert e.run(*args, **env).returncode == 0
    b = status(e)["instances"]["base"]
    assert b["post_run"] is not None and b["post_run"]["state"] == "running", b
    assert "did not finish" not in e.run().stdout


def test_without_the_hook_flag_the_event_is_recorded_as_given(e):
    src = e.repo()
    e.run("append", "--source", str(src), "base", "start", CHEZMOI="1", CHEZMOI_ARGS="chezmoi apply -n")
    assert e.lines()[0].split("\t")[3] == "start"


def test_a_preview_or_hand_run_is_invisible_to_status_and_wait(e):
    h = "abc1234"
    now = int(time.time())
    e.plant((iso(now), "base", "dry-run", h, "start: x"), (iso(now), "base", "dry-run", h, "deployed: x"),
            (iso(now), "overlay", "by-hand", h, "deployed: x"))
    assert status(e)["instances"]["base"]["state"] == "none"
    assert status(e)["instances"]["overlay"]["state"] == "none"
    out = e.run("wait", "--since", str(now - 5), "--timeout", "0.5s", "--interval", "0.1s")
    assert out.returncode == 3, out.stdout
    assert "dry-run" not in out.stdout and "by-hand" not in out.stdout, out.stdout


def test_status_shows_a_deployed_head_even_with_no_start(e):
    src = e.repo()
    e.plant(("2026-11-15T10:01:00Z", "base", "deployed", e.head(src), ""))
    b = status(e)["instances"]["base"]
    assert b["state"] == "deployed" and b["deployed_head"] == e.head(src)
    human = e.run().stdout
    assert "no apply recorded" not in human.split("overlay")[0]
    assert e.head(src) in human and "2026-11-15T10:01:00Z" in human


def test_head_subcommand_prints_the_head_the_ledger_would_record(e):
    src = e.repo()
    assert e.run("head", str(src)).stdout.strip() == e.head(src)
    (src / "f").write_text("changed\n")
    assert e.run("head", str(src)).stdout.strip() == e.head(src) + "-dirty"
    assert e.run("head", str(e.tmp / "nowhere")).stdout.strip() == "unknown"


def test_append_head_overrides_the_head_it_would_read(e):
    src = e.repo()
    e.run("append", "--source", str(src), "--head", "feedbee", "base", "post-pass")
    assert e.lines()[0].split("\t")[4] == "feedbee"


# --- applied: the commit an apply deployed, by its full id -------------------------------------------

FULL = "0123456789abcdef0123456789abcdef01234567"
OTHER_FULL = "0123456fedcba9876543210fedcba9876543210f"   # the same short id as FULL


def full_head(e, d: Path) -> str:
    return subprocess.run(["git", "-C", str(d), "rev-parse", "HEAD"], env=e.env(), check=True,
                          capture_output=True, text=True).stdout.strip()


def hook(e, src: Path, event: str, args: str = "chezmoi apply") -> None:
    """A hook of the apply that is going on: a `start` begins one, and so does an event after an end."""
    if event == "start" or not e.applies or getattr(e.applies[-1], "over", False):
        new_apply(e)
    e.applies[-1].hook(src, event, args)
    e.applies[-1].over = event in ("deployed", "refused")


def record(e, event="deployed", instance="base", head=FULL[:7], source=None, commit=FULL):
    """One ledger line as the tool writes it; commit None is a line from before the column."""
    e.ledger.parent.mkdir(parents=True, exist_ok=True)
    cols = ["2026-11-15T10:01:00Z", HOST, instance, event, head, str(source or e.tmp / "src"), "pre: 1 ran, 2 replayed"]
    with open(e.ledger, "a") as f:
        f.write("\t".join(cols + ([] if commit is None else [commit])) + "\n")


def applied(e, source=None):
    return e.run("applied", str(source or e.tmp / "src"))


def refused(e, *said, source=None):
    out = applied(e, source)
    assert (out.returncode, out.stdout) == (1, ""), out.stdout + out.stderr
    for words in said:
        assert words in out.stderr, out.stderr


def test_a_full_apply_records_the_commits_full_id_and_applied_prints_it(e):
    src = e.repo()
    hook(e, src, "start")
    hook(e, src, "deployed")
    start, end = [ln.split("\t")[7:] for ln in e.lines()]
    assert start == [full_head(e, src), start[1]] and end == [full_head(e, src)]
    out = applied(e, src)
    assert (out.returncode, out.stdout, out.stderr) == (0, full_head(e, src) + "\n", "")


def test_a_repository_with_sha256_ids_is_recorded_too(e):
    src = e.tmp / "src"
    subprocess.run(["git", "init", "-q", "--object-format=sha256", str(src)], env=e.env(), check=True)
    e.repo()
    hook(e, src, "start")
    hook(e, src, "deployed")
    assert len(full_head(e, src)) == 64
    assert applied(e, src).stdout.strip() == full_head(e, src)


# --- the full id stands only for the files on disk -----------------------------------------------------
#
# A session can write the whole checkout, .git too. Each case begins with a checkout that holds its commit,
# changes the files behind git's back, and first shows that git still calls the tree clean.

def g(e, d: Path, *args: str, data: bytes = None) -> str:
    return subprocess.run(["git", "-C", str(d), "-c", "user.name=t", "-c", "user.email=t@t", "-c",
                           "commit.gpgsign=false", *args], env=e.env(), check=True, capture_output=True,
                          input=data).stdout.decode().strip()


def full_tree(e) -> Path:
    """A checkout with every kind of entry that git tracks, but no submodule."""
    src = e.repo()
    (src / "sub" / "deep").mkdir(parents=True)
    (src / "sub" / "deep" / "g").write_text("deep\n")
    (src / "sub" / "a name\nwith ü").write_text("")
    (src / "run").write_text("#!/bin/sh\n")
    (src / "run").chmod(0o755)
    (src / "link").symlink_to("sub/deep/g")
    (src / "nowhere").symlink_to("no/such/file")
    g(e, src, "add", "-A")
    g(e, src, "commit", "-q", "-m", "two")
    return src


def hidden(e, src: Path, name: str, flag: str = "--assume-unchanged") -> None:
    g(e, src, "update-index", flag, name)


def edited_unseen(flag):
    def change(e, src):
        hidden(e, src, "f", flag)
        (src / "f").write_text("not the commit's\n")
    return change


def forged_index(e, src):
    """An index that holds the commit's id for f, with the size and times of the file that is there."""
    (src / "f").write_text("two\n")
    os.utime(src / "f", (1_600_000_000, 1_600_000_000))
    st = (src / "f").stat()
    index = src / ".git" / "index"
    raw = bytearray(index.read_bytes()[:-20])
    at = raw.index(b"\0\x01f\0") - 60   # the entry whose flags say a name of one byte: f
    struct.pack_into(">10I", raw, at, int(st.st_ctime), st.st_ctime_ns % 10**9, int(st.st_mtime), 0,
                     st.st_dev & 0xFFFFFFFF, st.st_ino & 0xFFFFFFFF, 0o100644, st.st_uid, st.st_gid, st.st_size)
    index.write_bytes(bytes(raw) + hashlib.sha1(raw).digest())


def write_object(src: Path, name: str, kind: str, content: bytes) -> None:
    """A loose object under a name of the caller's choice."""
    path = src / ".git" / "objects" / name[:2] / name[2:]
    path.parent.mkdir(exist_ok=True)
    path.unlink(missing_ok=True)
    path.write_bytes(zlib.compress(b"%s %d\0" % (kind.encode(), len(content)) + content))


def raw_object(e, src: Path, kind: str, name: str) -> bytes:
    return subprocess.run(["git", "-C", str(src), "cat-file", kind, name], env=e.env(), check=True,
                          capture_output=True).stdout


def forged_tree(e, src):
    """The tree of a subfolder: git checks a commit's top tree against its name, and none below it."""
    name = g(e, src, "rev-parse", "HEAD:sub/deep")
    (src / "sub" / "deep" / "g").write_text("not the commit's\n")
    g(e, src, "add", "sub")
    write_object(src, name, "tree", raw_object(e, src, "tree", g(e, src, "write-tree") + ":sub/deep"))


def forged_commit(e, src):
    name, tree = full_head(e, src), g(e, src, "rev-parse", "HEAD^{tree}")
    (src / "f").write_text("not the commit's\n")
    g(e, src, "add", "f")
    content = raw_object(e, src, "commit", name).replace(tree.encode(), g(e, src, "write-tree").encode())
    write_object(src, name, "commit", content)


# The other changes, each kind of entry and each way to hide one, are test-repo-read.py's (Holds).
UNSEEN = {"assume-unchanged": edited_unseen("--assume-unchanged"), "skip-worktree": edited_unseen("--skip-worktree"),
          "forged-index": forged_index, "forged-tree": forged_tree, "forged-commit": forged_commit}


@pytest.mark.parametrize("mark", ["start", "deployed"])
@pytest.mark.parametrize("change", UNSEEN.values(), ids=UNSEEN)
def test_no_mark_records_a_commit_whose_files_are_not_on_disk(e, change, mark):
    src = full_tree(e)
    was = full_head(e, src)
    if mark == "deployed":
        hook(e, src, "start")
        assert e.lines()[0].split("\t")[7] == was, "the control: the files are the commit's"
    change(e, src)
    assert (full_head(e, src), e.run("head", str(src)).stdout.strip()) == (was, e.head(src)), \
        "git calls this tree clean, or the case shows nothing"
    hook(e, src, mark)
    assert len(e.lines()[-1].split("\t")) == 7, e.lines()[-1]
    assert e.lines()[-1].split("\t")[4] == e.head(src), "column 5 stays git's own answer"
    if mark == "deployed":
        refused(e, "recorded no full id", "files", source=src)


def test_every_kind_of_entry_that_git_tracks_is_compared(e):
    src = full_tree(e)
    g(e, src, "gc", "-q")   # the objects in a pack, with deltas, as in a real checkout
    hook(e, src, "start")
    hook(e, src, "deployed")
    assert applied(e, src).stdout.strip() == full_head(e, src)


def converted(e, src):
    (src / ".gitattributes").write_text("f text eol=crlf\n")
    (src / "f").write_bytes(b"one\r\n")
    g(e, src, "add", "-A")


def submodule(e, src):
    (src / "module").mkdir()
    g(e, src, "update-index", "--add", "--cacheinfo", "160000,%s,module" % full_head(e, src))


@pytest.mark.parametrize("add", [converted, submodule])
def test_a_source_with_a_converted_file_or_a_submodule_never_gets_an_id(e, add):
    src = e.repo()
    add(e, src)
    g(e, src, "commit", "-q", "-m", "one that does not compare")
    hook(e, src, "start")
    hook(e, src, "deployed")
    for cols in (line.split("\t") for line in e.lines()):
        assert len(cols) == 7 and cols[4] == e.head(src), "git calls the tree clean, or the case shows nothing"
    refused(e, "recorded no full id", source=src)


def test_applied_keeps_to_the_apply_when_the_checkout_moves_after_it(e):
    src = e.repo()
    hook(e, src, "start")
    hook(e, src, "deployed")
    was = full_head(e, src)
    e.commit(src, "landed later")
    assert full_head(e, src) != was
    assert applied(e, src).stdout.strip() == was


def test_a_checkout_that_moved_during_the_apply_records_no_full_id(e):
    src = e.repo()
    hook(e, src, "start")
    e.commit(src, "moved")
    hook(e, src, "deployed")
    assert len(e.lines()[1].split("\t")) == 7, e.lines()[1]
    refused(e, "recorded no full id", "an apply from a checkout", source=src)


@pytest.mark.parametrize("before", [[], ["start", "deployed"], ["start", "refused"]])
def test_a_deploy_with_no_start_of_its_own_records_no_full_id(e, before):
    # Its start was not written, so nothing says which commit the apply began from.
    src = e.repo()
    for event in [*before, "deployed"]:
        hook(e, src, event)
    assert len(e.lines()[-1].split("\t")) == 7, e.lines()[-1]
    refused(e, "recorded no full id", source=src)


def test_a_start_from_another_source_does_not_vouch_for_a_deploy(e):
    # The same apply wrote both lines and the commit is the same: only the source differs.
    src = e.repo()
    shutil.copytree(src, e.tmp / "elsewhere")
    apply = new_apply(e)
    apply.hook(e.tmp / "elsewhere", "start")
    apply.hook(src, "deployed")
    assert [len(ln.split("\t")) for ln in e.lines()] == [9, 7]
    refused(e, "recorded no full id", source=src)


def test_a_start_of_the_other_instance_does_not_vouch_for_a_deploy(e):
    src = e.repo()
    apply = new_apply(e)
    apply.hook(src, "start", instance="overlay")
    apply.hook(src, "deployed")
    assert [len(ln.split("\t")) for ln in e.lines()] == [9, 7]
    refused(e, "recorded no full id", source=src)


# --- an end uses the start of its own apply -----------------------------------------------------------

def test_two_applies_at_once_each_use_their_own_start(e):
    """chezmoi holds no lock while a pre hook runs, so the second apply's start can stand between the
    first one's start and end."""
    src = e.repo()
    first, second = new_apply(e), new_apply(e)
    first.hook(src, "start")
    e.commit(src, "moved")
    second.hook(src, "start")
    first.hook(src, "deployed")
    refused(e, "recorded no full id", source=src)   # it began from the commit before
    second.hook(src, "deployed")
    assert applied(e, src).stdout.strip() == full_head(e, src)


def test_an_apply_that_was_broken_off_does_not_cost_the_next_one_its_id(e):
    src = e.repo()
    new_apply(e).hook(src, "start")
    e.applies.pop().end()
    e.commit(src, "moved")
    hook(e, src, "start")
    hook(e, src, "deployed")
    assert applied(e, src).stdout.strip() == full_head(e, src)


def test_a_process_with_the_number_of_an_earlier_apply_is_not_that_apply(e):
    src = e.repo()
    apply = new_apply(e)
    apply.hook(src, "start")
    cols = e.lines()[0].split("\t")
    number, born = cols[8].split("/", 1)
    assert number == str(apply.proc.pid) and born
    e.ledger.write_text("\t".join([*cols[:8], number + "/1" + born]) + "\n")
    apply.hook(src, "deployed")
    refused(e, "recorded no full id", source=src)


def test_a_hook_outside_any_apply_brings_no_full_id(e):
    # The name is one that no process has: this suite may itself run in an apply's hook.
    src = e.repo()
    apply = new_apply(e)
    for event in ("start", "deployed"):
        apply.hook(src, event, CHEZMOI_EXECUTABLE="/opt/no-such-name")
    assert [len(ln.split("\t")) for ln in e.lines()] == [8, 7]
    refused(e, "recorded no full id", source=src)


def test_an_apply_of_a_changed_tree_records_no_full_id(e):
    src = e.repo()
    (src / "f").write_text("changed\n")
    hook(e, src, "start")
    hook(e, src, "deployed")
    assert [len(ln.split("\t")) for ln in e.lines()] == [7, 7]
    refused(e, "uncommitted changes", e.head(src) + "-dirty", source=src)


def test_a_head_given_by_the_caller_brings_no_full_id(e):
    src = e.repo()
    hook(e, src, "start")
    e.run("append", "--source", str(src), "--head", e.head(src), "base", "deployed")
    assert len(e.lines()[1].split("\t")) == 7


@pytest.mark.parametrize("event", ["targeted", "dry-run", "by-hand", "start", "refused", "post-pass"])
def test_a_line_that_is_no_whole_apply_after_the_last_deployed_does_not_count(e, event):
    record(e)
    record(e, event, commit=OTHER_FULL)
    assert applied(e).stdout.strip() == FULL


def test_a_targeted_apply_after_a_whole_one_leaves_its_commit(e):
    src = e.repo()
    hook(e, src, "start")
    hook(e, src, "deployed")
    was = full_head(e, src)
    e.commit(src, "moved")
    for event in ("start", "deployed"):
        hook(e, src, event, "chezmoi apply /home/u/.zshrc")
    assert [ln.split("\t")[3] for ln in e.lines()[2:]] == ["targeted", "targeted"]
    assert applied(e, src).stdout.strip() == was


def test_applied_with_no_record_says_so(e):
    refused(e, "no apply", str(e.tmp / "src"))


@pytest.mark.parametrize("other", [{"instance": "overlay"}, {"source": "/another/checkout"}, {"event": "targeted"}])
def test_a_record_of_something_else_is_no_record(e, other):
    record(e, **other)
    refused(e, "no apply")


def test_a_later_record_of_another_source_is_passed_over(e):
    record(e)
    record(e, source="/another/checkout", commit=OTHER_FULL)
    assert applied(e).stdout.strip() == FULL


def test_applied_knows_its_checkout_through_a_link(e):
    src = e.repo()
    record(e, source=src)
    (e.tmp / "link").symlink_to(src)
    assert applied(e, e.tmp / "link").stdout.strip() == FULL


@pytest.mark.parametrize("head, said", [("abc1234-dirty", "uncommitted changes"), ("unknown", "unknown")])
def test_a_last_apply_that_names_no_commit_never_falls_back_to_an_earlier_one(e, head, said):
    record(e)
    record(e, head=head)   # whatever its last column claims
    refused(e, said)


@pytest.mark.parametrize("commit", [None, "", FULL[:7], FULL[:39], FULL + "0", FULL.upper(), "main", "-" + FULL[1:]])
def test_a_line_without_a_full_id_is_refused_naming_the_cure(e, commit):
    record(e)
    record(e, commit=commit)
    refused(e, "recorded no full id", "an apply from a checkout")


def test_the_full_id_decides_between_two_commits_with_one_short_id(e):
    record(e, commit=FULL)
    record(e, commit=OTHER_FULL)   # the head column is the same
    assert applied(e).stdout.strip() == OTHER_FULL


def test_status_and_wait_read_lines_with_and_without_the_full_id(e):
    e.repo()
    for commit in (None, FULL):
        record(e, "start", commit=commit)
        record(e, commit=commit)
        b = status(e)["instances"]["base"]
        assert (b["state"], b["deployed_head"]) == ("deployed", FULL[:7])
        assert b["budgets"]["pre"]["ran"] == 1 and b["events"][-1]["detail"] == "pre: 1 ran, 2 replayed"
    out = e.run("wait", "--since", "2026-11-15T10:00:00Z", "--instances", "base", "--timeout", "1s")
    assert out.returncode == 0 and FULL not in out.stdout, out.stdout


@pytest.mark.parametrize("args", [[], ["a", "b"]])
def test_applied_takes_one_directory(e, args):
    assert e.run("applied", *args).returncode == 2


# --- agents (macOS only) -----------------------------------------------------------------------------

AGENTS_OK = {"domain": "gui/501", "dir": "/d", "problems": 0, "agents": [
    {"label": "com.x.a", "file": "/d/a.plist", "state": "loaded", "loaded_path": "/d/a.plist"}]}
AGENTS_BAD = {"domain": "gui/501", "dir": "/d", "problems": 1, "agents": [
    {"label": "com.x.a", "file": "/d/a.plist", "state": "loaded", "loaded_path": "/d/a.plist"},
    {"label": "com.x.b", "file": "/d/b.plist", "state": "NOT-LOADED", "loaded_path": None}]}


def fake_agents(e, doc, rc=0, stderr=""):
    e.tool("launchagent-status", "#!/bin/sh\ncat <<'EOF_JSON'\n%s\nEOF_JSON\necho %r >&2\nexit %d\n"
           % (json.dumps(doc), stderr, rc))


def test_on_linux_the_status_view_has_no_agents_line_and_no_key(e):
    fake_agents(e, AGENTS_BAD, rc=1)
    out = e.run()
    assert out.returncode == 0
    assert "agents" not in out.stdout
    assert "agents" not in json.loads(e.run("--json").stdout)


def test_on_a_mac_the_status_view_ends_with_the_agents_line(e):
    fake_agents(e, AGENTS_BAD, rc=1)
    out = e.run(FAKE_UNAME="Darwin")
    assert out.returncode == 0
    last = out.stdout.splitlines()[-1]
    assert last.startswith("agents   ") and "com.x.b (NOT-LOADED)" in last
    assert "com.x.a" not in last


def test_a_slow_uname_is_not_cut_off_by_the_agents_limit(e):
    # A Mac's pre-apply, 2026-12-05: under load the stub `uname` outlasted a test's 0.5 s agents
    # limit, which the uname probe shared, and the view dropped the agents line as if not on a Mac.
    e.tool("uname", '#!/bin/sh\nsleep 1\nprintf "%s\\n" "${FAKE_UNAME:-Linux}"\n')
    e.tool("launchagent-status", "#!/bin/sh\nexec sleep 60\n")
    out = e.run(FAKE_UNAME="Darwin", APPLY_STATUS_AGENTS_TIMEOUT="0.5", timeout=45)
    assert out.returncode == 0
    assert "not checked: launchagent-status timed out after 0.5s" in out.stdout.splitlines()[-1]


def test_on_a_mac_with_no_problem_the_agents_line_says_so(e):
    fake_agents(e, AGENTS_OK)
    last = e.run(FAKE_UNAME="Darwin").stdout.splitlines()[-1]
    assert last == "agents   1 LaunchAgents, none unloaded or stale"


def test_on_a_mac_a_stale_agent_is_on_the_agents_line(e):
    doc = {"domain": "gui/501", "dir": "/d", "problems": 1, "agents": [
        {"label": "com.x.a", "file": "/d/a.plist", "state": "loaded", "loaded_path": "/d/a.plist",
         "current": True},
        {"label": "com.x.s", "file": "/d/s.plist", "state": "STALE", "loaded_path": "/d/s.plist",
         "current": False}]}
    fake_agents(e, doc, rc=1)
    last = e.run(FAKE_UNAME="Darwin").stdout.splitlines()[-1]
    assert last == "agents   1 of 2 LaunchAgents with a problem: com.x.s (STALE)"


def test_on_a_mac_json_carries_the_tools_object(e):
    fake_agents(e, AGENTS_BAD, rc=1)
    out = e.run("--json", FAKE_UNAME="Darwin")
    assert out.returncode == 0
    assert json.loads(out.stdout)["agents"] == AGENTS_BAD


def test_a_missing_tool_is_not_checked(e):
    out = e.run(FAKE_UNAME="Darwin", PATH=str(e.fakebin) + os.pathsep + "/usr/bin:/bin")
    assert out.returncode == 0
    assert out.stdout.splitlines()[-1].startswith("agents   not checked: ")
    agents = json.loads(e.run("--json", FAKE_UNAME="Darwin",
                              PATH=str(e.fakebin) + os.pathsep + "/usr/bin:/bin").stdout)["agents"]
    assert agents["checked"] is False and agents["reason"]


def test_a_tool_that_cannot_tell_is_not_checked_with_its_reason(e):
    e.tool("launchagent-status", "#!/bin/sh\necho 'launchagent-status: the gui domain cannot be read' >&2\nexit 3\n")
    out = e.run(FAKE_UNAME="Darwin")
    assert out.returncode == 0
    assert out.stdout.splitlines()[-1] == "agents   not checked: launchagent-status: the gui domain cannot be read"
    assert json.loads(e.run("--json", FAKE_UNAME="Darwin").stdout)["agents"] == {
        "checked": False, "reason": "launchagent-status: the gui domain cannot be read"}


def test_a_tool_that_hangs_is_not_checked_after_its_limit(e):
    e.tool("launchagent-status", "#!/bin/sh\nexec sleep 60\n")
    # The limit is 15 s; APPLY_STATUS_AGENTS_TIMEOUT shortens it so the test does not wait it out.
    out = e.run(FAKE_UNAME="Darwin", APPLY_STATUS_AGENTS_TIMEOUT="0.5", timeout=45)
    assert out.returncode == 0
    assert "not checked: launchagent-status timed out after 0.5s" in out.stdout.splitlines()[-1]



def test_the_launchagent_status_limit_is_15_s_unless_set(monkeypatch):
    import importlib.machinery
    import importlib.util

    def limit():
        loader = importlib.machinery.SourceFileLoader("apply_status_limit", str(TOOL))
        mod = importlib.util.module_from_spec(importlib.util.spec_from_loader(loader.name, loader))
        loader.exec_module(mod)
        return mod.AGENTS_TIMEOUT

    monkeypatch.delenv("APPLY_STATUS_AGENTS_TIMEOUT", raising=False)
    assert limit() == 15
    monkeypatch.setenv("APPLY_STATUS_AGENTS_TIMEOUT", "0.5")
    assert limit() == 0.5

def test_a_tool_that_prints_no_json_is_not_checked(e):
    e.tool("launchagent-status", "#!/bin/sh\necho nonsense\nexit 0\n")
    assert "not checked" in e.run(FAKE_UNAME="Darwin").stdout.splitlines()[-1]



# --- time budgets (D2): each base apply's walls against its budgets --------------------------------

def budgeted(e, pre_s, counts, post_s=None, post_detail="log: /x; over 120s: none; slowest: s 9s",
             end="deployed"):
    """A base apply: `start`, then `deployed` (or `refused`) pre_s seconds later carrying `counts`,
    then a post run of post_s seconds whose result carries post_detail."""
    src = e.tmp / "src" if (e.tmp / "src" / ".git").exists() else e.repo()
    h = e.head(src)
    rows = [(iso(T0), "base", "start", h, ""),
            (iso(T0 + pre_s), "base", end, h, counts)]
    if post_s is not None:
        rows += [(iso(T0 + pre_s), "base", "post-start", h, ""),
                 (iso(T0 + pre_s + post_s), "base", "post-pass", h, post_detail)]
    e.plant(*rows)
    return status(e)["instances"]["base"]["budgets"]


def budget_lines(e):
    """The `budget` lines that hold a time to a limit; `budget split` has tests of its own."""
    return [ln.strip() for ln in e.run().stdout.splitlines()
            if ln.strip().startswith("budget ") and not ln.strip().startswith("budget split")]


def test_a_warm_pre_is_held_to_two_minutes(e):
    b = budgeted(e, 121, "pre: 2 ran, 3 replayed")
    assert b["pre"] == {"seconds": 121, "kind": "warm", "ran": 2, "replayed": 3,
                        "budget_seconds": 120, "over": True}
    assert budget_lines(e) == ["budget pre: 121s, warm (2 ran, 3 replayed), limit 120s: OVER BUDGET"]


def test_a_warm_pre_inside_its_budget_is_within(e):
    b = budgeted(e, 120, "pre: 2 ran, 3 replayed")
    assert b["pre"]["over"] is False
    assert budget_lines(e) == ["budget pre: 120s, warm (2 ran, 3 replayed), limit 120s: within"]


def test_a_cold_pre_is_held_to_five_minutes(e):
    b = budgeted(e, 290, "pre: 5 ran, 0 replayed")
    assert (b["pre"]["kind"], b["pre"]["budget_seconds"], b["pre"]["over"]) == ("cold", 300, False)
    e.ledger.unlink()
    b = budgeted(e, 301, "pre: 5 ran, 0 replayed")
    assert b["pre"]["over"] is True


def test_a_refused_pre_is_timed_too(e):
    b = budgeted(e, 130, "suites failed: test-x.sh; report: /r; pre: 1 ran, 4 replayed", end="refused")
    assert (b["pre"]["kind"], b["pre"]["over"]) == ("warm", True)


def test_a_pre_with_no_counts_has_no_budget_to_judge(e):
    b = budgeted(e, 500, "")
    assert b["pre"] == {"seconds": 500, "kind": None, "ran": None, "replayed": None,
                        "budget_seconds": None, "over": None}
    assert budget_lines(e) == ["budget pre: 500s, no suite counts recorded, so no limit applies"]


def test_a_post_run_is_held_to_five_minutes_and_each_suite_to_two(e):
    b = budgeted(e, 60, "pre: 1 ran, 4 replayed", post_s=301,
                 post_detail="log: /x; over 120s: suite-sleepy 121s, suite-b 130s; slowest: suite-b 130s")
    assert b["post"] == {"seconds": 301, "budget_seconds": 300, "over": True}
    assert b["suites"] == {"budget_seconds": 120, "over": True,
                           "suites": [{"suite": "suite-sleepy", "seconds": 121},
                                      {"suite": "suite-b", "seconds": 130}]}
    assert budget_lines(e)[1:] == [
        "budget post: 301s, limit 300s: OVER BUDGET",
        "budget suites: 2 over 120s (suite-sleepy 121s, suite-b 130s): OVER BUDGET"]


def test_a_post_run_inside_its_budgets_is_within(e):
    b = budgeted(e, 60, "pre: 1 ran, 4 replayed", post_s=300)
    assert (b["post"]["over"], b["suites"]["over"], b["suites"]["suites"]) == (False, False, [])
    assert budget_lines(e)[1:] == ["budget post: 300s, limit 300s: within",
                                   "budget suites: none over 120s: within"]


def test_a_post_result_with_no_suite_field_makes_no_suite_claim(e):
    b = budgeted(e, 60, "pre: 1 ran, 4 replayed", post_s=200, post_detail="log: /x; slowest: s 9s")
    assert b["suites"] is None
    assert not any(ln.startswith("budget suites") for ln in budget_lines(e))


def test_a_post_run_still_going_has_no_wall_yet(e):
    src = e.repo()
    h = e.head(src)
    e.plant((iso(T0), "base", "start", h, ""), (iso(T0 + 60), "base", "deployed", h, "pre: 1 ran, 4 replayed"),
            (iso(T0 + 60), "base", "post-start", h, ""))
    b = status(e, APPLY_STATUS_NOW=str(T0 + 100))["instances"]["base"]["budgets"]
    assert b["post"] is None and b["suites"] is None


def test_the_overlay_has_no_budgets(e):
    budgeted(e, 60, "pre: 1 ran, 4 replayed")
    assert status(e)["instances"]["overlay"]["budgets"] is None


def test_a_skipped_pre_has_no_budget(e):
    src = e.repo()
    h = e.head(src)
    e.plant((iso(T0), "base", "start", h, ""), (iso(T0 + 1), "base", "skipped", h, "why"),
            (iso(T0 + 200), "base", "deployed", h, ""))
    b = status(e)["instances"]["base"]["budgets"]
    assert (b["pre"]["kind"], b["pre"]["over"]) == ("skipped", None)
    assert budget_lines(e) == ["budget pre: 200s, suites skipped, so no limit applies"]

# --- the checks' end: `checked`, and the time after it ----------------------------------------------

def checked_apply(e, checks_s, after_s=None, checked=True, counts="pre: 5 ran, 0 replayed", **extra):
    """A base apply whose checks end checks_s seconds after `start` (a `checked` line, unless not
    `checked`) and whose `deployed` comes after_s seconds after that."""
    src = e.tmp / "src" if (e.tmp / "src" / ".git").exists() else e.repo()
    h = e.head(src)
    rows = [(iso(T0), "base", "start", h, "")]
    if checked:
        rows.append((iso(T0 + checks_s), "base", "checked", h, ""))
    if after_s is not None:
        rows.append((iso(T0 + checks_s + after_s), "base", "deployed", h, counts))
    if e.ledger.exists():
        e.ledger.unlink()
    e.plant(*rows)
    return status(e, **extra)["instances"]["base"]


def test_append_takes_the_checked_event(e):
    src = e.repo()
    out = e.run("append", "--source", str(src), "base", "checked")
    assert out.returncode == 0, out.stderr
    assert e.lines()[0].split("\t")[3] == "checked"


def split(to_checked, after):
    return {"checks_seconds": to_checked, "after_checks_seconds": after}


UNKNOWN = split(None, None)


def planted(e, *lines, **extra):
    """A base ledger of (seconds after T0, event[, detail]) lines: its view, and its budget lines."""
    src = e.tmp / "src" if (e.tmp / "src" / ".git").exists() else e.repo()
    h = e.head(src)
    if e.ledger.exists():
        e.ledger.unlink()
    e.plant(*[(iso(T0 + at), "base", ev, h, "".join(detail)) for at, ev, *detail in lines])
    view = status(e, **extra)["instances"]["base"]
    said = [ln.strip() for ln in e.run(**extra).stdout.splitlines() if ln.strip().startswith("budget ")]
    return view, said


COLD = "pre: 5 ran, 0 replayed"
WARM = "pre: 2 ran, 3 replayed"


@pytest.mark.parametrize("end, counts, limit, kind", [
    ("deployed", COLD, 300, "cold"), ("deployed", WARM, 120, "warm"),
    ("refused", COLD, 300, "cold"), ("refused", WARM, 120, "warm")])
def test_the_pre_limit_is_held_against_the_whole_wait(e, end, counts, limit, kind):
    checked = [(100, "checked", counts)] if end == "deployed" else []
    view, _ = planted(e, (0, "start"), *checked, (585, end, counts))
    pre = view["budgets"]["pre"]
    assert (pre["seconds"], pre["kind"], pre["budget_seconds"], pre["over"]) == (585, kind, limit, True)


def test_the_report_shows_the_split(e):
    view, said = planted(e, (0, "start"), (100, "checked"), (585, "deployed", COLD))
    assert view["budgets"]["split"] == split(100, 485)
    assert said == ["budget pre: 585s, cold (5 ran, 0 replayed), limit 300s: OVER BUDGET",
                    "budget split: 100s to checked, 485s from checked to the end; neither has its own limit"]


@pytest.mark.parametrize("end", ["deployed", "refused"])
def test_with_no_checked_line_the_split_is_not_known(e, end):
    view, said = planted(e, (0, "start"), (100, end, COLD))
    assert view["budgets"]["split"] == UNKNOWN
    assert said == ["budget pre: 100s, cold (5 ran, 0 replayed), limit 300s: within", "budget split: not known"]


def test_a_skipped_apply_has_no_split(e):
    view, said = planted(e, (0, "start"), (1, "skipped", "why"), (200, "deployed"))
    assert view["budgets"]["split"] is None
    assert said == ["budget pre: 200s, suites skipped, so no limit applies"]


# Two applies that overlap: A starts, B starts, A writes `checked`, then B's slow checks end.
@pytest.mark.parametrize("b_end", [
    [(590, "checked", COLD), (600, "deployed", COLD)],
    [(600, "refused", COLD)]], ids=["deployed", "refused"])
@pytest.mark.parametrize("a_checked_first", [False, True], ids=["a-unchecked", "a-checked"])
def test_an_overlap_hides_no_breach(e, b_end, a_checked_first):
    a = [(0, "start"), *([(5, "checked")] if a_checked_first else []), (10, "start")]
    a += [] if a_checked_first else [(20, "checked")]
    view, said = planted(e, *a, *b_end)
    assert (view["budgets"]["pre"]["seconds"], view["budgets"]["pre"]["over"]) == (590, True)
    assert view["budgets"]["split"] == UNKNOWN
    assert said[-1] == "budget split: not known"


def test_the_checked_line_of_an_apply_still_open_is_not_taken_for_a_running_one(e):
    view, said = planted(e, (0, "start"), (10, "start"), (20, "checked", COLD))
    assert (view["budgets"]["pre"], view["budgets"]["split"], said) == (None, UNKNOWN, ["budget split: not known"])


def test_two_checked_lines_leave_the_split_unknown(e):
    view, _ = planted(e, (0, "start"), (1, "refused"), (10, "start"), (20, "checked"), (400, "checked"),
                      (600, "deployed", COLD))
    assert view["budgets"]["split"] == UNKNOWN


def test_an_end_after_the_start_before_lets_the_split_be_shown(e):
    # A guess, not proof: the end may be the first apply's, and the second still running.
    view, _ = planted(e, (0, "start"), (1, "start"), (2, "deployed"), (10, "start"), (20, "checked"),
                      (30, "deployed", COLD))
    assert view["budgets"]["split"] == split(10, 10)


def test_the_first_end_is_the_applys(e):
    view, _ = planted(e, (0, "start"), (50, "checked"), (100, "deployed", COLD), (900, "deployed", COLD))
    assert (view["budgets"]["pre"]["seconds"], view["budgets"]["split"]) == (100, split(50, 50))


def test_a_checked_line_after_the_end_is_not_the_applys(e):
    view, _ = planted(e, (0, "start"), (100, "refused", COLD), (101, "checked"))
    assert view["budgets"]["split"] == UNKNOWN
    view, _ = planted(e, (0, "start"), (100, "deployed", COLD), (101, "checked"))
    assert view["budgets"]["split"] == UNKNOWN


def test_a_refusal_shows_no_time_after_the_checks(e):
    view, said = planted(e, (0, "start"), (50, "checked"), (100, "refused", COLD))
    assert view["budgets"]["split"] == UNKNOWN
    assert said[-1] == "budget split: not known"


def test_checks_that_end_in_the_second_of_the_deploy_are_the_applys(e):
    view, _ = planted(e, (0, "start"), (100, "checked"), (100, "deployed", COLD))
    assert view["budgets"]["split"] == split(100, 0)


@pytest.mark.parametrize("counts, seconds, kind, limit, over, tail", [
    (COLD, 301, "cold", 300, True, "cold (5 ran, 0 replayed), limit 300s: OVER BUDGET"),
    (WARM, 121, "warm", 120, True, "warm (2 ran, 3 replayed), limit 120s: OVER BUDGET"),
    (COLD, 300, "cold", 300, None, "cold (5 ran, 0 replayed), limit 300s: not judged"),
    (COLD, 100, "cold", 300, None, "cold (5 ran, 0 replayed), limit 300s: not judged"),
    ("", 301, None, 300, True, "no suite counts recorded, over the longest limit 300s: OVER BUDGET"),
    ("", 300, None, None, None, "no suite counts recorded, so no limit applies"),
    ("", 200, None, None, None, "no suite counts recorded, so no limit applies")])
def test_an_apply_that_stopped_after_its_checks_is_reported(e, counts, seconds, kind, limit, over, tail):
    view, said = planted(e, (0, "start"), (seconds, "checked", counts))
    pre = view["budgets"]["pre"]
    assert view["state"] == "incomplete"
    assert (pre["seconds"], pre["kind"], pre["budget_seconds"], pre["over"]) == (seconds, kind, limit, over)
    assert view["budgets"]["split"] == split(seconds, None)
    assert said == ["budget pre: %ds to checked with no end recorded, %s" % (seconds, tail),
                    "budget split: %ds to checked, no end recorded" % seconds]


@pytest.mark.parametrize("lines", [
    [(0, "start"), (-50, "checked", COLD), (-40, "deployed", COLD)],
    [(0, "start"), (-50, "checked", COLD)],
    [(0, "start"), (-1, "refused", COLD)],
    [(0, "start"), (-5, "skipped", "why"), (-1, "deployed")]],
    ids=["deployed", "incomplete", "refused", "skipped"])
def test_a_clock_set_back_gives_no_negative_time(e, lines):
    view, said = planted(e, *lines)
    assert (view["budgets"]["pre"]["seconds"], view["budgets"]["pre"]["over"]) == (None, None)
    assert view["budgets"]["split"] in (UNKNOWN, None)
    assert said[0] == "budget pre: time not known (the clock was set back)"
    assert not re.search(r"-\d", " ".join(said))


def test_a_clock_set_back_before_checked_leaves_both_parts_unknown(e):
    view, _ = planted(e, (0, "start"), (-5, "checked"), (100, "deployed", COLD))
    assert (view["budgets"]["pre"]["seconds"], view["budgets"]["split"]) == (100, UNKNOWN)


def test_a_clock_set_back_in_the_post_run_gives_no_negative_time(e):
    view, said = planted(e, (0, "start"), (10, "deployed", COLD), (20, "post-start"), (5, "post-pass"))
    assert view["budgets"]["post"] == {"seconds": None, "budget_seconds": 300, "over": None}
    assert "budget post: time not known (the clock was set back)" in said


def test_a_clock_set_back_gives_an_open_apply_no_age(e):
    view, _ = planted(e, (0, "start"), (0, "post-start"), APPLY_STATUS_NOW=str(T0 - 100))
    assert view["age_seconds"] is None
    assert (view["post_run"]["age_seconds"], view["post_run"]["minutes"]) == (None, None)
    out = e.run(APPLY_STATUS_NOW=str(T0 - 100)).stdout
    assert "incomplete: started at a time not known from now" in out, out
    assert "post-apply running since %s (time not known)" % iso(T0) in out, out


def test_append_after_a_cut_off_line_starts_a_new_one(e):
    src = e.repo()
    e.ledger.parent.mkdir(parents=True)
    e.ledger.write_text("2026-01-01T00:0")
    assert e.run("append", "--source", str(src), "base", "start").returncode == 0
    assert e.lines()[0] == "2026-01-01T00:0"
    assert e.lines()[1].split("\t")[2:4] == ["base", "start"]
    assert e.run("append", "--source", str(src), "base", "deployed").returncode == 0
    assert len(e.lines()) == 3 and "" not in e.lines()


@pytest.mark.parametrize("after_s", [5, None])
def test_the_checked_line_leaves_the_rest_of_the_view_alone(e, after_s):
    """What every reader of `--json` takes (fleet-readout reads deployed_head, deployed_at and
    source) is the same with the line as without it. The clock is fixed, so that an apply with no
    `deployed` line has one age in both reads."""
    with_line = checked_apply(e, 100, after_s, APPLY_STATUS_NOW=str(T0 + 600))
    without = checked_apply(e, 100, after_s, checked=False, APPLY_STATUS_NOW=str(T0 + 600))
    for view in (with_line, without):
        del view["events"], view["budgets"]
    assert with_line == without


def test_wait_prints_the_checked_line_and_does_not_end_on_it(e):
    checked_apply(e, 100)
    out = e.run("wait", "--since", iso(T0 - 1), "--instances", "base", "--timeout", "0")
    assert out.returncode == 3, out.stdout
    assert " base checked " in out.stdout
    checked_apply(e, 100, 5)
    assert e.run("wait", "--since", iso(T0 - 1), "--instances", "base", "--timeout", "0").returncode == 0


if __name__ == "__main__":
    sys.exit(pytest.main([__file__, "-q", *sys.argv[1:]]))
