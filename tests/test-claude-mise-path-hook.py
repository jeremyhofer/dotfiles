#!/usr/bin/env -S uv run --script
# /// script
# requires-python = ">=3.15"
# dependencies = ["pytest==8.4.2"]
# ///
"""Tests for claude-mise-path-hook, the SessionStart hook that puts mise's shim directory first on
the PATH of every Bash command a Claude Code session runs (through the file Claude Code names in
CLAUDE_ENV_FILE and sources before each command).

Run: python3 tests/apply-suites.py run suite-claude-mise-path-hook
 or: uv run --script tests/test-claude-mise-path-hook.py [-k <pattern>]

What is held:

* Given --shims naming a directory and CLAUDE_ENV_FILE naming a file, the hook appends one line to
  that file; a shell that sources it, starting from a PATH whose head is a mise install's bin (the
  shape a seat's shell has), resolves `node` to the shim, not the install. Held for sh and for zsh,
  the shell Claude Code runs the Bash tool in here.
* The line is added once: SessionStart fires again on resume, clear and compact, with the same file.
* A line another hook wrote to the file is kept.
* The hook prints nothing on stdout, in every case: SessionStart stdout is added to the session's
  context.
* It always exits 0 and changes nothing when it cannot act: no CLAUDE_ENV_FILE, no --shims, a shim
  directory that does not exist, a shim path holding a character outside [A-Za-z0-9._/-] (the file
  is sourced, so such a path would be shell text), or an env file it cannot write. Each case but the
  first two says why on stderr.
* It reads its whole stdin (the hook's JSON input), so a large input does not break the pipe.
"""
import os
import shutil
import stat
import subprocess
from pathlib import Path

import pytest
from source_dir import source_path  # noqa: E402

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent
HOOK = ROOT / source_path("private_dot_local/bin/executable_claude-mise-path-hook")
ZSH = shutil.which("zsh")
MARK = "claude-mise-path-hook"


def run(args, env_file=None, stdin='{"hook_event_name":"SessionStart","source":"startup"}', extra_env=None):
    env = {"PATH": os.environ["PATH"], "HOME": os.environ.get("HOME", "/nonexistent")}
    if env_file is not None:
        env["CLAUDE_ENV_FILE"] = str(env_file)
    env.update(extra_env or {})
    return subprocess.run([str(HOOK), *args], input=stdin, capture_output=True, text=True,
                          env=env, timeout=30)


@pytest.fixture
def tree(tmp_path):
    """A shim directory and an install bin, each holding a `node` that prints which one it is."""
    shims = tmp_path / "mise" / "shims"
    install = tmp_path / "mise" / "installs" / "node" / "26.13.0" / "bin"
    for d, name in ((shims, "shim"), (install, "install")):
        d.mkdir(parents=True)
        node = d / "node"
        node.write_text(f"#!/bin/sh\necho {name}\n")
        node.chmod(node.stat().st_mode | stat.S_IXUSR)
    return tmp_path, shims, install


def resolve_node(shell, env_file, install):
    """`node` as a shell resolves it after sourcing env_file, starting from an install-first PATH."""
    script = f'. "{env_file}"; node'
    path = f"{install}:/usr/bin:/bin"
    out = subprocess.run([shell, "-c", script], capture_output=True, text=True,
                         env={"PATH": path, "HOME": "/nonexistent"}, timeout=30)
    assert out.returncode == 0, out.stderr
    return out.stdout.strip()


def test_shims_first_after_sourcing_sh(tree):
    tmp, shims, install = tree
    env_file = tmp / "env"
    env_file.touch()
    r = run(["--shims", str(shims)], env_file)
    assert r.returncode == 0, r.stderr
    assert r.stdout == ""
    assert resolve_node("/bin/sh", env_file, install) == "shim"


@pytest.mark.skipif(ZSH is None, reason="zsh not installed")
def test_shims_first_after_sourcing_zsh(tree):
    tmp, shims, install = tree
    env_file = tmp / "env"
    env_file.touch()
    run(["--shims", str(shims)], env_file)
    assert resolve_node(ZSH, env_file, install) == "shim"


def test_control_without_the_hook_the_install_wins(tree):
    """The probe can see the failure: with the env file left empty, the install's node answers."""
    tmp, _shims, install = tree
    env_file = tmp / "env"
    env_file.touch()
    assert resolve_node("/bin/sh", env_file, install) == "install"


def test_env_file_created_when_absent(tree):
    tmp, shims, install = tree
    env_file = tmp / "env"
    r = run(["--shims", str(shims)], env_file)
    assert r.returncode == 0 and r.stdout == ""
    assert resolve_node("/bin/sh", env_file, install) == "shim"


def test_added_once_across_resume_and_compact(tree):
    tmp, shims, _install = tree
    env_file = tmp / "env"
    env_file.touch()
    for source in ("startup", "resume", "compact"):
        r = run(["--shims", str(shims)], env_file,
                stdin=f'{{"hook_event_name":"SessionStart","source":"{source}"}}')
        assert r.returncode == 0 and r.stdout == ""
    lines = [l for l in env_file.read_text().splitlines() if MARK in l]
    assert len(lines) == 1, env_file.read_text()


def test_another_hooks_line_is_kept(tree):
    tmp, shims, _install = tree
    env_file = tmp / "env"
    env_file.write_text("export OTHER_HOOK=1\n")
    run(["--shims", str(shims)], env_file)
    text = env_file.read_text()
    assert text.startswith("export OTHER_HOOK=1\n")
    assert MARK in text


def test_no_env_file_variable_is_a_silent_noop(tree):
    _tmp, shims, _install = tree
    r = run(["--shims", str(shims)], env_file=None)
    assert (r.returncode, r.stdout, r.stderr) == (0, "", "")


def test_no_shims_argument_is_a_silent_noop(tree):
    tmp, _shims, _install = tree
    env_file = tmp / "env"
    env_file.touch()
    r = run([], env_file)
    assert (r.returncode, r.stdout, r.stderr) == (0, "", "")
    assert env_file.read_text() == ""


def test_missing_shim_directory_changes_nothing(tree):
    tmp, _shims, _install = tree
    env_file = tmp / "env"
    env_file.touch()
    r = run(["--shims", str(tmp / "absent")], env_file)
    assert r.returncode == 0 and r.stdout == ""
    assert "not a directory" in r.stderr
    assert env_file.read_text() == ""


@pytest.mark.parametrize("bad", ['x$(touch PWNED)', 'x"y', "x'y", "x y", "x`id`", "x;y"])
def test_unsafe_shim_path_is_refused(tree, bad):
    tmp, _shims, _install = tree
    shims = tmp / bad
    shims.mkdir()
    env_file = tmp / "env"
    env_file.touch()
    r = run(["--shims", str(shims)], env_file)
    assert r.returncode == 0 and r.stdout == ""
    assert "refusing" in r.stderr
    assert env_file.read_text() == ""
    assert not (tmp / "PWNED").exists()


def test_unwritable_env_file_fails_open(tree):
    tmp, shims, _install = tree
    env_file = tmp / "ro" / "env"
    env_file.parent.mkdir()
    env_file.touch()
    env_file.parent.chmod(0o500)
    env_file.chmod(0o400)
    try:
        r = run(["--shims", str(shims)], env_file)
    finally:
        env_file.parent.chmod(0o700)
        env_file.chmod(0o600)
    assert r.returncode == 0 and r.stdout == ""
    assert MARK in r.stderr


def test_large_stdin_is_read(tree):
    tmp, shims, _install = tree
    env_file = tmp / "env"
    env_file.touch()
    r = run(["--shims", str(shims)], env_file, stdin='{"pad":"' + "x" * 300_000 + '"}')
    assert r.returncode == 0 and r.stdout == ""
    assert MARK in env_file.read_text()


if __name__ == "__main__":
    import sys
    sys.exit(pytest.main([__file__, *sys.argv[1:]]))
