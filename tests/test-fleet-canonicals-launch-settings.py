#!/usr/bin/env -S uv run --script
# /// script
# requires-python = ">=3.15"
# dependencies = ["pytest==8.4.2"]
# ///
"""Tests for the two launch inputs `fleet-canonicals` reads from a seat's entry in the fleet record
besides its role: `canonicalLaunchSettings` (a settings file, relative to the seat-settings root, merged
into the --settings of a launch) and the context flag (`--append-system-prompt-file`, carrying the
seat's duties file) as a claude names it in its help text.

Run: python3 tests/apply-suites.py run suite-fleet-canonicals-launch-settings
 or: uv run --script tests/test-fleet-canonicals-launch-settings.py [-k <pattern>]

Every case drives the real tool as a process, in the fixtures of tests/test-fleet-canonicals.py (its
`fx`, `leak` and `rs` fixtures are used here as they are). A launch that must be refused has a control:
the same record with a usable settings file launches, so a refusal cannot come from some other fault.
"""
import importlib.util
import json
import re
import sys
from pathlib import Path

import pytest

HERE = Path(__file__).resolve().parent


def _load():
    spec = importlib.util.spec_from_file_location("tests_fleet_canonicals", HERE / "test-fleet-canonicals.py")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


T = _load()
world, fx, leak, rs = T.world, T.fx, T.leak, T.rs

GOOD = '{"sandbox":{"enabled":true},"permissions":{"deny":["Read(~/.ssh)"]},"env":{"KEEP_ME":"1"}}'
FILES = {
    "good.json": GOOD,
    "badjson.json": "{not json",
    "array.json": "[1,2]",
    "tmpdir.json": '{"env":{"CLAUDE_CODE_TMPDIR":"/elsewhere"}}',
}
# Each refusal: the value of canonicalLaunchSettings, and why the launch cannot use it.
REFUSED = {
    "a file that is not there": "seats/nothere.json",
    "a file that is not JSON": "seats/badjson.json",
    "a file holding an array": "seats/array.json",
    "a file that sets the launcher's own tmp root": "seats/tmpdir.json",
    "an absolute path": "/etc/x.json",
    "a parent reference": "../x.json",
}
STUB_BRACKET = """#!/bin/sh
if [ "$1" = --help ]; then
  echo "  --model <model>"
  echo "  --append-system-prompt <prompt>       Append a system prompt to the default"
  echo "                                        via: --system-prompt[-file],"
  echo "                                        --append-system-prompt[-file], --add-dir"
  exit 0
fi
printf '%s\\n' "$*" >> "$LEAKDIR/args.log"
"""


class World:
    def __init__(self, fx, leak, setting=None, extra="", roles=False):
        self.fx, self.leak = fx, leak
        self.root = leak.dir / "seatroot"
        (self.root / "seats").mkdir(parents=True)
        (self.root / "duties").mkdir()
        (self.root / "duties" / "one.md").write_text("- Duty one.\n")
        for name, text in FILES.items():
            (self.root / "seats" / name).write_text(text)
        bracket = leak.dir / "bracketstub"
        bracket.write_text(STUB_BRACKET)
        bracket.chmod(0o755)
        self.roles = roles
        self.record(setting or "seats/good.json", extra)

    def record(self, setting, extra=""):
        self.rec = self.leak.dir / "settings.yaml"
        one = "    canonicalLaunchSettings: %s\n%s" % (setting, extra)
        self.rec.write_text(T.RECORD_HEAD + T.seat_yaml("one", "one", "one-canonical", "one", "fable", one)
                            + "".join(T.seat_yaml(n, n, n + "-canonical", n, "fable", "    canonicalRole: independent\n" if self.roles else "")
                               for n in ("two", "three")))

    def up(self, *args, stub="argstub", env=None):
        (self.leak.dir / "args.log").write_text("")
        e = {"FLEET_SEAT_SETTINGS_ROOT": self.root}
        e.update(env or {})
        return self.leak.up(*args, stub=stub, rec=self.rec, env=e)

    def settings(self):
        m = re.search(r"--settings (\S+)", self.leak.args_log())
        return json.loads(m.group(1)) if m else None


@pytest.fixture
def w(fx, leak):
    return World(fx, leak)


def test_a_declared_settings_file_reaches_the_launch_merged_with_the_launchers_root(w):
    r = w.up("up", "one-canonical")
    assert r.rc == 0, r
    s = w.settings()
    assert s["sandbox"]["enabled"] is True and s["permissions"]["deny"][0] == "Read(~/.ssh)"
    assert s["env"]["KEEP_ME"] == "1"
    assert s["env"]["CLAUDE_CODE_TMPDIR"].startswith(str(w.fx.T / "tmproots"))


@pytest.mark.parametrize("why", sorted(REFUSED))
def test_a_settings_file_the_launch_cannot_use_refuses_it(fx, leak, why):
    w = World(fx, leak, setting=REFUSED[why])
    r = w.up("up", "one-canonical")
    assert r.rc != 0 and leak.args_log() == "" and "canonicalLaunchSettings" in r.out, (why, r)
    w.record("seats/good.json")                      # the control: the one fault removed launches
    r = w.up("up", "one-canonical")
    assert r.rc == 0 and leak.args_log() != "", r


def test_the_settings_root_can_be_moved_and_the_file_is_then_missing(w):
    r = w.up("up", "one-canonical", env={"FLEET_SEAT_SETTINGS_ROOT": w.leak.dir / "empty"})
    assert r.rc != 0 and w.leak.args_log() == "", r


def test_resume_fork_carries_the_merged_settings(fx, rs):
    w = World(fx, rs.leak)
    env = {"FLEET_RECORD": w.rec, "FLEET_SEAT_SETTINGS_ROOT": w.root}
    rs.arm(rs.after_fork())
    r = rs.run("--fork", env=env)
    forks = [c for c in rs.calls() if c.startswith("fork:")]
    assert r.rc == 0 and len(forks) == 1 and "--settings " in forks[0], (r, rs.calls())
    m = re.search(r"--settings (\S+)", forks[0])
    assert json.loads(m.group(1))["sandbox"]["enabled"] is True


def test_a_claude_that_names_the_flag_only_in_brackets_still_gets_it(fx, leak):
    # claude 2.1.322 has no line of its own for the flag: it is named inside another option's
    # description, as --append-system-prompt[-file]. Every seat of a record that gives roles needs one.
    w = World(fx, leak, extra="    canonicalRole: independent\n    canonicalDuties: duties/one.md\n", roles=True)
    r = w.up("up", "one-canonical", stub="bracketstub")
    assert r.rc == 0, r
    assert "--append-system-prompt-file %s/seat-lines/one-canonical.md" % leak.st in leak.args_log(), (leak.args_log(), r)


if __name__ == "__main__":
    sys.exit(pytest.main([__file__, "-q", "-p", "no:cacheprovider", *sys.argv[1:]]))
