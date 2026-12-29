#!/usr/bin/env -S uv run --script
# /// script
# requires-python = ">=3.15"
# dependencies = ["pytest==8.4.2"]
# ///
"""Every program that the base starts by a path under the home folder, outside every sandbox, is covered
by a permissions.deny rule, so no session's file tools can change it. So is every folder under the home
folder on the PATH that a unit or a LaunchAgent sets, since a program found there runs the same way.

The programs are read from the rendered sources, never from a list: the Exec lines of the systemd user
units (Linux), the program arguments of the LaunchAgents (macOS), and the hook and status line commands
of the composed user settings (both). Every path under the home folder in such a command counts, so
`python3 ~/.local/libexec/x.py` names the script. The PATH is read from `Environment=PATH=` in a unit
and from `EnvironmentVariables` in a LaunchAgent. A kind that yields no command, or no PATH with a home
folder, fails the suite, since the reading is then broken. Not read: the PATH of a hook, or of a unit
that sets none.

Each case renders with chezmoi from a copy of this source. The cases skip where chezmoi or jq is not
installed.
"""
import json
import os
import plistlib
import re
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent))
from source_copy import chezmoi_source  # noqa: E402  (a placeholder-free copy for chezmoi's --source)
from source_dir import source_path  # noqa: E402

REPO = Path(__file__).resolve().parent.parent
MERGE = REPO / source_path("dot_claude") / "modify_settings.json.tmpl"
UNITS = REPO / source_path("dot_config") / "systemd" / "user"
AGENTS = REPO / source_path("private_Library") / "LaunchAgents"
# A path under the home folder that a command or a PATH names and that no rule covers on purpose:
# path -> the reason.
UNCOVERED = {}
pytestmark = pytest.mark.skipif(shutil.which("chezmoi") is None or shutil.which("jq") is None,
                                reason="chezmoi or jq not installed")


def render(tmp: Path, template: Path, os_name: str, mise: bool) -> str:
    (tmp / "chezmoi.toml").touch()
    data = {"chezmoi": {"os": os_name, "osRelease": {"id": "", "idLike": ""}, "homeDir": str(tmp / "home")},
            "miseActive": mise}
    done = subprocess.run(["chezmoi", "--config", str(tmp / "chezmoi.toml"), "--persistent-state",
                           str(tmp / "state.boltdb"), "--source", str(chezmoi_source(REPO, __file__)), "--destination",
                           str(tmp / "home"), "--override-data", json.dumps(data), "execute-template"],
                          input=template.read_text(), capture_output=True, text=True, timeout=60)
    assert done.returncode == 0, done.stderr
    return done.stdout


def settings(tmp: Path, os_name: str, mise: bool) -> dict:
    """The settings the merge writes from an empty file, with no domain fragment."""
    script = tmp / "merge.sh"
    script.write_text(render(tmp, MERGE, os_name, mise))
    env = {**os.environ, "HOME": str(tmp / "home"), "CLAUDE_SETTINGS_FRAGMENT": str(tmp / "no-fragment"),
           "CLAUDE_CONTEXT_CAP_FILE": str(tmp / "no-cap")}
    done = subprocess.run(["bash", str(script)], input="", capture_output=True, text=True, env=env, timeout=60)
    assert done.returncode == 0, done.stderr
    return json.loads(done.stdout)


def units(tmp: Path, mise: bool) -> list:
    """(name, text) of each systemd user unit and drop-in, rendered for Linux."""
    return [(unit.name, render(tmp, unit, "linux", mise).replace("\\\n", " ")) for unit in sorted(UNITS.rglob("*"))
            if unit.is_file() and not unit.name.startswith("symlink_")]


def agents(tmp: Path, mise: bool) -> list:
    """(name, property list) of each LaunchAgent, rendered for macOS."""
    return [(agent.name, plistlib.loads(render(tmp, agent, "darwin", mise).encode()))
            for agent in sorted(AGENTS.iterdir())]


def unit_commands(rendered: list) -> list:
    return [(name, m) for name, text in rendered for m in re.findall(r"(?m)^\s*Exec\w*\s*=\s*(.*)$", text)]


def agent_commands(rendered: list) -> list:
    found = []
    for name, plist in rendered:
        words = plist.get("ProgramArguments", []) + ([plist["Program"]] if "Program" in plist else [])
        assert words, "%s names no program" % name
        found.append((name, " ".join(words)))
    return found


def unit_path_folders(rendered: list) -> list:
    return [(name, folder) for name, text in rendered
            for line in re.findall(r"(?m)^\s*Environment\s*=\s*(.*)$", text)
            for value in re.findall(r"""(?:^|[\s"'])PATH=([^\s"']*)""", line)
            for folder in value.split(":")]


def agent_path_folders(rendered: list) -> list:
    return [(name, folder) for name, plist in rendered
            for folder in plist.get("EnvironmentVariables", {}).get("PATH", "").split(":")]


def home_paths(command: str, home: Path) -> list:
    """Each path under the home folder that COMMAND names, relative to it."""
    start = "|".join([re.escape(str(home)), r"%h", r"\$\{HOME\}", r"\$HOME", "~"])
    return re.findall(r"(?:%s)/([^\s\"';:|&<>()]+)" % start, command)


def covered(path: str, deny: list) -> bool:
    for rule in deny:
        row = rule.removeprefix("Edit(~/").removesuffix(")")
        if row == rule:
            continue
        if row == path or (row.endswith("/**") and path.startswith(row[:-2])):
            return True
    return False


@pytest.mark.parametrize("mise", [False, True])
def test_a_rule_covers_what_the_base_starts_and_searches_under_the_home_folder(tmp_path, mise):
    home = tmp_path / "home"
    rendered_units, rendered_agents = units(tmp_path, mise), agents(tmp_path, mise)
    composed = {os_name: settings(tmp_path, os_name, mise) for os_name in ("linux", "darwin")}
    kinds = {
        "systemd unit": [("linux", n, c) for n, c in unit_commands(rendered_units)],
        "LaunchAgent": [("darwin", n, c) for n, c in agent_commands(rendered_agents)],
        "hook": [(os_name, event, hook["command"]) for os_name, s in composed.items()
                 for event, entries in s.get("hooks", {}).items() for entry in entries for hook in entry["hooks"]],
        "status line": [(os_name, "statusLine", s["statusLine"]["command"]) for os_name, s in composed.items()
                        if s.get("statusLine", {}).get("command")],
    }
    empty = [kind for kind, commands in kinds.items() if not any(home_paths(c, home) for _, _, c in commands)]
    assert empty == [], "no command with a home path was read for: %s" % empty
    # A PATH folder is written with a closing slash: a rule must cover what the folder holds.
    folders = {
        "systemd unit PATH": [("linux", n, f) for n, f in unit_path_folders(rendered_units)],
        "LaunchAgent PATH": [("darwin", n, f) for n, f in agent_path_folders(rendered_agents)],
    }
    named = [(kind, os_name, name, p) for kind, commands in kinds.items() for os_name, name, command in commands
             for p in home_paths(command, home)]
    for kind, entries in folders.items():
        on_path = [(kind, os_name, name, p.rstrip("/") + "/") for os_name, name, folder in entries
                   for p in home_paths(folder, home)]
        assert on_path, "no PATH with a home folder was read for: %s" % kind
        named += on_path
    open_paths = sorted({"~/%s (%s, %s, %s)" % (p.rstrip("/"), kind, name, os_name)
                         for kind, os_name, name, p in named
                         if "~/%s" % p.rstrip("/") not in UNCOVERED
                         and not covered(p, composed[os_name]["permissions"]["deny"])})
    assert not open_paths, "no deny rule covers what the base starts:\n" + "\n".join(open_paths)


if __name__ == "__main__":
    sys.exit(pytest.main([__file__, "-q", *sys.argv[1:]]))
