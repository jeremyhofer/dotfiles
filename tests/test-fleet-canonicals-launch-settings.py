#!/usr/bin/env -S uv run --script
# /// script
# requires-python = ">=3.15"
# dependencies = ["pytest==8.4.2"]
# ///
"""Tests for the launch inputs `fleet-canonicals` reads from a seat's entry in the fleet record besides
its role: `canonicalLaunchSettings` (a settings file, relative to the seat-settings root, merged into the
--settings of a launch), `canonicalBgIsolation` (the `worktree.bgIsolation` of those settings) and the
context flag (`--append-system-prompt-file`, carrying the seat's duties file) as a claude names it in its
help text.

Run: python3 tests/apply-suites.py run suite-fleet-canonicals-launch-settings
 or: uv run --script tests/test-fleet-canonicals-launch-settings.py [-k <pattern>]

Every case drives the real tool as a process, in the fixtures of tests/test-fleet-canonicals.py (its
`fx`, `leak` and `rs` fixtures are used here as they are). A launch that must be refused has a control:
the same record with a usable settings file launches, so a refusal cannot come from some other fault.
"""
import importlib.machinery
import importlib.util
import json
import re
import sys
from pathlib import Path

import pytest
from source_dir import source_path  # noqa: E402

HERE = Path(__file__).resolve().parent


def _load():
    spec = importlib.util.spec_from_file_location("tests_fleet_canonicals", HERE / "test-fleet-canonicals.py")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


T = _load()
world, fx, leak, rs, gate = T.world, T.fx, T.leak, T.rs, T.gate

GOOD = '{"sandbox":{"enabled":true},"permissions":{"deny":["Read(~/.ssh)"]},"env":{"KEEP_ME":"1"}}'
FILES = {
    "good.json": GOOD,
    "badjson.json": "{not json",
    "array.json": "[1,2]",
    "tmpdir.json": '{"env":{"CLAUDE_CODE_TMPDIR":"/elsewhere"}}',
    "isolation.json": '{"worktree":{"bgIsolation":"worktree","baseRef":"head"}}',
    "flatworktree.json": '{"worktree":"head"}',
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


ISO = "    canonicalBgIsolation: %s\n"


def raw_settings(w):
    """The --settings argument of the last launch as written, its per-launch tmp root blanked."""
    m = re.search(r"--settings (\S+)", w.leak.args_log())
    assert m, w.leak.args_log()
    return re.sub(r'("CLAUDE_CODE_TMPDIR":)"[^"]*"', r'\1"ROOT"', m.group(1))


def launch(w, setting="seats/good.json", extra=""):
    w.record(setting, extra)
    r = w.up("up", "one-canonical")
    assert r.rc == 0, r
    return r


def iso_lines(r):
    return [line for line in r.out.splitlines() if "bgIsolation" in line]


@pytest.mark.parametrize("value", ["none", "worktree"])
def test_the_records_isolation_reaches_the_settings_and_changes_nothing_else(w, value):
    launch(w)
    without = raw_settings(w)
    assert "worktree" not in without
    r = launch(w, extra=ISO % value)
    assert raw_settings(w) == without[:-1] + ',"worktree":{"bgIsolation":"%s"}}' % value
    assert iso_lines(r) == [], r


def test_the_record_wins_over_the_launch_file_with_one_line_and_other_keys_stay(w):
    r = launch(w, "seats/isolation.json", ISO % "none")
    assert w.settings()["worktree"] == {"bgIsolation": "none", "baseRef": "head"}
    assert len(iso_lines(r)) == 1 and "one-canonical" in iso_lines(r)[0], r
    r = launch(w, "seats/isolation.json", ISO % "worktree")         # the same value: nothing to say
    assert iso_lines(r) == [], r


def test_a_seat_without_the_key_keeps_its_launch_files_own_isolation(w):
    r = launch(w, "seats/isolation.json")
    assert w.settings()["worktree"] == {"bgIsolation": "worktree", "baseRef": "head"} and iso_lines(r) == [], r


@pytest.mark.parametrize("setting,value", [("seats/good.json", "off"), ("seats/good.json", "true"),
                                           ("seats/good.json", '"None"'), ("seats/good.json", "[none]"),
                                           ("seats/flatworktree.json", "none")])
def test_an_isolation_the_launch_cannot_use_refuses_it(w, setting, value):
    w.record(setting, ISO % value)
    r = w.up("up", "one-canonical")
    assert r.rc != 0 and w.leak.args_log() == "" and "canonicalBgIsolation" in r.out, r
    a = w.up("access", "one-canonical")
    assert a.rc != 0 and "would be refused" in a.out and "canonicalBgIsolation" in a.out, a
    launch(w, "seats/good.json", ISO % "none")                      # the control


def test_access_computes_from_the_same_settings(w):
    w.record("seats/isolation.json", ISO % "none")
    a = w.up("access", "one-canonical")
    assert a.rc == 0 and len(iso_lines(a)) == 1, a


def test_resume_fork_carries_the_records_isolation(fx, rs):
    w = World(fx, rs.leak, extra=ISO % "none")
    rs.arm(rs.after_fork())
    r = rs.run("--fork", env={"FLEET_RECORD": w.rec, "FLEET_SEAT_SETTINGS_ROOT": w.root})
    forks = [c for c in rs.calls() if c.startswith("fork:")]
    assert r.rc == 0 and len(forks) == 1, (r, rs.calls())
    m = re.search(r"--settings (\S+)", forks[0])
    assert json.loads(m.group(1))["worktree"] == {"bgIsolation": "none"}


def test_a_record_the_isolation_cannot_be_read_from_refuses_the_launch():
    loader = importlib.machinery.SourceFileLoader("fc_isolation", str(HERE.parent / source_path("private_dot_local/bin/executable_fleet-canonicals")))
    fc = importlib.util.module_from_spec(importlib.util.spec_from_loader("fc_isolation", loader))
    loader.exec_module(fc)
    for answer, value, refused in (((2, ""), None, True), ((127, ""), None, True), ((1, ""), None, False),
                                   ((0, "none\n"), "none", False)):
        fc.DECL = lambda *args, **kw: answer
        got, why = fc.record_bg_isolation("one-canonical")
        assert (got, why is not None) == (value, refused), (answer, got, why)


def test_a_launch_takes_what_the_records_defaults_supply(w):
    w.record("seats/good.json")
    text = w.rec.read_text().replace("    canonicalLaunchModel: fable\n", "")
    w.rec.write_text("canonicalDefaults:\n  canonicalLaunchModel: opus\n  canonicalBgIsolation: none\n" + text)
    r = w.up("up", "one-canonical")
    assert r.rc == 0 and "--model opus" in w.leak.args_log(), r
    assert w.settings()["worktree"] == {"bgIsolation": "none"}


@pytest.mark.parametrize("null", ["null", "~", ""])
def test_a_null_isolation_launches_as_if_the_key_were_absent(w, null):
    launch(w)
    without = raw_settings(w)
    launch(w, extra=ISO % null)
    assert raw_settings(w) == without
    a = w.up("access", "one-canonical")
    assert a.rc == 0, a


@pytest.mark.parametrize("value", ['"null"', '""'])
def test_an_isolation_string_that_says_nothing_is_refused(w, value):
    w.record("seats/good.json", ISO % value)
    r = w.up("up", "one-canonical")
    assert r.rc != 0 and w.leak.args_log() == "" and "canonicalBgIsolation" in r.out, r


def test_refresh_refuses_a_bad_isolation_before_it_stops_the_seat(fx, gate):
    rec = fx.T / "rec.yaml"
    good = rec.read_text()
    line = "    canonical: zeta-canonical\n"
    assert line in good
    gate.set_ptr(gate.now)
    rec.write_text(good.replace(line, line + ISO % "off"))
    r = gate.zfc("refresh", "zeta-canonical", "--force", "why", "--dry-run")
    assert r.rc != 0 and "canonicalBgIsolation" in r.out and "Refusing to stop" in r.out, r
    assert "would refresh" not in r.out and "would close" not in r.out and "would stop" not in r.out, r
    rec.write_text(good.replace(line, line + ISO % "none"))           # the control: the one fault removed
    r = gate.zfc("refresh", "zeta-canonical", "--force", "why", "--dry-run")
    assert r.rc == 0 and "would" in r.out, r

if __name__ == "__main__":
    sys.exit(pytest.main([__file__, "-q", "-p", "no:cacheprovider", *sys.argv[1:]]))
