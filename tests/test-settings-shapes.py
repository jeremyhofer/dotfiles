#!/usr/bin/env -S uv run --script
# /// script
# requires-python = ">=3.15"
# dependencies = ["pytest==8.4.2"]
# ///
"""Tests that no shape of the private layer's Claude settings fragment can stop the merge or leave
anything behind.

Run: python3 tests/apply-suites.py run suite-settings-shapes
 or: uv run --script tests/test-settings-shapes.py [-k <pattern>]

chezmoi only renders home/dot_claude/modify_settings.json.tmpl, once. Each case then runs the merge script
and the check after an apply (`apply-suites.py settings`) in a scratch HOME.

KEYS is the one table of what the merge reads from a fragment. From it each wrong shape is generated:
the merge runs with the bad fragment, again with it on that output, then with the repaired one. All
three exit 0, the third gives what the repaired fragment gives on the first live file, and no live
deny, grant or hook goes. A key that the script reads and KEYS lacks fails the suite.
"""
import copy
import json
import os
import re
import shutil
import subprocess
import sys
from pathlib import Path

import pytest
from source_dir import source_path  # noqa: E402

ROOT = Path(__file__).resolve().parent.parent
TEMPLATE = ROOT / source_path("dot_claude") / "modify_settings.json.tmpl"
CHEZMOI = shutil.which("chezmoi")

pytestmark = pytest.mark.skipif(CHEZMOI is None or shutil.which("jq") is None, reason="needs chezmoi and jq")

VALUES = {"string": "zz", "number": 7, "list": ["zz"], "object": {"zz": "zz"}, "null": None, "true": True}
TEXT, LIST, OBJECT = ("string",), ("list",), ("object",)
# `null` at these declares nothing, as the key left out does.
NOTHING = ("null",)
ANY = tuple(VALUES)

GUARD = {"matcher": "Bash", "hooks": [{"type": "command", "command": "/live/guard"}]}
STOP = {"hooks": [{"type": "command", "command": "/live/stop"}]}
DECLARED = ("declared",)
HOOKS = DECLARED + ("hooks",)
FILES = DECLARED + ("sandbox", "filesystem")

# Each key that the merge reads, by its path in the fragment (a number is one item of a list), with the
# types that are right there. A wrong item of ensureAllow, retiredHooks or retiredEnv is passed over.
KEYS = {
    DECLARED: OBJECT + NOTHING,
    HOOKS: OBJECT,
    HOOKS + ("Stop",): LIST,
    HOOKS + ("PreToolUse",): LIST,
    HOOKS + ("Stop", 0): OBJECT,
    HOOKS + ("Stop", 0, "matcher"): TEXT,
    HOOKS + ("Stop", 0, "hooks"): LIST,
    HOOKS + ("Stop", 0, "hooks", 0): OBJECT,
    HOOKS + ("Stop", 0, "hooks", 0, "command"): TEXT,
    DECLARED + ("permissions",): OBJECT,
    DECLARED + ("permissions", "allow"): LIST,
    DECLARED + ("permissions", "allow", 0): TEXT,
    DECLARED + ("permissions", "deny"): LIST,
    DECLARED + ("permissions", "deny", 0): TEXT,
    DECLARED + ("sandbox",): OBJECT,
    DECLARED + ("sandbox", "excludedCommands"): LIST,
    DECLARED + ("sandbox", "excludedCommands", 0): TEXT,
    FILES: OBJECT,
    FILES + ("allowWrite",): LIST,
    FILES + ("allowWrite", 0): TEXT,
    FILES + ("denyRead",): LIST,
    FILES + ("denyRead", 0): TEXT,
    FILES + ("denyWrite",): LIST,
    FILES + ("denyWrite", 0): TEXT,
    DECLARED + ("sandbox", "network"): OBJECT,
    DECLARED + ("sandbox", "network", "allowedDomains"): LIST,
    DECLARED + ("sandbox", "network", "allowedDomains", 0): TEXT,
    DECLARED + ("env",): OBJECT,
    DECLARED + ("env", "CLAUDE_CODE_AUTO_COMPACT_WINDOW"): TEXT,
    DECLARED + ("env", "CLAUDE_AUTOCOMPACT_PCT_OVERRIDE"): TEXT,
    ("ensureAllow",): LIST + NOTHING,
    ("ensureAllow", 0): ANY,
    ("retiredHooks",): LIST + NOTHING,
    ("retiredHooks", 0): ANY,
    ("retiredEnv",): LIST + NOTHING,
    ("retiredEnv", 0): ANY,
}

# The repaired fragment. It declares every list entry that LIVE holds, so a live entry that goes, goes
# because of the bad value.
REPAIRED = {
    "declared": {
        "hooks": {"Stop": [{"matcher": "", **STOP}], "PreToolUse": [GUARD]},
        "permissions": {"allow": ["Read"], "deny": ["Edit(~/live/**)"]},
        "sandbox": {"excludedCommands": ["live *"],
                    "filesystem": {"allowWrite": ["~/live-grant"], "denyRead": ["/live"], "denyWrite": ["/live-w"]},
                    "network": {"allowedDomains": ["live.invalid"]}},
        "env": {"CLAUDE_CODE_AUTO_COMPACT_WINDOW": "200000"},
    },
    "ensureAllow": ["Bash(ensured *)"],
    "retiredHooks": ["retired-hook"],
    "retiredEnv": ["RETIRED"],
}

LIVE = {
    "model": "kept",
    "env": {"MINE": "1"},
    "permissions": {"allow": ["Read"], "deny": ["Edit(~/live/**)"]},
    "sandbox": {"excludedCommands": ["live *"],
                "filesystem": {"allowWrite": ["~/live-grant"], "denyRead": ["/live"], "denyWrite": ["/live-w"]},
                "network": {"allowedDomains": ["live.invalid"]}},
    "hooks": {"Stop": [{"matcher": "", **STOP}], "PreToolUse": [GUARD],
              "Notification": [{"hooks": [{"type": "command", "command": "/live/only"}]}]},
}


def with_value(path, value):
    fragment = copy.deepcopy(REPAIRED)
    node = fragment
    for part in path[:-1]:
        node = node[part]
    if isinstance(node, dict) or node:
        node[path[-1]] = value
    else:
        node.append(value)
    return fragment


def name_of(path) -> str:
    """The key as a message names it: no `declared`, and no list positions."""
    return ".".join(p for p in path if isinstance(p, str) and p != "declared")


WRONG = [pytest.param(path, VALUES[kind], id=f"{'.'.join(map(str, path))}={kind}")
         for path, right in KEYS.items() for kind in VALUES if kind not in right]

CASES = [(("ensureAllow",), "Bash(ls)", "ensureAllow"),
         (HOOKS, "x", "hooks"),
         (HOOKS + ("Stop",), {"hooks": []}, "hooks.Stop")]


@pytest.fixture(scope="module")
def script(tmp_path_factory) -> str:
    tmp = tmp_path_factory.mktemp("render")
    (tmp / "chezmoi.toml").write_text("")
    done = subprocess.run(
        [CHEZMOI, "--config", str(tmp / "chezmoi.toml"), "--source", str(ROOT), "--destination", str(tmp),
         "--persistent-state", str(tmp / "state.db"), "--cache", str(tmp / "cache"), "execute-template"],
        input=TEMPLATE.read_text(), capture_output=True, text=True, timeout=120,
        env={"HOME": str(tmp), "PATH": os.environ["PATH"]})
    assert done.returncode == 0, done.stderr
    return done.stdout


class Rig:
    def __init__(self, tmp: Path, script: str):
        self.home = tmp / "home"
        self.script = tmp / "merge.sh"
        self.script.write_text(script)
        self.fragment = self.home / ".dotlocal" / "claude" / "settings-declared"
        self.fragment.parent.mkdir(parents=True)
        (self.home / ".claude").mkdir()

    def declare(self, fragment):
        self.fragment.write_text("cat <<'EOF'\n" + json.dumps(fragment) + "\nEOF\n")

    def merge(self, live, fragment):
        self.declare(fragment)
        done = subprocess.run(["bash", str(self.script)], input=json.dumps(live), capture_output=True, text=True,
                              timeout=120, env={"HOME": str(self.home), "PATH": os.environ["PATH"]})
        assert done.returncode == 0, done.stderr
        return json.loads(done.stdout), done.stderr

    def check(self, live, fragment):
        self.declare(fragment)
        (self.home / ".claude" / "settings.json").write_text(json.dumps(live))
        return subprocess.run([sys.executable, str(ROOT / "tests" / "apply-suites.py"), "settings"],
                              capture_output=True, text=True, timeout=120, stdin=subprocess.DEVNULL,
                              env={"HOME": str(self.home), "PATH": os.environ["PATH"]})


@pytest.fixture
def rig(tmp_path, script) -> Rig:
    return Rig(tmp_path, script)


def held(settings) -> set:
    """Every deny, grant and hook command in a settings file."""
    found = set()

    def walk(at, node):
        if isinstance(node, dict):
            for key, value in node.items():
                walk(at + "." + key, value)
        elif isinstance(node, list):
            for value in node:
                walk(at, value)
        elif at.startswith((".permissions.", ".sandbox.")) or at.endswith(".command"):
            found.add((at, str(node)))

    walk("", settings)
    return found


def survives(rig, live, bad):
    """The three runs of point 2 above. Returns what the first said."""
    good, _ = rig.merge(live, REPAIRED)
    first, said = rig.merge(live, bad)
    second, _ = rig.merge(first, bad)
    for output in (first, second):
        assert not held(live) - held(output), said
    third, _ = rig.merge(second, REPAIRED)
    assert third == good, said
    assert third["model"] == "kept" and third["env"]["MINE"] == "1" and "Notification" in third["hooks"]
    return first, said


@pytest.mark.parametrize("path,value", WRONG)
def test_a_wrong_shape_stops_nothing_and_leaves_nothing_behind(rig, path, value):
    bad = with_value(path, value)
    first, said = survives(rig, LIVE, bad)
    assert "jq: error" not in said, said
    if "applying the base block" in said and path != DECLARED:
        # The check after the apply fails for it too, even where the live file lacks nothing.
        good, _ = rig.merge(LIVE, REPAIRED)
        done = rig.check(good, bad)
        assert done.returncode == 1 and "NOT MERGED" in done.stderr, done.stderr
        assert name_of(path) in done.stderr, done.stderr


@pytest.mark.parametrize("path,value", [(p, v) for p, v, _ in CASES])
def test_a_shape_that_nobody_listed_takes_the_same_way_out(rig, tmp_path, path, value):
    """With the table of types emptied, the merge itself fails, and that is enough."""
    text, count = re.subn(r"(<<'SHAPES'\n).*?(\nSHAPES\n)", r"\1[]\2", rig.script.read_text(), flags=re.S)
    assert count == 1
    rig.script.write_text(text)
    bad = with_value(path, value)
    _, said = survives(rig, LIVE, bad)
    assert "can be merged only without " + name_of(path).split(".")[0] in said, said
    assert "jq: error" not in said and "zz" not in said, said


@pytest.mark.parametrize("path,value,named", CASES)
def test_each_reported_case_is_named(rig, path, value, named):
    bad = with_value(path, value)
    _, said = rig.merge(LIVE, bad)
    assert "holds the wrong type at " + named in said, said
    done = rig.check(LIVE, bad)
    assert done.returncode == 1 and named in done.stderr, done.stderr
    assert "Bash(ls)" not in done.stderr + said, "a declared value can be private"


def test_an_ensured_rule_still_joins_a_live_allow_that_is_no_list(rig):
    merged, said = rig.merge({"permissions": {"allow": "x"}}, {"ensureAllow": ["Bash(ensured *)"]})
    assert merged["permissions"]["allow"] == ["Bash(ensured *)"], said
    assert "applying the base block" not in said, said


# Words that follow a dot in the script and name no key of a fragment.
NOT_KEYS = {"claudeHooks", "sourceDir", "miseActive", "mise_shims_dir", "sandboxGrants", "chezmoi", "os", "tool", "reason",
            "inSession", "value", "kind", "key", "local", "claude", "json", "sh", "dotlocal", "toml", "r", "s", "_"}


def keys_read(script_text: str) -> set:
    """Each name the script's code reads: `.name`, and `has("name")`."""
    code = "\n".join(line for line in script_text.splitlines() if not line.lstrip().startswith("#"))
    code = re.sub(r"base=\$\(cat <<EOF\n.*?\nEOF\n", "", code, flags=re.S)
    code = re.sub(r"printf '[^\n]*>&2", "", code)
    return set(re.findall(r"\.([A-Za-z_]\w*)", code)) | set(re.findall(r'has\("(\w+)"\)', code))


def test_the_script_reads_no_key_that_the_table_lacks():
    listed = {part for path in KEYS for part in path if isinstance(part, str)}
    assert not keys_read(TEMPLATE.read_text()) - listed - NOT_KEYS


if __name__ == "__main__":
    sys.exit(pytest.main([__file__, "-q", "-p", "no:cacheprovider", *sys.argv[1:]]))
