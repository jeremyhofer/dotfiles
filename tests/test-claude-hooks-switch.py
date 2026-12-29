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
import tomllib
from pathlib import Path

import pytest

from source_copy import chezmoi_source  # noqa: E402  (a placeholder-free copy for chezmoi's --source)
from source_dir import source_path  # noqa: E402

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
                              stdin=(ROOT / source_path("dot_claude") / "modify_settings.json.tmpl").read_text()))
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


def base_hooks(home, mise):
    """The hooks a machine with the switch on has from the base alone, written out here."""
    tool = f"{home}/.local/bin/"
    expected = {
        "PreToolUse": [
            {"matcher": "Bash", "hooks": [hook(tool + "claude-worktree-hook bash")]},
            {"matcher": "SendMessage", "hooks": [hook(tool + "claude-message-stamp-hook")]}],
        "SubagentStart": [{"hooks": [hook(tool + "claude-worktree-hook subagent-start")]}]}
    if mise:
        shims = f"{home}/.local/share/mise/shims"
        expected["SessionStart"] = [{"hooks": [hook(f"{tool}claude-mise-path-hook --shims {shims}")]}]
    return expected


@renders
@pytest.mark.parametrize("mise", ["true", "false"])
@pytest.mark.parametrize("live", ["", LIVE], ids=["fresh", "applied"])
def test_unset_and_true_print_the_same_bytes_and_wire_the_hooks(tmp_path, mise, live):
    unset = merge(tmp_path, {"miseActive": mise}, live)
    assert merge(tmp_path, {"miseActive": mise, "claudeHooks": "true"}, live) == unset
    kept = {"Stop": [{"hooks": [hook("/x/claude-worktree-hook-report.sh")]}]} if live else {}
    assert json.loads(unset)["hooks"] == base_hooks(tmp_path / "home", mise == "true") | kept


@renders
@pytest.mark.parametrize("data, line", [({}, "claudeHooks = true"),
                                        ({"claudeHooks": "true"}, "claudeHooks = true"),
                                        ({"claudeHooks": "false"}, "claudeHooks = false")])
def test_the_config_carries_the_switch(tmp_path, data, line):
    base = {"domain": '"personal"', "overlayRepo": '""', "dpi": '"120"'}
    out = chezmoi(tmp_path, base | data, "execute-template", "--init", "--no-tty",
                  stdin=(ROOT / source_path(".chezmoi.toml.tmpl")).read_text())
    assert f"    {line}" in out.splitlines()


@renders
@pytest.mark.parametrize("value", ['""', '"no"', '"false"', "0"])
def test_an_odd_switch_value_leaves_the_config_valid_and_keeps_its_meaning(tmp_path, value):
    base = {"domain": '"personal"', "overlayRepo": '""', "dpi": '"120"'}
    out = chezmoi(tmp_path, base | {"claudeHooks": value}, "execute-template", "--init", "--no-tty",
                  stdin=(ROOT / source_path(".chezmoi.toml.tmpl")).read_text())
    assert tomllib.loads(out)["data"]["claudeHooks"] == tomllib.loads(f"v = {value}")["v"]


def start_file(tmp, data):
    return chezmoi(tmp, data, "execute-template", '{{ template "claude-start-file.md" . }}')


@renders
def test_the_start_file_names_the_routes_only_where_the_switch_is_off(tmp_path):
    unset = start_file(tmp_path, {})
    assert start_file(tmp_path, {"claudeHooks": "true"}) == unset
    assert "claudeHooks" not in unset
    off = start_file(tmp_path, {"claudeHooks": "false"})
    assert "claudeHooks = false" in off and "working-in-worktrees" in off
    assert "removal is Jeremy's to run" in off and "`--no-remove`" in off
    assert "mise exec" not in off
    mise = start_file(tmp_path, {"claudeHooks": "false", "miseActive": "true"})
    assert "mise exec" in mise and "MISE_*_DIR" in mise


def doctor(tmp, data, managed=None, wired=None, dropins=()):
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
    if managed is not False:        # False: no managed-settings.json at all
        policy.write_text(json.dumps(managed or {}))
    for number, dropin in enumerate(dropins):       # a str is the file's text as it stands
        (tmp / "managed-settings.d").mkdir(exist_ok=True)
        (tmp / "managed-settings.d" / f"{number}0-policy.json").write_text(
            dropin if isinstance(dropin, str) else json.dumps(dropin))
    env = dict(os.environ, HOME=str(home), PATH=f"{bin_dir}{os.pathsep}{os.environ['PATH']}",
               ASSESS_MANAGED_SETTINGS=str(policy), ASSESS_TOOLS="git")
    done = subprocess.run([sys.executable, str(ROOT / "setup" / "overlay-doctor"), "--machine"],
                          env=env, capture_output=True, text=True)
    assert done.returncode == 0, done.stderr
    return done.stdout


def made(*paths):
    """An empty regular file at each path."""
    for path in paths:
        path.parent.mkdir(parents=True, exist_ok=True)
        path.touch()


def wired_in(tmp):
    """Settings hooks whose programs are there, one of them with a value in an argument."""
    guard, notify = tmp / "h" / "bin" / "claude-worktree-hook", tmp / "h" / "private" / "notify-attention.sh"
    made(guard, notify)
    return {"PreToolUse": [{"matcher": "Bash", "hooks": [hook(f"{guard} bash")]}],
            "Notification": [{"hooks": [hook(f"bash {notify} --token SECRETVALUE")]}]}


def test_the_doctor_prints_the_route_for_each_hook_where_the_switch_is_off(tmp_path):
    out = doctor(tmp_path, {"claudeHooks": False})
    assert "claudeHooks = false" in out
    for name in (*BASE_HOOKS, "claude-writing-hook", "claude-scratch-hook", "claude-worklog-hook",
                 "claude-dispatch-hook", "alert-digest"):
        assert f"route       `{name}" in out, name
    assert "still wired" not in out


def test_the_doctor_names_each_hook_still_wired_where_the_switch_is_off(tmp_path):
    out = doctor(tmp_path, {"claudeHooks": False}, wired=wired_in(tmp_path))
    assert "still wired: PreToolUse runs claude-worktree-hook" in out
    assert "still wired: Notification runs notify-attention.sh" in out
    assert "SECRETVALUE" not in out and "/h/private" not in out


def test_the_doctor_names_the_switch_where_only_managed_hooks_run(tmp_path):
    out = doctor(tmp_path, {}, managed={"allowManagedHooksOnly": True}, wired=wired_in(tmp_path))
    assert "allow only managed hooks" in out and "claudeHooks = false" in out
    assert "route       `" not in out and "still wired" not in out


@pytest.mark.parametrize("managed", [{}, {"allowManagedHooksOnly": False}])
def test_the_doctor_says_nothing_of_the_switch_elsewhere(tmp_path, managed):
    assert "claudeHooks" not in doctor(tmp_path, {}, managed=managed, wired=wired_in(tmp_path))


ONLY = "allow only managed hooks"


@pytest.mark.parametrize("managed, dropins", [
    ({"allowManagedHooksOnly": "true"}, ()),
    ({}, [{"allowManagedHooksOnly": True}]),
    ({"allowManagedHooksOnly": False}, [{"allowManagedHooksOnly": "true"}, {"other": 1}]),
], ids=["quoted", "drop-in", "drop-in-overrides"])
def test_the_doctor_reads_every_managed_file_and_a_quoted_true(tmp_path, managed, dropins):
    assert ONLY in doctor(tmp_path, {}, managed=managed, dropins=dropins)


def test_a_later_managed_file_can_turn_the_restriction_off(tmp_path):
    out = doctor(tmp_path, {}, managed={"allowManagedHooksOnly": True},
                 dropins=[{"allowManagedHooksOnly": "false"}])
    assert ONLY not in out


UNTOLD = "a hook whose command isn't shown"


@pytest.mark.parametrize("command, name", [
    # "@" is a folder of the fixture that holds the files; a value stands as SECRETPART.
    ("env MY-TOKEN=ab/SECRETPART @/y.sh", "y.sh"),
    ("${T}=ab/SECRETPART @/y.sh", "y.sh"),
    ("TOKEN= SECRETPART @/y.sh", "y.sh"),
    ('bash "@/y.sh SECRETPART"', UNTOLD),
    ("@/y.sh 2>/dev/null", "y.sh"),
    ("@/y.sh; exit 0", "y.sh"),
    ("[ -x @/y.sh ] && @/y.sh", "y.sh"),
    ("python3 -u @/y.py", "y.py"),
    ("@/python3 @/y.py", "y.py"),
    ('TOKEN="abc SECRETPART" @/y.sh', "y.sh"),
    ('"@/my dir/my hook.sh" --flag', "my hook.sh"),
    ("~/bin/y.sh", "y.sh"),
    ('"$HOME/bin/y.sh" || true', "y.sh"),
    ("${HOME}/bin/y.sh", "y.sh"),
    ("cd @ && ./y.sh", UNTOLD),
    ("@", UNTOLD),
    ("@/missing/SECRETPART", UNTOLD),
    ("MY-TOKEN=SECRETPART y.sh", UNTOLD),
    ("@/python3 -c 'print(\"SECRETPART\")'", UNTOLD),
    ('TOKEN="abc SECRETPART @/y.sh', UNTOLD),
])
def test_the_doctor_prints_only_the_name_of_a_file_that_is_there(tmp_path, command, name):
    x = tmp_path / "x"
    made(x / "y.sh", x / "y.py", x / "python3", x / "my dir" / "my hook.sh", tmp_path / "home" / "bin" / "y.sh")
    out = doctor(tmp_path, {"claudeHooks": False},
                 wired={"Stop": [{"hooks": [hook(command.replace("@", str(x)))]}]})
    assert f"still wired: Stop runs {name}\n" in out
    assert "SECRETPART" not in out


def test_the_doctor_counts_the_hooks_it_does_not_show(tmp_path):
    wired = {"Stop": [{"hooks": [hook("one SECRETPART"), hook("two")]}, {"hooks": [hook("two")]}],
             "Notification": [{"hooks": [hook("three")]}]}
    out = doctor(tmp_path, {"claudeHooks": False}, wired=wired)
    assert "still wired: Stop runs 3 hooks whose command isn't shown\n" in out
    assert f"still wired: Notification runs {UNTOLD}\n" in out


def test_the_doctor_does_not_call_drop_ins_alone_no_managed_settings(tmp_path):
    out = doctor(tmp_path, {}, managed=False, dropins=[{"allowManagedHooksOnly": True}])
    assert "managed settings      none" not in out
    assert "managed settings      in managed-settings.d only" in out and ONLY in out


@pytest.mark.parametrize("managed", [False, {}], ids=["alone", "beside-the-main-file"])
def test_the_doctor_names_a_drop_in_it_cannot_read(tmp_path, managed):
    out = doctor(tmp_path, {}, managed=managed, dropins=['{"token": "SECRETPART",'])
    assert "managed-settings.d/00-policy.json is not a JSON object" in out
    assert "SECRETPART" not in out


@pytest.mark.parametrize("value, off", [("false", False), ("", True), (0, True), ("no", False)])
def test_the_doctor_reads_an_odd_value_as_the_merge_does_and_reports_it(tmp_path, value, off):
    out = doctor(tmp_path, {"claudeHooks": value})
    assert "claudeHooks is neither true nor false" in out and "claudeHooks = false" in out
    assert ("route       `" in out) is off


if __name__ == "__main__":
    sys.exit(pytest.main([__file__, "-q", "-p", "no:cacheprovider", *sys.argv[1:]]))
