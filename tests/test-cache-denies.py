#!/usr/bin/env -S uv run --script
# /// script
# requires-python = ">=3.15"
# dependencies = ["pytest==8.4.2"]
# ///
"""Four of the folders under ~/.cache whose content a program later runs or installs outside every sandbox, which
the base denies every session's writes to: the permissions.deny rules in the composed user settings
(home/dot_claude/modify_settings.json.tmpl), and the apply step that makes the folders
(run_after_create-sandbox-deny-dirs.sh.tmpl). pre-commit writes its folder itself, so ~/.zshenv gives a
sandboxed command another one (dot_zshenv.tmpl).

It also covers the rule on ~/.local/state/dotfiles, the apply ledger's folder: the ledger names the commit
that the nightly run of the suites takes outside every sandbox.

It also covers the rows that deny every session's file tools (Edit, Write) files that a shell, a hook,
Claude Code or a login reads or runs outside every sandbox.

Each case renders a template with chezmoi from a copy of this source and runs the result under a
scratch HOME. The cases skip where chezmoi is not installed.
"""
import json
import os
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
ZSHENV = REPO / source_path("dot_zshenv.tmpl")
DIRS = REPO / source_path("run_after_create-sandbox-deny-dirs.sh.tmpl")
YAY, PYENV, HOOKS, CHEZMOI = ".cache/yay", ".cache/mise/python/pyenv", ".cache/pre-commit", ".cache/chezmoi"
LEDGER = ".local/state/dotfiles"
# What a shell, a hook, git, ssh, Claude Code, mise, chezmoi, a unit or a login reads or runs at its start,
# under the home folder, and the two lists that `brew bundle` runs as Ruby code.
START_ROWS = (
    ".zshenv", ".zshrc",
    ".dotlocal/zshenv", ".dotlocal/zshrc", ".dotlocal/claude/**", ".dotlocal/hooks/**",
    ".claude/shell-snapshots/**", ".claude/session-env/**", ".claude/rm-guard/**", ".claude/hooks/**",
    ".claude/statusline-command.sh", ".claude/plugins/**",
    ".config/chezmoi/**",
    ".local/bin/**", ".local/share/mise/**", ".config/mise/**",
    ".oh-my-zsh/**", ".local/state/oh-my-zsh/**",
    ".config/systemd/user/**", "Library/LaunchAgents/**",
    ".local/libexec/**", ".local/share/claude/versions/**", ".local/share/git-secret-scan/**",
    ".local/share/uv-tools/**", ".local/share/pipx/**", ".claude.json", ".claude/.config.json",
    ".gitconfig", ".dotlocal/gitconfig", ".zprofile", ".dotlocal/zprofile", ".ssh/config",
    ".dotlocal/ssh/config", ".config/autostart/**", ".config/environment.d/**", ".config/sway/**",
    ".config/i3/**", ".local/share/fnm/**", "Library/Application Support/fnm/**", ".fnm/**",
    ".config/git/**", ".homebrew/**", ".dotlocal/Brewfile.role",
)
pytestmark = pytest.mark.skipif(shutil.which("chezmoi") is None, reason="chezmoi not installed")


def render(tmp: Path, template: Path, os_name: str = "linux", release: dict = None) -> str:
    (tmp / "chezmoi.toml").touch()
    # chezmoi merges the override into what it reads from this machine, so both keys are always set.
    data = {"chezmoi": {"os": os_name, "osRelease": {"id": "", "idLike": "", **(release or {})}}}
    done = subprocess.run(["chezmoi", "--config", str(tmp / "chezmoi.toml"), "--persistent-state",
                           str(tmp / "state.boltdb"), "--source", str(chezmoi_source(REPO, __file__)), "--destination",
                           str(tmp / "home"), "--override-data", json.dumps(data), "execute-template"],
                          input=template.read_text(), capture_output=True, text=True, timeout=60)
    assert done.returncode == 0, done.stderr
    return done.stdout


def composed_deny(tmp_path: Path, fragment, os_name: str = "linux") -> list:
    """permissions.deny of the settings the merge writes from an empty file on OS_NAME, with a domain's
    fragment that declares the deny list FRAGMENT, or with no fragment (None)."""
    script = tmp_path / "merge.sh"
    script.write_text(render(tmp_path, MERGE, os_name))
    frag = tmp_path / "settings-declared"
    if fragment is not None:
        out = json.dumps({"declared": {"permissions": {"deny": fragment}}})
        frag.write_text("#!/bin/sh\ncat <<'JSON'\n%s\nJSON\n" % out)
        frag.chmod(0o755)
    env = {**os.environ, "HOME": str(tmp_path / "home"), "CLAUDE_SETTINGS_FRAGMENT": str(frag),
           "CLAUDE_CONTEXT_CAP_FILE": str(tmp_path / "no-cap")}
    done = subprocess.run(["bash", str(script)], input="", capture_output=True, text=True, env=env, timeout=60)
    assert done.returncode == 0, done.stderr
    return json.loads(done.stdout)["permissions"]["deny"]


@pytest.mark.skipif(shutil.which("jq") is None, reason="jq not installed")
@pytest.mark.parametrize("fragment", [None, ["Edit(~/domain-only/**)"]])
def test_the_composed_settings_deny_each_folder_and_what_it_holds(tmp_path, fragment):
    deny = composed_deny(tmp_path, fragment)
    for folder in (YAY, PYENV, HOOKS, CHEZMOI):
        # `/**` covers what the folder holds; the bare path covers the name itself.
        assert "Edit(~/%s/**)" % folder in deny and "Edit(~/%s)" % folder in deny, deny
    assert set(fragment or []) <= set(deny), deny


@pytest.mark.skipif(shutil.which("jq") is None, reason="jq not installed")
@pytest.mark.parametrize("os_name", ["linux", "darwin"])
@pytest.mark.parametrize("fragment", [None, ["Edit(~/domain-only/**)"]])
def test_the_composed_settings_deny_what_starts_outside_the_sandbox(tmp_path, os_name, fragment):
    deny = composed_deny(tmp_path, fragment, os_name)
    assert [row for row in START_ROWS if "Edit(~/%s)" % row not in deny] == []
    # Sessions read the private halves of the skills there all day, and a rule can refuse a reading command.
    assert "Edit(~/.dotlocal/**)" not in deny and "Edit(~/.dotlocal)" not in deny, deny


@pytest.mark.skipif(shutil.which("jq") is None, reason="jq not installed")
@pytest.mark.parametrize("os_name", ["linux", "darwin"])
@pytest.mark.parametrize("fragment", [None, ["Edit(~/domain-only/**)"]])
def test_the_composed_settings_deny_the_apply_ledgers_folder(tmp_path, os_name, fragment):
    deny = composed_deny(tmp_path, fragment, os_name)
    assert "Edit(~/%s)" % LEDGER in deny and "Edit(~/%s/**)" % LEDGER in deny, deny


@pytest.mark.skipif(shutil.which("zsh") is None, reason="zsh not installed")
@pytest.mark.parametrize("os_name, marker, pid1, moved", [
    ("linux", "1", "bwrap", True),
    ("linux", "", "bwrap", True),          # only the marker's presence counts
    ("linux", None, "bwrap", False),       # another program's bubblewrap
    ("linux", "1", "systemd", False),      # outside the sandbox, whatever the environment says
    ("linux", "1", None, True),            # a sandbox that hides process 1
    ("linux", None, None, False),
    ("linux", None, "systemd", False),     # a terminal
    ("darwin", "1", None, True),
    ("darwin", None, None, False),
])
def test_only_a_sandboxed_shell_gets_a_hook_folder_of_its_own(tmp_path, os_name, marker, pid1, moved):
    """~/.zshenv gives a sandboxed command PRE_COMMIT_HOME, never a terminal: a program outside the
    sandbox must not run hooks from a folder a session can write."""
    comm = tmp_path / "comm"
    if pid1:
        comm.write_text(pid1 + "\n")
    text = render(tmp_path, ZSHENV, os_name)
    assert ("/proc/1/comm" in text) == (os_name == "linux")
    zshenv = tmp_path / "zshenv"
    zshenv.write_text(text.replace("/proc/1/comm", str(comm)))
    env = {"HOME": str(tmp_path / "home"), "PATH": "/usr/bin:/bin"}
    if marker is not None:
        env["SANDBOX_RUNTIME"] = marker
    done = subprocess.run([shutil.which("zsh"), "-f", "-c", 'source "$1"; sh -c \'echo "${PRE_COMMIT_HOME-none}"\'',
                           "_", str(zshenv)], env=env, capture_output=True, text=True, timeout=60)
    assert done.returncode == 0 and not done.stderr, done.stderr
    assert done.stdout.strip() == (str(tmp_path / "home/.cache/pre-commit-sandbox") if moved else "none")


def apply(tmp: Path, os_name: str, release: dict, home: Path) -> subprocess.CompletedProcess:
    script = tmp / "dirs.sh"
    script.write_text(render(tmp, DIRS, os_name, release))
    home.mkdir(exist_ok=True)
    done = subprocess.run(["sh", str(script)], env={**os.environ, "HOME": str(home)}, capture_output=True,
                          text=True, timeout=60)
    assert done.returncode == 0, done.stderr
    return done


@pytest.mark.parametrize("os_name, release, made", [
    ("linux", {"id": "arch"}, {YAY, PYENV, HOOKS, CHEZMOI, LEDGER}),
    ("linux", {"id": "derived", "idLike": "arch"}, {YAY, PYENV, HOOKS, CHEZMOI, LEDGER}),
    ("linux", {"id": "ubuntu", "idLike": "debian"}, {PYENV, HOOKS, CHEZMOI, LEDGER}),
    ("linux", {}, {PYENV, HOOKS, CHEZMOI, LEDGER}),
    ("darwin", {}, set()),
])
def test_the_apply_makes_the_folders_where_they_are_wanted(tmp_path, os_name, release, made):
    home = tmp_path / "home"
    apply(tmp_path, os_name, release, home)
    assert {f for f in (YAY, PYENV, HOOKS, CHEZMOI, LEDGER) if (home / f).is_dir()} == made


def test_the_apply_replaces_an_empty_file_left_where_a_folder_belongs(tmp_path):
    home = tmp_path / "home"
    for folder in (YAY, PYENV, HOOKS, CHEZMOI, LEDGER):
        (home / folder).parent.mkdir(parents=True, exist_ok=True)
        (home / folder).touch(mode=0o400)
    apply(tmp_path, "linux", {"id": "arch"}, home)
    assert all((home / folder).is_dir() for folder in (YAY, PYENV, HOOKS, CHEZMOI, LEDGER))
    assert (home / LEDGER).stat().st_mode & 0o777 == 0o700, "nobody else reads the apply's logs"


def test_the_apply_keeps_a_folder_and_what_it_holds(tmp_path):
    home = tmp_path / "home"
    (home / YAY / "pkg").mkdir(parents=True)
    apply(tmp_path, "linux", {"id": "arch"}, home)
    assert (home / YAY / "pkg").is_dir()


@pytest.mark.parametrize("folder, other", [(YAY, PYENV), (PYENV, YAY)])
def test_the_apply_leaves_a_file_with_content_says_so_and_goes_on(tmp_path, folder, other):
    home = tmp_path / "home"
    (home / folder).parent.mkdir(parents=True)
    (home / folder).write_text("someone's")
    done = apply(tmp_path, "linux", {"id": "arch"}, home)
    assert (home / folder).read_text() == "someone's" and str(home / folder) in done.stderr, done.stderr
    assert (home / other).is_dir(), "the other folder is still made"


@pytest.mark.parametrize("target", ["empty file", "folder", "nothing"])
def test_the_apply_keeps_a_symlink_and_says_so(tmp_path, target):
    home = tmp_path / "home"
    (home / YAY).parent.mkdir(parents=True)
    if target == "empty file":
        (tmp_path / "target").touch()
    elif target == "folder":
        (tmp_path / "target").mkdir()
    (home / YAY).symlink_to(tmp_path / "target")
    done = apply(tmp_path, "linux", {"id": "arch"}, home)
    assert (home / YAY).is_symlink(), "the link was removed"
    assert "%s is a symlink" % (home / YAY) in done.stderr, done.stderr


@pytest.mark.skipif(not hasattr(os, "geteuid") or os.geteuid() == 0, reason="root writes a read-only folder")
def test_the_apply_does_not_call_a_missing_folder_a_file(tmp_path):
    home = tmp_path / "home"
    (home / ".cache").mkdir(parents=True)
    (home / ".cache").chmod(0o500)
    try:
        done = apply(tmp_path, "linux", {"id": "arch"}, home)
    finally:
        (home / ".cache").chmod(0o700)
    assert "could not make %s" % (home / YAY) in done.stderr, done.stderr
    assert "is not a folder" not in done.stderr, done.stderr


if __name__ == "__main__":
    sys.exit(pytest.main([__file__, "-q", *sys.argv[1:]]))
