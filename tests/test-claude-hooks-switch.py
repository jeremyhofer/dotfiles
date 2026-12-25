#!/usr/bin/env -S uv run --script
# /// script
# requires-python = ">=3.15"
# dependencies = ["pytest==8.4.2"]
# ///
"""Tests for the claudeHooks switch: a machine whose managed settings allow only managed hooks sets it
false, and the base then wires no Claude Code hook and says what stands in for each one.

Run: python3 tests/apply-suites.py run suite-claude-hooks-switch

What is held:

* The generated chezmoi config writes claudeHooks = true unless the machine set false.
* With it false, the settings merge wires no base hook and takes out each one an earlier apply left,
  whether the domain's fragment works, fails or is absent. Another hook stays, even in the same entry.
* With it unset or true, the merge wires the base's hooks, and the two renders print the same bytes.
* The start file names the routes only where the switch is false.
* overlay-doctor prints the routes and each hook still wired where the switch is false, and names the
  switch where the managed settings allow only managed hooks and it is not false.

Skips the cases that render where chezmoi or jq is not installed.
"""
import json
import os
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

from source_copy import chezmoi_source  # noqa: E402  (a placeholder-free copy for chezmoi's --source)

ROOT = Path(__file__).resolve().parent.parent
CHEZMOI = shutil.which("chezmoi")
BASE_HOOKS = ("claude-mise-path-hook", "claude-worktree-hook", "claude-message-stamp-hook")
renders = pytest.mark.skipif(CHEZMOI is None or shutil.which("jq") is None,
                             reason="chezmoi or jq not installed")


def chezmoi(tmp, data, *args, stdin=None):
    """Run chezmoi against this source with a scratch config and state, holding `data` as TOML."""
    config = tmp / "chezmoi.toml"
    config.write_text("\n".join(["[data]", *(f"    {k} = {v}" for k, v in data.items()), ""]))
    command = [CHEZMOI, "--config", str(config), "--source", str(chezmoi_source(ROOT, __file__)),
               "--persistent-state", str(tmp / "state.db"), "--destination", str(tmp / "home"), *args]
    done = subprocess.run(command, input=stdin, capture_output=True, text=True)
    assert done.returncode == 0, done.stderr
    return done.stdout


def merge(tmp, data, live, fragment=None):
    """The merge script rendered with `data`, run on `live`: its standard output."""
    script = tmp / "modify_settings.sh"
    script.write_text(chezmoi(tmp, data, "execute-template",
                              stdin=(ROOT / "dot_claude" / "modify_settings.json.tmpl").read_text()))
    home = tmp / "home"
    home.mkdir(exist_ok=True)
    env = dict(os.environ, HOME=str(home), CLAUDE_CONTEXT_CAP_FILE=str(tmp / "no-cap"),
               CLAUDE_SETTINGS_FRAGMENT=str(fragment or tmp / "no-fragment"))
    done = subprocess.run(["bash", str(script)], input=live, env=env, capture_output=True, text=True)
    assert done.returncode == 0, done.stderr
    return done.stdout


def commands(out):
    return [(event, hook["command"]) for event, entries in json.loads(out).get("hooks", {}).items()
            for entry in entries for hook in entry["hooks"]]


def hook(command):
    return {"type": "command", "command": command}


# What an apply with the switch on left behind, beside hooks that are not the base's.
LIVE = json.dumps({"keep": 1, "hooks": {
    "SessionStart": [{"hooks": [hook("/h/.local/bin/claude-mise-path-hook --shims /h/shims")]}],
    "PreToolUse": [
        {"matcher": "Bash", "hooks": [hook("/h/.local/bin/claude-worktree-hook bash"),
                                      hook("/x/shares-the-entry.sh")]},
        {"matcher": "SendMessage", "hooks": [hook("/h/.local/bin/claude-message-stamp-hook")]},
        {"matcher": "EnterWorktree", "hooks": [hook("/h/.local/bin/claude-worktree-hook enter-worktree")]}],
    "SubagentStart": [{"hooks": [hook("/h/.local/bin/claude-worktree-hook subagent-start")]}],
    "Stop": [{"hooks": [hook("/x/claude-worktree-hook-report.sh")]}]}})
OTHERS = [("PreToolUse", "/x/shares-the-entry.sh"), ("Stop", "/x/claude-worktree-hook-report.sh")]


def fragment(tmp, kind):
    if kind == "absent":
        return None
    path = tmp / "settings-declared"
    if kind == "failing":
        path.write_text("#!/bin/sh\nexit 1\n")
    else:
        declared = {"declared": {"hooks": {"Notification": [{"hooks": [hook("/x/domain.sh")]}]}}}
        path.write_text(f"#!/bin/sh\ncat <<'JSON'\n{json.dumps(declared)}\nJSON\n")
    return path


@renders
@pytest.mark.parametrize("mise", ["true", "false"])
@pytest.mark.parametrize("kind", ["absent", "failing", "working"])
def test_off_takes_out_the_base_hooks_and_keeps_every_other(tmp_path, mise, kind):
    data = {"claudeHooks": "false", "miseActive": mise}
    out = merge(tmp_path, data, LIVE, fragment(tmp_path, kind))
    domain = [("Notification", "/x/domain.sh")] if kind == "working" else []
    assert sorted(commands(out)) == sorted(OTHERS + domain)
    assert json.loads(out)["keep"] == 1
    assert merge(tmp_path, data, out, fragment(tmp_path, kind)) == out, "a second apply changes nothing"


@renders
@pytest.mark.parametrize("kind", ["absent", "failing", "working"])
def test_off_wires_nothing_on_a_fresh_machine(tmp_path, kind):
    out = merge(tmp_path, {"claudeHooks": "false", "miseActive": "true"}, "", fragment(tmp_path, kind))
    assert not [c for _, c in commands(out) if any(name in c for name in BASE_HOOKS)]


@renders
@pytest.mark.parametrize("mise", ["true", "false"])
@pytest.mark.parametrize("live", ["", LIVE], ids=["fresh", "applied"])
def test_unset_and_true_print_the_same_bytes_and_wire_the_hooks(tmp_path, mise, live):
    unset = merge(tmp_path, {"miseActive": mise}, live)
    assert merge(tmp_path, {"miseActive": mise, "claudeHooks": "true"}, live) == unset
    wired = " ".join(c for _, c in commands(unset))
    for name in ("claude-worktree-hook bash", "claude-worktree-hook subagent-start",
                 "claude-message-stamp-hook"):
        assert name in wired
    assert ("claude-mise-path-hook" in wired) is (mise == "true")


@renders
@pytest.mark.parametrize("data, line", [({}, "claudeHooks = true"),
                                        ({"claudeHooks": "true"}, "claudeHooks = true"),
                                        ({"claudeHooks": "false"}, "claudeHooks = false")])
def test_the_config_carries_the_switch(tmp_path, data, line):
    base = {"domain": '"personal"', "overlayRepo": '""', "dpi": '"120"'}
    out = chezmoi(tmp_path, base | data, "execute-template", "--init", "--no-tty",
                  stdin=(ROOT / ".chezmoi.toml.tmpl").read_text())
    assert f"    {line}" in out.splitlines()


def start_file(tmp, data):
    return chezmoi(tmp, data, "execute-template", '{{ template "claude-start-file.md" . }}')


@renders
def test_the_start_file_names_the_routes_only_where_the_switch_is_off(tmp_path):
    unset = start_file(tmp_path, {})
    assert start_file(tmp_path, {"claudeHooks": "true"}) == unset
    assert "claudeHooks" not in unset
    off = start_file(tmp_path, {"claudeHooks": "false"})
    assert "claudeHooks = false" in off and "working-in-worktrees" in off
    assert "removal is Jeremy's to run" in off
    assert "mise exec" not in off
    mise = start_file(tmp_path, {"claudeHooks": "false", "miseActive": "true"})
    assert "mise exec" in mise and "MISE_*_DIR" in mise


def doctor(tmp, data, managed=None, wired=None):
    """`overlay-doctor --machine` with a stand-in chezmoi reporting `data`, a scratch home holding
    `wired` as its settings hooks, and `managed` as the managed settings."""
    bin_dir, home = tmp / "bin", tmp / "home"
    bin_dir.mkdir(exist_ok=True)
    (home / ".claude").mkdir(parents=True, exist_ok=True)
    stand_in = bin_dir / "chezmoi"
    stand_in.write_text(f"#!/bin/sh\n[ \"$1\" = data ] && {{ cat <<'JSON'\n{json.dumps(data)}\nJSON\n"
                        "exit 0; }\nexit 1\n")
    stand_in.chmod(0o755)
    if wired is not None:
        (home / ".claude" / "settings.json").write_text(json.dumps({"hooks": wired}))
    policy = tmp / "managed-settings.json"
    policy.write_text(json.dumps(managed or {}))
    env = dict(os.environ, HOME=str(home), PATH=f"{bin_dir}{os.pathsep}{os.environ['PATH']}",
               ASSESS_MANAGED_SETTINGS=str(policy), ASSESS_TOOLS="git")
    done = subprocess.run([sys.executable, str(ROOT / "setup" / "overlay-doctor"), "--machine"],
                          env=env, capture_output=True, text=True)
    assert done.returncode == 0, done.stderr
    return done.stdout


WIRED = {"PreToolUse": [{"matcher": "Bash", "hooks": [hook("/h/.local/bin/claude-worktree-hook bash")]}],
         "Notification": [{"hooks": [hook("bash /h/private/notify-attention.sh --token SECRETVALUE")]}]}


def test_the_doctor_prints_the_route_for_each_hook_where_the_switch_is_off(tmp_path):
    out = doctor(tmp_path, {"claudeHooks": False})
    assert "claudeHooks = false" in out
    for name in (*BASE_HOOKS, "claude-writing-hook", "claude-scratch-hook", "claude-worklog-hook",
                 "claude-dispatch-hook", "alert-digest"):
        assert f"route       `{name}" in out, name
    assert "still wired" not in out


def test_the_doctor_names_each_hook_still_wired_where_the_switch_is_off(tmp_path):
    out = doctor(tmp_path, {"claudeHooks": False}, wired=WIRED)
    assert "still wired: PreToolUse runs claude-worktree-hook" in out
    assert "still wired: Notification runs notify-attention.sh" in out
    assert "SECRETVALUE" not in out and "/h/" not in out


def test_the_doctor_names_the_switch_where_only_managed_hooks_run(tmp_path):
    out = doctor(tmp_path, {}, managed={"allowManagedHooksOnly": True}, wired=WIRED)
    assert "allow only managed hooks" in out and "claudeHooks = false" in out
    assert "route       `" not in out and "still wired" not in out


@pytest.mark.parametrize("managed", [{}, {"allowManagedHooksOnly": False}])
def test_the_doctor_says_nothing_of_the_switch_elsewhere(tmp_path, managed):
    assert "claudeHooks" not in doctor(tmp_path, {}, managed=managed, wired=WIRED)


if __name__ == "__main__":
    sys.exit(pytest.main([__file__, "-q", "-p", "no:cacheprovider", *sys.argv[1:]]))
