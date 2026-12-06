#!/usr/bin/env -S uv run --script
# /// script
# requires-python = ">=3.12"
# dependencies = ["pytest==8.4.2"]
# ///
"""Tests for scratch-expiring, the report of scratch-area files about to age out.

Each test writes a rule file in tmpfiles.d's format naming areas under a temporary HOME, plants files
there, and runs the tool as a subprocess with SCRATCH_EXPIRING_NOW moved forward: a file's birth time
cannot be set, so "a file written days ago" is a file written now, read from days ahead. Where a test
needs a modification time older than the birth time, it sets it with os.utime, which is how a copy
or an unpacked archive keeps an old one. The alert hook is a stub script that records its argument."""
import os
import subprocess
import sys
import time
from pathlib import Path

import pytest

HERE = Path(__file__).resolve().parent
TOOL = HERE.parent / "private_dot_local" / "bin" / "executable_scratch-expiring"
DAY = 86400

RULE = """# a comment line
e /tmp/claude-%U - - - bmBM:1d
x /tmp/claude-%U/-home-*
d %h/exchange 0700 - - bmBM:7d
d %h/agent 0700 - - bmBM:3d
d %h/no-age 0700 - - -
d /run/%t/unknown-specifier 0700 - - bmBM:1d
"""


@pytest.fixture
def home(tmp_path):
    h = tmp_path / "home"
    (h / "exchange").mkdir(parents=True)
    (h / "agent").mkdir()
    (tmp_path / "rule.conf").write_text(RULE)
    return h


def plant(path, size=10, mtime=None):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(b"x" * size)
    if mtime is not None:
        os.utime(path, (mtime, mtime))
    return path


def run(home, *args, ahead_days=0.0, rule=None, hook=None):
    env = dict(os.environ)
    env.update({
        "HOME": str(home),
        "XDG_CONFIG_HOME": str(home / ".config"),
        "SCRATCH_EXPIRING_NOW": str(time.time() + ahead_days * DAY),
        "SCRATCH_EXPIRING_CONF": str(rule or home.parent / "rule.conf"),
    })
    if hook is not None:
        env["SCRATCH_EXPIRING_ALERT"] = str(hook)
    return subprocess.run([sys.executable, str(TOOL), *args], capture_output=True, text=True, env=env)


def stub_hook(tmp_path):
    log = tmp_path / "hook.log"
    hook = tmp_path / "alert"
    hook.write_text(f"#!{sys.executable}\nimport sys\nopen({str(log)!r}, 'a').write(sys.argv[1] + '\\n')\n")
    hook.chmod(0o755)
    return hook, log


def test_a_file_inside_the_window_is_reported_and_one_outside_is_not(home):
    plant(home / "exchange" / "seat-a-to-seat-b" / "draft.md")
    # Written now, aged at 7 days: from 6 days ahead it goes within a day, from 4 days ahead in 3.
    near = run(home, ahead_days=6)
    far = run(home, ahead_days=4)
    assert near.returncode == 0 and far.returncode == 0
    assert "seat-a-to-seat-b" in near.stdout and "1 file" in near.stdout
    assert "seat-a-to-seat-b" not in far.stdout
    assert "nothing ages out within 2 days" in far.stdout


def test_the_window_is_set_by_within(home):
    plant(home / "exchange" / "f" / "x")
    assert "f " in run(home, "--within", "4", ahead_days=4).stdout
    assert "nothing ages out" in run(home, "--within", "2.5", ahead_days=4).stdout


@pytest.mark.skipif(sys.platform == "darwin", reason=(
    "macOS moves a file's birth time back when its modification time is set earlier, so a new file "
    "with an old modification time cannot be made there (seen on the CI node 2026-12-06); the tool "
    "reports nothing on macOS anyway, having no tmpfiles rule"))
def test_birth_time_newer_than_modification_time_keeps_the_file(home):
    # An old modification time on a new file (a copy keeping its time): the rule counts the newer
    # of birth and modification, so the file has its full 7 days from now.
    plant(home / "exchange" / "copied" / "old.tgz", mtime=time.time() - 30 * DAY)
    assert "nothing ages out" in run(home).stdout
    assert "copied" in run(home, ahead_days=6).stdout


def test_only_the_letters_in_the_age_count(home, tmp_path):
    # With `m` alone the same file is judged by its 30-day-old modification time: overdue now.
    rule = tmp_path / "m-only.conf"
    rule.write_text("d %h/exchange 0700 - - m:7d\n")
    plant(home / "exchange" / "copied" / "old.tgz", mtime=time.time() - 30 * DAY)
    r = run(home, rule=rule)
    assert r.returncode == 0 and "copied" in r.stdout and "overdue" in r.stdout


def test_each_area_uses_its_own_age(home):
    plant(home / "exchange" / "ex-folder" / "a")
    plant(home / "agent" / "session-root" / "b")
    # From 2 days ahead: the agent file (3 days) goes within a day, the exchange file (7) in five.
    r = run(home, ahead_days=2)
    assert "session-root" in r.stdout and "ex-folder" not in r.stdout
    assert "~/agent  (age bmBM:3d)" in r.stdout


def test_files_are_grouped_by_top_level_folder(home):
    plant(home / "exchange" / "one" / "a", size=1000)
    plant(home / "exchange" / "one" / "deep" / "b", size=500)
    plant(home / "exchange" / "two" / "c")
    plant(home / "exchange" / "loose.txt")
    r = run(home, "--files", ahead_days=6)
    out = r.stdout
    assert "4 files age out" in out
    assert "one " in out and "2 files" in out and "1.5 kB" in out
    assert "two " in out and "(top level)" in out
    assert "one/deep/b" in out and "loose.txt" in out


def test_lines_that_are_not_areas_are_skipped(home):
    # The `e` and `x` lines, a `d` line with no age and one with a specifier it does not expand
    # name no area: only the two areas print.
    plant(home / "exchange" / "f" / "x")
    plant(home / "agent" / "g" / "y")
    out = run(home, ahead_days=6).stdout
    assert "~/exchange" in out and "~/agent" in out
    assert "/tmp" not in out and "no-age" not in out and "unknown-specifier" not in out


def test_a_missing_area_is_nothing_due(home):
    (home / "agent").rmdir()
    plant(home / "exchange" / "f" / "x")
    r = run(home, ahead_days=6)
    assert r.returncode == 0 and "~/agent" in r.stdout and "f " in r.stdout


def test_no_rule_file_means_nothing_ages_out(home, tmp_path):
    r = run(home, rule=tmp_path / "absent.conf")
    assert r.returncode == 0 and "no aging rule on this machine" in r.stdout
    n = run(home, "notify", rule=tmp_path / "absent.conf")
    assert n.returncode == 0 and n.stdout == ""


def test_an_unreadable_age_is_a_usage_error(home, tmp_path):
    rule = tmp_path / "bad.conf"
    rule.write_text("d %h/exchange 0700 - - bmBM:7fortnights\n")
    r = run(home, rule=rule)
    assert r.returncode == 2 and "cannot read" in r.stderr


def test_notify_sends_one_line_only_when_something_is_due(home, tmp_path):
    hook, log = stub_hook(tmp_path)
    plant(home / "exchange" / "seat-a-to-seat-b" / "draft.md")
    quiet = run(home, "notify", hook=hook)
    assert quiet.returncode == 0 and quiet.stdout == "" and not log.exists()
    sent = run(home, "notify", ahead_days=6, hook=hook)
    assert sent.returncode == 0
    lines = log.read_text().splitlines()
    assert len(lines) == 1 and lines[0].startswith("scratch: 1 file in 1 folder on ")
    assert "seat-a-to-seat-b" in lines[0]


def test_notify_dry_run_prints_and_sends_nothing(home, tmp_path):
    hook, log = stub_hook(tmp_path)
    plant(home / "exchange" / "f" / "x")
    r = run(home, "notify", "--dry-run", ahead_days=6, hook=hook)
    assert r.returncode == 0 and r.stdout.startswith("scratch: ") and not log.exists()


def test_notify_survives_a_failing_hook(home, tmp_path):
    hook = tmp_path / "alert"
    hook.write_text("#!/bin/sh\nexit 3\n")
    hook.chmod(0o755)
    plant(home / "exchange" / "f" / "x")
    assert run(home, "notify", ahead_days=6, hook=hook).returncode == 0


if __name__ == "__main__":
    sys.exit(pytest.main([__file__, "-q", *sys.argv[1:]]))
